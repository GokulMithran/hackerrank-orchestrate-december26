from dataclasses import replace
from decimal import Decimal

import pytest
from contracts.models import EconomicsSpec
from engine.economics import project
from engine.metrics import candidates
from tests.engine.fixtures import store, D


def test_pool_sums_not_means(store):
    store.scope()
    store.candidate(spend=10, count=2, num=1, den=10)
    store.delivery("second", spend=100)
    store.outcome("second-outcome", "second", count=5)
    store.secondary("second-secondary", "second", num=5, den=100)
    cand = candidates(store.conn, store.context())[0]
    assert cand.secondary.value == D(600) / 110
    assert cand.secondary.numerator == 6 and cand.secondary.denominator == 110
    assert cand.outcomes == 7 and cand.spend == 110
    assert cand.primary.value == D(110) / 7
    assert len(cand.source_ids) == 6


def test_zero_outcomes_cost_unavailable(store):
    store.scope()
    store.candidate(count=0)
    cand = candidates(store.conn, store.context())[0]
    assert cand.primary.status == "unavailable" and cand.primary.value is None
    assert cand.outcomes == 0 and not cand.fundable


def test_operator_ge_floor(store):
    store.scope()
    store.candidate(num=94)
    cand = candidates(store.conn, store.context(secondary_operator=">=", secondary_limit_pct=D(94)))[0]
    assert cand.secondary.meets_limit is True


def test_le_boundary_exact(store):
    store.scope()
    store.candidate(num=2, den=25)
    cand = candidates(store.conn, store.context(secondary_limit_pct=D(8)))[0]
    assert cand.secondary.value == 8 and cand.secondary.meets_limit is True


def test_unrounded_secondary_rejects_display_boundary(store):
    store.scope()
    store.candidate(num=80001, den=1000000)
    cand = candidates(store.conn, store.context(secondary_limit_pct=D(8)))[0]
    assert cand.secondary.value.quantize(D("0.01")) == 8
    assert cand.secondary.meets_limit is False and not cand.fundable


def test_net_value_historical(store):
    store.scope()
    store.candidate(count=19, spend=58)
    cand = candidates(store.conn, store.context(objective="net_value", outcome_value=D(26)))[0]
    assert cand.primary.value == 436 and cand.rank_value == D(436) / 58
    cand = candidates(store.conn, store.context(objective="net_value", outcome_value=D(26), incentive_cost=D(2)))[0]
    assert cand.primary.value == 398


@pytest.mark.parametrize("pending", ["outcome", "secondary"])
def test_pending_not_fundable(store, pending):
    store.scope()
    store.candidate()
    if pending == "outcome":
        store.outcome("later", "ad-delivery", count=None, when="2026-06-04")
    else:
        store.secondary("later", "ad-delivery", num=None, when="2026-06-04")
    cand = candidates(store.conn, store.context())[0]
    assert not cand.fundable
    if pending == "outcome":
        assert cand.outcomes is None
    else:
        assert cand.secondary.meets_limit is None


def test_ineligible_scope_flagged(store):
    store.scope(eligible=0)
    store.candidate()
    cand = candidates(store.conn, store.context())[0]
    assert not cand.fundable and "scope_ineligible" in cand.blockers


def test_missing_zero_denominator_and_partial_window(store):
    store.scope()
    store.candidate(num=0, den=0)
    cand = candidates(store.conn, store.context())[0]
    assert cand.secondary.status == "unavailable" and cand.secondary.meets_limit is None
    store.conn.execute("UPDATE secondary_reports SET denominator=100")
    store.conn.execute("UPDATE delivery_report SET delivery_date='2026-05-30'")
    assert candidates(store.conn, store.context())[0].secondary.status == "partial_window"
    store.conn.execute("DELETE FROM secondary_reports")
    assert candidates(store.conn, store.context())[0].secondary.status == "unavailable"


def test_max_outcomes_ranks_by_efficiency(store):
    store.scope()
    store.candidate(count=20, spend=50)
    cand = candidates(store.conn, store.context(objective="max_confirmed_outcomes"))[0]
    assert cand.primary.value == 20 and cand.rank_value == D("0.4")


def test_economics_projection_floors_count(store):
    store.scope()
    store.candidate(count=3, spend=10)
    cand = candidates(store.conn, store.context())[0]
    assert project(EconomicsSpec(D(20), D(2)), cand, D(9)) == 27
    with pytest.raises(ValueError):
        project(EconomicsSpec(D(20)), replace(cand, spend=D(0)), D(9))
