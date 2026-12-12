"""Degraded path: deterministic engine plan with a templated rationale. Never invents evidence and
never funds anything the engine did not mark fundable. Used when the model fails, runs out of budget
or time, or its answer cannot be validated."""
from __future__ import annotations

from contracts.models import RequestPolicy
from agent.assemble import _num, build_plan


def fallback_plan(reg, reason: str):
    if reg.solve_result is None:
        reg.policy = RequestPolicy()
        reg.solve_result = reg.engine.solve(reg.ctx, reg.cands(), reg.limits(), reg.policy)
    res = reg.solve_result
    funded = "; ".join(f"{a.ad_id} in {a.scope_id} ${_num(a.amount)}" for a in res.allocations) or "nothing"
    blocked = sorted({f"{c.ad_id}/{c.scope_id} ({', '.join(c.blockers)})" for c in reg.cands() if not c.fundable})[:4]
    req = reg.ctx.request
    rationale = (f"Funded {funded} by {req.objective.replace('_', ' ')} among candidates that pass "
                 f"{req.secondary_metric} {req.secondary_operator} {_num(req.secondary_limit_pct)}% with settled evidence "
                 f"at {req.as_of}. ${_num(res.unallocated)} stays unallocated because no further eligible, settled, "
                 f"within-limit capacity exists.")
    if blocked:
        rationale += " Not funded: " + "; ".join(blocked) + "."
    rationale += f" [degraded: {reason}]"
    plan = build_plan(reg, {"rationale": rationale, "comparisons": [], "creative_recommendations": [], "evidence_notes": []})
    return plan
