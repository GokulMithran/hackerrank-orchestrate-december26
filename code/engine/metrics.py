"""Pooled, unrounded metrics shared by candidates and comparison arms."""
from collections import defaultdict
from dataclasses import replace
from decimal import Decimal
import re

from contracts.models import CandidateMetrics, MetricValue, SecondaryValue
from engine.limits import applicable_limits, current_cap
from engine.snapshots import latest_outcome, latest_secondary


def cohort_conflict(assignments):
    return any(re.search(r"cannot clear household overlap|no cross-list|unlinked roster|"
                         r"never used the first-install assignment roster|cannot be joined back|"
                         r"receipt counts reconcile within each delivery only", text, re.I)
               for text in assignments)


def meets(value, operator, limit):
    if operator == "<=":
        return value <= limit
    if operator == ">=":
        return value >= limit
    raise ValueError("Unsupported secondary operator: " + operator)


def _status(snapshots):
    if any(s is not None and s.status == "pending" for s in snapshots):
        return "pending"
    if not snapshots or any(s is None or s.status == "unavailable" for s in snapshots):
        return "unavailable"
    if any(s.status == "partial_window" for s in snapshots):
        return "partial_window"
    return "confirmed"


def pooled_metrics(conn, request, deliveries):
    spend = sum((d.spend for d in deliveries), Decimal(0))
    outcomes = [latest_outcome(conn, d.delivery_id, request.success_event, request.as_of) for d in deliveries]
    secondary = [latest_secondary(conn, d.delivery_id, request.secondary_metric, request.as_of) for d in deliveries]
    primary_status = _status(outcomes)
    count = sum(s.value for s in outcomes) if primary_status == "confirmed" else None
    value = rank = None
    unit = "USD"
    if request.objective == "cost_per_outcome":
        if count:
            value = spend / count
            rank = -value if spend > 0 else None
        elif count == 0:
            primary_status = "unavailable"
    elif request.objective == "max_confirmed_outcomes":
        unit = "count"
        if count is not None:
            value = Decimal(count)
            rank = value / spend if spend > 0 else None
    elif request.objective == "net_value":
        if count is not None and request.outcome_value is not None:
            value = count * (request.outcome_value - (request.incentive_cost or Decimal(0))) - spend
            rank = value / spend if spend > 0 else None
        elif count is not None:
            primary_status = "unavailable"
    else:
        raise ValueError("Unsupported objective: " + request.objective)
    sec_status = _status(secondary)
    numerator = (sum(s.value for s in secondary)
                 if secondary and all(s is not None and s.value is not None for s in secondary) else None)
    denominator = (sum(s.denominator for s in secondary)
                   if secondary and all(s is not None and s.denominator is not None for s in secondary) else None)
    rate = passes = None
    if sec_status in ("confirmed", "partial_window"):
        if denominator:
            rate = Decimal(100) * numerator / denominator
            # Cross multiplication avoids both display rounding and recurring-decimal boundary errors.
            if sec_status == "confirmed":
                passes = meets(Decimal(100) * numerator, request.secondary_operator,
                               request.secondary_limit_pct * denominator)
        else:
            sec_status = "unavailable"
    primary = MetricValue(request.objective, value, unit, primary_status)
    secondary_value = SecondaryValue(request.secondary_metric, rate, "percent", sec_status,
                                     request.secondary_operator, request.secondary_limit_pct,
                                     passes, numerator, denominator)
    sources = tuple(d.delivery_id for d in deliveries) + tuple(s.report_id for s in outcomes + secondary if s)
    return spend, count, primary, secondary_value, rank, sources


def candidates(conn, ctx) -> list[CandidateMetrics]:
    groups = defaultdict(list)
    scopes = {s.scope_id: s for s in ctx.scopes if s.case_id == ctx.request.case_id}
    for d in ctx.deliveries:
        ad = ctx.ads.get(d.ad_id)
        if (d.scope_id in scopes and d.delivery_date <= ctx.request.as_of and ad
                and ad.ad_source == "campaign" and ad.campaign_id == ctx.request.campaign_id):
            groups[(d.ad_id, d.scope_id)].append(d)
    limits = applicable_limits(conn, scopes, ctx.request.as_of)
    result = []
    for (ad_id, scope_id), deliveries in sorted(groups.items()):
        deliveries.sort(key=lambda d: d.delivery_id)
        spend, count, primary, secondary, rank, sources = pooled_metrics(conn, ctx.request, deliveries)
        blockers = []
        if len(deliveries) > 1:
            ids = [d.delivery_id for d in deliveries]
            placeholders = ",".join("?" for _ in ids)
            assignments = conn.execute(
                f"SELECT assignment_method FROM ab_tests WHERE delivery_id IN ({placeholders}) AND reported_on<=?",
                (*ids, ctx.request.as_of.isoformat()))
            if cohort_conflict(row["assignment_method"] for row in assignments):
                count = rank = None
                primary = replace(primary, value=None, status="unavailable")
                secondary = replace(secondary, value=None, status="unavailable", meets_limit=None,
                                    numerator=None, denominator=None)
                blockers.append("unverified_cohort_pooling")
        if scopes[scope_id].eligible is not True:
            blockers.append("scope_ineligible")
        if primary.status != "confirmed" or primary.value is None or rank is None:
            blockers.append("primary_" + primary.status)
        if secondary.status != "confirmed" or secondary.meets_limit is not True:
            blockers.append("secondary_" + ("fails_limit" if secondary.meets_limit is False else secondary.status))
        cap = current_cap(limits, scope_id, ad_id)
        if cap is not None and cap <= 0 or scopes[scope_id].max_spend == 0:
            blockers.append("zero_cap")
        result.append(CandidateMetrics(ad_id, scope_id, tuple(d.delivery_id for d in deliveries),
                                        spend, count, primary, secondary, rank, sources,
                                        not blockers, tuple(blockers)))
    return result
