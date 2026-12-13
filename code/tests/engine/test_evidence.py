from engine.evidence import comparisons, segments
from tests.engine.fixtures import store, CUTOFF


def comparison_row(store, arm, delivery, reported="2026-06-04", comparison="comparison"):
    store.insert("ab_tests", comparison_id=comparison, arm_id=arm, delivery_id=delivery,
                 assignment_method="random", changed_element="opening", held_fixed="audience", reported_on=reported)


def test_comparison_pools_arms_and_filters_future_and_foreign(store):
    store.scope()
    store.candidate("a", count=10, num=1, den=10)
    store.candidate("b", count=20, num=5, den=100)
    store.candidate("c", count=15)
    comparison_row(store, "arm-a", "a-delivery")
    comparison_row(store, "arm-a", "b-delivery")
    comparison_row(store, "arm-b", "c-delivery")
    comparison_row(store, "future-arm", "c-delivery", reported="2026-06-06", comparison="incomplete")
    comparison_row(store, "known-arm", "a-delivery", comparison="incomplete")
    result = comparisons(store.conn, store.context())
    assert len(result) == 1 and len(result[0].arms) == 2
    arm = result[0].arms[0]
    assert arm.outcomes == 30 and arm.spend == 200
    assert arm.secondary.numerator == 6 and arm.secondary.denominator == 110
    assert set(arm.delivery_ids) == {"a-delivery", "b-delivery"}
    store.conn.execute("UPDATE case_scopes SET case_id='foreign'")
    assert comparisons(store.conn, store.context()) == []


def test_one_visible_arm_is_not_completed_comparison(store):
    store.scope()
    store.candidate()
    comparison_row(store, "one", "ad-delivery")
    assert comparisons(store.conn, store.context()) == []


def test_assignment_contamination_disallows_pooling_but_retains_deliveries(store):
    store.scope()
    for ad in ("a", "b", "c"):
        store.candidate(ad)
    comparison_row(store, "control", "a-delivery")
    comparison_row(store, "treatment", "b-delivery")
    comparison_row(store, "treatment", "c-delivery")
    store.conn.execute("UPDATE ab_tests SET assignment_method=? WHERE delivery_id=?",
                       ("The supplemental delivery used an unlinked roster.", "c-delivery"))
    comparison = comparisons(store.conn, store.context())[0]
    treatment = next(arm for arm in comparison.arms if arm.arm_id == "treatment")
    assert not treatment.poolable and treatment.primary.status == "unavailable"
    assert {r["delivery_id"] for r in treatment.by_delivery} == {"b-delivery", "c-delivery"}


def test_segments_preserve_original_bounds_and_cutoff(store):
    store.scope()
    store.candidate()
    for name, reported in (("visible", "2026-06-05"), ("future", "2026-06-06")):
        store.insert("video_segment_metrics", segment_report_id=name, delivery_id="ad-delivery",
                     segment_start_ms=3000, segment_end_ms=4000, playbacks_at_start=100,
                     playbacks_at_end=60, cta_clicks=5, reported_on=reported)
    result = segments(store.conn, "ad-delivery", CUTOFF)
    assert len(result) == 1 and result[0].segment_report_id == "visible"
    assert (result[0].start_ms, result[0].end_ms) == (3000, 4000)
