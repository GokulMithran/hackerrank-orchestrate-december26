"""Rebuild the advisory report from real sample inputs; never case-specific logic."""
import csv
import json
from decimal import Decimal

import config
from contracts.models import RequestPolicy
from engine.allocate import solve
from engine.db import connect, load_case
from engine.limits import applicable_limits
from engine.metrics import candidates


def test_samples_regression():
    conn = connect(config.DATA_DIR)
    matches, mismatches, rows = 0, [], []
    amounts = []
    capacity_bindings = []
    try:
        with (config.DATA_DIR / "sample_output.csv").open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                ctx = load_case(conn, row["case_id"], config.DATA_DIR)
                cands = candidates(conn, ctx)
                limits = applicable_limits(conn, [s.scope_id for s in ctx.scopes], ctx.request.as_of)
                result = solve(ctx, cands, limits, RequestPolicy())
                expected = {(a["ad_variant_id"], a["scope"]["scope_id"]): Decimal(str(a["allocation_usd"]))
                            for a in json.loads(row["allocations_json"])}
                actual = {(a.ad_id, a.scope_id): a.amount for a in result.allocations}
                expected_rest = Decimal(row["unallocated_budget_usd"])
                amounts.extend(expected.values())
                amounts.append(expected_rest)
                agrees = actual == expected and result.unallocated == expected_rest
                matches += agrees
                rows.append(f"| {row['case_id']} | {'exact' if agrees else 'mismatch'} | {sum(actual.values(), Decimal(0))} | {result.unallocated} |")
                for limit in limits:
                    if limit.role == "current" and limit.remaining_capacity is not None:
                        cand = next((c for c in cands if (c.ad_id, c.scope_id) == (limit.ad_id, limit.scope_id)), None)
                        if cand and cand.outcomes and (limit.ad_id, limit.scope_id) in actual:
                            inferred = Decimal(limit.remaining_capacity) * cand.spend / cand.outcomes
                            if actual[limit.ad_id, limit.scope_id] > inferred:
                                capacity_bindings.append(f"{row['case_id']}: {limit.limit_id}, inferred capacity cap {inferred}, allocation {actual[limit.ad_id, limit.scope_id]}")
                if not agrees:
                    detail = [f"### {row['case_id']}", f"Expected: {expected}; unallocated {expected_rest}.",
                              f"Engine: {actual}; unallocated {result.unallocated}.",
                              "The empty-policy ranked fill selected the following placements under the recorded constraints:"]
                    for cand in cands:
                        detail.append(f"- {cand.ad_id}/{cand.scope_id}: rank={cand.rank_value}, secondary={cand.secondary}, blockers={cand.blockers}; sources={cand.source_ids}.")
                    detail += [f"Scopes: {ctx.scopes}", f"Limits: {limits}", f"Request: {ctx.request.question}",
                               f"Sample rationale: {row['rationale']}"]
                    mismatches.append("\n\n".join(detail))
    finally:
        conn.close()
    whole_dollars = all(a == a.to_integral_value() for a in amounts)
    report = ["# Engine-only sample regression", "",
              f"Agreement: **{matches}/{len(rows)} exact** on placement/amount mappings and unallocated budget. Allocation order is not significant.", "",
              "Reproduction: `python -m pytest code` (Python 3.10; no LLM calls). This test regenerates this report from the request CSVs, eight read-only SQLite databases, and `dataset/sample_output.csv`.", "",
              f"All {len(amounts)} sample allocation/unallocated amounts are whole dollars: **{whole_dollars}**. This does not imply a whole-dollar minimum. Greedy allocations floor to cents so they never exceed a cap or leave a usable dollar fraction behind. The writer displays Decimal values to two decimal places.", "",
              "## Assumptions and interface resolutions", "",
              "- D-007: eligible NULL scope cap means no scope cap. The alternative is observable by setting `engine.allocate.NULL_SCOPE_CAP_MEANS_UNBOOKABLE = True`; both interpretations are tested. Samples contain no eligible NULL-cap scope and cannot resolve this assumption.",
              "- Ad limits are keyed by `(scope_id, ad_id)`. Spending for the same pair is accumulated across bundle items; scope caps are shared across all ads. The plan's `test_shared_ad_cap_across_scopes` exercises separate recorded limits for the same ad across scopes. No global ad cap can be represented by the frozen contract; no such cap is inferred.",
              "- Positive `remaining_capacity` is informational because B9 leaves its conversion to spend open. Explicit zero capacity blocks spend. Hypothetical capacity × historical cost-per-outcome bindings in these sample allocations: " + str(len(capacity_bindings)) + ".",
              "- Budget validation resolves `case_id` against `config.DATA_DIR` request CSVs (scored first, samples second); neither frozen Plan nor the official CSV carries budget. Unknown IDs fail closed.",
              "- A completed comparison needs at least two visible arms. Metrics pool only visible deliveries and latest visible reports, preserving pending status. Every arm's recorded design description is preserved.",
              "- Dependencies and frozen contracts remain unchanged. The engine consumes typed policies; policy extraction and span validation belong to the separate agent work order.", "",
              "## Sample results", "", "| Case | Agreement | Allocated USD | Unallocated USD |", "|---|---|---:|---:|", *rows, "",
              "## Mismatches", "", *(mismatches or ["None. All 37 samples agree without case-specific rules."]), "",
              "## Capacity sensitivity", "", *(capacity_bindings or ["No sample allocation exceeds the hypothetical remaining-capacity × historical-cost-per-outcome bound. This does not settle B9 for other requests."]), ""]
    with (config.REPO_ROOT / "docs" / "sample_regression.md").open("w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(report))
    assert len(rows) == 37
    assert whole_dollars
    assert matches >= 36, "See docs/sample_regression.md for every mismatch and its underlying records"
