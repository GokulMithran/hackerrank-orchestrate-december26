"""Cutoff-bound completed comparisons and measured video segments."""
from collections import defaultdict
from datetime import date

from contracts.models import ComparisonArm, CompletedComparison, Segment
from engine.db import delivery_from_row
from engine.metrics import cohort_conflict, pooled_metrics


def comparisons(conn, ctx) -> list[CompletedComparison]:
    case_deliveries = {d.delivery_id for d in ctx.deliveries}
    allowed = case_deliveries | {d.delivery_id for d in ctx.peer_deliveries}
    if not allowed:
        return []
    placeholders = ",".join("?" for _ in allowed)
    rows = conn.execute(
        "SELECT t.*, d.* FROM ab_tests t LEFT JOIN delivery_report d USING(delivery_id) "
        f"WHERE t.comparison_id IN (SELECT comparison_id FROM ab_tests WHERE delivery_id IN ({placeholders})) "
        "ORDER BY t.comparison_id, t.arm_id, d.delivery_id",
        sorted(allowed))
    groups = defaultdict(list)
    for row in rows:
        groups[row["comparison_id"]].append(row)
    result = []
    cutoff = ctx.request.as_of.isoformat()
    for comparison_id, records in groups.items():
        if any(row["delivery_id"] not in allowed or row["reported_on"] > cutoff
               for row in records):
            continue
        arm_groups = defaultdict(list)
        for row in records:
            arm_groups[row["arm_id"]].append(row)
        # One visible arm cannot establish a completed comparison.
        if len(arm_groups) < 2:
            continue
        arms = []
        for arm_id, arm_rows in sorted(arm_groups.items()):
            deliveries = [delivery_from_row(r) for r in arm_rows]
            spend, count, primary, secondary, _, sources = pooled_metrics(conn, ctx.request, deliveries)
            poolable = len(deliveries) == 1 or not cohort_conflict(r["assignment_method"] for r in arm_rows)
            breakdown = []
            if not poolable:
                from dataclasses import replace
                count = None
                primary = replace(primary, value=None, status="unavailable")
                secondary = replace(secondary, value=None, status="unavailable", meets_limit=None,
                                    numerator=None, denominator=None)
                for delivery in deliveries:
                    cost, outcomes, p, s, _, evidence = pooled_metrics(conn, ctx.request, [delivery])
                    breakdown.append({"delivery_id": delivery.delivery_id, "spend": cost,
                                      "outcomes": outcomes, "primary": p, "secondary": s,
                                      "source_ids": evidence})
            arms.append(ComparisonArm(arm_id, tuple(d.delivery_id for d in deliveries),
                                      tuple(sorted({d.ad_id for d in deliveries})),
                                      tuple(sorted({d.scope_id for d in deliveries})),
                                      spend, count, primary, secondary, sources, poolable, tuple(breakdown)))
        # Preserve design descriptions from every arm; they can differ in the source.
        def descriptions(key):
            return "\n".join(dict.fromkeys(r[key] for r in records))
        result.append(CompletedComparison(comparison_id, tuple(arms), descriptions("assignment_method"),
                                           descriptions("changed_element"), descriptions("held_fixed"),
                                           max(date.fromisoformat(r["reported_on"]) for r in records)))
    return result


def segments(conn, delivery_id, as_of) -> list[Segment]:
    rows = conn.execute(
        "SELECT s.* FROM video_segment_metrics s JOIN delivery_report d USING(delivery_id) "
        "WHERE s.delivery_id=? AND s.reported_on<=? AND d.delivery_date<=? "
        "ORDER BY s.segment_start_ms, s.segment_end_ms, s.reported_on, s.segment_report_id",
        (delivery_id, as_of.isoformat(), as_of.isoformat()))
    return [Segment(r["segment_report_id"], r["delivery_id"], r["segment_start_ms"],
                    r["segment_end_ms"], r["playbacks_at_start"], r["playbacks_at_end"],
                    r["cta_clicks"], date.fromisoformat(r["reported_on"])) for r in rows]
