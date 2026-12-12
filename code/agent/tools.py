"""Case-bound tool registry exposed to the model.

Every tool is bound at construction to one case and its cutoff; the model cannot pass a case id or
date. Each successful tool records the source ids it returned in an evidence registry, which is the
only pool of ids the final answer may cite. Tool output is compact JSON (data, not instructions).
"""
from __future__ import annotations

import base64
import json
from dataclasses import asdict, is_dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Callable

from agent.engine_api import EngineAPI
from agent.policy import POLICY_JSON_SCHEMA, parse_policy
from contracts.models import RequestPolicy, ToolResult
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
            "ads": {a for a in ctx.ads} | {d.ad_id for d in ctx.deliveries},
            "scopes": {s.scope_id for s in ctx.scopes},
        }
        self.media_durations: dict[str, int] = {}
        self.segments_seen: dict[str, list[Any]] = {}
        self.comparisons_seen: dict[str, Any] = {}

    # ------------------------------------------------------------ cached engine reads
    def cands(self):
        if self._cands is None:
            self._cands = self.engine.candidates(self.ctx)
        return self._cands

    def limits(self):
        if self._limits is None:
            self._limits = self.engine.limits(self.ctx)
        return self._limits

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
            self._record(c.source_ids + (c.scope_id,) + tuple(c.delivery_ids))
        return ToolResult(True, {"candidates": rows})

    def t_get_limits(self) -> ToolResult:
        rows = [jsonable(l) for l in self.limits()]
        self._record(l.limit_id for l in self.limits())
        return ToolResult(True, {"ad_limits": rows})

    def t_get_funnel(self, delivery_id: str) -> ToolResult:
        if delivery_id not in {d.delivery_id for d in self.ctx.deliveries}:
            return ToolResult(False, error=f"unknown delivery {delivery_id} for this case")
        snaps = self.engine.funnel(self.ctx, delivery_id)
        self._record([delivery_id] + [s.report_id for s in snaps])
        return ToolResult(True, {"delivery_id": delivery_id, "reports": jsonable(snaps)})

    def t_get_comparisons(self) -> ToolResult:
        comps = self.engine.comparisons(self.ctx)
        for c in comps:
            self.comparisons_seen[c.comparison_id] = c
            self._record([c.comparison_id] + [a.arm_id for a in c.arms] + [i for a in c.arms for i in a.source_ids]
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
        ad = self.ctx.ads.get(ad_id) or next((a for a in self.ctx.peer_ads if a.ad_id == ad_id), None)
        return ad

    def t_get_creative(self, ad_id: str) -> ToolResult:
        ad = self._ad(ad_id)
        if ad is None:
            return ToolResult(False, error=f"unknown ad {ad_id} for this case")
        media = frames.describe_media(ad.media_path).data if ad.media_path else None
        if media and media.get("duration_ms"):
            self.media_durations[ad_id] = media["duration_ms"]
        self._record([ad_id])
        return ToolResult(True, {"ad_id": ad.ad_id, "source": ad.ad_source, "brand": ad.brand, "copy": ad.ad_copy,
                                 "cta": ad.cta, "media": media or "no media file"})

    def t_view_media(self, ad_id: str, timestamps_ms: list[int] | None = None) -> ToolResult:
        """Returns image blocks (handled specially by the loop)."""
        ad = self._ad(ad_id)
        if ad is None or not ad.media_path:
            return ToolResult(False, error=f"media_unavailable: no media for {ad_id}")
        try:
            p = frames.safe_media_path(ad.media_path)
        except frames.MediaError as e:
            return ToolResult(False, error=f"media_unavailable: {e}")
        info = frames.probe(p)
        if info is None:
            return ToolResult(False, error=f"media_unavailable: cannot read media for {ad_id}")
        self._record([ad_id])
        if info.kind == "image":
            return ToolResult(True, {"ad_id": ad_id, "kind": "image", "images": [(None, frames.image_for_model(p))]})
        self.media_durations[ad_id] = info.duration_ms
        ts = timestamps_ms or [0, info.duration_ms // 3, (2 * info.duration_ms) // 3]
        fr = frames.frames_at(p, ts[:MAX_FRAMES])
        if not fr:
            return ToolResult(False, error=f"media_unavailable: no frames extracted for {ad_id}")
        return ToolResult(True, {"ad_id": ad_id, "kind": "video", "duration_ms": info.duration_ms,
                                 "images": [(f.ms, f.jpeg) for f in fr]})

    def t_get_peer_ads(self) -> ToolResult:
        rows = []
        for a in self.ctx.peer_ads:
            ds = [d for d in self.ctx.peer_deliveries if d.ad_id == a.ad_id]
            rows.append({"ad_id": a.ad_id, "brand": a.brand, "copy": a.ad_copy, "cta": a.cta,
                         "deliveries": jsonable(ds), "note": "peer ad: inspiration/benchmark only, never fundable"})
            self._record([a.ad_id] + [d.delivery_id for d in ds])
        return ToolResult(True, {"peer_ads": rows})

    def t_submit_policy(self, policy: dict[str, Any]) -> ToolResult:
        pol, errs = parse_policy(policy, self.ctx.request.question, self.known)
        if errs:
            return ToolResult(False, error="policy rejected: " + "; ".join(errs))
        res = self.engine.solve(self.ctx, self.cands(), self.limits(), pol)
        self.policy, self.solve_result = pol, res
        return ToolResult(True, {"engine_allocation": [{"ad_id": a.ad_id, "scope_id": a.scope_id, "usd": jsonable(a.amount)}
                                                       for a in res.allocations],
                                 "unallocated_usd": jsonable(res.unallocated), "notes": list(res.notes),
                                 "option_choice": res.option_choice,
                                 "next": "Allocation is computed by the engine and is final. Now call submit_final."})

    def t_check_test_feasibility(self, test: dict[str, Any]) -> ToolResult:
        pol, errs = parse_policy({"test": test, "spans": {"test": test.pop("span", "")} if isinstance(test, dict) else {}},
                                 self.ctx.request.question, self.known)
        if errs or pol is None or pol.test is None:
            return ToolResult(False, error="; ".join(errs) or "invalid test spec")
        allocated = sum((a.amount for a in self.solve_result.allocations), Decimal("0")) if self.solve_result else Decimal("0")
        f = self.engine.feasibility(pol.test, self.ctx.request.budget, allocated, self.ctx.request.as_of)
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
            {"name": "submit_final", "description": "Submit the explanatory parts of the plan. Cite only ids returned by tools. Do not restate allocation amounts differently from the engine.",
             "input_schema": {"type": "object", "additionalProperties": False, "required": ["rationale", "comparisons", "creative_recommendations", "evidence_notes"],
                              "properties": {"rationale": {"type": "string", "maxLength": 700},
                                             "comparisons": {"type": "array", "items": comp},
                                             "creative_recommendations": {"type": "array", "items": crea},
                                             "evidence_notes": {"type": "array", "items": ref}}}},
        ]

    def dispatch(self, name: str, args: dict[str, Any]) -> ToolResult:
        self.calls.append(name)
        fn: Callable[..., ToolResult] | None = getattr(self, f"t_{name}", None)
        if fn is None:
            return ToolResult(False, error=f"unknown tool {name}")
        try:
            if name == "submit_policy":
                return fn(args.get("policy", {}))
            if name == "check_test_feasibility":
                return fn(dict(args.get("test", {})))
            return fn(**args)
        except TypeError as e:
            return ToolResult(False, error=f"bad arguments for {name}: {e}")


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
