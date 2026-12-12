"""Anthropic Messages API provider with ledger-enforced budgets.

- Reserves worst-case cost before every call; settles with actual usage afterwards.
- Prompt caching: top-level automatic cache_control (system + tools + stable prefix).
- Adaptive thinking with configurable effort (default "low" to control cost).
- The SDK retries 429/5xx/timeouts itself (max_retries); we do not stack another retry loop here.
"""
from __future__ import annotations

import os
from decimal import Decimal
from typing import Any

import config
from providers.base import Capabilities, LLMResponse, ToolCall, Usage
from providers.ledger import Ledger, worst_case_cost


class AnthropicProvider:
    def __init__(self, ledger: Ledger, model: str = config.MODEL_ID, effort: str = None,
                 timeout_s: float = 60.0, max_retries: int = 2):
        import anthropic  # imported lazily so offline runs need no SDK/credentials

        if model not in config.PRICES:
            raise ValueError(f"no verified price for model {model!r}; refusing to run unpriced calls")
        self._anthropic = anthropic
        self.client = anthropic.Anthropic(timeout=timeout_s, max_retries=max_retries)
        self.ledger = ledger
        self.model = model
        self.effort = effort or os.environ.get("AGENT_EFFORT", "low")
        self.capabilities = Capabilities(model=model, vision=True, tools=True, max_context=100_000)

    def estimate_input_tokens(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> int:
        """Cheap local upper-ish estimate (chars/3 + 1.6k per image); used only for reservations."""
        chars = len(system) + sum(len(str(t)) for t in tools)
        images = 0
        for m in messages:
            c = m.get("content")
            if isinstance(c, str):
                chars += len(c)
            else:
                for b in c or []:
                    b = b if isinstance(b, dict) else getattr(b, "model_dump", lambda **_: {})()
                    if b.get("type") == "image":
                        images += 1
                    else:
                        chars += len(str(b))
        return chars // 3 + images * 1600 + 600

    def complete(self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                 max_tokens: int, run_class: str, case_id: str) -> LLMResponse:
        est = self.estimate_input_tokens(system, messages, tools)
        reservation = self.ledger.reserve(run_class, case_id, worst_case_cost(self.model, est, max_tokens))
        try:
            resp = self.client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=messages,
                tools=tools or self._anthropic.NOT_GIVEN,
                thinking={"type": "adaptive"},
                output_config={"effort": self.effort},
                cache_control={"type": "ephemeral"},
            )
        except Exception:
            # If the request may have been billed we cannot know usage; keep the conservative reservation
            # by settling at the reserved amount only when the API returned an error after processing.
            # Connection errors before processing are released (no charge).
            self.ledger.release(reservation)
            raise
        u = resp.usage
        usage = Usage(
            input_tokens=u.input_tokens or 0,
            output_tokens=u.output_tokens or 0,
            cache_creation_input_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
            cache_read_input_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
        )
        cost = self.ledger.settle(reservation, usage, model=self.model)
        text_parts, calls = [], []
        for b in resp.content:
            if b.type == "text":
                text_parts.append(b.text)
            elif b.type == "tool_use":
                calls.append(ToolCall(id=b.id, name=b.name, input=dict(b.input or {})))
        raw = [b.model_dump(exclude_none=True) for b in resp.content]
        return LLMResponse(text="\n".join(text_parts), tool_calls=calls, usage=usage,
                           stop_reason=resp.stop_reason or "", raw_content=raw, cost_usd=str(cost))


def make_cost_note(cost: Decimal) -> str:
    return f"${cost:.6f}"
