"""LLM-facing schema for request-specific constraints, converted to the frozen RequestPolicy.

The model proposes; Python decides: schema validation (pydantic), verbatim-span validation against the
question, and referential checks (every ad/scope id must belong to this case). Errors are returned to
the model for revision, never silently dropped.
"""
from __future__ import annotations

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
    spend: Decimal
    outcomes: int = Field(ge=0)
    adverse: Optional[int] = Field(default=None, ge=0)
    adverse_denominator: Optional[int] = Field(default=None, ge=0)


class OptionIn(_M):
    name: str
    items: list[ItemIn]
    excludes: list[str] = []


class EconomicsIn(_M):
    value_per_outcome: Decimal
    incentive_per_outcome: Decimal = Decimal("0")
    projection: str = Field(default="historical", pattern="^(historical|floor_rate_times_price)$")
    reservation_prices: list[tuple[str, str, Decimal]] = []
    mutually_exclusive: bool = False


class TestIn(_M):
    arms: int = Field(default=2, ge=2, le=4)
    price_per_arm: Optional[Decimal] = None
    fees: Decimal = Decimal("0")
    result_deadline: Optional[str] = None      # ISO date
    delivery_days: Optional[int] = Field(default=None, ge=0)
    reporting_days: Optional[int] = Field(default=None, ge=0)


class WorstCaseIn(_M):
    ad_id: Optional[str] = None
    adjudicated_adverse: int = Field(ge=0)
    unresolved: int = Field(ge=0)
    denominator: int = Field(gt=0)


class PolicyIn(_M):
    options: list[OptionIn] = []
    min_outcomes: Optional[int] = Field(default=None, ge=0)
    closed_scope_ids: list[str] = []
    excluded_ad_ids: list[str] = []
    per_scope_secondary_limit_pct: Optional[Decimal] = None
    economics: Optional[EconomicsIn] = None
    test: Optional[TestIn] = None
    worst_case: Optional[WorstCaseIn] = None
    spans: dict[str, str] = {}


POLICY_JSON_SCHEMA = PolicyIn.model_json_schema()


def parse_policy(raw: dict[str, Any], question: str, known: dict[str, set[str]]
                 ) -> tuple[Optional[RequestPolicy], list[str]]:
    try:
        p = PolicyIn.model_validate(raw or {})
    except ValidationError as e:
        return None, [f"schema: {err['loc']}: {err['msg']}" for err in e.errors()]
    from datetime import date

    test = None
    if p.test:
        test = TestSpec(arms=p.test.arms, price_per_arm=p.test.price_per_arm, fees=p.test.fees,
                        result_deadline=date.fromisoformat(p.test.result_deadline) if p.test.result_deadline else None,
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
    return pol, errors
