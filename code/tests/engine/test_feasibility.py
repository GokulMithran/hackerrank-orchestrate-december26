from datetime import date

from contracts.models import TestSpec as Spec
from engine.feasibility import assess
from tests.engine.fixtures import D, CUTOFF


def test_feasibility_gold_budget_60():
    result = assess(Spec(2, D(20), D(10)), D(180), D(120), CUTOFF)
    assert result.estimated_cost_usd == 50
    assert result.available_for_test_usd == 60 and result.fits_budget is True
    assert result.fits_deadline is None


def test_feasibility_gold_budget_30():
    result = assess(Spec(2, D(20), D(10)), D(180), D(150), CUTOFF)
    assert result.available_for_test_usd == 30 and result.fits_budget is False


def test_deadline_includes_delivery_and_reporting():
    spec = Spec(2, D(20), D(10), date(2026, 6, 12), 2, 5)
    result = assess(spec, D(100), D(50), CUTOFF)
    assert result.timeline_days == 7 and result.fits_deadline is True and result.fits_budget is True
    assert assess(spec, D(100), D(50), date(2026, 6, 6)).fits_deadline is False


def test_unknown_cost_or_timing_not_zero():
    result = assess(Spec(result_deadline=date(2026, 6, 10)), D(100), D(40), CUTOFF)
    assert result.estimated_cost_usd is None and result.fits_budget is None
    assert result.timeline_days is None and result.fits_deadline is None
