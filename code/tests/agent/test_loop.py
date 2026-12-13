import json
from dataclasses import replace
from decimal import Decimal

import pytest

from agent.fallback import fallback_plan
from agent.loop import run_case
from agent.tools import ToolRegistry
from contracts.models import ToolResult
from providers.fake import FakeProvider, reply, tool
from tests.agent.stub_engine import StubEngine

FINAL_OK = dict(rationale="Fund ad_1 in Seattle; ad_2 fails the uninstall limit.", comparisons=[],
                creative_recommendations=[], evidence_notes=[{"source_id": "outcome-report_ad_1", "detail": "10 orders"}])
OPENING_PROPOSAL = {"status": "proposed", "comparison_id": None, "arms": ["current", "new opening"],
                    "varied": ["opening shot"], "held_fixed": ["audience and CTA"],
                    "decision_rule": "Prefer lower cost per fulfilled order when uninstall rate passes its limit."}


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
    final = dict(FINAL_OK, comparisons=[OPENING_PROPOSAL], creative_recommendations=[{"ad_variant_id": "ad_1", "element": "video opening",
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
    prov = FakeProvider([reply("I think ad_1."), reply("Still thinking."), reply("Done."), reply("x"), reply("y"), reply("z"), reply("w")])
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


def test_cross_asset_timestamp_rejected():
    eng = StubEngine()
    bad = dict(FINAL_OK, creative_recommendations=[
        {"ad_variant_id": "ad_2", "element": "opening", "proposed_change": "Show the product here.",
         "reference": "00:03–00:04", "source_id": "video-segment_5"}])
    prov = FakeProvider([reply("", tool("list_candidates")),
                         reply("", tool("get_video_segments", delivery_id="delivery_ad_1_scope_1")),
                         reply("", tool("submit_policy", policy={})), reply("", tool("submit_final", **bad)),
                         reply("", tool("submit_final", **FINAL_OK))])
    result = run_case("case_900", prov, eng)
    assert not result.degraded and not result.plan.creative_recommendations
    assert any("retrieve a matching segment or view frames for ad_2" in str(e.result_summary)
               for e in result.trace if e.kind == "validate")


def test_repeated_tools_have_a_model_turn_limit():
    prov = FakeProvider([reply("", tool("unknown_tool")) for _ in range(20)])
    result = run_case("case_900", prov, StubEngine(), max_tool_calls=1, max_revisions=1)
    assert result.degraded and result.stop_reason == "model_turn_budget"
    assert result.llm_calls == 5


def test_fallback_withholds_unverified_fixed_reservation():
    result = run_case("case_900", FakeProvider([RuntimeError()]),
                      StubEngine("Which fixed reservation should we book? No partial blocks."))
    assert not result.plan.allocations and result.plan.unallocated == Decimal("100")


def test_real_engine_path_replans_when_candidate_is_pending():
    from agent.engine_api import Engine
    from output.contract import validate_row
    from output.writer import plan_to_row
    eng = Engine()

    def next_action(messages):
        raw = messages[-1]["content"][0]["content"][0]["text"]
        rows = json.loads(raw)["candidates"]
        pending = next(c for c in rows if c["secondary"]["status"] == "pending")
        return reply("", tool("get_funnel", delivery_id=pending["delivery_ids"][0]), tool("get_comparisons"))

    prov = FakeProvider([reply("", tool("list_candidates")), next_action, reply("", tool("submit_policy", policy={})),
                         reply("", tool("submit_final", rationale="The settled in-limit placements use the stated caps.",
                                        comparisons=[OPENING_PROPOSAL, {
                                            "status": "analyzed", "comparison_id": "ab-test_01",
                                            "arms": ["arm_01", "arm_02"], "varied": ["media"],
                                            "held_fixed": ["audience"], "finding": "The Boston text arm passes."}],
                                        creative_recommendations=[], evidence_notes=[]))])
    result = run_case("case_01", prov, eng)
    assert not result.degraded and result.tool_path == [
        "list_candidates", "get_funnel", "get_comparisons", "submit_policy", "submit_final"]
    assert sum(a.amount for a in result.plan.allocations) == Decimal("165")
    assert validate_row(plan_to_row(result.plan)) == []
    assert any(source.startswith("ab-test_") for source in result.retrieved_ids)
    assert not any(source.startswith("arm_") for source in result.retrieved_ids)


def test_final_validation_identifies_missing_arrays_and_overlong_rationale():
    from agent.assemble import validate_final
    from agent.tools import ToolRegistry
    eng = StubEngine()
    registry = ToolRegistry(eng, eng.load("case_900"))
    bad = {k: v for k, v in FINAL_OK.items() if k != "comparisons"}
    bad["rationale"] = "a" * 901
    errors = validate_final(bad, registry)
    assert any("missing comparisons" in msg for msg in errors)
    assert any("901 characters" in msg and "900" in msg for msg in errors)


def test_copy_quote_requires_retrieved_catalog_ad_id():
    from agent.assemble import validate_final
    from agent.tools import ToolRegistry
    eng = StubEngine()
    registry = ToolRegistry(eng, eng.load("case_900"))
    registry.t_list_candidates()
    registry.t_get_creative("ad_1")
    registry.t_submit_policy({})
    recommendation = {"ad_variant_id": "ad_1", "element": "copy",
                      "proposed_change": "Retain the opening line.",
                      "reference": "Copy line: 'Order ahead in the app.'", "source_id": "outcome-report_ad_1"}
    final = dict(FINAL_OK, creative_recommendations=[recommendation])
    assert any("retrieved ad ID" in msg for msg in validate_final(final, registry))
    recommendation["source_id"] = "ad_1"
    assert validate_final(final, registry) == []
    recommendation["reference"] = 'Copy line: "Order ahead…"'
    assert validate_final(final, registry) == []
    recommendation["reference"] = 'Copy line: "Order ahead…" (ad_1)'
    assert validate_final(final, registry) == []
    recommendation["reference"] = 'Copy line: "Order ahead…" (ad_2)'
    assert any("retrieved ad ID" in msg for msg in validate_final(final, registry))
    recommendation["reference"] = 'Copy line: "Order yesterday…"'
    assert any("retrieved ad ID" in msg for msg in validate_final(final, registry))


def test_catalog_quote_can_omit_decorative_glyphs_but_not_invent_words():
    from agent.assemble import _contains_catalog_words
    assert _contains_catalog_words("Also enjoy Free Delivery", "Also enjoy 🚚 Free Delivery")
    assert not _contains_catalog_words("Also enjoy express Free Delivery", "Also enjoy 🚚 Free Delivery")
    assert not _contains_catalog_words("Also enjoy 🚀 Free Delivery", "Also enjoy 🚚 Free Delivery")


def test_requested_proposal_and_stated_price_are_preserved():
    from agent.assemble import build_plan, validate_final
    from agent.tools import ToolRegistry
    eng = StubEngine("Sketch a two-arm copy test against the $25-per-arm minimum after rollout.")
    registry = ToolRegistry(eng, eng.load("case_900"))
    registry.t_list_candidates()
    result = registry.t_submit_policy({})
    assert result.ok and result.data["test_feasibility"]["fits_budget"] is False
    assert any("proposed comparison" in msg for msg in validate_final(FINAL_OK, registry))
    proposed = dict(FINAL_OK, comparisons=[OPENING_PROPOSAL])
    assert validate_final(proposed, registry) == []
    comparison = build_plan(registry, proposed).comparisons[0]
    assert comparison["estimated_cost_usd"] == 50
    assert comparison["available_for_test_usd"] == 45
    assert comparison["fits_budget"] is False


def test_requested_still_comparison_requires_both_asset_views():
    from agent.assemble import validate_final
    from agent.engine_api import Engine
    from agent.tools import ToolRegistry
    eng = Engine()
    reg = ToolRegistry(eng, eng.load("case_32"))
    reg.t_get_comparisons()
    reg.t_submit_policy({})
    comp = next(iter(reg.comparisons_seen.values()))
    completed = {"status": "analyzed", "comparison_id": comp.comparison_id,
                 "arms": [arm.arm_id for arm in comp.arms], "varied": ["image"],
                 "held_fixed": ["audience"], "finding": "The observed comparison changed flavor and composition."}
    final = dict(rationale="Use the lower-cost eligible arm.", comparisons=[completed, OPENING_PROPOSAL],
                 creative_recommendations=[], evidence_notes=[])
    assert any("comparison stills" in message for message in validate_final(final, reg))
    for ad_id in sorted({ad_id for arm in comp.arms for ad_id in arm.ad_ids}):
        assert reg.t_view_media(ad_id).ok
    assert validate_final(final, reg) == []


def test_requested_completed_comparison_and_pending_counts_remain_distinct():
    from agent.assemble import validate_final
    from agent.engine_api import Engine
    from agent.tools import ToolRegistry
    engine = Engine()
    registry = ToolRegistry(engine, engine.load("case_01"))
    registry.t_submit_policy({})
    final = dict(rationale="The Seattle text result is pending (0 of 28 measured).",
                 comparisons=[OPENING_PROPOSAL], creative_recommendations=[], evidence_notes=[])
    assert any("call get_comparisons" in msg for msg in validate_final(final, registry))
    registry.t_get_comparisons()
    errors = validate_final(final, registry)
    assert any("analyzed comparison" in msg for msg in errors)
    assert any("numerator is unknown" in msg for msg in errors)


def test_arm_label_rejection_is_prescriptive_and_revision_budget_allows_recovery():
    from agent import assemble
    import inspect, config
    src = inspect.getsource(assemble.validate_final)
    assert "bare arm ids" in src and "json.dumps(sorted(arm_ids))" in src
    assert config.MAX_REVISIONS >= 4


def test_mid_sentence_recommendation_of_unfunded_ad_is_rejected_but_negation_is_fine():
    eng = StubEngine()
    bad = dict(FINAL_OK, rationale="The engine allocated ad_1, but I would fund ad_2 because it is cheapest.")
    prov = FakeProvider([reply("", tool("list_candidates")), reply("", tool("submit_policy", policy={})),
                         reply("", tool("submit_final", **bad)), reply("", tool("submit_final", **FINAL_OK))])
    r = run_case("case_900", prov, eng)
    assert any("did not fund" in str(e.result_summary) for e in r.trace if e.kind == "validate")
    ok = dict(FINAL_OK, rationale="Do not fund ad_2 because it is blocked; the plan funds ad_1.")
    prov = FakeProvider([reply("", tool("list_candidates")), reply("", tool("submit_policy", policy={})),
                         reply("", tool("submit_final", **ok))])
    assert not run_case("case_900", prov, StubEngine()).degraded


@pytest.mark.parametrize("outcomes", [None, 0, 2])
def test_follow_up_requires_a_settled_zero_count(outcomes):
    class CohortEngine(StubEngine):
        def candidates(self, ctx):
            first, target = super().candidates(ctx)
            return [first, replace(target, outcomes=outcomes,
                                   primary=replace(target.primary, value=None, status="unavailable"))]

    engine = CohortEngine("Recommend a follow-up creative test for ad_2 only if the current cohort has a settled count of zero.")
    registry = ToolRegistry(engine, engine.load("case_900"))
    assert registry.t_list_candidates().data["conditional_follow_up"]["settled_zero"] is (outcomes == 0)
    assert registry.t_submit_policy({}).ok
    proposal = dict(FINAL_OK, comparisons=[OPENING_PROPOSAL])
    if outcomes == 0:
        assert "include the requested follow-up" in registry.t_submit_final(**FINAL_OK).error
        contradictory = dict(proposal, rationale="The engine funds ad_1. ad_2 has no cost per outcome and is not a settled zero.")
        assert "cost per outcome is undefined" in registry.t_submit_final(**contradictory).error
        assert registry.t_submit_final(**proposal).ok
    else:
        assert "omit the proposed test" in registry.t_submit_final(**proposal).error
        assert registry.t_submit_final(**FINAL_OK).ok


def test_current_handoff_requires_the_funded_delivery_window_and_current_limit():
    engine = StubEngine("Check the portion that ran and the current placement handoff before buying the edit.")
    context = engine.load("case_900")
    registry = ToolRegistry(engine, context)
    registry.t_list_candidates()
    assert "retrieve the current approval" in registry.t_submit_policy({}).error
    registry.t_get_limits()
    assert "view the actual approved asset" in registry.t_submit_policy({}).error
    registry.t_get_video_segments(context.deliveries[0].delivery_id)
    registry.viewed["ad_1"] = {2000}
    assert "inside its served window" in registry.t_submit_policy({}).error
    registry.viewed["ad_1"] = {3500}
    assert registry.t_submit_policy({}).ok
    assert "cite the current placement approval" in registry.t_submit_final(**FINAL_OK).error
    final = dict(FINAL_OK, evidence_notes=[{"source_id": "ad-limit_1", "detail": "The viewed cut clears the active cap."}])
    assert registry.t_submit_final(**final).ok
    fallback = fallback_plan(registry, "validation_failed")
    assert not fallback.allocations and fallback.unallocated == context.request.budget


def test_active_placement_has_two_bounded_media_calls_after_general_budget(monkeypatch):
    engine = StubEngine("Which edit can go live under the current handoff?")
    monkeypatch.setattr(ToolRegistry, "t_view_media", lambda self, ad_id, timestamps_ms=None: ToolResult(True, {}))
    provider = FakeProvider([
        reply("", tool("list_candidates"), tool("get_creative", ad_id="ad_1")),
        reply("", tool("view_media", ad_id="ad_1"), tool("view_media", ad_id="ad_2"),
              tool("view_media", ad_id="ad_1")),
    ])
    result = run_case("case_900", provider, engine, max_tool_calls=1)
    media = [event.result_summary for event in result.trace if event.name == "view_media"]
    assert [entry["ok"] for entry in media[:2]] == [True, True]
    assert media[2] == "refused: tool budget exhausted"
    assert any(event.result_summary == "refused: tool budget exhausted" for event in result.trace
               if event.name == "get_creative")


def test_booking_expansion_uses_rollout_instead_of_historical_spend():
    engine = StubEngine("Which booking could still expand if more money were available?")
    engine.limits = lambda ctx: []
    wrong = dict(FINAL_OK, rationale="Fund ad_1. The current booking can expand by $27.")
    provider = FakeProvider([reply("", tool("list_candidates")), reply("", tool("submit_policy", policy={})),
                             reply("", tool("submit_final", **wrong)), reply("", tool("submit_final", **FINAL_OK))])
    result = run_case("case_900", provider, engine)
    assert not result.degraded
    assert any("omit expansion or headroom claims" in str(event.result_summary) for event in result.trace)
    assert "ad_1 in scope_1: 5.00 USD" in result.plan.rationale


def test_malformed_video_timecode_is_rejected_and_retry_identifies_support():
    engine = StubEngine()
    context = engine.load("case_900")
    registry = ToolRegistry(engine, context)
    registry.t_list_candidates()
    registry.t_get_video_segments(context.deliveries[0].delivery_id)
    registry.viewed["ad_1"] = {3500}
    registry.media_durations["ad_1"] = 5000
    assert registry.t_submit_policy({}).ok
    item = {"ad_variant_id": "ad_1", "element": "opening shot", "proposed_change": "Keep the opening",
            "source_id": "video-segment_5", "reference": "03:800"}
    final = dict(FINAL_OK, creative_recommendations=[item])
    assert "invalid video timestamp" in registry.t_submit_final(**final).error
    item["reference"] = "00:02.000–00:03.800"
    error = registry.t_submit_final(**final).error
    assert "video-segment_5 covers 00:03.000–00:04.000" in error
    assert "cite ad_1 for viewed frames such as 00:03.500" in error
    item["reference"] = "00:03.800"
    assert registry.t_submit_final(**final).ok


def test_explicit_actual_copy_request_requires_grounded_selected_ad_quote():
    engine = StubEngine("Pull the actual copy and cost per outcome for the booking.")
    registry = ToolRegistry(engine, engine.load("case_900"))
    registry.t_list_candidates()
    assert registry.t_submit_policy({}).ok
    assert "include a sourced copy line" in registry.t_submit_final(**FINAL_OK).error
    registry.t_get_creative("ad_1")
    item = {"ad_variant_id": "ad_1", "element": "copy", "proposed_change": "Keep the app ordering instruction",
            "source_id": "ad_1", "reference": "Copy line: Order ahead in the app."}
    assert registry.t_submit_final(**dict(FINAL_OK, creative_recommendations=[item])).ok
