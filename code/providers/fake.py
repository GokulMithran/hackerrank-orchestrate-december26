"""Scripted provider for offline tests. Each script step is either an LLMResponse or a callable
(messages -> LLMResponse) so tests can react to tool results."""
from __future__ import annotations

from typing import Any, Callable, Union

from providers.base import Capabilities, LLMResponse, ToolCall, Usage

Step = Union[LLMResponse, Callable[[list[dict[str, Any]]], LLMResponse], Exception]


def tool(name: str, _id: str = None, **inp) -> ToolCall:
    return ToolCall(id=_id or f"tu_{name}", name=name, input=inp)


def reply(text: str = "", *calls: ToolCall, stop: str = None) -> LLMResponse:
    raw = ([{"type": "text", "text": text}] if text else []) + [
        {"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in calls]
    return LLMResponse(text=text, tool_calls=list(calls), usage=Usage(input_tokens=100, output_tokens=20),
                       stop_reason=stop or ("tool_use" if calls else "end_turn"), raw_content=raw, cost_usd="0")


class FakeProvider:
    def __init__(self, script: list[Step]):
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []
        self.capabilities = Capabilities(model="fake", vision=True, tools=True, max_context=100_000)

    def estimate_input_tokens(self, system, messages, tools) -> int:
        return 0

    def complete(self, *, system, messages, tools, max_tokens, run_class, case_id, deadline=None) -> LLMResponse:
        self.calls.append({"messages": [dict(m) for m in messages], "tools": [t["name"] for t in tools]})
        if not self.script:
            raise RuntimeError("fake provider script exhausted")
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step(messages) if callable(step) else step
