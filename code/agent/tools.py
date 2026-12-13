"""Case-bound tool registry exposed to the model.

Every tool is bound at construction to one case and its cutoff; the model cannot pass a case id or
date. Each successful tool records the source ids it returned in an evidence registry, which is the
only pool of ids the final answer may cite. Tool output is compact JSON (data, not instructions).
"""
from __future__ import annotations

import base64
import json
from dataclasses import asdict, is_dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any, Callable

from agent.engine_api import EngineAPI
from agent.assemble import RATIONALE_CHAR_LIMIT
from agent.policy import (CURRENT_ASSET_REQUIREMENT, DELIVERED_WINDOW, POLICY_JSON_SCHEMA,
                          SETTLED_ZERO_FOLLOW_UP, explicit_arm_price, material_requirements, parse_policy,
                          stated_closed_scopes)
from contracts.models import RequestPolicy, TestSpec, ToolResult
from media import frames

MAX_FRAMES = 4


def jsonable(o: Any) -> Any:
    if is_dataclass(o):
        return {k: jsonable(v) for k, v in asdict(o).items()}
    if isinstance(o, dict):
        return {k: jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, Decimal):
        return float(round(o, 4))
    if isinstance(o, date):
        return o.isoformat()
    return o


def _schema(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": False}


class ToolRegistry:
    def __init__(self, engine: EngineAPI, ctx: Any):
        self.engine = engine
        self.ctx = ctx
        req = ctx.request
        self.case_id = req.case_id
        self.registry: set[str] = {req.case_id}
        self.calls: list[str] = []
        self._cands = None
        self._limits = None
        self.policy: RequestPolicy | None = None
        self.solve_result = None
        self.final: dict[str, Any] | None = None
        self.known = {
            "ads": {d.ad_id for d in ctx.deliveries},
            "scopes": {s.scope_id for s in ctx.scopes},
        }
        self.media_durations: dict[str, int] = {}
        self.viewed: dict[str, set[int | None]] = {}
        self.media_attempts: set[str] = set()
        self.creative_seen: set[str] = set()
        self.segments_seen: dict[str, list[Any]] = {}
        self.comparisons_seen: dict[str, Any] = {}
        self.comparisons_retrieved = False

    # ------------------------------------------------------------ cached engine reads
    def cands(self):
        if self._cands is None:
            self._cands = self.engine.candidates(self.ctx)
        return self._cands

    def limits(self):
        if self._limits is None:
            self._limits = self.engine.limits(self.ctx)
        return self._limits

    def settled_zero_follow_up(self):
        match = SETTLED_ZERO_FOLLOW_UP.search(self.ctx.request.question)
        if match is None:
            return None
        ad_id = match[1].lower()
        eligible = {scope.scope_id for scope in self.ctx.scopes if scope.eligible is True}
        counts = [c.outcomes for c in self.cands() if c.ad_id == ad_id and c.scope_id in eligible]
        return ad_id, bool(counts) and all(count == 0 for count in counts)

    def current_creative_limits(self, allocations):
        if not CURRENT_ASSET_REQUIREMENT.search(self.ctx.request.question):
            return {}
        current = {(limit.ad_id, limit.scope_id): limit.limit_id for limit in self.limits()
                   if limit.role == "current"}
        return {(allocation.ad_id, allocation.scope_id): current.get((allocation.ad_id, allocation.scope_id))
                for allocation in allocations}

    def viewed_delivery_window(self, ad_id, scope_id):
        times = self.viewed.get(ad_id, ())
        return any(segment.start_ms <= ts < segment.end_ms
                   for d in self.ctx.deliveries if (d.ad_id, d.scope_id) == (ad_id, scope_id)
                   for segment in self.segments_seen.get(d.delivery_id, ())
                   for ts in times if ts is not None)

    def _record(self, ids) -> None:
        self.registry.update(i for i in ids if i)

    # ------------------------------------------------------------ tool implementations
    def t_get_brief(self) -> ToolResult:
        return ToolResult(True, {"brief": self.engine.brief(self.ctx)[:4000]})

    def t_list_candidates(self) -> ToolResult:
        scopes = {s.scope_id: s for s in self.ctx.scopes}
        rows = []
        for c in self.cands():
            s = scopes.get(c.scope_id)
            rows.append({
                "ad_id": c.ad_id, "scope_id": c.scope_id,
                "scope": {"region": s.region, "audience": s.audience, "channel": s.channel, "language": s.language,
                          "os": s.os, "eligible": s.eligible, "scope_cap_usd": jsonable(s.max_spend)} if s else None,
                "delivery_ids": list(c.delivery_ids), "spend_usd": jsonable(c.spend), "outcomes": c.outcomes,
                "primary": jsonable(c.primary), "secondary": jsonable(c.secondary),
                "fundable": c.fundable, "blockers": list(c.blockers), "source_ids": list(c.source_ids)})
            self._record(c.source_ids + (c.scope_id, c.ad_id) + tuple(c.delivery_ids))
        data = {"candidates": rows}
        if gate := self.settled_zero_follow_up():
            data["conditional_follow_up"] = {"ad_id": gate[0], "settled_zero": gate[1]}
        return ToolResult(True, data)

    def t_get_limits(self) -> ToolResult:
        rows = [jsonable(l) for l in self.limits()]
        self._record(l.limit_id for l in self.limits())
        return ToolResult(True, {"ad_limits": rows})

    def t_get_funnel(self, delivery_id: str) -> ToolResult:
        if delivery_id not in {d.delivery_id for d in self.ctx.deliveries + self.ctx.peer_deliveries}:
            return ToolResult(False, error=f"unknown delivery {delivery_id} for this case")
        snaps = self.engine.funnel(self.ctx, delivery_id)
        self._record([delivery_id] + [s.report_id for s in snaps])
        return ToolResult(True, {"delivery_id": delivery_id, "reports": jsonable(snaps)})

    def t_get_comparisons(self) -> ToolResult:
        comps = self.engine.comparisons(self.ctx)
        self.comparisons_retrieved = True
        for c in comps:
            self.comparisons_seen[c.comparison_id] = c
            # Arm labels are scoped by comparison and can repeat across cases.
            self._record([c.comparison_id] + [i for a in c.arms for i in a.source_ids]
                         + [d for a in c.arms for d in a.delivery_ids])
        return ToolResult(True, {"completed_comparisons": jsonable(comps)})

    def t_get_video_segments(self, delivery_id: str) -> ToolResult:
        if delivery_id not in {d.delivery_id for d in self.ctx.deliveries} | {d.delivery_id for d in self.ctx.peer_deliveries}:
            return ToolResult(False, error=f"unknown delivery {delivery_id} for this case")
        segs = self.engine.segments(self.ctx, delivery_id)
        self.segments_seen[delivery_id] = segs
        self._record([delivery_id] + [s.segment_report_id for s in segs])
        return ToolResult(True, {"delivery_id": delivery_id, "segments": jsonable(segs),
                                 "note": "timestamps are ms from the start of the original video"})

    def _ad(self, ad_id: str):
        if ad_id in self.known["ads"]:
            return self.ctx.ads.get(ad_id)
        return next((a for a in self.ctx.peer_ads if a.ad_id == ad_id), None)

    def t_get_creative(self, ad_id: str) -> ToolResult:
        ad = self._ad(ad_id)
        if ad is None:
            return ToolResult(False, error=f"unknown ad {ad_id} for this case")
        media = frames.describe_media(ad.media_path).data if ad.media_path else None
        if media and media.get("duration_ms"):
            self.media_durations[ad_id] = media["duration_ms"]
        self.creative_seen.add(ad_id)
        self._record([ad_id])
        return ToolResult(True, {"ad_id": ad.ad_id, "source": ad.ad_source, "brand": ad.brand, "copy": ad.ad_copy,
                                 "cta": ad.cta, "media": media or "no media file"})

    def t_view_media(self, ad_id: str, timestamps_ms: list[int] | None = None) -> ToolResult:
        """Returns image blocks (handled specially by the loop)."""
        ad = self._ad(ad_id)
        if ad is None or not ad.media_path:
            return ToolResult(False, error=f"media_unavailable: no media for {ad_id}")
        self.media_attempts.add(ad_id)
        try:
            p = frames.safe_media_path(ad.media_path)
        except frames.MediaError as e:
            return ToolResult(False, error=f"media_unavailable: {e}")
        info = frames.probe(p)
        if info is None:
            return ToolResult(False, error=f"media_unavailable: cannot read media for {ad_id}")
        if info.kind == "image":
            try:
                jpeg = frames.image_for_model(p)
            except frames.MediaError as exc:
                return ToolResult(False, error=f"media_unavailable: {exc}")
            self.viewed[ad_id] = {None}
            self._record([ad_id])
            return ToolResult(True, {"ad_id": ad_id, "kind": "image", "images": [(None, jpeg)]})
        if not info.duration_ms:
            return ToolResult(False, error=f"media_unavailable: unknown duration for {ad_id}")
        self.media_durations[ad_id] = info.duration_ms
        ts = timestamps_ms or [0, info.duration_ms // 3, (2 * info.duration_ms) // 3]
        fr = frames.frames_at(p, ts[:MAX_FRAMES])
        if not fr:
            return ToolResult(False, error=f"media_unavailable: no frames extracted for {ad_id}")
        self.viewed.setdefault(ad_id, set()).update(f.ms for f in fr)
        self._record([ad_id])
        return ToolResult(True, {"ad_id": ad_id, "kind": "video", "duration_ms": info.duration_ms,
                                 "images": [(f.ms, f.jpeg) for f in fr]})

    def t_get_peer_ads(self) -> ToolResult:
        rows = []
        scopes = {s.scope_id: s for s in getattr(self.ctx, "peer_scopes", ())}
        for a in self.ctx.peer_ads:
            ds = [d for d in self.ctx.peer_deliveries if d.ad_id == a.ad_id]
            rows.append({"ad_id": a.ad_id, "brand": a.brand, "copy": a.ad_copy, "cta": a.cta,
                         "deliveries": jsonable(ds),
                         "audience_and_placement": [jsonable(scopes[s]) for s in sorted({d.scope_id for d in ds}) if s in scopes],
                         "note": "peer ad: inspiration only unless the goals, audience and windows are comparable"})
            self._record([a.ad_id] + [d.delivery_id for d in ds] + [d.scope_id for d in ds if d.scope_id in scopes])
        return ToolResult(True, {"peer_ads": rows})

    def t_submit_policy(self, policy: dict[str, Any]) -> ToolResult:
        req = self.ctx.request
        pol, errs = parse_policy(policy, req.question, self.known, request=req, limits=self.limits())
        if errs:
            return ToolResult(False, error="policy rejected: " + "; ".join(errs))
        if explicit := explicit_arm_price(req.question):
            price, span = explicit
            if pol.test and pol.test.price_per_arm is not None and pol.test.price_per_arm != price:
                return ToolResult(False, error=f"the request fixes each arm at {price} USD")
            pol = replace(pol, test=replace(pol.test or TestSpec(), price_per_arm=price),
                          spans={**pol.spans, "test": pol.spans.get("test", span)})
        required = material_requirements(req.question)
        if "worst_case" in required and pol.worst_case is None:
            return ToolResult(False, error="policy needs the unresolved cohort and worst-case audit counts")
        closed, _ = stated_closed_scopes(req.question, self.ctx.scopes)
        if not set(closed).issubset(pol.closed_scope_ids):
            return ToolResult(False, error=f"policy must close the scopes specified in the request: {closed}")
        res = self.engine.solve(self.ctx, self.cands(), self.limits(), pol)
        if ("fixed_booking" in required and res.reservations is None
                and not (pol.options or (pol.economics and pol.economics.reservation_prices))):
            return ToolResult(False, error="policy needs the stated indivisible booking prices and restrictions")
        if "excluded_ad_ids" in required:
            if any(a.ad_id not in self.creative_seen and a.ad_id not in self.viewed for a in res.allocations):
                return ToolResult(False, error="inspect each fundable creative against the placement conditions first")
            if any(self._ad(a.ad_id).media_path and a.ad_id not in self.viewed for a in res.allocations):
                return ToolResult(False, error="view the proposed asset before authorizing this creative-restricted spend")
        for (ad_id, scope_id), limit_id in self.current_creative_limits(res.allocations).items():
            if limit_id is None or limit_id not in self.registry:
                return ToolResult(False, error=f"retrieve the current approval for {ad_id} in {scope_id} with get_limits; "
                                   "exclude this option if approval cannot be verified")
            if ad_id not in self.viewed:
                return ToolResult(False, error=f"view the actual approved asset for {ad_id} in {scope_id}, or exclude it")
            if DELIVERED_WINDOW.search(req.question) and not self.viewed_delivery_window(ad_id, scope_id):
                return ToolResult(False, error=f"retrieve the delivery segments for {ad_id} in {scope_id} and view a "
                                   "frame inside its served window, or exclude the unverified option")
        self.policy, self.solve_result = pol, res
        self._record(r.source_id for r in (res.reservations or ()))
        feasibility = None
        if pol.test:
            feasibility = self.engine.feasibility(pol.test, req.budget, req.budget - res.unallocated, req.as_of)
        return ToolResult(True, {"engine_allocation": [{"ad_id": a.ad_id, "scope_id": a.scope_id, "usd": jsonable(a.amount)}
                                                       for a in res.allocations],
                                 "unallocated_usd": jsonable(res.unallocated), "notes": list(res.notes),
                                 "option_choice": res.option_choice,
                                 "signed_reservations": jsonable(res.reservations),
                                 "test_feasibility": jsonable(feasibility),
                                 "next": ("Use this allocation. The signed-reservation results supersede historical fundability "
                                          "for those quotes. Retrieve any remaining evidence before submit_final.")})

    def t_check_test_feasibility(self, test: dict[str, Any]) -> ToolResult:
        pol, errs = parse_policy({"test": test, "spans": {"test": test.pop("span", "")} if isinstance(test, dict) else {}},
                                 self.ctx.request.question, self.known)
        if errs or pol is None or pol.test is None:
            return ToolResult(False, error="; ".join(errs) or "invalid test spec")
        if (explicit := explicit_arm_price(self.ctx.request.question)) and pol.test.price_per_arm != explicit[0]:
            return ToolResult(False, error=f"the request fixes each arm at {explicit[0]} USD")
        if self.solve_result is None:
            return ToolResult(False, error="submit the rollout policy before assessing test feasibility")
        allocated = sum((a.amount for a in self.solve_result.allocations), Decimal("0"))
        f = self.engine.feasibility(pol.test, self.ctx.request.budget, allocated, self.ctx.request.as_of)
        self.policy = replace(self.policy, test=pol.test, spans={**self.policy.spans, **pol.spans})
        return ToolResult(True, jsonable(f))

    def t_submit_final(self, **final: Any) -> ToolResult:
        from agent.assemble import validate_final  # local import avoids cycle
        if self.solve_result is None:
            return ToolResult(False, error="call submit_policy first (use {} if the question adds no constraints)")
        errs = validate_final(final, self)
        if errs:
            return ToolResult(False, error="final answer rejected: " + "; ".join(errs[:12]))
        self.final = final
        return ToolResult(True, {"accepted": True})

    # ------------------------------------------------------------ model-facing definitions
    def definitions(self) -> list[dict[str, Any]]:
        S = {"type": "string"}
        ref = {"type": "object", "properties": {"source_id": S, "detail": S}, "required": ["source_id", "detail"],
               "additionalProperties": False}
        comp = {"type": "object", "additionalProperties": True,
                "properties": {"status": {"type": "string", "enum": ["analyzed", "proposed"]},
                               "comparison_id": {"type": ["string", "null"]},
                               "arms": {"type": "array", "items": S}, "varied": {"type": "array", "items": S},
                               "held_fixed": {"type": "array", "items": S}, "finding": S, "decision_rule": S},
                "required": ["status", "comparison_id", "arms", "varied", "held_fixed"]}
        crea = {"type": "object", "additionalProperties": False,
                "properties": {"ad_variant_id": {"type": ["string", "null"]}, "element": S, "proposed_change": S,
                               "reference": {"type": ["string", "null"]}, "reason": S,
                               "source_id": {"type": ["string", "null"]}},
                "required": ["ad_variant_id", "element", "proposed_change"]}
        return [
            {"name": "get_brief", "description": "Campaign brief: goal, audience, qualifying outcome definition, budget, deadline.",
             "input_schema": _schema({})},
            {"name": "list_candidates", "description": "All client ad x scope candidates for this case with pooled spend, qualifying outcomes, primary metric, secondary metric vs the request limit, status (confirmed/pending/unavailable), fundability, blockers, scope caps and the report ids behind each number. Numbers are computed by the engine from evidence visible at the cutoff.",
             "input_schema": _schema({})},
            {"name": "get_limits", "description": "Ad-specific spend/capacity limits for this case's scopes, with role current/future/superseded and the reason text.",
             "input_schema": _schema({})},
            {"name": "get_funnel", "description": "All funnel and outcome report snapshots (latest visible at cutoff) for one delivery, e.g. installs, starts, submissions. Use when the question asks about intermediate funnel steps.",
             "input_schema": _schema({"delivery_id": S}, ["delivery_id"])},
            {"name": "get_comparisons", "description": "Completed A/B comparisons visible at the cutoff that involve this case's ads: arms, deliveries per arm, what changed, what was held fixed, and per-arm pooled metrics.",
             "input_schema": _schema({})},
            {"name": "get_video_segments", "description": "Timestamp-range playback and CTA-click metrics for one video delivery (ms from the original video start).",
             "input_schema": _schema({"delivery_id": S}, ["delivery_id"])},
            {"name": "get_creative", "description": "Ad copy, CTA label, source (campaign/peer) and media metadata (duration) for one ad.",
             "input_schema": _schema({"ad_id": S}, ["ad_id"])},
            {"name": "view_media", "description": "Look at the actual image, or at video frames at specific timestamps (ms from start; max 4). Use only when a visual detail could change what to fund or test.",
             "input_schema": _schema({"ad_id": S, "timestamps_ms": {"type": "array", "items": {"type": "integer"}, "maxItems": 4}}, ["ad_id"])},
            {"name": "get_peer_ads", "description": "Competitor/peer ads linked to this campaign with their deliveries. Inspiration/benchmark only; never fundable.",
             "input_schema": _schema({})},
            {"name": "check_test_feasibility", "description": "Engine-computed cost/budget/deadline feasibility for a proposed A/B test. Include a verbatim 'span' from the question that states the prices or deadline.",
             "input_schema": {"type": "object", "properties": {"test": {"type": "object"}}, "required": ["test"]}},
            {"name": "submit_policy", "description": "Submit request-specific constraints stated in the question (fixed booking options, minimum outcome counts, closed scopes, excluded ads, economics, test prices/deadline, worst-case audit). Every field you set needs a verbatim question span in `spans`. Submit {} when the question adds nothing beyond the request row. The engine then computes the allocation.",
             "input_schema": {"type": "object", "properties": {"policy": POLICY_JSON_SCHEMA}, "required": ["policy"]}},
            {"name": "submit_final", "description": f"Submit all four fields. Use [] for unused arrays and keep rationale within {RATIONALE_CHAR_LIMIT} characters. Put tests in comparisons and edits in creative_recommendations. Cite only retrieved ids.",
             "input_schema": {"type": "object", "additionalProperties": False, "required": ["rationale", "comparisons", "creative_recommendations", "evidence_notes"],
                              "properties": {"rationale": {"type": "string", "maxLength": RATIONALE_CHAR_LIMIT},
                                             "comparisons": {"type": "array", "items": comp},
                                             "creative_recommendations": {"type": "array", "items": crea},
                                             "evidence_notes": {"type": "array", "items": ref}}}},
        ]

    def dispatch(self, name: str, args: dict[str, Any]) -> ToolResult:
        self.calls.append(name)
        fn: Callable[..., ToolResult] | None = getattr(self, f"t_{name}", None)
        if fn is None:
            return ToolResult(False, error=f"unknown tool {name}")
        if not isinstance(args, dict):
            return ToolResult(False, error="tool arguments must be an object")
        try:
            if name == "submit_policy":
                if set(args) != {"policy"} or not isinstance(args["policy"], dict):
                    return ToolResult(False, error="submit_policy needs exactly one policy object")
                return fn(args["policy"])
            if name == "check_test_feasibility":
                if set(args) != {"test"} or not isinstance(args["test"], dict):
                    return ToolResult(False, error="check_test_feasibility needs exactly one test object")
                return fn(dict(args["test"]))
            for key in ("ad_id", "delivery_id"):
                if key in args and not isinstance(args[key], str):
                    return ToolResult(False, error=key + " must be a string")
            if "timestamps_ms" in args:
                times = args["timestamps_ms"]
                if not isinstance(times, list) or len(times) > MAX_FRAMES or any(type(t) is not int or t < 0 for t in times):
                    return ToolResult(False, error="timestamps_ms must contain at most four nonnegative integers")
            return fn(**args)
        except (TypeError, ValueError):
            return ToolResult(False, error=f"bad arguments for {name}")


def tool_result_content(r: ToolResult) -> list[dict[str, Any]] | str:
    """Convert a ToolResult into Messages API tool_result content (text JSON + optional images)."""
    if not r.ok:
        return json.dumps({"error": r.error})
    data = dict(r.data) if isinstance(r.data, dict) else {"data": r.data}
    images = data.pop("images", None)
    blocks: list[dict[str, Any]] = [{"type": "text", "text": json.dumps(data, separators=(",", ":"), default=str)}]
    for ms, jpeg in images or []:
        if ms is not None:
            blocks.append({"type": "text", "text": f"frame at {ms} ms"})
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                   "data": base64.standard_b64encode(jpeg).decode()}})
    return blocks
