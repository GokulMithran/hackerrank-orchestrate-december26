from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from contracts.models import Allocation, BookingItem, BookingOption, RequestPolicy


def test_models_frozen_and_decimal():
    a = Allocation("ad_1", "scope_1", Decimal("10"))
    with pytest.raises(FrozenInstanceError):
        a.amount = Decimal("11")  # type: ignore[misc]
    assert isinstance(a.amount, Decimal)


def test_policy_spans_required():
    p = RequestPolicy(min_outcomes=10, spans={})
    assert p.validate_spans("Require at least 10 confirmed outcomes.") == ["min_outcomes: missing span"]


def test_policy_span_must_be_verbatim():
    q = "Require at least 10 confirmed outcomes before funding an unproven option."
    ok = RequestPolicy(min_outcomes=10, spans={"min_outcomes": "at least 10 confirmed   outcomes"})
    bad = RequestPolicy(min_outcomes=10, spans={"min_outcomes": "at least 12 confirmed outcomes"})
    assert ok.validate_spans(q) == []
    assert bad.validate_spans(q) == ["min_outcomes: span not found in question"]


def test_empty_policy_is_valid():
    assert RequestPolicy().validate_spans("anything") == []


def test_booking_option_shape():
    opt = BookingOption(
        name="bundle",
        items=(BookingItem("ad_13", "scope_29", Decimal("42"), 10, 1, 12),),
        excludes=("seattle video",),
    )
    assert opt.total_spend == Decimal("42")
    assert opt.total_outcomes == 10
