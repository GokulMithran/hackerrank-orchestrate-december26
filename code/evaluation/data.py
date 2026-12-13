"""Independent, read-only evidence access and historical recomputation.

No production calculations are reused. SQLite connections are short-lived and
opened with mode=ro; all subsequent inspection operates on in-memory records.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
import sqlite3


TABLES = {
    "case_scopes": "scope_id", "ads": "ad_id", "delivery_report": "delivery_id",
    "outcome_reports": "report_id", "secondary_reports": "report_id",
    "ad_limits": "limit_id", "ab_tests": "comparison_id",
    "video_segment_metrics": "segment_report_id",
}


def number(value):
    if isinstance(value, bool) or value is None:
        raise ValueError("expected finite number")
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("expected finite number")
    return result


def pair(item):
    return item["ad_variant_id"], item["scope"]["scope_id"]


def objects(value):
    """Walk all objects, including optional nested evidence fields."""
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def source_ids(row):
    return {obj["source_id"] for obj in objects(row) if isinstance(obj.get("source_id"), str)}


def visible(record, cutoff):
    available = record.get("reported_on") or record.get("delivery_date")
    return available is None or available <= cutoff


def settled(record, cutoff):
    return record is not None and (not record.get("settles_on") or record["settles_on"] <= cutoff)


def latest(records, cutoff, key):
    selected = {}
    for record in records:
        if visible(record, cutoff):
            group = tuple(record[k] for k in key)
            if group not in selected or record["reported_on"] > selected[group]["reported_on"]:
                selected[group] = record
    return selected


class Data:
    def __init__(self, directory: Path):
        self.directory = Path(directory).resolve()
        self.tables = {}
        self.sources = defaultdict(list)
        for table, key in TABLES.items():
            connection = sqlite3.connect((self.directory / (table + ".sqlite")).as_uri() + "?mode=ro", uri=True)
            try:
                connection.row_factory = sqlite3.Row
                records = [dict(row) for row in connection.execute('SELECT * FROM "' + table + '"')]
            finally:
                connection.close()
            self.tables[table] = records
            for record in records:
                self.sources[record[key]].append((table, record))
                if table == "ab_tests":
                    self.sources[record["arm_id"]].append((table, record))
        self.ads = {r["ad_id"]: r for r in self.tables["ads"]}
        self.scopes = {r["scope_id"]: r for r in self.tables["case_scopes"]}
        self.deliveries = {r["delivery_id"]: r for r in self.tables["delivery_report"]}
        self.duration_cache = {}

    def case(self, request, row):
        return Case(self, request, row)


@dataclass(frozen=True)
class Metrics:
    spend: Decimal
    outcomes: Decimal | None
    primary: Decimal | None
    primary_status: str
    secondary: Decimal | None
    secondary_status: str
    meets: bool | None
    numerator: Decimal | None
    denominator: Decimal | None


class Case:
    def __init__(self, data, request, row):
        self.data, self.request, self.row = data, request, row
        self.cutoff = request["as_of"]
        self.case_id = request["case_id"]
        self.scopes = {s for s, r in data.scopes.items() if r["case_id"] == self.case_id}
        self.ads = {a for a, r in data.ads.items() if r["campaign_id"] == request["campaign_id"]}
        peer_scopes = {r["scope_id"] for r in data.deliveries.values()
                       if r["ad_id"] in self.ads and data.ads[r["ad_id"]]["ad_source"] == "peer"
                       and data.scopes[r["scope_id"]]["case_id"] is None}
        self.evidence_scopes = self.scopes | peer_scopes
        self.delivery_ids = {d for d, r in data.deliveries.items()
                             if r["scope_id"] in self.evidence_scopes and r["ad_id"] in self.ads}
        self.outcomes = latest(data.tables["outcome_reports"], self.cutoff, ("delivery_id", "event"))
        self.secondary = latest(data.tables["secondary_reports"], self.cutoff, ("delivery_id", "metric"))
        self._metrics = {}

    def belongs(self, table, record):
        if table == "ads":
            return record["ad_id"] in self.ads
        if table == "case_scopes":
            return record["scope_id"] in self.evidence_scopes
        if table == "ad_limits":
            return record["scope_id"] in self.evidence_scopes and record["ad_id"] in self.ads
        return record["delivery_id"] in self.delivery_ids

    def limit(self, ad, scope):
        rows = [r for r in self.data.tables["ad_limits"] if r["ad_id"] == ad and r["scope_id"] == scope
                and visible(r, self.cutoff) and r["effective_on"] <= self.cutoff]
        return max(rows, key=lambda r: (r["effective_on"], r["reported_on"]), default=None)

    def metrics(self, ad, scope):
        if (ad, scope) in self._metrics:
            return self._metrics[ad, scope]
        deliveries = [r for r in self.data.deliveries.values()
                      if r["ad_id"] == ad and r["scope_id"] == scope and visible(r, self.cutoff)]
        result = self.metrics_for_deliveries(deliveries)
        self._metrics[ad, scope] = result
        return result

    def metrics_for_deliveries(self, deliveries):
        spend = sum((number(r["spend_usd"]) for r in deliveries), Decimal(0))
        outcomes = [self.outcomes.get((r["delivery_id"], self.request["success_event"])) for r in deliveries]
        secondary = [self.secondary.get((r["delivery_id"], self.request["secondary_metric"])) for r in deliveries]

        def state(records, fields):
            if any(r is not None and (r[fields[0]] is None or not settled(r, self.cutoff)) for r in records):
                return "pending"
            if not records or any(r is None or any(r[f] is None for f in fields) for r in records):
                return "unavailable"
            return "confirmed"

        ps = state(outcomes, ("count",))
        count = sum((number(r["count"]) for r in outcomes), Decimal(0)) if ps == "confirmed" else None
        primary = None
        if count is not None:
            objective = self.request["objective"]
            if objective == "cost_per_outcome":
                primary = spend / count if count else None
                if not count:
                    ps = "unavailable"
            elif objective == "max_confirmed_outcomes":
                primary = count
            elif objective == "net_value":
                if self.request.get("outcome_value_usd"):
                    primary = count * (number(self.request["outcome_value_usd"]) -
                                       number(self.request.get("incentive_cost_usd") or 0)) - spend
                else:
                    ps = "unavailable"
            else:
                ps = "unavailable"
        ss = state(secondary, ("numerator", "denominator"))
        num = (sum((number(r["numerator"]) for r in secondary), Decimal(0))
               if secondary and all(settled(r, self.cutoff) and r["numerator"] is not None for r in secondary) else None)
        den = (sum((number(r["denominator"]) for r in secondary), Decimal(0))
               if secondary and all(r is not None and r["denominator"] is not None for r in secondary) else None)
        rate = meets = None
        if ss == "confirmed":
            if any(s["denominator"] == 0 for s in secondary):
                ss = "unavailable"
            else:
                rate = 100 * num / den
                if any(date.fromisoformat(s["reported_on"]) < date.fromisoformat(d["delivery_date"]) +
                       timedelta(days=s["window_days"] or 0) for d, s in zip(deliveries, secondary)):
                    ss = "partial_window"
                else:
                    limit = number(self.request["secondary_limit_pct"])
                    meets = 100 * num <= limit * den if self.request["secondary_operator"] == "<=" else 100 * num >= limit * den
        if len(deliveries) > 1:
            ids = {d["delivery_id"] for d in deliveries}
            restrictions = ("cannot clear household overlap", "no cross-list", "unlinked roster",
                            "never used the first-install assignment roster", "cannot be joined back",
                            "receipt counts reconcile within each delivery only")
            for assignment in self.data.tables["ab_tests"]:
                if assignment["delivery_id"] in ids and visible(assignment, self.cutoff) and any(
                        warning in assignment.get("assignment_method", "").lower() for warning in restrictions):
                    return Metrics(spend, None, None, "unavailable", None, "unavailable", None, None, None)
        return Metrics(spend, count, primary, ps, rate, ss, meets, num, den)
