"""Bounded, adaptive tool-use loop for one case.

Fixed safety boundaries: bootstrap context (request + scopes) and final validation. Everything in
between is chosen by the model from tool results: which evidence to fetch, whether to inspect media,
whether a comparison or test matters. Engine numbers are authoritative; validation failures are sent
back to the model (bounded revisions); any failure degrades to the deterministic fallback for this
case only.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import config
from agent.assemble import build_plan
from agent.fallback import fallback_plan
from agent.policy import CURRENT_ASSET_REQUIREMENT
from agent.prompts import SYSTEM, user_message
from agent.tools import ToolRegistry, tool_result_content
from contracts.models import Plan, TraceEvent

MAX_TOKENS = 4000
APPROVAL_MEDIA_CALLS = 2


@dataclass
class CaseResult:
    plan: Plan
    trace: list[TraceEvent] = field(default_factory=list)
    degraded: bool = False
    stop_reason: str = ""
    tool_path: list[str] = field(default_factory=list)
    retrieved_ids: list[str] = field(default_factory=list)
    llm_calls: int = 0
    cost_usd: float = 0.0


def run_case(case_id: str, provider, engine, *, run_class: str = "dev",
             max_tool_calls: int = config.MAX_TOOL_CALLS, max_revisions: int = config.MAX_REVISIONS,
             wall_seconds: float = config.CASE_WALL_SECONDS) -> CaseResult:
    t0 = time.monotonic()
    trace: list[TraceEvent] = []
    ev = lambda kind, name, args=None, res=None, tokens=None, cost=None: trace.append(  # noqa: E731
        TraceEvent(round(time.monotonic() - t0, 3), kind, name, args, res, tokens, cost))

    ctx = engine.load(case_id)
    reg = ToolRegistry(engine, ctx)
    ev("info", "bootstrap", {"case_id": case_id, "as_of": str(ctx.request.as_of), "scopes": [s.scope_id for s in ctx.scopes]})
    tools = reg.definitions()
    messages: list[dict[str, Any]] = [{"role": "user", "content": user_message(ctx.request, ctx.scopes)}]
    media_allowance = APPROVAL_MEDIA_CALLS if CURRENT_ASSET_REQUIREMENT.search(ctx.request.question) else 0
    investigative, approvals, rejections, llm_calls, cost = 0, 0, 0, 0, 0.0
    stop = ""
    try:
        while True:
            if llm_calls >= max_tool_calls + media_allowance + max_revisions + 3:
                stop = "model_turn_budget"
                break
            if time.monotonic() - t0 > wall_seconds:
                stop = "wall_clock"
                break
            resp = provider.complete(system=SYSTEM, messages=messages, tools=tools, max_tokens=MAX_TOKENS,
                                     run_class=run_class, case_id=case_id, deadline=t0 + wall_seconds)
            llm_calls += 1
            cost += float(resp.cost_usd or 0)
            ev("llm", "turn", None, {"stop_reason": resp.stop_reason, "tool_calls": [c.name for c in resp.tool_calls],
                                     "text": resp.text[:300]},
               {"in": resp.usage.input_tokens, "out": resp.usage.output_tokens,
                "cache_read": resp.usage.cache_read_input_tokens, "cache_write": resp.usage.cache_creation_input_tokens},
               resp.cost_usd)
            messages.append({"role": "assistant", "content": resp.raw_content or [{"type": "text", "text": resp.text or "."}]})
            if resp.stop_reason in ("refusal", "max_tokens") and not resp.tool_calls:
                stop = resp.stop_reason
                break
            if not resp.tool_calls:
                rejections += 1
                if rejections > max_revisions:
                    stop = "no_submission"
                    break
                messages.append({"role": "user", "content": "Continue: call submit_policy (if not done) and then submit_final."})
                ev("revise", "nudge", None, "model stopped without submitting")
                continue
            results = []
            for call in resp.tool_calls:
                if time.monotonic() - t0 > wall_seconds:
                    stop = "wall_clock"
                    break
                over_budget = False
                if call.name == "view_media" and approvals < media_allowance:
                    approvals += 1
                elif call.name not in ("submit_policy", "submit_final"):
                    investigative += 1
                    over_budget = investigative > max_tool_calls
                if over_budget:
                    r_content, ok = '{"error":"tool budget exhausted; submit now"}', False
                    ev("tool", call.name, call.input, "refused: tool budget exhausted")
                else:
                    before = reg.registry.copy()
                    r = reg.dispatch(call.name, call.input)
                    ok = r.ok
                    r_content = tool_result_content(r)
                    ev("tool", call.name, call.input,
                       {"ok": r.ok, "error": r.error} if not r.ok else
                       {"ok": True, "new_source_ids": sorted(reg.registry - before),
                        "media_timestamps_ms": [ts for ts, _ in r.data.get("images", [])]
                        if call.name == "view_media" else []})
                    if not r.ok and call.name == "submit_final":
                        rejections += 1
                        ev("validate", "submit_final_rejected", None, r.error)
                results.append({"type": "tool_result", "tool_use_id": call.id, "content": r_content, "is_error": not ok})
                if reg.final is not None:
                    break
            messages.append({"role": "user", "content": results})
            if stop == "wall_clock":
                break
            if reg.final is not None:
                stop = "submitted"
                break
            if rejections > max_revisions:
                stop = "validation_failed"
                break
    except Exception as e:  # provider/budget/engine failure -> isolated fallback
        stop = f"error:{type(e).__name__}"
        ev("info", "exception", None, stop)

    degraded = reg.final is None
    if degraded:
        plan = fallback_plan(reg, stop or "unknown")
        ev("fallback", "engine_plan", None, stop)
    else:
        plan = build_plan(reg, reg.final)
        ev("validate", "accepted", None, {"allocations": len(plan.allocations)})
    return CaseResult(plan=plan, trace=trace, degraded=degraded, stop_reason=stop, tool_path=list(reg.calls),
                      retrieved_ids=sorted(reg.registry), llm_calls=llm_calls, cost_usd=round(cost, 6))
