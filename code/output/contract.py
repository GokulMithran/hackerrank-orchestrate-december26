"""Structural and budget validation; budgets come from the request CSVs.

The frozen Plan and official CSV deliberately contain no budget column. An
unknown case therefore fails closed, instead of silently skipping conservation.
"""
import csv
import json
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

import config

STATUSES = {"confirmed", "pending", "unavailable", "partial_window", "projected"}


def _budgets():
    result = {}
    for name in ("marketing_requests.csv", "sample_marketing_requests.csv"):
        path = config.DATA_DIR / name
        if path.exists():
            with path.open(encoding="utf-8-sig", newline="") as handle:
                for row in csv.DictReader(handle):
                    result.setdefault(row["case_id"], Decimal(row["budget_usd"]))
    return result


def _reject_constant(value):
    raise ValueError("Non-finite JSON number: " + value)


def _number(value):
    return not isinstance(value, bool) and isinstance(value, (int, float, Decimal)) and Decimal(str(value)).is_finite()


def _validate(row, budgets):
    errors = []
    if set(row) != set(config.OUTPUT_HEADER):
        errors.append("Row keys do not match output header")
    for key in config.OUTPUT_HEADER:
        if not isinstance(row.get(key), str):
            errors.append(key + ": expected string cell")
    if not isinstance(row.get("case_id"), str) or not row.get("case_id"):
        errors.append("case_id: required nonempty string")
    arrays = {}
    for key in config.OUTPUT_HEADER:
        if not key.endswith("_json"):
            continue
        try:
            value = json.loads(row.get(key, ""), parse_float=Decimal, parse_constant=_reject_constant)
            if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
                raise ValueError("expected an array of objects")
            arrays[key] = value
        except (ValueError, TypeError) as exc:
            errors.append(key + ": " + str(exc))

    def required(obj, keys, label):
        if not isinstance(obj, dict):
            errors.append(label + ": expected object")
            return False
        missing = set(keys) - obj.keys()
        if missing:
            errors.append(label + ": missing " + ", ".join(sorted(missing)))
        return not missing

    def text(obj, key, label, nullable=False):
        value = obj.get(key)
        if not (nullable and value is None) and (not isinstance(value, str) or not value):
            errors.append(label + "." + key + ": expected nonempty string")

    def placement(obj, label):
        text(obj, "ad_variant_id", label)
        scope = obj.get("scope")
        if required(scope, ("scope_id",), label + ".scope"):
            text(scope, "scope_id", label + ".scope")

    def metric(obj, label, secondary=False):
        keys = ["name", "value", "unit", "status"]
        if secondary:
            keys += ["operator", "limit", "meets_limit"]
        if not required(obj, keys, label):
            return
        text(obj, "name", label)
        text(obj, "unit", label)
        if not isinstance(obj["status"], str) or obj["status"] not in STATUSES:
            errors.append(label + ": invalid metric status")
        if obj["value"] is not None and not _number(obj["value"]):
            errors.append(label + ": value must be finite numeric or null")
        if obj["status"] in ("pending", "unavailable") and obj["value"] is not None:
            errors.append(label + ": pending/unavailable value must be null")
        if obj["status"] in ("confirmed", "projected") and obj["value"] is None:
            errors.append(label + ": confirmed/projected value must be numeric")
        if secondary:
            if obj["operator"] not in ("<=", ">=") or not _number(obj["limit"]):
                errors.append(label + ": invalid operator or limit")
            if obj["meets_limit"] is not None and type(obj["meets_limit"]) is not bool:
                errors.append(label + ": meets_limit must be true, false or null")
            if obj["status"] in ("pending", "unavailable", "partial_window") and obj["meets_limit"] is not None:
                errors.append(label + ": unsettled meets_limit must be null")

    total = Decimal(0)
    pairs = set()
    for i, obj in enumerate(arrays.get("allocations_json", [])):
        label = "allocations_json[" + str(i) + "]"
        if not required(obj, ("ad_variant_id", "scope", "allocation_usd"), label):
            continue
        placement(obj, label)
        amount = obj["allocation_usd"]
        if not _number(amount) or amount <= 0:
            errors.append(label + ": allocation must be positive and finite")
        else:
            total += Decimal(str(amount))
        if isinstance(obj["ad_variant_id"], str) and isinstance(obj["scope"], dict):
            sid = obj["scope"].get("scope_id")
            if isinstance(sid, str):
                pair = (obj["ad_variant_id"], sid)
                if pair in pairs:
                    errors.append(label + ": duplicate placement")
                pairs.add(pair)
    for i, obj in enumerate(arrays.get("decision_metrics_json", [])):
        label = "decision_metrics_json[" + str(i) + "]"
        if required(obj, ("ad_variant_id", "scope", "primary", "secondary"), label):
            placement(obj, label)
            metric(obj["primary"], label + ".primary")
            metric(obj["secondary"], label + ".secondary", True)
    for obj in arrays.get("creative_recommendations_json", []):
        label = "creative_recommendations_json"
        if required(obj, ("ad_variant_id", "element", "proposed_change"), label):
            text(obj, "ad_variant_id", label, nullable=True)
            text(obj, "element", label)
            text(obj, "proposed_change", label)
    for obj in arrays.get("comparisons_json", []):
        label = "comparisons_json"
        if not required(obj, ("status", "comparison_id", "arms", "varied", "held_fixed"), label):
            continue
        for key in ("arms", "varied", "held_fixed"):
            if not isinstance(obj[key], list) or any(not isinstance(v, str) for v in obj[key]):
                errors.append(label + "." + key + ": expected list of strings")
        if obj["status"] == "analyzed":
            text(obj, "comparison_id", label)
            text(obj, "finding", label)
        elif obj["status"] == "proposed":
            if obj["comparison_id"] is not None:
                errors.append(label + ": proposed comparison_id must be null")
            text(obj, "decision_rule", label)
        else:
            errors.append(label + ": invalid comparison status")
        for key in ("fits_budget", "fits_deadline"):
            if key in obj and obj[key] is not None and type(obj[key]) is not bool:
                errors.append(label + "." + key + ": expected boolean or null")
        for key in ("estimated_cost_usd", "available_for_test_usd"):
            if key in obj and obj[key] is not None and not _number(obj[key]):
                errors.append(label + "." + key + ": expected finite numeric or null")
    for obj in arrays.get("evidence_refs_json", []):
        if required(obj, ("source_id", "detail"), "evidence_refs_json"):
            text(obj, "source_id", "evidence_refs_json")
            text(obj, "detail", "evidence_refs_json")
    try:
        unallocated = Decimal(row.get("unallocated_budget_usd", ""))
        if not unallocated.is_finite() or unallocated < 0:
            raise ValueError("must be finite and nonnegative")
        budget = budgets.get(row.get("case_id"))
        if budget is None:
            errors.append("case_id: unknown request; cannot validate budget")
        elif total + unallocated != budget:
            errors.append("allocations plus unallocated do not equal request budget")
    except (InvalidOperation, ValueError, TypeError):
        errors.append("unallocated_budget_usd: must be finite and nonnegative")
    return errors


def validate_row(row: dict) -> list[str]:
    return _validate(row, _budgets())


def validate_file(path: Path, expected_ids: list[str]) -> list[str]:
    errors = []
    budgets = _budgets()
    try:
        with Path(path).open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            if reader.fieldnames != config.OUTPUT_HEADER:
                errors.append("CSV header does not exactly match OUTPUT_HEADER")
            ids = []
            for line, row in enumerate(reader, 2):
                ids.append(row.get("case_id"))
                errors.extend("row " + str(line) + ": " + e for e in _validate(row, budgets))
            if len(expected_ids) != len(set(expected_ids)):
                errors.append("expected_ids contains duplicates")
            if Counter(ids) != Counter(expected_ids) or len(ids) != len(set(ids)):
                errors.append("Case ID coverage/uniqueness does not match expected_ids")
    except (OSError, UnicodeError, csv.Error) as exc:
        errors.append("Cannot read CSV: " + str(exc))
    return errors
