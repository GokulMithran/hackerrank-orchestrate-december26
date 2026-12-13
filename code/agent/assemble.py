"""Validate the model's explanatory answer and assemble the output row.

Numbers (allocations, residual, metrics, feasibility) always come from the engine. The model supplies
comparisons, creative recommendations, evidence notes and the rationale; those are checked against the
evidence registry (ids must have been retrieved for this case) before acceptance.
"""
from __future__ import annotations

import json
import re
import unicodedata
from decimal import Decimal
from typing import Any

from contracts.models import CandidateMetrics, Plan
from agent.policy import BOOKING_EXPANSION, COMPLETED_TEST, DENIES_SETTLED_ZERO, EXPANSION_CLAIM, PROPOSE_TEST
from engine.allocate import funded_booking_headroom

ID_RE = re.compile(r"\b(?:ad|scope|delivery|ab-test|arm|outcome-report|secondary-report|ad-limit|video-segment|case)_\d+\b")
TS_RE = re.compile(r"(\d{1,2}):([0-5]\d)(?:\.(\d{1,3}))?")
TS_LIKE = re.compile(r"(?<!\d)\d+(?::\d+)+(?:\.\d+)?(?!\d)")
RATIONALE_CHAR_LIMIT = 900
STILL_REQUEST = re.compile(r"\b(?:which|the|both|each)\s+(?:existing\s+)?(?:still|image|photo)s?\b", re.I)
EXACT_COPY_REQUEST = re.compile(
    r"\b(?:pull|quote|provide|show|cite|give)\b[^.!?]{0,40}\b(?:actual|exact)\s+(?:ad\s+)?(?:copy|wording)\b", re.I)
PEER_IDEA = re.compile(r"\b(?:suggest|propose|recommend)\s+(?:one|a|an)\s+(?:idea|angle|lesson)\b"
                       r"[^.!?]{0,100}\bpeer\b", re.I)
PENDING_ZERO = re.compile(r"\b(?:pending|unsettled)\b[^.;]{0,100}\b0\s*(?:of|out of|/)\s*\d+\b", re.I)


def _num(d: Decimal | None):
    if d is None:
        return None
    q = Decimal(d).quantize(Decimal("0.01"))
    return int(q) if q == q.to_integral_value() else float(q)


def _ts_ms(s: str) -> list[int] | None:
    out = []
    for token in TS_LIKE.findall(s):
        match = TS_RE.fullmatch(token)
        if match is None:
            return None
        m, sec, frac = match.groups()
        out.append((int(m) * 60 + int(sec)) * 1000 + (int((frac + "00")[:3]) if frac else 0))
    return out


def _timecode(milliseconds: int) -> str:
    minutes, remainder = divmod(milliseconds, 60_000)
    seconds, fraction = divmod(remainder, 1000)
    return f"{minutes:02d}:{seconds:02d}.{fraction:03d}"


def _contains_catalog_words(quote: str, copy: str) -> bool:
    quoted = " ".join(quote.casefold().split())
    catalog = " ".join(copy.casefold().split())
    if not quoted:
        return False
    if quoted in catalog:
        return True
    # Allow a text-only excerpt of catalog copy that includes decorative emoji.
    text_only = "".join(" " if unicodedata.category(char) == "So" else char
                        for char in catalog if char not in "\ufe0e\ufe0f\u200d")
    return quoted in " ".join(text_only.split())


def validate_final(final: dict[str, Any], reg) -> list[str]:
    errs: list[str] = []
    arrays = ("comparisons", "creative_recommendations", "evidence_notes")
    required = {*arrays, "rationale"}
    if missing := required - set(final):
        errs.append(f"missing {', '.join(sorted(missing))}; provide [] for any unused arrays")
    if extra := set(final) - required:
        errs.append(f"unexpected fields: {', '.join(sorted(extra))}")
    rationale = final.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip():
        errs.append("rationale must be nonempty text")
    elif len(rationale.strip()) > RATIONALE_CHAR_LIMIT:
        errs.append(f"rationale has {len(rationale.strip())} characters; shorten it to {RATIONALE_CHAR_LIMIT} and move comparison details into comparisons")
    for field in arrays:
        if field in final and (not isinstance(final[field], list) or len(final[field]) > 24
                               or any(not isinstance(item, dict) for item in final[field])):
            errs.append(f"{field} must be an array of up to 24 objects")
    if errs:
        return errs
    if BOOKING_EXPANSION.search(reg.ctx.request.question) and EXPANSION_CLAIM.search(rationale):
        errs.append("the engine adds the booking expansion figures after validation; omit expansion or headroom claims from rationale")
    proposed = [item for item in final["comparisons"] if item.get("status") == "proposed"]
    follow_up = reg.settled_zero_follow_up()
    if follow_up:
        ad_id, settled_zero = follow_up
        if not settled_zero and proposed:
            errs.append(f"the eligible cohort for {ad_id} has no verified settled zero; omit the proposed test")
        elif settled_zero and not proposed:
            errs.append(f"the eligible cohort for {ad_id} settled at zero; include the requested follow-up test")
        elif settled_zero and any(DENIES_SETTLED_ZERO.search(text) for text in (
                rationale, *(item.get("decision_rule") or "" for item in proposed if isinstance(item.get("decision_rule"), str)))):
            errs.append(f"the eligible cohort for {ad_id} settled at zero even though cost per outcome is undefined")
    elif PROPOSE_TEST.search(reg.ctx.request.question) and not proposed:
        errs.append("the request asks for a proposed test; add a proposed comparison object with arms, varied, held_fixed and decision_rule")
    if COMPLETED_TEST.search(reg.ctx.request.question):
        if not reg.comparisons_retrieved:
            errs.append("the request asks about a completed test; call get_comparisons to check what was available")
        elif reg.comparisons_seen and not any(item.get("status") == "analyzed" for item in final["comparisons"]):
            errs.append("include the retrieved completed test as an analyzed comparison, separate from any proposed test")
    if PEER_IDEA.search(reg.ctx.request.question) and not final["creative_recommendations"]:
        errs.append("the request asks for an idea from a peer creative; add a recommendation with its evidence source")
    known_ads = reg.known["ads"] | {a.ad_id for a in reg.ctx.peer_ads}
    for n in final.get("evidence_notes", []):
        if not isinstance(n.get("detail"), str) or not n["detail"].strip():
            errs.append("evidence notes require a nonempty detail")
        if n.get("source_id") not in reg.registry:
            errs.append(f"evidence source_id {n.get('source_id')!r} was not retrieved for this case")
    allocations = reg.solve_result.allocations if reg.solve_result else ()
    cited = {n.get("source_id") for n in final["evidence_notes"] if isinstance(n.get("source_id"), str)}
    for (ad_id, scope_id), limit_id in reg.current_creative_limits(allocations).items():
        if limit_id not in cited:
            errs.append(f"cite the current placement approval {limit_id} for {ad_id} in {scope_id} and explain how its asset meets it")
    for c in final.get("comparisons", []):
        if any(not isinstance(c.get(k), list) or not c[k] or any(
                not isinstance(s, str) or not s.strip() for s in c[k]) for k in ("arms", "varied", "held_fixed")):
            errs.append("comparison arms, varied and held_fixed need nonempty string lists")
            continue
        st = c.get("status")
        if st == "analyzed":
            comp = reg.comparisons_seen.get(c.get("comparison_id"))
            if comp is None:
                errs.append(f"analyzed comparison {c.get('comparison_id')!r} not among retrieved completed comparisons")
                continue
            if STILL_REQUEST.search(reg.ctx.request.question):
                ads = {ad_id for arm in comp.arms for ad_id in arm.ad_ids
                       if ad_id in reg.ctx.ads and reg.ctx.ads[ad_id].media_path.lower().endswith(
                           (".jpg", ".jpeg", ".png", ".webp"))}
                if missing_assets := ads - reg.media_attempts:
                    errs.append(f"inspect the comparison stills with view_media before describing them: {sorted(missing_assets)}")
            arm_ids = {a.arm_id for a in comp.arms}
            if set(c["arms"]) != arm_ids or len(c["arms"]) != len(arm_ids):
                errs.append(f"{comp.comparison_id}: set \"arms\" to exactly {json.dumps(sorted(arm_ids))} "
                            "(bare arm ids, no ad IDs or notes; no extra fields); put ad IDs in varied or finding")
            if not c.get("finding"):
                errs.append(f"{comp.comparison_id}: analyzed comparison needs a finding")
        elif st == "proposed":
            if c.get("comparison_id") is not None:
                errs.append("proposed comparison must have comparison_id null")
            if not c.get("decision_rule"):
                errs.append("proposed comparison needs a decision_rule")
            if len(c.get("arms", [])) < 2:
                errs.append("proposed comparison needs at least two arms")
            if reg.policy and reg.policy.test and len(c["arms"]) != reg.policy.test.arms:
                errs.append("proposed comparison must use the arm count from the assessed test")
        else:
            errs.append(f"comparison status must be analyzed or proposed, got {st!r}")
    for r in final.get("creative_recommendations", []):
        if any(not isinstance(r.get(k), str) or not r[k].strip() for k in ("element", "proposed_change")):
            errs.append("creative recommendation needs an element and proposed change")
            continue
        ad = r.get("ad_variant_id")
        if ad is not None and ad not in known_ads:
            errs.append(f"creative recommendation references unknown ad {ad!r}")
        sid = r.get("source_id")
        if not isinstance(sid, str) or sid not in reg.registry:
            errs.append(f"creative source_id {sid!r} was not retrieved")
            continue
        ref = r.get("reference") or ""
        if not isinstance(ref, str):
            errs.append("creative reference must be text")
            continue
        is_copy = ref.lower().startswith("copy line:")
        ms = [] if is_copy else _ts_ms(ref)
        if ms is None:
            errs.append("invalid video timestamp; use mm:ss or mm:ss.mmm, for example 00:04.800")
            continue
        if ms:
            deliveries = {d.delivery_id: d.ad_id for d in reg.ctx.deliveries + reg.ctx.peer_deliveries}
            matched = [s for delivery, segments in reg.segments_seen.items() if deliveries.get(delivery) == ad
                       for s in segments if s.segment_report_id == sid]
            from_segment = any(s.start_ms <= min(ms) <= max(ms) <= s.end_ms for s in matched)
            from_frames = (sid == ad and ad in reg.media_durations and any(
                t is not None and min(ms) <= t <= max(ms) for t in reg.viewed.get(ad, ())))
            if len(ms) > 2 or ms != sorted(ms) or not (from_segment or from_frames) or (
                    ad in reg.media_durations and max(ms) > reg.media_durations[ad]):
                viewed = sorted(t for t in reg.viewed.get(ad, ()) if t is not None)
                choices = [f"{s.segment_report_id} covers {_timecode(s.start_ms)}–{_timecode(s.end_ms)}" for s in matched]
                if viewed:
                    choices.append(f"cite {ad} for viewed frames such as " + ", ".join(map(_timecode, viewed[:4])))
                evidence = "; ".join(choices) if choices else f"retrieve a matching segment or view frames for {ad}"
                errs.append(f"use one timestamp or one range, in order, for {ad} whose source supports it: {evidence}")
        elif is_copy:
            ad_record = reg.ctx.ads.get(sid)
            if ad_record is None:
                ad_record = next((a for a in reg.ctx.peer_ads if a.ad_id == sid), None)
            quote = ref.partition(":")[2].strip()
            quote = re.sub(rf"\s+\({re.escape(sid)}\)$", "", quote)
            quote = quote.strip().strip("'\"“”‘’")
            quote = re.sub(r"(?:…|\.{3})$", "", quote).rstrip()
            if ad_record is None or not _contains_catalog_words(quote, ad_record.ad_copy or ""):
                errs.append("quote the observed copy and use its retrieved ad ID as source_id")
        elif ad is not None and sid == ad and ad not in reg.creative_seen and ad not in reg.viewed:
            errs.append(f"inspect creative {ad} before citing it")
    rat = final.get("rationale") or ""
    if not rat.strip():
        errs.append("rationale is empty")
    described_arms = {arm.arm_id for comp in reg.comparisons_seen.values() for arm in comp.arms}
    for tok in set(ID_RE.findall(rat)):
        if tok not in reg.registry and tok not in known_ads and tok not in described_arms:
            errs.append(f"rationale mentions {tok} which was not retrieved for this case")
    funded = {a.ad_id for a in reg.solve_result.allocations} if reg.solve_result else set()
    if EXACT_COPY_REQUEST.search(reg.ctx.request.question):
        quotes = {item["ad_variant_id"] for item in final["creative_recommendations"]
                  if isinstance(item.get("ad_variant_id"), str) and item.get("ad_variant_id") == item.get("source_id")
                  and isinstance(item.get("reference"), str) and item["reference"].lower().startswith("copy line:")}
        if missing := funded - quotes:
            errs.append(f"include a sourced copy line and its message emphasis for each funded ad: {sorted(missing)}")
    for m in re.finditer(r"\b(?:fund|funded|book|use|keep|choose)\s+(ad_\d+)", rat, re.I):
        # A negated instruction ("do not fund ad_x") is not a recommendation.
        if re.search(r"\b(?:not|never|don't|cannot|can't|avoid|without)\s+$", rat[:m.start()], re.I):
            continue
        if m[1].lower() not in funded:
            errs.append(f"rationale recommends {m[1]} but the engine did not fund it; if the evidence disqualifies "
                        "an ad, call submit_policy with it in excluded_ad_ids so the engine allocation matches")
    if PENDING_ZERO.search(rat) and any(
            c.secondary.status == "pending" for c in reg.cands()):
        errs.append("the pending secondary numerator is unknown; do not report zero resolved observations")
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
    reservations = {r.source_id for r in (reg.solve_result.reservations or ())} if reg.solve_result else set()
    for l in reg.limits():
        if l.role == "current" and (l.limit_id in reservations or (l.ad_id, l.scope_id) in funded):
            refs.append({"source_id": l.limit_id, "detail": f"{l.ad_id} in {l.scope_id} capped at ${_num(l.max_spend)}: {l.reason}"})
    return refs


def build_plan(reg, final: dict[str, Any] | None) -> Plan:
    res = reg.solve_result
    eligible = {s.scope_id for s in reg.ctx.scopes if s.eligible}
    dms = [decision_metric_row(c) for c in reg.cands() if c.scope_id in eligible]
    for dm in dms:
        reservation = next((r for r in (res.reservations or ()) if
                            (r.ad_id, r.scope_id) == (dm["ad_variant_id"], dm["scope"]["scope_id"])), None)
        if reservation:
            dm["reservation_projection"] = {
                "status": "projected", "source_id": reservation.source_id, "price_usd": _num(reservation.price),
                "qualifying_outcomes": reservation.outcomes,
                "contribution_per_outcome_usd": _num(reservation.contribution_per_outcome),
                "net_value_usd": _num(reservation.net_value),
            }
        items = [item for item in res.booking_projection
                 if item.ad_id == dm["ad_variant_id"] and item.scope_id == dm["scope"]["scope_id"]]
        if items:
            dm["booking_projection"] = [
                {"source_id": reg.case_id, "status": "projected", "allocation_usd": _num(item.spend),
                 "qualifying_outcomes": item.outcomes, "secondary_numerator": item.adverse,
                 "secondary_denominator": item.adverse_denominator} for item in items]
    refs = engine_evidence(reg)
    reg.registry.update(r["source_id"] for r in refs)
    comps, creative, rationale = [], [], ""
    if final:
        seen = {r["source_id"] for r in refs}
        refs += [n for n in final.get("evidence_notes", []) if n["source_id"] not in seen]
        creative = [{k: v for k, v in r.items() if v is not None or k == "ad_variant_id"} for r in final.get("creative_recommendations", [])]
        for r in creative:
            if (source := r.get("source_id")) and source not in {e["source_id"] for e in refs}:
                refs.append({"source_id": source, "detail": f"Source for the {r['element']} recommendation."})
        for c in final.get("comparisons", []):
            c = {key: c[key] for key in ("status", "comparison_id", "arms", "varied", "held_fixed",
                                         "finding", "decision_rule") if key in c}
            if c["status"] == "analyzed":
                comparison = reg.comparisons_seen[c["comparison_id"]]
                c["arms"] = [arm.arm_id for arm in comparison.arms]
                c["varied"] = comparison.changed_element.splitlines()
                c["held_fixed"] = comparison.held_fixed.splitlines()
                c["arm_results"] = [_arm_result(arm) for arm in comparison.arms]
                for source in (comparison.comparison_id, *(sid for arm in comparison.arms for sid in arm.source_ids)):
                    if source not in {r["source_id"] for r in refs}:
                        refs.append({"source_id": source, "detail": f"Assignment or result for {comparison.comparison_id}."})
            elif reg.policy and reg.policy.test:
                test = reg.policy.test
                allocated = sum((a.amount for a in res.allocations), Decimal("0"))
                f = reg.engine.feasibility(test, reg.ctx.request.budget, allocated, reg.ctx.request.as_of)
                c["test_terms"] = {"arms": test.arms, "price_per_arm": _num(test.price_per_arm),
                                   "fees": _num(test.fees), "delivery_days": test.delivery_days,
                                   "reporting_days": test.reporting_days,
                                   "result_deadline": test.result_deadline.isoformat() if test.result_deadline else None}
                if f.estimated_cost_usd is not None:
                    c.update({"estimated_cost_usd": _num(f.estimated_cost_usd), "available_for_test_usd": _num(f.available_for_test_usd),
                              "fits_budget": f.fits_budget})
                if f.fits_deadline is not None:
                    c["fits_deadline"] = f.fits_deadline
            comps.append(c)
        rationale = final.get("rationale", "")
    if res.reservations is not None:
        rationale = _signed_reservation_rationale(res, reg.ctx.request.incentive_cost or Decimal(0))
    if BOOKING_EXPANSION.search(reg.ctx.request.question):
        if res.reservations is not None or res.option_choice is not None:
            rationale += " The indivisible booking terms do not authorize incremental spending."
        elif res.allocations:
            details = []
            for (ad, scope), amount in funded_booking_headroom(reg.ctx, res.allocations, reg.limits()).items():
                room = "no explicit cap" if amount is None else f"{amount:.2f} USD"
                details.append(f"{ad} in {scope}: {room}")
            rationale += " Additional spending room under current caps after these allocations is " + ", ".join(details) + "."
        else:
            rationale += " The plan has no funded booking to expand."
    return Plan(case_id=reg.case_id, allocations=tuple(res.allocations), unallocated=res.unallocated,
                decision_metrics=dms, creative_recommendations=creative, comparisons=comps,
                evidence_refs=refs, rationale=rationale)


def _signed_reservation_rationale(result, incentive):
    if result.option_choice is None:
        return (f"Keep {result.unallocated:.2f} USD unallocated. No applicable signed alternative "
                "clears the settlement, budget and positive projected outcome or value checks.")
    chosen = next(offer for offer in result.reservations if offer.source_id == result.option_choice)
    alternatives = []
    for offer in result.reservations:
        detail = f"{offer.ad_id} at {offer.price:.2f} USD projects {offer.outcomes} qualifying outcomes"
        if offer.net_value is not None:
            detail += (f" at {offer.contribution_per_outcome:.2f} USD contribution per outcome before the "
                       f"{incentive:.2f} USD incentive, for {offer.net_value:.2f} USD net contribution")
        alternatives.append(detail)
    return (f"Book {chosen.ad_id} in {chosen.scope_id} at the signed {chosen.price:.2f} USD price "
            f"under {chosen.source_id}. The settled secondary rate clears the limit. "
            f"{'; '.join(alternatives)}. Keep {result.unallocated:.2f} USD unallocated.")


def _arm_result(arm):
    from agent.tools import jsonable
    return {"arm_id": arm.arm_id, "delivery_ids": list(arm.delivery_ids), "spend_usd": _num(arm.spend),
            "poolable": arm.poolable, "delivery_results": jsonable(arm.by_delivery),
            "qualifying_outcomes": arm.outcomes,
            "primary": {"name": arm.primary.name, "value": _num(arm.primary.value), "status": arm.primary.status},
            "secondary": {"name": arm.secondary.name, "value": _num(arm.secondary.value),
                          "status": arm.secondary.status, "meets_limit": arm.secondary.meets_limit}}
