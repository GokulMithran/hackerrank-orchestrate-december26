from engine.limits import applicable_limits, current_cap
from tests.engine.fixtures import store, CUTOFF, D


def test_limit_future_effective_is_future(store):
    store.limit("old", cap=30)
    store.limit("new", cap=40, effective="2026-06-04", reported="2026-06-04")
    store.limit("future", cap=90, effective="2026-06-07", reported="2026-06-05")
    limits = applicable_limits(store.conn, ["scope"], CUTOFF)
    assert {r.limit_id: r.role for r in limits} == {"old": "superseded", "new": "current", "future": "future"}
    assert current_cap(limits, "scope", "ad") == D(40)
    assert current_cap(limits, "other", "ad") is None


def test_limit_reported_after_asof_invisible(store):
    store.limit(reported="2026-06-06")
    assert applicable_limits(store.conn, ["scope"], CUTOFF) == []


def test_effective_date_precedes_report_date_in_version_selection(store):
    store.limit("effective-latest", cap=40, effective="2026-06-04", reported="2026-06-04")
    store.limit("reported-latest", cap=30, effective="2026-06-01", reported="2026-06-05")
    assert current_cap(applicable_limits(store.conn, ["scope"], CUTOFF), "scope", "ad") == D(40)


def test_zero_capacity_is_no_spend(store):
    store.limit(cap=None, capacity=0)
    assert current_cap(applicable_limits(store.conn, ["scope"], CUTOFF), "scope", "ad") == 0
