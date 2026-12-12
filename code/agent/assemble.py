"""Validate the model's explanatory answer and assemble the output row.

Numbers (allocations, residual, metrics, feasibility) always come from the engine. The model supplies
comparisons, creative recommendations, evidence notes and the rationale; those are checked against the
evidence registry (ids must have been retrieved for this case) before acceptance.
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from contracts.models import CandidateMetrics, Plan

ID_RE = re.compile(r"\b(?:ad|scope|delivery|ab-test|arm|outcome-report|secondary-report|ad-limit|video-segment|case)_\d+\b")
TS_RE = re.compile(r"(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?")


def _num(d: Decimal | None):
    if d is None:
        return None
    q = Decimal(d).quantize(Decimal("0.01"))
    return int(q) if q == q.to_integral_value() else float(q)


def _ts_ms(s: str) -> list[int]:
    out = []
    for m, sec, frac in TS_RE.findall(s or ""):
        out.append((int(m) * 60 + int(sec)) * 1000 + (int((frac + "00")[:3]) if frac else 0))
    return out


def validate_final(final: dict[str, Any], reg) -> list[str]:
    errs: list[str] = []
    known_ads = reg.known["ads"] | {a.ad_id for a in reg.ctx.peer_ads}
    for n in final.get("evidence_notes", []):
        if n.get("source_id") not in reg.registry:
            errs.append(f"evidence source_id {n.get('source_id')!r} was not retrieved for this case")
    for c in final.get("comparisons", []):
        st = c.get("status")
        if st == "analyzed":
            comp = reg.comparisons_seen.get(c.get("comparison_id"))
            if comp is None:
                errs.append(f"analyzed comparison {c.get('comparison_id')!r} not among retrieved completed comparisons")
                continue
            arm_ids = {a.arm_id for a in comp.arms}
            if set(c.get("arms", [])) != arm_ids:
                errs.append(f"{comp.comparison_id}: arms must be exactly {sorted(arm_ids)}")
            if not c.get("finding"):
                errs.append(f"{comp.comparison_id}: analyzed comparison needs a finding")
        elif st == "proposed":
            if c.get("comparison_id") is not None:
                errs.append("proposed comparison must have comparison_id null")
            if not c.get("decision_rule"):
                errs.append("proposed comparison needs a decision_rule")
            if len(c.get("arms", [])) < 2:
                errs.append("proposed comparison needs at least two arms")
        else:
            errs.append(f"comparison status must be analyzed or proposed, got {st!r}")
    for r in final.get("creative_recommendations", []):
        ad = r.get("ad_variant_id")
        if ad is not None and ad not in known_ads:
            errs.append(f"creative recommendation references unknown ad {ad!r}")
        sid = r.get("source_id")
        if sid is not None and sid not in reg.registry:
            errs.append(f"creative source_id {sid!r} was not retrieved")
        ref = r.get("reference") or ""
        ms = _ts_ms(ref)
        if ms and ad in reg.media_durations:
            if any(m > reg.media_durations[ad] for m in ms):
                errs.append(f"timestamp {ref!r} exceeds the video length of {ad}")
        elif ms and ad and ad not in reg.media_durations and not reg.segments_seen:
            errs.append(f"timestamp {ref!r} cited without inspecting the video or its segments")
    rat = final.get("rationale") or ""
    if not rat.strip():
        errs.append("rationale is empty")
    for tok in set(ID_RE.findall(rat)):
        if tok not in reg.registry and tok not in known_ads:
            errs.append(f"rationale mentions {tok} which was not retrieved for this case")
    funded = {a.ad_id for a in reg.solve_result.allocations} if reg.solve_result else set()
    blocked = {c.ad_id for c in reg.cands() if not c.fundable} - funded
    m = re.search(r"\b(?:fund|book|use|keep|choose)\s+(ad_\d+)", rat, re.I)
    if m and m.group(1) in blocked:
        errs.append(f"rationale recommends {m.group(1)} but the engine did not fund it")
    return errs


def decision_metric_row(c: CandidateMetrics) -> dict[str, Any]:
    s = c.secondary
    return {
        "ad_variant_id": c.ad_id, "scope": {"scope_id": c.scope_id},
        "spend_usd": _num(c.spend), "qualifying_outcomes": c.outcomes,
        "primary": {"name": c.primary.name, "value": _num(c.primary.value), "unit": c.primary.unit,
                    "status": c.primary.status},
        "secondary": {"name": s.name, "value": _num(s.value), "unit": s.unit, "status": s.status,
                      "numerator": s.numerator, "denominator": s.denominator,
                      "operator": s.operator, "limit": _num(s.limit), "meets_limit": s.meets_limit},
    }


def engine_evidence(reg) -> list[dict[str, str]]:
    req = reg.ctx.request
    refs = [{"source_id": req.case_id,
             "detail": f"{req.objective} for {req.success_event}; budget ${_num(req.budget)}; cutoff {req.as_of}; "
                       f"{req.secondary_metric} {req.secondary_operator} {_num(req.secondary_limit_pct)}%"}]
    scopes = {s.scope_id: s for s in reg.ctx.scopes}
    funded = {(a.ad_id, a.scope_id) for a in (reg.solve_result.allocations if reg.solve_result else ())}
    for sid, s in scopes.items():
        cap = "no scope-level cap" if s.max_spend is None else f"spend cap ${_num(s.max_spend)}"
        refs.append({"source_id": sid, "detail": f"{'Eligible' if s.eligible else 'Ineligible'} {s.region or s.country} "
                                                 f"{s.channel} ({s.audience}); {cap}"})
    for c in reg.cands():
        if (c.ad_id, c.scope_id) in funded:
            for i in c.source_ids:
                refs.append({"source_id": i, "detail": f"Evidence for funded {c.ad_id} in {c.scope_id}: "
                                                       f"{c.outcomes} qualifying outcomes on ${_num(c.spend)}; "
                                                       f"{c.secondary.name} {c.secondary.numerator}/{c.secondary.denominator}"})
    for l in reg.limits():
        if l.role == "current" and any(l.ad_id == a and l.scope_id == s for a, s in funded):
            refs.append({"source_id": l.limit_id, "detail": f"{l.ad_id} in {l.scope_id} capped at ${_num(l.max_spend)}: {l.reason}"})
    return refs


def build_plan(reg, final: dict[str, Any] | None) -> Plan:
    res = reg.solve_result
    eligible = {s.scope_id for s in reg.ctx.scopes if s.eligible}
    dms = [decision_metric_row(c) for c in reg.cands() if c.scope_id in eligible]
    refs = engine_evidence(reg)
    comps, creative, rationale = [], [], ""
    if final:
        seen = {r["source_id"] for r in refs}
        refs += [n for n in final.get("evidence_notes", []) if n["source_id"] not in seen]
        creative = [{k: v for k, v in r.items() if v is not None or k == "ad_variant_id"} for r in final.get("creative_recommendations", [])]
        for c in final.get("comparisons", []):
            c = dict(c)
            if c.get("status") == "proposed" and reg.policy and reg.policy.test:
                allocated = sum((a.amount for a in res.allocations), Decimal("0"))
                f = reg.engine.feasibility(reg.policy.test, reg.ctx.request.budget, allocated, reg.ctx.request.as_of)
                c.update({"estimated_cost_usd": _num(f.estimated_cost_usd), "available_for_test_usd": _num(f.available_for_test_usd),
                          "fits_budget": f.fits_budget})
                if f.fits_deadline is not None:
                    c["fits_deadline"] = f.fits_deadline
            comps.append(c)
        rationale = final.get("rationale", "")
    return Plan(case_id=reg.case_id, allocations=tuple(res.allocations), unallocated=res.unallocated,
                decision_metrics=dms, creative_recommendations=creative, comparisons=comps,
                evidence_refs=refs, rationale=rationale)
