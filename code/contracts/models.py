"""Shared, frozen data contracts between engine (Codex), agent (Claude) and evaluator.

Changing anything here requires agreement from both agents and the technical lead
(see docs/decision_log.md). Money is always Decimal. Optional values use None for
"unknown/pending" and 0 for a measured zero.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, fields
from datetime import date
from decimal import Decimal
from typing import Any, Literal, Optional

Status = Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]
Objective = Literal["cost_per_outcome", "max_confirmed_outcomes", "net_value"]
Operator = Literal["<=", ">="]
LimitRole = Literal["current", "future", "superseded"]


# ---------------------------------------------------------------- inputs / raw rows
@dataclass(frozen=True)
class CaseRequest:
    case_id: str
    campaign_id: str
    question: str
    as_of: date
    decision_deadline: date
    budget: Decimal
    objective: Objective
    success_event: str
    outcome_value: Optional[Decimal]
    incentive_cost: Optional[Decimal]
    secondary_metric: str
    secondary_operator: Operator
    secondary_limit_pct: Decimal


@dataclass(frozen=True)
class Scope:
    scope_id: str
    case_id: Optional[str]          # None => peer scope
    country: str
    region: Optional[str]
    audience: str
    platform: str
    channel: str
    device: Optional[str]
    os: Optional[str]
    language: Optional[str]
    age_band: Optional[str]
    eligible: Optional[bool]        # None => peer scope
    max_spend: Optional[Decimal]    # None on an eligible scope => no scope-level cap (D-007 assumption)


@dataclass(frozen=True)
class AdRow:
    ad_id: str
    campaign_id: str
    ad_copy: Optional[str]
    cta: Optional[str]
    media_path: str                 # '' when no media
    ad_source: Literal["campaign", "peer"]
    brand: str


@dataclass(frozen=True)
class Delivery:
    delivery_id: str
    scope_id: str
    ad_id: str
    delivery_date: date
    impressions: int
    clicks: int
    interactions: Optional[int]
    video_starts: Optional[int]
    spend: Decimal


@dataclass(frozen=True)
class Snapshot:
    """Latest visible report row for (delivery, event|metric) at the case cutoff."""
    report_id: str
    delivery_id: str
    key: str                        # event (outcome) or metric (secondary)
    value: Optional[int]            # count / numerator; None => pending
    denominator: Optional[int]      # secondary only
    window_days: Optional[int]      # secondary only
    reported_on: date
    settles_on: Optional[date]
    status: Status
    stage: Optional[str] = None     # outcome rows: 'funnel' | 'outcome'
    measurement_definition: Optional[str] = None


@dataclass(frozen=True)
class AdLimit:
    limit_id: str
    scope_id: str
    ad_id: str
    max_spend: Optional[Decimal]
    remaining_capacity: Optional[int]
    effective_on: date
    reported_on: date
    reason: str
    role: LimitRole


# ---------------------------------------------------------------- metrics
@dataclass(frozen=True)
class MetricValue:
    name: str
    value: Optional[Decimal]        # None => pending/undefined
    unit: str                       # 'USD' | 'count' | 'percent'
    status: Status


@dataclass(frozen=True)
class SecondaryValue:
    name: str
    value: Optional[Decimal]        # percent, unrounded
    unit: str
    status: Status
    operator: Operator
    limit: Decimal
    meets_limit: Optional[bool]
    numerator: Optional[int]
    denominator: Optional[int]


@dataclass(frozen=True)
class CandidateMetrics:
    ad_id: str
    scope_id: str
    delivery_ids: tuple[str, ...]
    spend: Decimal
    outcomes: Optional[int]
    primary: MetricValue
    secondary: SecondaryValue
    rank_value: Optional[Decimal]   # objective-specific; larger is better after normalisation by engine
    source_ids: tuple[str, ...]
    fundable: bool
    blockers: tuple[str, ...]


# ---------------------------------------------------------------- request policy (LLM-extracted, Python-validated)
@dataclass(frozen=True)
class BookingItem:
    ad_id: str
    scope_id: str
    spend: Decimal
    outcomes: int                   # projected qualifying outcomes stated in the question
    adverse: Optional[int] = None   # projected secondary numerator (e.g. uninstalls)
    adverse_denominator: Optional[int] = None


@dataclass(frozen=True)
class BookingOption:
    name: str
    items: tuple[BookingItem, ...]
    excludes: tuple[str, ...] = ()  # names of options that cannot be bought together with this one

    @property
    def total_spend(self) -> Decimal:
        return sum((i.spend for i in self.items), Decimal("0"))

    @property
    def total_outcomes(self) -> int:
        return sum(i.outcomes for i in self.items)


@dataclass(frozen=True)
class EconomicsSpec:
    value_per_outcome: Decimal
    incentive_per_outcome: Decimal = Decimal("0")
    projection: Literal["historical", "floor_rate_times_price"] = "historical"
    reservation_prices: tuple[tuple[str, str, Decimal], ...] = ()   # (ad_id, scope_id, price)
    mutually_exclusive: bool = False


@dataclass(frozen=True)
class TestSpec:
    arms: int = 2
    price_per_arm: Optional[Decimal] = None
    fees: Decimal = Decimal("0")
    result_deadline: Optional[date] = None
    delivery_days: Optional[int] = None
    reporting_days: Optional[int] = None


@dataclass(frozen=True)
class WorstCaseSpec:
    ad_id: Optional[str]
    adjudicated_adverse: int
    unresolved: int
    denominator: int


@dataclass(frozen=True)
class RequestPolicy:
    options: tuple[BookingOption, ...] = ()
    min_outcomes: Optional[int] = None
    closed_scope_ids: tuple[str, ...] = ()
    excluded_ad_ids: tuple[str, ...] = ()
    per_scope_secondary_limit_pct: Optional[Decimal] = None
    economics: Optional[EconomicsSpec] = None
    test: Optional[TestSpec] = None
    worst_case: Optional[WorstCaseSpec] = None
    spans: dict[str, str] = field(default_factory=dict)   # field name -> verbatim question span

    _DEFAULTS = {
        "options": (), "min_outcomes": None, "closed_scope_ids": (), "excluded_ad_ids": (),
        "per_scope_secondary_limit_pct": None, "economics": None, "test": None, "worst_case": None,
    }

    def set_fields(self) -> list[str]:
        return [f.name for f in fields(self)
                if f.name in self._DEFAULTS and getattr(self, f.name) != self._DEFAULTS[f.name]]

    def validate_spans(self, question: str) -> list[str]:
        """Every non-default field must be justified by a span that occurs verbatim
        (whitespace-normalised, case-insensitive) in the question."""
        norm = lambda s: re.sub(r"\s+", " ", s).strip().lower()  # noqa: E731
        q = norm(question)
        errors: list[str] = []
        for name in self.set_fields():
            span = self.spans.get(name)
            if not span or not span.strip():
                errors.append(f"{name}: missing span")
            elif norm(span) not in q:
                errors.append(f"{name}: span not found in question")
        return errors


# ---------------------------------------------------------------- evidence & outputs
@dataclass(frozen=True)
class Segment:
    segment_report_id: str
    delivery_id: str
    start_ms: int
    end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: Optional[int]
    reported_on: date


@dataclass(frozen=True)
class ComparisonArm:
    arm_id: str
    delivery_ids: tuple[str, ...]
    ad_ids: tuple[str, ...]
    scope_ids: tuple[str, ...]
    spend: Decimal
    outcomes: Optional[int]
    primary: MetricValue
    secondary: SecondaryValue
    source_ids: tuple[str, ...]
    poolable: bool = True
    by_delivery: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class CompletedComparison:
    comparison_id: str
    arms: tuple[ComparisonArm, ...]
    assignment_method: str
    changed_element: str
    held_fixed: str
    reported_on: date


@dataclass(frozen=True)
class Feasibility:
    estimated_cost_usd: Optional[Decimal]
    available_for_test_usd: Decimal
    fits_budget: Optional[bool]
    fits_deadline: Optional[bool]       # None when the request gives no result deadline
    timeline_days: Optional[int]


@dataclass(frozen=True)
class Allocation:
    ad_id: str
    scope_id: str
    amount: Decimal


@dataclass(frozen=True)
class ReservationProjection:
    ad_id: str
    scope_id: str
    source_id: str
    price: Decimal
    outcomes: int
    contribution_per_outcome: Optional[Decimal]
    net_value: Optional[Decimal]


@dataclass(frozen=True)
class SolveResult:
    allocations: tuple[Allocation, ...]
    unallocated: Decimal
    notes: tuple[str, ...]
    option_choice: Optional[str] = None
    booking_projection: tuple[BookingItem, ...] = ()
    reservations: Optional[tuple[ReservationProjection, ...]] = None


@dataclass(frozen=True)
class Plan:
    """One output row. JSON-ish fields are lists of plain dicts already in output-contract shape."""
    case_id: str
    allocations: tuple[Allocation, ...]
    unallocated: Decimal
    decision_metrics: list[dict[str, Any]]
    creative_recommendations: list[dict[str, Any]]
    comparisons: list[dict[str, Any]]
    evidence_refs: list[dict[str, Any]]
    rationale: str


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    data: Any = None
    error: Optional[str] = None
    source_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class TraceEvent:
    t: float
    kind: Literal["llm", "tool", "validate", "revise", "fallback", "engine", "info"]
    name: str
    args: Any = None
    result_summary: Any = None
    tokens: Optional[dict[str, int]] = None
    cost_usd: Optional[str] = None
