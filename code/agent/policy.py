"""LLM-facing schema for request-specific constraints, converted to the frozen RequestPolicy.

The model proposes; Python decides: schema validation (pydantic), verbatim-span validation against the
question, and referential checks (every ad/scope id must belong to this case). Errors are returned to
the model for revision, never silently dropped.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from contracts.models import (BookingItem, BookingOption, EconomicsSpec, RequestPolicy, TestSpec,
                              WorstCaseSpec)


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ItemIn(_M):
    ad_id: str
    scope_id: str
    spend: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    outcomes: int = Field(ge=0)
    adverse: Optional[int] = Field(default=None, ge=0)
    adverse_denominator: Optional[int] = Field(default=None, ge=0)


class OptionIn(_M):
    name: str
    items: list[ItemIn] = Field(min_length=1, max_length=12)
    excludes: list[str] = []


class EconomicsIn(_M):
    value_per_outcome: Decimal = Field(ge=0)
    incentive_per_outcome: Decimal = Field(default=Decimal("0"), ge=0)
    projection: str = Field(default="historical", pattern="^(historical|floor_rate_times_price)$")
    reservation_prices: list[tuple[str, str, Decimal]] = Field(default_factory=list, max_length=12)
    mutually_exclusive: bool = False


class TestIn(_M):
    arms: int = Field(default=2, ge=2, le=4)
    price_per_arm: Optional[Decimal] = Field(default=None, ge=0)
    fees: Decimal = Field(default=Decimal("0"), ge=0)
    result_deadline: Optional[str] = None      # ISO date
    delivery_days: Optional[int] = Field(default=None, ge=0, le=3650)
    reporting_days: Optional[int] = Field(default=None, ge=0, le=3650)


class WorstCaseIn(_M):
    ad_id: Optional[str] = None
    adjudicated_adverse: int = Field(ge=0)
    unresolved: int = Field(ge=0)
    denominator: int = Field(gt=0)


class PolicyIn(_M):
    options: list[OptionIn] = Field(default_factory=list, max_length=12)
    min_outcomes: Optional[int] = Field(default=None, ge=0)
    closed_scope_ids: list[str] = []
    excluded_ad_ids: list[str] = []
    per_scope_secondary_limit_pct: Optional[Decimal] = Field(default=None, ge=0, le=100)
    economics: Optional[EconomicsIn] = None
    test: Optional[TestIn] = None
    worst_case: Optional[WorstCaseIn] = None
    spans: dict[str, str] = {}


POLICY_JSON_SCHEMA = PolicyIn.model_json_schema()

MINIMUM_OUTCOMES = re.compile(r"\b(?:require|need|needs) at least (\d+) confirmed\b", re.I)
ASSET_REQUIREMENT = re.compile(
    r"\b(?:placement approval requires|signed creative and destination conditions|"
    r"signed storefront artwork clearance|creative clearance|requires the shipped creative)\b", re.I)
CURRENT_ASSET_REQUIREMENT = re.compile(
    r"\b(?:current|active|latest|live)\s+(?:(?:placement|production)\s+)?(?:handoff|sign-off|trafficking note)\b", re.I)
DELIVERED_WINDOW = re.compile(
    r"\b(?:portion that (?:actually )?ran|(?:served )?playback windows?|same master|cuts? actually show)\b", re.I)
BOOKING_EXPANSION = re.compile(
    r"\b(?:can|could)\s+(?:still\s+)?(?:expand|take (?:more|additional) spend)\b[^.!?]{0,95}"
    r"\b(?:new|extra|additional|more)\s+(?:money|funds|budget|spend)\b", re.I)
EXPANSION_CLAIM = re.compile(
    r"\b(?:headroom|expand(?:s|ing)?|expansion|additional spend|new money|remaining capacity|"
    r"can take (?:more|\$)|room (?:under|to|for))\b", re.I)
FIXED_BOOKING = re.compile(
    r"\b(?:fixed (?:booking|reservations?|options?|prices?|blocks?)|"
    r"no partial (?:blocks?|bookings?)|cannot be prorated|full-budget alternatives|"
    r"mutually exclusive|at most one complete block)\b", re.I)
WORST_CASE = re.compile(r"\b(?:worst[- ]case|every unresolved|all unresolved)\b", re.I)
PROPOSE_TEST = re.compile(
    r"\b(?:propose|specify|design|draft|sketch|recommend)\b[^.!?]{0,96}"
    r"\b(?:test|experiment|follow-up)\b", re.I)
SETTLED_ZERO_FOLLOW_UP = re.compile(
    r"\bfollow[- ]up (?:creative )?(?:test|experiment) for (ad_\d+) only if "
    r"(?:the )?current cohort has (?:a )?settled count of (?:zero|0)\b", re.I)
DENIES_SETTLED_ZERO = re.compile(r"\b(?:not a settled zero|still unsettled|still pending|remains unsettled)\b", re.I)
COMPLETED_TEST = re.compile(r"\b(?:completed|finished)\s+(?:\w+\s+){0,2}(?:test|comparison)\b", re.I)
PER_ARM_PRICE = re.compile(
    r"\$\s*(\d+(?:\.\d{1,2})?)(?:-per-arm|\s+per arm|\s+(?:of media\s+)?for each arm)\b", re.I)


def explicit_arm_price(question):
    matches = list(PER_ARM_PRICE.finditer(question))
    prices = {Decimal(match[1]) for match in matches}
    if len(prices) == 1:
        return prices.pop(), matches[0][0]
    return None


def directly_stated_minimum(question):
    match = MINIMUM_OUTCOMES.search(question)
    return (int(match[1]), match[0]) if match else (None, "")


def material_requirements(question):
    fields = set()
    if ASSET_REQUIREMENT.search(question):
        fields.add("excluded_ad_ids")
    if FIXED_BOOKING.search(question):
        fields.add("fixed_booking")
    if WORST_CASE.search(question):
        fields.add("worst_case")
    return fields


def stated_closed_scopes(question, scopes):
    closed = []
    evidence = ""
    for scope in scopes:
        if not scope.region:
            continue
        name = re.escape(scope.region)
        match = re.search(rf"\b{name}\s+(?:(?:is|are|remains?)\s+)?(?:closed|unavailable)\b", question, re.I)
        if match:
            closed.append(scope.scope_id)
            evidence = match[0]
    return tuple(closed), evidence


def parse_policy(raw: dict[str, Any], question: str, known: dict[str, set[str]], *, request=None, limits=()
                 ) -> tuple[Optional[RequestPolicy], list[str]]:
    try:
        p = PolicyIn.model_validate(raw or {})
    except ValidationError as e:
        return None, [f"schema: {err['loc']}: {err['msg']}" for err in e.errors()]
    test = None
    if p.test:
        try:
            deadline = date.fromisoformat(p.test.result_deadline) if p.test.result_deadline else None
        except ValueError:
            return None, ["test.result_deadline must be an ISO date"]
        test = TestSpec(arms=p.test.arms, price_per_arm=p.test.price_per_arm, fees=p.test.fees,
                        result_deadline=deadline,
                        delivery_days=p.test.delivery_days, reporting_days=p.test.reporting_days)
    pol = RequestPolicy(
        options=tuple(BookingOption(o.name, tuple(BookingItem(i.ad_id, i.scope_id, i.spend, i.outcomes, i.adverse,
                                                              i.adverse_denominator) for i in o.items),
                                    tuple(o.excludes)) for o in p.options),
        min_outcomes=p.min_outcomes,
        closed_scope_ids=tuple(p.closed_scope_ids),
        excluded_ad_ids=tuple(p.excluded_ad_ids),
        per_scope_secondary_limit_pct=p.per_scope_secondary_limit_pct,
        economics=EconomicsSpec(p.economics.value_per_outcome, p.economics.incentive_per_outcome,
                                p.economics.projection, tuple(tuple(r) for r in p.economics.reservation_prices),
                                p.economics.mutually_exclusive) if p.economics else None,
        test=test,
        worst_case=WorstCaseSpec(p.worst_case.ad_id, p.worst_case.adjudicated_adverse, p.worst_case.unresolved,
                                 p.worst_case.denominator) if p.worst_case else None,
        spans=dict(p.spans),
    )
    errors = pol.validate_spans(question)
    ads, scopes = known.get("ads", set()), known.get("scopes", set())
    ref_ads = list(pol.excluded_ad_ids) + [i.ad_id for o in pol.options for i in o.items]
    if pol.worst_case and pol.worst_case.ad_id:
        ref_ads.append(pol.worst_case.ad_id)
    ref_ads += [r[0] for r in (pol.economics.reservation_prices if pol.economics else ())]
    ref_scopes = list(pol.closed_scope_ids) + [i.scope_id for o in pol.options for i in o.items]
    ref_scopes += [r[1] for r in (pol.economics.reservation_prices if pol.economics else ())]
    errors += [f"unknown ad id {a}" for a in sorted(set(ref_ads)) if a not in ads]
    errors += [f"unknown scope id {s}" for s in sorted(set(ref_scopes)) if s not in scopes]
    names = {o.name for o in pol.options}
    errors += [f"option excludes unknown option {x!r}" for o in pol.options for x in o.excludes if x not in names]
    if len(names) != len(pol.options):
        errors.append("option names must be unique")
    minimum, _ = directly_stated_minimum(question)
    if minimum is not None and pol.min_outcomes != minimum:
        errors.append(f"the question requires at least {minimum} confirmed outcomes")
    if pol.worst_case and pol.worst_case.adjudicated_adverse + pol.worst_case.unresolved > pol.worst_case.denominator:
        errors.append("worst-case adverse events exceed the cohort")
    if not errors:
        _verify_numbers(pol, question, request, limits, errors)
    return pol, errors


def _verify_numbers(policy, question, request, limits, errors):
    numbers = {Decimal(n.replace(",", "")) for n in re.findall(r"(?<![\w])\d[\d,]*(?:\.\d+)?", question)}
    prices = {Decimal(n.replace(",", "")) for n in re.findall(r"\$\s*(\d[\d,]*(?:\.\d+)?)", question)}
    recorded = {(r.ad_id, r.scope_id): r.max_spend for r in limits if r.role == "current"}
    if request is not None:
        prices.add(request.budget)
    checks = {}
    if policy.options:
        items = [item for option in policy.options for item in option.items]
        checks["options"] = [value for item in items for value in
                             (item.outcomes, item.adverse, item.adverse_denominator) if value is not None]
        for item in items:
            if item.spend not in prices or item.ad_id not in question:
                errors.append(f"booking for {item.ad_id} needs a stated ad ID and dollar amount")
    if policy.min_outcomes is not None:
        checks["min_outcomes"] = [policy.min_outcomes]
    if policy.per_scope_secondary_limit_pct is not None:
        checks["per_scope_secondary_limit_pct"] = [policy.per_scope_secondary_limit_pct]
    if policy.worst_case:
        w = policy.worst_case
        checks["worst_case"] = [w.adjudicated_adverse, w.unresolved, w.denominator]
    if policy.economics:
        e = policy.economics
        if request is not None and request.objective == "net_value" and (
                e.value_per_outcome != request.outcome_value or
                e.incentive_per_outcome != (request.incentive_cost or Decimal(0))):
            errors.append("economic values must agree with the structured request")
        for ad, scope, price in e.reservation_prices:
            if price <= 0 or (price not in prices and price != recorded.get((ad, scope))):
                errors.append(f"{ad}/{scope}: unsupported reservation price")
    if policy.test:
        t = policy.test
        for value in (t.price_per_arm, t.fees or None):
            if value is not None and value not in prices:
                errors.append(f"test price {value} is not stated in the request")
        checks["test"] = [v for v in (t.delivery_days, t.reporting_days) if v is not None]
    for field, values in checks.items():
        missing = {v for v in values if v not in numbers}
        if missing:
            errors.append(f"{field}: numeric values are not in the request: {sorted(missing)}")
