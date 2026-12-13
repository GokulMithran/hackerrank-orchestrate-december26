import csv
import json
from dataclasses import replace
from decimal import Decimal

import pytest
import config
from contracts.models import Allocation, Plan
from output.contract import validate_row, validate_file
from output.writer import plan_to_row, write_csv


@pytest.fixture
def plan(tmp_path, monkeypatch):
    (tmp_path / "marketing_requests.csv").write_text("case_id,budget_usd\nrequest,100\nother,100\n", encoding="utf-8")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    return Plan("request", (Allocation("ad", "scope", Decimal("60")),), Decimal("40"),
                [{"ad_variant_id": "ad", "scope": {"scope_id": "scope"},
                  "primary": {"name": "cost_per_outcome", "value": Decimal("1.235"), "unit": "USD", "status": "confirmed"},
                  "secondary": {"name": "guard", "value": Decimal("8"), "unit": "percent", "status": "confirmed",
                                "operator": "<=", "limit": Decimal("10"), "meets_limit": True}}],
                [{"ad_variant_id": None, "element": "opening", "proposed_change": "A new idea"}],
                [{"status": "proposed", "comparison_id": None, "arms": ["a", "b"], "varied": ["opening"],
                  "held_fixed": ["audience"], "decision_rule": "Improve settled outcomes within the limit"}],
                [{"source_id": "source", "detail": "A measured result"}], 'A comma, a "quote"\nand unicode – café.')


def test_writer_roundtrip_escaping(plan, tmp_path):
    path = tmp_path / "output.csv"
    write_csv([plan], path)
    raw = path.read_bytes()
    assert b"\r" not in raw
    assert "café".encode() in raw
    assert raw.split(b"\n", 1)[0].decode() == ",".join(config.OUTPUT_HEADER)
    with path.open(encoding="utf-8", newline="") as handle:
        row = next(csv.DictReader(handle))
    assert row["rationale"] == plan.rationale
    assert json.loads(row["decision_metrics_json"])[0]["primary"]["value"] == 1.24
    assert row["unallocated_budget_usd"] == "40"
    assert '\n' not in row["decision_metrics_json"]
    assert ': ' not in row["decision_metrics_json"]
    assert validate_row(row) == []
    assert validate_file(path, [plan.case_id]) == []


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_contract_rejects_nan(plan, literal):
    row = plan_to_row(plan)
    row["evidence_refs_json"] = '[{"source_id":"source","detail":"claim","extra":' + literal + '}]'
    assert any("Non-finite" in e for e in validate_row(row))
    row = plan_to_row(plan)
    row["unallocated_budget_usd"] = literal
    assert validate_row(row)


@pytest.mark.parametrize("cell", ['{}', 'null', '"text"', '[1]', '[null]', '[[]]'])
def test_contract_rejects_non_array(plan, cell):
    row = plan_to_row(plan)
    row["allocations_json"] = cell
    assert any("array of objects" in e for e in validate_row(row))


@pytest.mark.parametrize("value", [float("nan"), float("inf"), Decimal("NaN"), Decimal("Infinity")])
def test_writer_rejects_nonfinite(plan, value):
    with pytest.raises(ValueError):
        plan_to_row(replace(plan, evidence_refs=[{"source_id": "s", "detail": "d", "extra": value}]))


def test_decimal_fraction_rounding(plan):
    row = plan_to_row(replace(plan, allocations=(Allocation("ad", "scope", Decimal("60.125")),),
                              unallocated=Decimal("39.875")))
    assert json.loads(row["allocations_json"])[0]["allocation_usd"] == 60.12
    assert row["unallocated_budget_usd"] == "39.88"
    assert validate_row(row) == []


@pytest.mark.parametrize("amount,valid", [("40.00", True), ("40.01", False), ("40.02", False), ("-1", False)])
def test_exact_budget_conservation(plan, amount, valid):
    row = plan_to_row(plan)
    row["unallocated_budget_usd"] = amount
    assert (validate_row(row) == []) is valid


def test_required_fields_metric_status_and_boolean(plan):
    row = plan_to_row(plan)
    metrics = json.loads(row["decision_metrics_json"])
    del metrics[0]["primary"]["name"]
    metrics[0]["secondary"]["status"] = "invented"
    metrics[0]["secondary"]["meets_limit"] = 1
    row["decision_metrics_json"] = json.dumps(metrics)
    errors = validate_row(row)
    assert any("missing name" in e for e in errors)
    assert any("invalid metric status" in e for e in errors)
    assert any("meets_limit" in e for e in errors)


@pytest.mark.parametrize("status", ["confirmed", "pending", "unavailable", "partial_window", "projected"])
def test_all_metric_statuses(plan, status):
    row = plan_to_row(plan)
    metrics = json.loads(row["decision_metrics_json"])
    metric = metrics[0]["secondary"]
    metric["status"] = status
    if status in ("pending", "unavailable"):
        metric["value"] = None
    if status in ("pending", "unavailable", "partial_window"):
        metric["meets_limit"] = None
    row["decision_metrics_json"] = json.dumps(metrics)
    assert validate_row(row) == []


def test_missing_required_keys_in_every_array(plan):
    for key in config.OUTPUT_HEADER:
        if key.endswith("_json"):
            row = plan_to_row(plan)
            row[key] = "[{}]"
            assert any("missing" in e for e in validate_row(row))


def test_file_header_coverage_duplicates_and_order(plan, tmp_path):
    path = tmp_path / "output.csv"
    other = replace(plan, case_id="other")
    write_csv([other, plan], path)
    assert validate_file(path, ["request", "other"]) == []
    assert validate_file(path, ["request"])
    write_csv([plan, plan], path)
    assert any("coverage/uniqueness" in e for e in validate_file(path, ["request", "other"]))
    raw = path.read_text(encoding="utf-8")
    path.write_text(raw.replace("case_id,", "wrong,", 1), encoding="utf-8")
    assert any("header" in e for e in validate_file(path, ["request"]))


def test_unknown_request_cannot_skip_budget_check(plan):
    errors = validate_row(plan_to_row(replace(plan, case_id="unknown")))
    assert any("cannot validate budget" in e for e in errors)


def test_duplicate_placement_and_negative_allocation_rejected(plan):
    duplicate = replace(plan, allocations=(Allocation("ad", "scope", Decimal(30)),) * 2)
    assert any("duplicate placement" in e for e in validate_row(plan_to_row(duplicate)))
    negative = replace(plan, allocations=(Allocation("ad", "scope", Decimal(-1)),), unallocated=Decimal(101))
    assert any("positive" in e for e in validate_row(plan_to_row(negative)))


def test_completed_comparison_requires_finding_and_record_id(plan):
    row = plan_to_row(plan)
    row["comparisons_json"] = json.dumps([{"status": "analyzed", "comparison_id": None,
                                         "arms": ["a", "b"], "varied": [], "held_fixed": []}])
    errors = validate_row(row)
    assert any("comparison_id" in e for e in errors)
    assert any("finding" in e for e in errors)
