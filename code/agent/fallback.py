"""Degraded path: deterministic engine plan with a templated rationale. Never invents evidence and
never funds anything the engine did not mark fundable. Used when the model fails, runs out of budget
or time, or its answer cannot be validated."""
from __future__ import annotations

import re

from contracts.models import RequestPolicy, SolveResult
from agent.assemble import _num, build_plan
from agent.policy import CURRENT_ASSET_REQUIREMENT, directly_stated_minimum, material_requirements, stated_closed_scopes


def fallback_plan(reg, reason: str):
    req = reg.ctx.request
    needs_approval = CURRENT_ASSET_REQUIREMENT.search(req.question)
    if needs_approval:
        reg.solve_result = SolveResult((), req.budget, ("Unverified current placement approval.",))
    if reg.solve_result is None:
        minimum, span = directly_stated_minimum(req.question)
        closed, closure = stated_closed_scopes(req.question, reg.ctx.scopes)
        spans = {key: text for key, text in (("min_outcomes", span), ("closed_scope_ids", closure)) if text}
        reg.policy = reg.policy or RequestPolicy(min_outcomes=minimum, closed_scope_ids=closed, spans=spans)
        requirements = material_requirements(req.question)
        if not requirements or requirements == {"fixed_booking"}:
            result = reg.engine.solve(reg.ctx, reg.cands(), reg.limits(), reg.policy)
            if not requirements or result.reservations is not None:
                reg.solve_result = result
        if reg.solve_result is None:
            reg.solve_result = SolveResult((), req.budget, ("Unverified question-specific rollout requirements.",))
            return build_plan(reg, {"rationale": f"Keep the full budget of {_num(req.budget)} USD unallocated until the "
                                                  "request-specific rollout conditions can be verified."})
    res = reg.solve_result
    if needs_approval:
        rationale = (f"Keep {_num(req.budget)} USD unallocated until the current placement approval and the "
                     "actual creative can be verified together.")
    else:
        funded = "; ".join(f"{a.ad_id} in {a.scope_id} ${_num(a.amount)}" for a in res.allocations) or "nothing"
        blocked = sorted({f"{c.ad_id}/{c.scope_id} ({', '.join(c.blockers)})" for c in reg.cands() if not c.fundable})[:4]
        rationale = (f"Funded {funded} by {req.objective.replace('_', ' ')} among candidates that pass "
                     f"{req.secondary_metric} {req.secondary_operator} {_num(req.secondary_limit_pct)}% with settled evidence "
                     f"at {req.as_of}. ${_num(res.unallocated)} stays unallocated because no further eligible, settled, "
                     "within-limit capacity exists.")
        if blocked:
            rationale += " Not funded: " + "; ".join(blocked) + "."
    rationale += f" [degraded: {reason}]"
    completed = []
    if reg.comparisons_seen or re.search(
            r"\b(?:A/B|completed (?:\w+ ){0,2}(?:test|comparison)|assignment audit|finished test|treatment|control arm)\b",
            req.question, re.I):
        reg.t_get_comparisons()
        for comparison in reg.comparisons_seen.values():
            facts = []
            for arm in comparison.arms:
                primary, secondary = arm.primary, arm.secondary
                limit = "passes" if secondary.meets_limit is True else "fails" if secondary.meets_limit is False else "unsettled"
                outcomes = (f"{arm.outcomes} qualifying outcomes" if arm.outcomes is not None else
                            "an unsettled or unavailable qualifying count")
                observed_primary = "unavailable" if primary.value is None else str(_num(primary.value))
                observed_secondary = "unavailable" if secondary.value is None else f"{_num(secondary.value)}%"
                facts.append(f"{arm.arm_id} spent {arm.spend} USD with {outcomes}. "
                             f"{primary.name} {observed_primary} ({primary.status}). "
                             f"{secondary.name} {observed_secondary} ({secondary.status}, {limit}).")
                if not arm.poolable:
                    facts.append("The assignment audit prevents pooling this arm's delivery counts.")
            completed.append({"status": "analyzed", "comparison_id": comparison.comparison_id,
                              "arms": [a.arm_id for a in comparison.arms], "varied": [], "held_fixed": [],
                              "finding": " ".join(facts)})
    plan = build_plan(reg, {"rationale": rationale, "comparisons": completed,
                            "creative_recommendations": [], "evidence_notes": []})
    return plan
