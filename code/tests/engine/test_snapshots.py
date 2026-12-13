import csv
import sqlite3

import pytest
import config
from engine.db import connect, load_case, load_request, load_brief
from engine.snapshots import latest_outcome, latest_secondary, funnel
from engine.limits import applicable_limits
from engine.evidence import comparisons, segments
from engine.metrics import candidates
from tests.engine.fixtures import store, CUTOFF


def seed(store):
    store.scope()
    store.ad()
    store.delivery()


def test_future_report_invisible(store):
    seed(store)
    store.outcome(when="2026-06-06")
    store.secondary(when="2026-06-06")
    assert latest_outcome(store.conn, "delivery", "success", CUTOFF) is None
    assert latest_secondary(store.conn, "delivery", "guard", CUTOFF) is None
    assert funnel(store.conn, "delivery", CUTOFF) == []


def test_latest_snapshot_supersedes_not_sums(store):
    seed(store)
    store.outcome("old", count=140)
    store.outcome("new", count=70, when="2026-06-04")
    store.secondary("old-sec", num=7)
    store.secondary("new-sec", num=3, when="2026-06-04")
    assert latest_outcome(store.conn, "delivery", "success", CUTOFF).value == 70
    assert latest_secondary(store.conn, "delivery", "guard", CUTOFF).value == 3
    assert [s.report_id for s in funnel(store.conn, "delivery", CUTOFF)] == ["new"]


def test_latest_visible_pending_wins(store):
    seed(store)
    store.outcome()
    store.secondary()
    store.secondary("pending", num=None, when="2026-06-04", settles="2026-06-08")
    store.secondary("future", num=1, when="2026-06-08")
    snap = latest_secondary(store.conn, "delivery", "guard", CUTOFF)
    assert snap.status == "pending" and snap.value is None
    assert snap.settles_on.isoformat() == "2026-06-08"
    assert not candidates(store.conn, store.context())[0].fundable
    store.outcome("pending-outcome", count=None, when="2026-06-04", settles="2026-06-08")
    assert latest_outcome(store.conn, "delivery", "success", CUTOFF).status == "pending"


def test_future_delivery_never_exposes_reports(store):
    seed(store)
    store.conn.execute("UPDATE delivery_report SET delivery_date='2026-06-06'")
    store.outcome()
    store.secondary()
    assert latest_outcome(store.conn, "delivery", "success", CUTOFF) is None
    assert latest_secondary(store.conn, "delivery", "guard", CUTOFF) is None


def test_published_preliminary_count_waits_for_settlement(store):
    seed(store)
    # The release schema disallows this combination. Exercise defensive handling
    # of a preliminary report from a downstream snapshot store.
    store.conn.execute("PRAGMA ignore_check_constraints = ON")
    store.outcome(count=12, settles="2026-06-06")
    store.secondary(num=0, den=100, settles="2026-06-06")
    assert latest_outcome(store.conn, "delivery", "success", CUTOFF).value is None
    c = candidates(store.conn, store.context())[0]
    assert c.secondary.status == "pending" and c.secondary.denominator == 100
    assert c.secondary.value is None and c.secondary.meets_limit is None


def test_connection_read_only_and_brief_lookup():
    conn = connect(config.DATA_DIR)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM ads")
        with (config.DATA_DIR / "sample_marketing_requests.csv").open(encoding="utf-8") as f:
            row = next(csv.DictReader(f))
        req = load_request(row["case_id"], config.DATA_DIR)
        assert req.outcome_value is None
        assert "`" + req.campaign_id + "`" in load_brief(req.campaign_id, config.DATA_DIR)
        assert load_brief("absent", config.DATA_DIR) == ""
        with pytest.raises(KeyError):
            load_request("absent", config.DATA_DIR)
    finally:
        conn.close()


def test_peer_scopes_excluded_from_client_scopes(store):
    store.scope()
    store.scope("peer-scope", cap=None, eligible=None, case_id=None)
    store.candidate()
    store.ad("peer", source="peer")
    store.delivery("peer-delivery", "scope", "peer")
    store.outcome("peer-outcome", "peer-delivery", count=100)
    store.secondary("peer-secondary", "peer-delivery", num=0)
    ctx = store.context()
    assert [s.scope_id for s in ctx.scopes] == ["scope"]
    assert [c.ad_id for c in candidates(store.conn, ctx)] == ["ad"]


def test_no_post_cutoff_rows_reachable():
    conn = connect(config.DATA_DIR)
    seen = 0
    try:
        for name in ("marketing_requests.csv", "sample_marketing_requests.csv"):
            with (config.DATA_DIR / name).open(encoding="utf-8") as handle:
                for request in csv.DictReader(handle):
                    ctx = load_case(conn, request["case_id"], config.DATA_DIR)
                    seen += 1
                    cutoff = ctx.request.as_of
                    assert all(s.case_id == ctx.request.case_id for s in ctx.scopes)
                    for delivery in ctx.deliveries + ctx.peer_deliveries:
                        assert delivery.delivery_date <= cutoff
                        snaps = funnel(conn, delivery.delivery_id, cutoff)
                        metrics = conn.execute("SELECT DISTINCT metric FROM secondary_reports WHERE delivery_id=?",
                                               (delivery.delivery_id,)).fetchall()
                        snaps += [s for m in metrics if (s := latest_secondary(conn, delivery.delivery_id, m[0], cutoff))]
                        assert all(s.reported_on <= cutoff for s in snaps)
                        for snap in snaps:
                            table, key = ("outcome_reports", "event") if snap.stage else ("secondary_reports", "metric")
                            latest = conn.execute(f"SELECT max(reported_on) FROM {table} WHERE delivery_id=? AND {key}=? AND reported_on<=?",
                                                  (delivery.delivery_id, snap.key, cutoff.isoformat())).fetchone()[0]
                            assert snap.reported_on.isoformat() == latest
                        assert all(s.reported_on <= cutoff for s in segments(conn, delivery.delivery_id, cutoff))
                    limits = applicable_limits(conn, [s.scope_id for s in ctx.scopes], cutoff)
                    assert all(l.reported_on <= cutoff for l in limits)
                    assert all(l.effective_on <= cutoff for l in limits if l.role == "current")
                    for comparison in comparisons(conn, ctx):
                        assert comparison.reported_on <= cutoff
                        for arm in comparison.arms:
                            for source in arm.source_ids:
                                for table in ("outcome_reports", "secondary_reports"):
                                    row = conn.execute(f"SELECT reported_on FROM {table} WHERE report_id=?", (source,)).fetchone()
                                    assert row is None or row[0] <= cutoff.isoformat()
                    for cand in candidates(conn, ctx):
                        for source in cand.source_ids:
                            for table in ("outcome_reports", "secondary_reports"):
                                row = conn.execute(f"SELECT reported_on FROM {table} WHERE report_id=?", (source,)).fetchone()
                                assert row is None or row[0] <= cutoff.isoformat()
        assert seen == 537
    finally:
        conn.close()
