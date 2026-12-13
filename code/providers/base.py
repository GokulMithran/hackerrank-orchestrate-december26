"""Provider-neutral types. The agent loop talks only to `Provider`."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Protocol


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0                 # includes thinking tokens (billed as output)
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0

    @property
    def prompt_tokens(self) -> int:
        return self.input_tokens + self.cache_creation_input_tokens + self.cache_read_input_tokens


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[ToolCall]
    usage: Usage
    stop_reason: str
    raw_content: list[Any] = field(default_factory=list)   # provider-native blocks, replayed verbatim
    cost_usd: Optional[str] = None


@dataclass(frozen=True)
class Capabilities:
    model: str
    vision: bool
    tools: bool
    max_context: int


class Provider(Protocol):
    capabilities: Capabilities

    def complete(self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                 max_tokens: int, run_class: str, case_id: str, deadline: float | None = None) -> LLMResponse: ...

    def estimate_input_tokens(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> int: ...
