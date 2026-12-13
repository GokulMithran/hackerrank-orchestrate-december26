from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from evaluation.checks import caps, citations, coherence, comparisons, contract, funding, metrics, snapshot, temporal, timestamps
from evaluation.data import Data, number
from evaluation.evaluate import Verdict, run
from evaluation.report import write_markdown
from tests.evaluation.helpers import DATA, ROOT, one_case, read_rows, sample_rows, tiny_dataset, write_rows


@pytest.fixture
def tiny(tmp_path):
    directory, request, row = tiny_dataset(tmp_path / "data")
    return Data(directory).case(request, row)


def test_all_unmodified_samples_pass():
    verdicts = run(DATA / "sample_output.csv", DATA / "sample_marketing_requests.csv", DATA)
    assert len(verdicts) == 37
    assert all(v.verdict == "pass" for v in verdicts), [(v.case_id, v.critical_failures) for v in verdicts]
    assert all(v.steps == [f"C{i}" for i in range(1, 13)] for v in verdicts)


def test_latest_snapshot_and_pooled_counts(tiny):
    result = tiny.metrics("ad_1", "scope_1")
    assert result.spend == 60
    assert result.outcomes == 12  # Not 112 (old snapshot) or 210 (future snapshot).
    assert result.primary == 5
    assert result.secondary == 5
    assert result.meets is True
    assert snapshot.check(tiny) == metrics.check(tiny) == funding.check(tiny) == []


def test_means_of_secondary_ratios_rejected(tiny):
    tiny.row["decision_metrics_json"][0]["secondary"]["value"] = (100 / 3 + 400 / 97) / 2
    assert any("pooled value" in e for e in metrics.check(tiny))


@pytest.mark.parametrize("operator,limit,expected", [("<=", "5", True), (">=", "5", True),
                                                    ("<=", "4.999", False), (">=", "5.001", False)])
def test_unrounded_secondary_boundary(tiny, operator, limit, expected):
    tiny.request.update(secondary_operator=operator, secondary_limit_pct=limit)
    assert tiny.metrics("ad_1", "scope_1").meets is expected


@pytest.mark.parametrize("objective,expected", [("cost_per_outcome", 5), ("max_confirmed_outcomes", 12), ("net_value", 156)])
def test_primary_objectives(tiny, objective, expected):
    tiny.request["objective"] = objective
    assert tiny.metrics("ad_1", "scope_1").primary == expected


@pytest.mark.parametrize("field", ["outcome", "secondary"])
def test_latest_pending_supersedes_confirmed(tiny, field):
    if field == "outcome":
        tiny.outcomes["delivery_1", "order"]["count"] = None
    else:
        tiny.secondary["delivery_1", "return_rate"]["numerator"] = None
    result = tiny.metrics("ad_1", "scope_1")
    assert getattr(result, "primary_status" if field == "outcome" else "secondary_status") == "pending"
    assert getattr(result, "primary" if field == "outcome" else "secondary") is None
    assert funding.check(tiny)


def test_pending_numerator_can_report_known_denominator(tiny):
    tiny.secondary["delivery_1", "return_rate"]["numerator"] = None
    secondary = tiny.row["decision_metrics_json"][0]["secondary"]
    secondary.update(value=None, status="pending", meets_limit=None, numerator=None, denominator=100)
    assert metrics.check(tiny) == []


@pytest.mark.parametrize("field", ["outcome", "secondary"])
def test_missing_report_is_unavailable(tiny, field):
    (tiny.outcomes if field == "outcome" else tiny.secondary).pop(
        ("delivery_1", "order" if field == "outcome" else "return_rate"))
    result = tiny.metrics("ad_1", "scope_1")
    assert getattr(result, "primary_status" if field == "outcome" else "secondary_status") == "unavailable"
    assert funding.check(tiny)


def test_zero_denominator_is_not_a_measured_zero(tmp_path):
    directory, request, row = tiny_dataset(tmp_path / "data", zero_denominator=True)
    output, requests = one_case(tmp_path, row, request)
    assert run(output, requests, directory)[0].verdict == "pass"
    row["decision_metrics_json"][0]["secondary"]["value"] = 0
    output, requests = one_case(tmp_path, row, request)
    assert any(f.startswith("C7:") for f in run(output, requests, directory)[0].critical_failures)


def test_zero_outcomes_only_undefined_for_ratio(tiny):
    for record in tiny.outcomes.values():
        record["count"] = 0
    assert tiny.metrics("ad_1", "scope_1").primary is None
    tiny.request["objective"] = "max_confirmed_outcomes"
    tiny._metrics.clear()
    assert tiny.metrics("ad_1", "scope_1").primary == 0


def test_proposed_follow_up_detects_nonzero_pending_and_denial_of_confirmed_zero(tiny):
    tiny.request["question"] = "Recommend a follow-up creative test for ad_1 only if the current cohort has a settled count of zero."
    tiny.row["comparisons_json"] = [{"status": "proposed", "comparison_id": None,
                                    "decision_rule": "Assess the confirmed order count."}]
    assert any("requires a confirmed zero" in e for e in comparisons.check(tiny))
    for record in tiny.outcomes.values():
        record["count"] = None
    tiny._metrics.clear()
    assert any("requires a confirmed zero" in e for e in comparisons.check(tiny))
    for record in tiny.outcomes.values():
        record["count"] = 0
    tiny._metrics.clear()
    assert comparisons.check(tiny) == []
    tiny.row["rationale"] = "ad_1 has no defined cost per outcome and is not a settled zero."
    assert any("contradicts the confirmed zero" in e for e in comparisons.check(tiny))


def test_active_placement_detects_old_citation_and_frames_outside_delivery(tiny):
    tiny.request["question"] = "Check the portion that ran and the current handoff before booking."
    trace = {"events": [{"name": "view_media", "args": {"ad_id": "ad_1"},
                         "result_summary": {"ok": True, "media_timestamps_ms": [3000]}}]}
    tiny.row["evidence_refs_json"].append({"source_id": "limit_old", "detail": "Old placement note"})
    errors = coherence.check_placement_trace(tiny, trace)
    assert any("effective placement approval" in error for error in errors)
    assert any("inside the funded delivery" in error for error in errors)
    tiny.row["evidence_refs_json"][-1]["source_id"] = "limit_current"
    trace["events"][0]["result_summary"]["media_timestamps_ms"] = [1500]
    assert coherence.check_placement_trace(tiny, trace) == []
    trace["events"][0]["args"]["ad_id"] = "ad_2"
    assert any("funded asset" in error for error in coherence.check_placement_trace(tiny, trace))


def test_booking_expansion_claim_uses_allocations_and_active_caps(tiny):
    tiny.request["question"] = "Which booking could still expand if new money becomes available?"
    tiny.data.scopes["scope_1"]["max_spend_usd"] = 60
    tiny.row["rationale"] = "Scope_1 is the booking that could still expand if $10 were available."
    assert any("reaches the scope cap" in e for e in coherence.check(tiny))
    tiny.data.scopes["scope_1"]["max_spend_usd"] = 68
    prefix = "Additional spending room under current caps after these allocations is "
    tiny.row["rationale"] = prefix + "ad_1 in scope_1: 10.00 USD."
    assert any("expansion room differs" in e for e in coherence.check(tiny))
    tiny.row["rationale"] = prefix + "ad_1 in scope_1: 8.00 USD."
    assert coherence.check(tiny) == []


def test_partial_window_cannot_fund(tiny):
    tiny.secondary["delivery_1", "return_rate"]["reported_on"] = "2026-01-02"
    assert tiny.metrics("ad_1", "scope_1").secondary_status == "partial_window"
    assert tiny.metrics("ad_1", "scope_1").meets is None
    assert funding.check(tiny)


def test_delivery_cutoff_is_inclusive(tiny):
    tiny.data.deliveries["delivery_1"]["delivery_date"] = tiny.cutoff
    assert tiny.metrics("ad_1", "scope_1").spend == 60
    tiny.data.deliveries["delivery_1"]["delivery_date"] = "2026-01-11"
    tiny._metrics.clear()
    assert tiny.metrics("ad_1", "scope_1").spend == 30


def test_applicable_limit_version_and_null_scope_cap(tiny):
    assert tiny.limit("ad_1", "scope_1")["limit_id"] == "limit_current"
    assert caps.check(tiny) == []
    tiny.row["allocations_json"].append(deepcopy(tiny.row["allocations_json"][0]))
    assert any("limit_current" in e for e in caps.check(tiny))


def test_zero_scope_cap_and_shared_scope_aggregation(tiny):
    tiny.data.scopes["scope_1"]["max_spend_usd"] = 0
    assert caps.check(tiny)
    tiny.data.scopes["scope_1"]["max_spend_usd"] = 100
    second = deepcopy(tiny.row["allocations_json"][0])
    second["ad_variant_id"] = "ad_2"
    tiny.row["allocations_json"].append(second)
    assert any("scope cap" in e for e in caps.check(tiny))


def test_missing_ad_limit_does_not_create_zero_cap(tiny):
    tiny.data.tables["ad_limits"].clear()
    assert caps.check(tiny) == []


def test_temporal_and_citation_checks_nested_sources(tiny):
    tiny.row["creative_recommendations_json"] = [{"nested": {"source_id": "outcome_1_future"}}]
    assert temporal.check(tiny)
    assert any("not visible" in e for e in citations.check(tiny))
    tiny.row["creative_recommendations_json"] = [{"source_id": "does_not_exist"}]
    assert any("unknown" in e for e in citations.check(tiny))
    assert temporal.check(tiny) == []


def test_visible_limit_with_future_effective_date_can_be_cited(tiny):
    tiny.row["evidence_refs_json"] = [{"source_id": "limit_future_effective"}]
    assert temporal.check(tiny) == citations.check(tiny) == []


def test_linked_peer_evidence_allowed_but_other_campaign_not():
    data = Data(DATA)
    request = read_rows(DATA / "sample_marketing_requests.csv")[0]
    case = data.case(request, sample_rows()[0])
    peer = next(a for a in case.ads if data.ads[a]["ad_source"] == "peer")
    case.row["evidence_refs_json"] = [{"source_id": peer}]
    assert citations.check(case) == []
    other = next(a for a, r in data.ads.items() if r["campaign_id"] != request["campaign_id"])
    case.row["evidence_refs_json"] = [{"source_id": other}]
    assert citations.check(case)


def test_full_comparison_arm_set_and_visibility(tiny):
    item = dict(status="analyzed", comparison_id="test_1", arms=["arm_1", "arm_2"], varied=[], held_fixed=[])
    tiny.row["comparisons_json"] = [item]
    assert comparisons.check(tiny) == []
    item["arms"] = ["arm_1", "arm_2", "arm_other"]
    assert comparisons.check(tiny)
    item["arms"] = ["arm_1", "arm_2"]
    tiny.data.tables["ab_tests"][0]["reported_on"] = "2026-01-11"
    assert comparisons.check(tiny)


def test_completed_arm_metrics_and_confounded_causal_claim_mutations(tiny):
    arm_results = [
        dict(arm_id=f"arm_{i}", delivery_ids=[f"delivery_{i}"], spend_usd=30, qualifying_outcomes=count,
             primary=dict(name="cost_per_outcome", value=30 / count, status="confirmed"),
             secondary=dict(name="return_rate", value=round(100 * num / den, 2), status="confirmed",
                            meets_limit=100 * num / den <= 5))
        for i, count, num, den in [(1, 2, 1, 3), (2, 10, 4, 97)]
    ]
    item = dict(status="analyzed", comparison_id="test_1", arms=["arm_1", "arm_2"],
                varied=["copy and audience"], held_fixed=["channel"], arm_results=arm_results,
                finding="Compare the observed results across the two arms.")
    tiny.row["comparisons_json"] = [item]
    tiny.data.tables["ab_tests"][1]["assignment_method"] = "Treatment used audience expansion."
    assert comparisons.check(tiny) == []
    arm_results[0]["qualifying_outcomes"] = 100
    assert any("metric values" in e for e in comparisons.check(tiny))
    arm_results[0]["qualifying_outcomes"] = 2
    item["finding"] = "The new line alone caused the improvement."
    assert any("confounding" in e for e in comparisons.check(tiny))


def test_wrong_success_event_and_unknown_source_mutations(tiny):
    tiny.row["decision_metrics_json"][0]["primary"]["name"] = "click"
    assert any("metric name" in e for e in metrics.check(tiny))
    tiny.row["evidence_refs_json"].append({"source_id": "fabricated-report"})
    assert any("unknown source" in e for e in citations.check(tiny))


def test_test_deadline_and_request_cost_mutations(tiny):
    tiny.request["question"] = "Both arms cost $20 each. Report by January 14."
    item = dict(status="proposed", comparison_id=None, arms=["a", "b"], varied=["copy"],
                held_fixed=["audience"], decision_rule="Improve CPA with returns <=5%.",
                estimated_cost_usd=40, available_for_test_usd=40, fits_budget=True, fits_deadline=False,
                test_terms=dict(arms=2, price_per_arm=20, fees=0, delivery_days=3, reporting_days=2,
                                result_deadline="2026-01-14"))
    tiny.row["comparisons_json"] = [item]
    assert comparisons.check(tiny) == []
    item["fits_deadline"] = True
    assert any("reporting time" in e for e in comparisons.check(tiny))
    item["test_terms"]["price_per_arm"] = 15
    assert any("absent from the request" in e for e in comparisons.check(tiny))


def test_creative_segment_for_other_ad_is_rejected(tiny):
    tiny.row["creative_recommendations_json"] = [
        {"ad_variant_id": "ad_other", "element": "opening", "proposed_change": "Use this shot",
         "source_id": "segment_1"}]
    assert any("different ad" in e for e in citations.check(tiny))


def test_cross_ad_copy_requires_attribution_and_exact_catalogue_evidence(tiny):
    source = dict(ad_id="ad_2", campaign_id="campaign_1", ad_source="campaign",
                  ad_copy="Read more before placing your order.")
    tiny.data.sources["ad_2"] = [("ads", source)]
    tiny.ads.add("ad_2")
    recommendation = dict(ad_variant_id="ad_1", element="opening copy", source_id="ad_2",
                          proposed_change='Test borrowing the ad_2 wording "Read more before placing your order."',
                          reference='Copy line: "Read more before placing your order."')
    tiny.row["creative_recommendations_json"] = [recommendation]
    assert citations.check(tiny) == []
    recommendation["reference"] = "00:01–00:02"
    assert any("different ad" in error for error in citations.check(tiny))
    recommendation.pop("reference")
    recommendation["proposed_change"] = "Test a delivery callout against the existing creative."
    recommendation["reason"] = 'ad_2’s copy ("Read more before placing your order.") is a comparator.'
    assert citations.check(tiny) == []
    recommendation["reason"] = 'ad_2’s copy ("Guaranteed same-day delivery.") supports the change.'
    assert any("different ad" in error for error in citations.check(tiny))
    recommendation["reason"] = 'The copy "Read more before placing your order." supports the change.'
    assert any("different ad" in error for error in citations.check(tiny))


def test_proposed_feasibility_and_remaining_rollout_budget(tiny):
    item = dict(status="proposed", comparison_id=None, arms=["a", "b"], varied=[], held_fixed=[],
                decision_rule="Switch when CPA improves while returns remain <=5%.",
                estimated_cost_usd=40, available_for_test_usd=40, fits_budget=True)
    tiny.row["comparisons_json"] = [item]
    assert comparisons.check(tiny) == []
    item["available_for_test_usd"] = 100
    assert comparisons.check(tiny)
    item["available_for_test_usd"] = 40
    item["decision_rule"] = " "
    assert comparisons.check(tiny)


def test_timestamps_reject_malformed_colon_units_without_interpreting_copy(tiny, monkeypatch):
    tiny.data.ads["ad_1"]["media_path"] = "media/video.mp4"
    monkeypatch.setattr(timestamps, "duration", lambda *_: 4000)
    item = {"ad_variant_id": "ad_1", "source_id": "segment_1", "reference": "01:800–02:100"}
    tiny.row["creative_recommendations_json"] = [item]
    assert any("invalid video timestamp" in e for e in timestamps.check(tiny))
    item["reference"] = "00:01:800"
    assert any("invalid video timestamp" in e for e in timestamps.check(tiny))
    item["reference"] = "00:01.800–00:02.100"
    assert timestamps.check(tiny) == []
    item["reference"] = "Copy line: We work 24:7 for you."
    assert timestamps.check(tiny) == []


def test_timestamps_duration_and_segment_overlap(tiny, monkeypatch):
    tiny.data.ads["ad_1"]["media_path"] = "media/fixture.mp4"
    monkeypatch.setattr(timestamps, "duration", lambda *_: 4000)
    rec = dict(ad_variant_id="ad_1", reference="00:01–00:03", source_id="segment_1")
    tiny.row["creative_recommendations_json"] = [rec]
    assert timestamps.check(tiny) == []
    rec["reference"] = "00:03-00:04"
    assert any("overlap" in e for e in timestamps.check(tiny))
    rec["reference"] = "00:01-00:05"
    assert any("duration" in e for e in timestamps.check(tiny))


def test_ffprobe_failure_is_not_silently_passed(tiny, monkeypatch):
    tiny.data.ads["ad_1"]["media_path"] = "media/fixture.mp4"
    def unavailable(*args, **kwargs):
        raise FileNotFoundError("ffprobe")
    monkeypatch.setattr(subprocess, "run", unavailable)
    tiny.row["creative_recommendations_json"] = [dict(ad_variant_id="ad_1", reference="00:01-00:02")]
    assert any("cannot verify" in e for e in timestamps.check(tiny))


def test_media_path_cannot_escape_dataset(tiny):
    with pytest.raises(ValueError, match="escapes"):
        timestamps.duration(tiny.data, {"media_path": "../outside.mp4"})


@pytest.mark.parametrize("fault", ["missing", "duplicate", "extra", "header", "json_object", "json_scalar",
                                  "nan", "status", "boolean_amount", "missing_metric", "truncated_row"])
def test_contract_failures_are_verdicts(tmp_path, tiny, fault):
    raw = deepcopy(tiny.row)
    output, requests = one_case(tmp_path, raw, tiny.request)
    if fault in {"missing", "duplicate", "extra"}:
        rows = [] if fault == "missing" else [raw, deepcopy(raw)]
        if fault == "extra":
            rows[1]["case_id"] = "extra_case"
        write_rows(output, rows)
    elif fault in {"header", "truncated_row"}:
        text = output.read_text(encoding="utf-8")
        output.write_text(text.replace("case_id", "wrong_header", 1) if fault == "header" else text.splitlines()[0] + "\ncase_1\n", encoding="utf-8")
    else:
        if fault == "json_object":
            raw["allocations_json"] = {}
        elif fault == "json_scalar":
            raw["allocations_json"] = [1]
        elif fault == "nan":
            raw["allocations_json"][0]["allocation_usd"] = float("nan")
        elif fault == "status":
            raw["decision_metrics_json"][0]["primary"]["status"] = "done"
        elif fault == "boolean_amount":
            raw["allocations_json"][0]["allocation_usd"] = True
        elif fault == "missing_metric":
            del raw["decision_metrics_json"][0]["primary"]
        write_rows(output, [raw])
    verdict = run(output, requests, tiny.data.directory)[0]
    assert verdict.verdict == "fail"
    assert verdict.steps == ["C1"]
    assert all(f.startswith("C1:") for f in verdict.critical_failures)


def test_csv_valid_embedded_newlines_quotes_and_commas(tmp_path, tiny):
    tiny.row["rationale"] = 'A "quoted", multiline\nexplanation.'
    output, requests = one_case(tmp_path, tiny.row, tiny.request)
    assert run(output, requests, tiny.data.directory)[0].verdict == "pass"


@pytest.mark.parametrize("delta,expected", [("0.00", "pass"), ("0.01", "fail"), ("-0.01", "fail")])
def test_budget_requires_exact_decimals(tmp_path, tiny, delta, expected):
    tiny.row["unallocated_budget_usd"] = str(Decimal("40") + Decimal(delta))
    output, requests = one_case(tmp_path, tiny.row, tiny.request)
    assert run(output, requests, tiny.data.directory)[0].verdict == expected


@pytest.mark.parametrize("amount", [0, -1])
def test_nonpositive_allocation_rejected(tmp_path, tiny, amount):
    tiny.row["allocations_json"][0]["allocation_usd"] = amount
    tiny.row["unallocated_budget_usd"] = str(100 - amount)
    output, requests = one_case(tmp_path, tiny.row, tiny.request)
    assert any(f.startswith("C2:") for f in run(output, requests, tiny.data.directory)[0].critical_failures)


def test_trace_optional_degraded_and_critical_precedence(tmp_path, tiny):
    output, requests = one_case(tmp_path, tiny.row, tiny.request)
    trace_dir = tmp_path / "traces"
    trace_dir.mkdir()
    assert run(output, requests, tiny.data.directory, trace_dir)[0].verdict == "pass"
    trace = dict(case_id="case_1", fingerprint="fixture", degraded=True, stop_reason="fixture fallback",
                 tool_path=[], retrieved_ids=[], llm_calls=0, cost_usd=0, events=[], row=tiny.row)
    (trace_dir / "case_1.json").write_text(json.dumps(trace), encoding="utf-8")
    verdict = run(output, requests, tiny.data.directory, trace_dir)[0]
    assert verdict.verdict == "degraded"
    assert any("retrieval" in note for note in verdict.semantic_notes)
    tiny.row["unallocated_budget_usd"] = "0"
    one_case(tmp_path, tiny.row, tiny.request)
    assert run(output, requests, tiny.data.directory, trace_dir)[0].verdict == "fail"


def test_bad_trace_nonblocking(tmp_path, tiny):
    output, requests = one_case(tmp_path, tiny.row, tiny.request)
    (tmp_path / "case_1.json").write_text("{broken", encoding="utf-8")
    verdict = run(output, requests, tiny.data.directory, tmp_path)[0]
    assert verdict.verdict == "pass"
    assert any("Trace notes skipped" in n for n in verdict.semantic_notes)


def test_completed_proposal_is_semantic_note(tmp_path, tiny):
    tiny.row["comparisons_json"] = [dict(status="proposed", comparison_id=None, arms=["a", "b"], varied=[], held_fixed=[],
                                        decision_rule="Use completed reports to choose the lower CPA.")]
    output, requests = one_case(tmp_path, tiny.row, tiny.request)
    verdict = run(output, requests, tiny.data.directory)[0]
    assert verdict.verdict == "pass"
    assert any(n.startswith("C12:") for n in verdict.semantic_notes)


@pytest.mark.parametrize("rationale,failed", [("Fund ad_2.", True), ("We funded ad_2.", True),
                                             ("Do not fund ad_2.", False), ("Never fund ad_2.", False),
                                             ("Fund ad_1.", False)])
def test_coherence_requires_positive_funding_claim(tiny, rationale, failed):
    tiny.row["rationale"] = rationale
    assert bool(coherence.check(tiny)) is failed


def test_coherence_rejects_withholding_a_funded_full_budget(tiny):
    tiny.row["rationale"] = "I recommend leaving the $100 market budget unallocated."
    assert any("full budget" in err for err in coherence.check(tiny))
    tiny.row["rationale"] = "Fund ad_1 and keep the $40 remainder unallocated."
    assert coherence.check(tiny) == []


def test_report_separates_critical_and_semantic_and_counts_cases_once(tmp_path):
    path = tmp_path / "report.md"
    verdicts = [Verdict("a", "fail", ["C1: first", "C1: second"], [], ["C1"]),
                Verdict("b", "degraded", [], ["note | escaped"], ["C1", "C2"])]
    write_markdown(verdicts, path)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("| Check | Cases checked | Failures |")
    assert "| C1 | 2 | 1 |" in text and "| C2 | 1 | 0 |" in text
    assert "1/2 (50.00%)" in text and "Semantic notes (non-blocking): 1" in text
    assert "note \\| escaped" in text
    write_markdown([], path)
    assert "N/A" in path.read_text(encoding="utf-8")


def test_sqlite_opened_read_only(tmp_path, monkeypatch):
    directory, _, _ = tiny_dataset(tmp_path / "data")
    real_connect = sqlite3.connect
    seen = []
    def checked(database_uri, *args, **kwargs):
        assert database_uri.endswith("?mode=ro") and kwargs["uri"] is True
        connection = real_connect(database_uri, *args, **kwargs)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            connection.execute("CREATE TABLE forbidden (x)")
        seen.append(database_uri)
        return connection
    monkeypatch.setattr(sqlite3, "connect", checked)
    Data(directory)
    assert len(seen) == 8


@pytest.mark.parametrize("bad", [True, None, "NaN", "Infinity", "-Infinity"])
def test_nonfinite_numbers_rejected(bad):
    with pytest.raises((ValueError, ArithmeticError)):
        number(bad)


def test_cli_exit_codes(tmp_path, tiny):
    output, requests = one_case(tmp_path, tiny.row, tiny.request)
    command = [sys.executable, str(ROOT / "code/evaluation/main.py"), "--output", str(output),
               "--requests", str(requests), "--data-dir", str(tiny.data.directory), "--md", str(tmp_path / "report.md")]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    tiny.row["unallocated_budget_usd"] = "0"
    one_case(tmp_path, tiny.row, tiny.request)
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 1 and "1 failures" in result.stdout
