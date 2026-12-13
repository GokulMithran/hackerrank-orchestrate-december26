from dataclasses import replace

from contracts.models import BookingItem, BookingOption, EconomicsSpec, RequestPolicy, WorstCaseSpec, TestSpec as ComparisonTestSpec
from engine import allocate
from engine.allocate import solve
from engine.limits import applicable_limits
from engine.metrics import candidates
from tests.engine.fixtures import store, D, CUTOFF


def run(store, policy=None, **changes):
    ctx = store.context(**changes)
    return solve(ctx, candidates(store.conn, ctx),
                 applicable_limits(store.conn, [s.scope_id for s in ctx.scopes], CUTOFF), policy or RequestPolicy())


def test_scope_remainder_fill(store):
    store.scope(cap=100)
    store.candidate("best", count=20)
    store.candidate("next", count=10)
    store.limit(aid="best", cap=30)
    result = run(store)
    assert [(a.ad_id, a.amount) for a in result.allocations] == [("best", 30), ("next", 70)]
    assert result.unallocated == 0


def test_budget_exhausts_exactly(store):
    store.scope(cap=200)
    store.scope("second", cap=200)
    store.candidate("best", count=20)
    store.candidate("next", "second", count=10)
    result = run(store, budget=D("43.25"))
    assert [a.amount for a in result.allocations] == [D("43.25")]
    assert result.unallocated == 0
    assert run(store, budget=D(43)).unallocated == 0


def test_null_scope_cap_bounded_by_ad_limit(store, monkeypatch):
    store.scope(cap=None)
    store.candidate()
    store.limit(cap=25)
    assert run(store).allocations[0].amount == 25
    assert "cap_source=ad_limit_or_budget" in run(store).notes[0]
    monkeypatch.setattr(allocate, "NULL_SCOPE_CAP_MEANS_UNBOOKABLE", True)
    assert run(store).allocations == ()


def test_null_scope_cap_without_ad_limit_bounded_by_budget(store):
    store.scope(cap=None)
    store.candidate()
    assert run(store).allocations[0].amount == 100


def test_zero_cap_no_spend(store):
    store.scope(cap=0)
    store.candidate()
    assert run(store).allocations == ()
    store.conn.execute("UPDATE case_scopes SET max_spend_usd=100")
    store.limit(cap=0)
    assert run(store).allocations == ()


def test_shared_ad_cap_across_scopes(store):
    # The same ad is reusable across scopes; each recorded cap is scope-specific.
    store.scope(cap=100)
    store.scope("second", cap=100)
    store.candidate()
    store.delivery("second-delivery", "second", "ad")
    store.outcome("second-outcome", "second-delivery")
    store.secondary("second-secondary", "second-delivery")
    store.limit("first-cap", cap=30)
    store.limit("second-cap", sid="second", cap=20)
    result = run(store)
    assert {(a.scope_id, a.amount) for a in result.allocations} == {("scope", D(30)), ("second", D(20))}
    assert result.unallocated == 50


def test_bundle_enumeration_respects_overlap_and_pooled_secondary(store):
    store.scope(cap=200)
    store.candidate("ad-a", num=20)
    store.candidate("ad-b", num=0)
    high = BookingOption("high", (BookingItem("ad-a", "scope", D(40), 20, 20, 100),), ("overlap",))
    low = BookingOption("low", (BookingItem("ad-b", "scope", D(40), 10, 0, 100),))
    overlap = BookingOption("overlap", (BookingItem("ad-b", "scope", D(20), 15, 0, 100),))
    result = run(store, RequestPolicy(options=(high, low, overlap)))
    assert result.option_choice == "high; low"
    assert sum(a.amount for a in result.allocations) == 80
    assert result.unallocated == 20
    # A tighter per-market limit invalidates the high+low pooled rate (10%).
    result = run(store, RequestPolicy(options=(high, low, overlap), per_scope_secondary_limit_pct=D(5)))
    assert result.option_choice == "low; overlap"
    result = run(store, RequestPolicy(options=(high, low, overlap)),
                 question="The plan also has a 5% cancellation cap in every funded market.")
    assert result.option_choice == "low; overlap"


def test_bundle_aggregates_repeated_pair_caps_and_never_prorates(store):
    store.scope()
    store.candidate()
    store.limit(cap=50)
    a = BookingOption("a", (BookingItem("ad", "scope", D(40), 10, 1, 100),))
    b = BookingOption("b", (BookingItem("ad", "scope", D(40), 11, 1, 100),))
    result = run(store, RequestPolicy(options=(a, b)))
    assert result.option_choice == "b" and result.unallocated == 60
    assert run(store, RequestPolicy(options=(a, b)), budget=D(39)).allocations == ()


def test_min_outcomes_filters(store):
    store.scope()
    store.candidate(count=9)
    assert run(store, RequestPolicy(min_outcomes=10)).allocations == ()
    assert run(store, RequestPolicy(min_outcomes=9)).allocations


def test_worst_case_blocks(store):
    store.scope()
    store.candidate()
    assert run(store, RequestPolicy(worst_case=WorstCaseSpec("ad", 1, 10, 100))).allocations == ()
    assert run(store, RequestPolicy(worst_case=WorstCaseSpec("ad", 1, 9, 100))).allocations


def test_closed_excluded_ineligible_and_peer_never_funded(store):
    store.scope()
    store.candidate()
    assert run(store, RequestPolicy(closed_scope_ids=("scope",))).allocations == ()
    assert run(store, RequestPolicy(excluded_ad_ids=("ad",))).allocations == ()
    ctx = store.context()
    cands = candidates(store.conn, ctx)
    for modified in (replace(ctx, scopes=[replace(ctx.scopes[0], eligible=False)]),
                     replace(ctx, ads={"ad": replace(ctx.ads["ad"], ad_source="peer")}),
                     replace(ctx, scopes=[replace(ctx.scopes[0], case_id="foreign")])):
        assert solve(modified, cands, [], RequestPolicy()).allocations == ()


def test_economic_alternatives_pick_positive_net_or_none(store):
    store.scope()
    store.candidate("a", spend=100, count=20)
    store.candidate("b", spend=100, count=10)
    spec = EconomicsSpec(D(20), reservation_prices=(("a", "scope", D(40)), ("b", "scope", D(50))),
                         mutually_exclusive=True, projection="floor_rate_times_price")
    result = run(store, RequestPolicy(economics=spec))
    assert [(a.ad_id, a.amount) for a in result.allocations] == [("a", 40)]
    assert run(store, RequestPolicy(economics=replace(spec, value_per_outcome=D(1)))).allocations == ()


def test_structured_net_value_does_not_fund_negative_contribution(store):
    store.scope()
    store.candidate(spend=100, count=10)
    result = run(store, objective="net_value", outcome_value=D(10), incentive_cost=D(1))
    assert result.allocations == () and result.unallocated == 100


def test_ties_use_secondary_margin_then_ad_id(store):
    store.scope()
    store.candidate("a", num=2)
    store.candidate("b", num=1)
    assert run(store).allocations[0].ad_id == "b"
    store.conn.execute("UPDATE secondary_reports SET numerator=1")
    assert run(store).allocations[0].ad_id == "a"


def test_proposed_test_cost_never_reduces_rollout_remainder(store):
    store.scope(cap=40)
    store.candidate()
    result = run(store, RequestPolicy(test=ComparisonTestSpec(2, D(20), D(10))))
    assert sum(a.amount for a in result.allocations) == 40
    assert result.unallocated == 60
