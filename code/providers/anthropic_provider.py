"""Anthropic Messages API provider with ledger-enforced budgets.

- Reserves worst-case cost before every call; settles with actual usage afterwards.
- Prompt caching: top-level automatic cache_control (system + tools + stable prefix).
- Adaptive thinking with configurable effort (default "low" to control cost).
- Retries have separate reservations. Unknown outcomes remain reserved.
"""
from __future__ import annotations

import os
import time
from decimal import Decimal
from typing import Any

import config
from providers.base import Capabilities, LLMResponse, ToolCall, Usage
from providers.ledger import Ledger, worst_case_cost


class AnthropicProvider:
    def __init__(self, ledger: Ledger, model: str = config.MODEL_ID, effort: str = None,
                 timeout_s: float = 12.0, max_retries: int = 1):
        import anthropic  # imported lazily so offline runs need no SDK/credentials

        if model not in config.PRICES:
            raise ValueError(f"no verified price for model {model!r}; refusing to run unpriced calls")
        self._anthropic = anthropic
        self.client = anthropic.Anthropic(timeout=timeout_s, max_retries=0)
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.ledger = ledger
        self.model = model
        self.effort = effort or os.environ.get("AGENT_EFFORT", "low")
        self.capabilities = Capabilities(model=model, vision=True, tools=True, max_context=100_000)

    def estimate_input_tokens(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                              *, timeout=None) -> int:
        params = {"model": self.model, "system": system, "messages": messages, "timeout": timeout or self.timeout_s}
        if tools:
            params["tools"] = tools
        return self.client.messages.count_tokens(**params).input_tokens

    def complete(self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                 max_tokens: int, run_class: str, case_id: str, deadline: float | None = None) -> LLMResponse:
        def remaining():
            timeout = self.timeout_s if deadline is None else min(self.timeout_s, deadline - time.monotonic())
            if timeout <= 0:
                raise TimeoutError("case deadline reached")
            return timeout

        count = self.estimate_input_tokens(system, messages, tools, timeout=remaining())
        upper = count + max(1024, (count + 9) // 10)
        if upper + max_tokens > self.capabilities.max_context:
            raise ValueError("provider context budget exceeded")
        maximum = worst_case_cost(self.model, upper, max_tokens)
        params = dict(model=self.model, max_tokens=max_tokens, system=system, messages=messages,
                      thinking={"type": "adaptive"}, output_config={"effort": self.effort},
                      cache_control={"type": "ephemeral", "ttl": "5m"})
        if tools:
            params["tools"] = tools
        for attempt in range(self.max_retries + 1):
            timeout = remaining()
            reservation = self.ledger.reserve(run_class, case_id, maximum)
            try:
                resp = self.client.messages.create(**params, timeout=timeout)
                break
            except self._anthropic.APIError as exc:
                status = getattr(exc, "status_code", None)
                if status in (400, 401, 403, 404, 413, 422, 429):
                    self.ledger.release(reservation)
                retryable = status in (429, 500, 502, 503, 504, 529) or status is None
                if not retryable or attempt >= self.max_retries:
                    raise
                time.sleep(min(remaining(), 0.5 * 2**attempt))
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
