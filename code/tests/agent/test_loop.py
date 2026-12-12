import json
from decimal import Decimal

from agent.loop import run_case
from providers.fake import FakeProvider, reply, tool
from tests.agent.stub_engine import StubEngine

FINAL_OK = dict(rationale="Fund ad_1 in Seattle; ad_2 fails the uninstall limit.", comparisons=[],
                creative_recommendations=[], evidence_notes=[{"source_id": "outcome-report_ad_1", "detail": "10 orders"}])


def test_plain_case_path_and_engine_numbers():
    eng = StubEngine()
    prov = FakeProvider([
        reply("", tool("list_candidates")),
        reply("", tool("submit_policy", policy={})),
        reply("", tool("submit_final", **FINAL_OK)),
    ])
    r = run_case("case_900", prov, eng)
    assert not r.degraded and r.stop_reason == "submitted"
    assert r.tool_path == ["list_candidates", "submit_policy", "submit_final"]
    assert r.plan.allocations[0].amount == Decimal("55") and r.plan.unallocated == Decimal("45")
    assert "view_media" not in r.tool_path


def test_different_tool_paths_video_question():
    eng = StubEngine("Propose a single opening-shot test with a timestamp for the Seattle video.")
    final = dict(FINAL_OK, creative_recommendations=[{"ad_variant_id": "ad_1", "element": "video opening",
                                                      "proposed_change": "Open with the phone shot.",
                                                      "reference": "00:03–00:04", "reason": "CTA clicks peak there",
                                                      "source_id": "video-segment_5"}])
    prov = FakeProvider([
        reply("", tool("list_candidates")),
        reply("", tool("get_video_segments", delivery_id="delivery_ad_1_scope_1")),
        reply("", tool("submit_policy", policy={})),
        reply("", tool("submit_final", **final)),
    ])
    r = run_case("case_900", prov, eng)
    assert "get_video_segments" in r.tool_path and not r.degraded
    assert r.plan.creative_recommendations[0]["reference"] == "00:03–00:04"


def test_followup_after_tool_result():
    """The model's second action depends on what the first tool returned (pending/blocked candidate)."""
    eng = StubEngine()

    def react(messages):
        last = messages[-1]["content"][0]["content"]
        text = last if isinstance(last, str) else last[0]["text"]
        blocked = [c["ad_id"] for c in json.loads(text)["candidates"] if not c["fundable"]]
        return reply("", tool("get_creative", ad_id=blocked[0]))

    prov = FakeProvider([reply("", tool("list_candidates")), react,
                         reply("", tool("submit_policy", policy={})), reply("", tool("submit_final", **FINAL_OK))])
    r = run_case("case_900", prov, eng)
    assert r.tool_path[:2] == ["list_candidates", "get_creative"]


def test_uncited_id_triggers_revision_then_accepts():
    eng = StubEngine()
    bad = dict(FINAL_OK, evidence_notes=[{"source_id": "secondary-report_999", "detail": "made up"}])
    prov = FakeProvider([reply("", tool("list_candidates")), reply("", tool("submit_policy", policy={})),
                         reply("", tool("submit_final", **bad)), reply("", tool("submit_final", **FINAL_OK))])
    r = run_case("case_900", prov, eng)
    assert not r.degraded
    assert any(e.kind == "validate" and e.name == "submit_final_rejected" for e in r.trace)


def test_malformed_then_exhausted_falls_back():
    eng = StubEngine()
    prov = FakeProvider([reply("I think ad_1."), reply("Still thinking."), reply("Done."), reply("x")])
    r = run_case("case_900", prov, eng)
    assert r.degraded and r.stop_reason == "no_submission"
    assert r.plan.allocations[0].amount == Decimal("55")      # fallback uses engine plan, nothing invented
    assert "[degraded:" in r.plan.rationale


def test_provider_exception_isolated_to_case():
    eng = StubEngine()
    prov = FakeProvider([RuntimeError("API down")])
    r = run_case("case_900", prov, eng)
    assert r.degraded and r.stop_reason.startswith("error:RuntimeError")


def test_recommending_blocked_ad_rejected():
    eng = StubEngine()
    bad = dict(FINAL_OK, rationale="Fund ad_2 because it is cheapest.")
    prov = FakeProvider([reply("", tool("list_candidates")), reply("", tool("submit_policy", policy={})),
                         reply("", tool("submit_final", **bad)), reply("", tool("submit_final", **FINAL_OK))])
    r = run_case("case_900", prov, eng)
    assert any("did not fund" in str(e.result_summary) for e in r.trace if e.kind == "validate")


def test_tools_cannot_escape_case():
    eng = StubEngine()
    prov = FakeProvider([reply("", tool("get_funnel", delivery_id="delivery_999")),
                         reply("", tool("submit_policy", policy={})), reply("", tool("submit_final", **FINAL_OK))])
    r = run_case("case_900", prov, eng)
    errs = [e for e in r.trace if e.kind == "tool" and e.name == "get_funnel"]
    assert errs and errs[0].result_summary["ok"] is False


def test_missing_media_reported_unavailable():
    eng = StubEngine()
    prov = FakeProvider([reply("", tool("view_media", ad_id="ad_1")),
                         reply("", tool("submit_policy", policy={})), reply("", tool("submit_final", **FINAL_OK))])
    r = run_case("case_900", prov, eng)
    vm = [e for e in r.trace if e.name == "view_media"][0]
    assert vm.result_summary["ok"] is False and "media_unavailable" in vm.result_summary["error"]
