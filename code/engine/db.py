"""Read-only access to the supplied databases and request files."""
from __future__ import annotations

import csv
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from contracts.models import AdRow, CaseRequest, Delivery, Scope


def connect(data_dir: Path) -> sqlite3.Connection:
    # Only the in-memory coordinator is writable; every attached file is read-only.
    conn = sqlite3.connect(":memory:", uri=True)
    conn.row_factory = sqlite3.Row
    tables = ("case_scopes", "ads", "delivery_report", "outcome_reports",
              "secondary_reports", "ad_limits", "ab_tests", "video_segment_metrics")
    try:
        for table in tables:
            uri = (Path(data_dir) / (table + ".sqlite")).resolve().as_uri() + "?mode=ro"
            conn.execute('ATTACH DATABASE ? AS "' + table + '_db"', (uri,))
        conn.execute("PRAGMA query_only = ON")
        return conn
    except Exception:
        conn.close()
        raise


def decimal_or_none(value):
    return None if value is None or value == "" else Decimal(str(value))


def load_request(case_id: str, data_dir: Path) -> CaseRequest:
    for name in ("marketing_requests.csv", "sample_marketing_requests.csv"):
        path = Path(data_dir) / name
        if not path.exists():
            continue
        with path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if row["case_id"] == case_id:
                    return CaseRequest(
                        case_id, row["campaign_id"], row["question"],
                        date.fromisoformat(row["as_of"]), date.fromisoformat(row["decision_deadline"]),
                        Decimal(row["budget_usd"]), row["objective"], row["success_event"],
                        decimal_or_none(row["outcome_value_usd"]),
                        decimal_or_none(row["incentive_cost_usd"]), row["secondary_metric"],
                        row["secondary_operator"], Decimal(row["secondary_limit_pct"]),
                    )
    raise KeyError("Unknown request: " + case_id)


def load_brief(campaign_id: str, data_dir: Path) -> str:
    for path in sorted((Path(data_dir) / "campaign_briefs").glob("*.md")):
        content = path.read_text(encoding="utf-8")
        if "`" + campaign_id + "`" in content:
            return content
    return ""


def delivery_from_row(row) -> Delivery:
    return Delivery(row["delivery_id"], row["scope_id"], row["ad_id"],
                    date.fromisoformat(row["delivery_date"]), row["impressions"],
                    row["clicks"], row["interactions"], row["video_starts"],
                    Decimal(str(row["spend_usd"])))


@dataclass(frozen=True)
class CaseContext:
    request: CaseRequest
    scopes: list[Scope]
    deliveries: list[Delivery]
    ads: dict[str, AdRow]
    peer_ads: list[AdRow]
    peer_deliveries: list[Delivery]
    peer_scopes: list[Scope] = field(default_factory=list)


def scope_from_row(row):
    data = dict(row)
    data["max_spend"] = decimal_or_none(data.pop("max_spend_usd"))
    data["eligible"] = None if data["eligible"] is None else data["eligible"] == 1
    return Scope(**data)


def load_case(conn: sqlite3.Connection, case_id: str, data_dir: Path) -> CaseContext:
    request = load_request(case_id, data_dir)
    scopes = [scope_from_row(row) for row in conn.execute(
        "SELECT * FROM case_scopes WHERE case_id=? ORDER BY scope_id", (case_id,))]
    ads = {r["ad_id"]: AdRow(**dict(r)) for r in conn.execute(
        "SELECT * FROM ads WHERE campaign_id=? ORDER BY ad_id", (request.campaign_id,))}
    deliveries = [delivery_from_row(r) for r in conn.execute(
        "SELECT d.* FROM delivery_report d JOIN case_scopes s USING(scope_id) "
        "JOIN ads a USING(ad_id) WHERE s.case_id=? AND a.campaign_id=? "
        "AND a.ad_source='campaign' AND d.delivery_date<=? ORDER BY d.delivery_id",
        (case_id, request.campaign_id, request.as_of.isoformat()))]
    peers = [a for a in ads.values() if a.ad_source == "peer"]
    peer_deliveries = [delivery_from_row(r) for r in conn.execute(
        "SELECT d.* FROM delivery_report d JOIN ads a USING(ad_id) "
        "JOIN case_scopes s USING(scope_id) WHERE a.campaign_id=? "
        "AND a.ad_source='peer' AND s.case_id IS NULL AND d.delivery_date<=? "
        "ORDER BY d.delivery_id", (request.campaign_id, request.as_of.isoformat()))]
    peer_ids = sorted({d.scope_id for d in peer_deliveries})
    keys = ",".join("?" for _ in peer_ids)
    peer_scopes = ([scope_from_row(r) for r in conn.execute(
        f"SELECT * FROM case_scopes WHERE scope_id IN ({keys}) ORDER BY scope_id", peer_ids)] if peer_ids else [])
    return CaseContext(request, scopes, deliveries, ads, peers, peer_deliveries, peer_scopes)
