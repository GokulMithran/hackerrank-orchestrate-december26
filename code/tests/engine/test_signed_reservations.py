import csv
from copy import deepcopy

import pytest

import config
from agent.engine_api import Engine
from agent.fallback import fallback_plan
from agent.tools import ToolRegistry
from evaluation.checks import funding
from evaluation.data import Data
from output.writer import plan_to_row


@pytest.mark.parametrize(("case_id", "ad_id", "price", "outcomes", "net"), [
    ("case_282", "ad_34", 150, 25, 68.75),
    ("case_586", "ad_75", 139, 29, None),
])
def test_current_signed_quote_reaches_offline_output_and_independent_check(case_id, ad_id, price, outcomes, net):
    from agent.assemble import build_plan
    from evaluation.checks.contract import parse

    engine = Engine()
    context = engine.load(case_id)
    registry = ToolRegistry(engine, context)
    plan = fallback_plan(registry, "test")
    assert [(a.ad_id, a.amount) for a in plan.allocations] == [(ad_id, price)]
    alternatives = [row["reservation_projection"] for row in plan.decision_metrics if "reservation_projection" in row]
    assert len(alternatives) == 2
    chosen = next(row for row in plan.decision_metrics if row["ad_variant_id"] == ad_id
                  and "reservation_projection" in row)["reservation_projection"]
    assert chosen["qualifying_outcomes"] == outcomes
    assert chosen["net_value_usd"] == net
    assert chosen["source_id"] in registry.registry
    misleading = build_plan(registry, {"rationale": "Leave the full budget unallocated."})
    assert misleading.rationale.startswith(f"Book {ad_id}")
    assert f"projects {outcomes} qualifying outcomes" in misleading.rationale
    if net is not None:
        assert f"{chosen['contribution_per_outcome_usd']:.2f} USD contribution per outcome" in misleading.rationale
        assert f"{context.request.incentive_cost or 0:.2f} USD incentive" in misleading.rationale
    row, errors = parse(plan_to_row(plan))
    assert not errors
    with (config.DATA_DIR / "marketing_requests.csv").open(encoding="utf-8", newline="") as f:
        request = next(r for r in csv.DictReader(f) if r["case_id"] == case_id)
    data = Data(config.DATA_DIR)
    assert funding.check(data.case(request, row)) == []

    mutated = deepcopy(row)
    mutated["allocations_json"][0]["allocation_usd"] -= 1
    assert any("full price" in reason for reason in funding.check(data.case(request, mutated)))
    projection = next(m["reservation_projection"] for m in row["decision_metrics_json"] if
                      m.get("reservation_projection") and m["ad_variant_id"] == ad_id)
    projection["qualifying_outcomes"] += 1
    assert any("signed projection" in reason for reason in funding.check(data.case(request, row)))
