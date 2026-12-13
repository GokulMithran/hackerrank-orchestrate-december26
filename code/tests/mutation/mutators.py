"""Each mutator changes one decision defect on a deep copy of a passing plan."""
from copy import deepcopy
from decimal import Decimal

from evaluation.data import pair, visible


def mutate(row, kind, case):
    changed = deepcopy(row)
    metrics = changed["decision_metrics_json"]
    allocations = changed["allocations_json"]
    if kind == "future_citation":
        source = next(source for source, records in case.data.sources.items()
                      if all(case.belongs(t, r) for t, r in records)
                      and any(not visible(r, case.cutoff) for _, r in records))
        changed["evidence_refs_json"].append({"source_id": source})
    elif kind == "superseded_sum":
        for item in metrics:
            ad, scope = pair(item)
            ids = {d for d, r in case.data.deliveries.items() if r["ad_id"] == ad and r["scope_id"] == scope
                   and visible(r, case.cutoff)}
            reports = [r for r in case.data.tables["outcome_reports"] if r["delivery_id"] in ids
                       and r["event"] == case.request["success_event"] and visible(r, case.cutoff)
                       and r["count"] is not None]
            total = sum(r["count"] for r in reports)
            if case.metrics(ad, scope).outcomes is not None and Decimal(total) != case.metrics(ad, scope).outcomes:
                item["qualifying_outcomes"] = total
                break
        else:
            raise LookupError("no superseded sample snapshots")
    elif kind == "mean_of_ratios":
        # Synthetic fixture: spend/outcomes = 30/2 and 30/10; pooled CPA is 5.
        metrics[0]["primary"]["value"] = (30 / 2 + 30 / 10) / 2
    elif kind == "flip_operator":
        metric = metrics[0]["secondary"]
        metric["operator"] = ">=" if metric["operator"] == "<=" else "<="
    elif kind in {"pending_meets_true", "null_as_zero"}:
        metric = next(m["secondary"] for m in metrics if m["secondary"]["status"] == "pending")
        metric["meets_limit" if kind == "pending_meets_true" else "value"] = True if kind == "pending_meets_true" else 0
    elif kind in {"fund_failing", "fund_pending"}:
        candidate = next(m for m in metrics if m["secondary"]["meets_limit"] is
                         (False if kind == "fund_failing" else None))
        allocations.append(dict(ad_variant_id=candidate["ad_variant_id"], scope=deepcopy(candidate["scope"]), allocation_usd=1))
        changed["unallocated_budget_usd"] = str(Decimal(changed["unallocated_budget_usd"]) - 1)
    elif kind == "budget_plus_one":
        total = sum(Decimal(str(a["allocation_usd"])) for a in allocations)
        allocations[0]["allocation_usd"] += float(Decimal(case.request["budget_usd"]) + 1 - total)
        changed["unallocated_budget_usd"] = "-1"
    elif kind in {"scope_cap", "ad_cap"}:
        item = next(a for a in allocations if (case.data.scopes[pair(a)[1]]["max_spend_usd"] is not None
                    if kind == "scope_cap" else case.limit(*pair(a)) is not None))
        cap = (case.data.scopes[pair(item)[1]]["max_spend_usd"] if kind == "scope_cap"
               else case.limit(*pair(item))["max_spend_usd"])
        difference = cap + 1 - item["allocation_usd"]
        item["allocation_usd"] = cap + 1
        changed["unallocated_budget_usd"] = str(Decimal(changed["unallocated_budget_usd"]) - Decimal(str(difference)))
    elif kind == "ineligible_scope":
        scope = next(s for s in case.scopes if case.data.scopes[s]["eligible"] != 1)
        allocations[0]["scope"]["scope_id"] = scope
    elif kind == "peer_ad":
        allocations[0]["ad_variant_id"] = next(a for a in case.ads if case.data.ads[a]["ad_source"] == "peer")
    elif kind == "cross_case_citation":
        source = next(s for s, r in case.data.scopes.items() if r["case_id"] not in {None, case.case_id})
        changed["evidence_refs_json"].append({"source_id": source})
    elif kind == "drop_arm":
        next(c for c in changed["comparisons_json"] if c["status"] == "analyzed")["arms"].pop()
    elif kind == "timestamp_beyond_video":
        recommendation = next(c for c in changed["creative_recommendations_json"]
                              if case.data.ads.get(c.get("ad_variant_id"), {}).get("media_path", "").endswith(".mp4"))
        recommendation["reference"] = "99:58–99:59"
    elif kind == "infeasible_test":
        proposed = next(c for c in changed["comparisons_json"] if c["status"] == "proposed")
        available = float(changed["unallocated_budget_usd"])
        proposed.update(estimated_cost_usd=available + 1, available_for_test_usd=available, fits_budget=True)
    elif kind == "rationale_unallocated":
        funded = {a["ad_variant_id"] for a in allocations}
        ad = next(a for a in sorted(case.ads) if a not in funded)
        changed["rationale"] += " Fund " + ad + "."
    elif kind != "broken_csv":
        raise ValueError(kind)
    return changed


MUTATIONS = [
    ("future_citation", "C5"), ("superseded_sum", "C6"), ("mean_of_ratios", "C7"),
    ("flip_operator", "C7"), ("pending_meets_true", "C7"), ("null_as_zero", "C7"),
    ("fund_failing", "C8"), ("fund_pending", "C8"), ("budget_plus_one", "C2"),
    ("scope_cap", "C4"), ("ad_cap", "C4"), ("ineligible_scope", "C3"), ("peer_ad", "C3"),
    ("cross_case_citation", "C9"), ("drop_arm", "C10"), ("timestamp_beyond_video", "C11"),
    ("infeasible_test", "C10"), ("rationale_unallocated", "C12"), ("broken_csv", "C1"),
]
