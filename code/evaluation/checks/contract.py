"""CSV and JSON contract checks, before evidence-dependent checks run."""
import csv
import json
from decimal import Decimal
from evaluation.data import number, objects

HEADER = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
          "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]
STATUSES = {"confirmed", "pending", "unavailable", "partial_window", "projected"}


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        return reader.fieldnames, list(reader)


def reject_constant(value):
    raise ValueError("non-finite JSON number: " + value)


def parse(raw):
    row = dict(raw)
    errors = []
    try:
        if set(row) != set(HEADER) or any(v is None for v in row.values()):
            raise ValueError("wrong number of CSV cells")
        number(row["unallocated_budget_usd"])
        for key in HEADER:
            if key.endswith("_json"):
                value = json.loads(row[key], parse_float=Decimal, parse_constant=reject_constant)
                if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
                    raise ValueError(key + " must be an array of objects")
                row[key] = value
        for obj in objects(row):
            for key, value in obj.items():
                if isinstance(value, (float, Decimal)):
                    number(value)
                if key == "source_id" and (not isinstance(value, str) or not value):
                    raise ValueError("source_id must be a non-empty string")
                if key == "status" and (not isinstance(value, str) or value not in STATUSES | {"analyzed", "proposed"}):
                    raise ValueError("invalid status enum")
        for key in ("allocations_json", "decision_metrics_json"):
            for item in row[key]:
                if not isinstance(item.get("ad_variant_id"), str) or not isinstance(item.get("scope"), dict):
                    raise ValueError(key + " requires ad_variant_id and scope")
                if not isinstance(item["scope"].get("scope_id"), str):
                    raise ValueError("scope requires scope_id")
                if key == "allocations_json":
                    require_number(item.get("allocation_usd"))
                else:
                    for field in ("primary", "secondary"):
                        metric = item.get(field)
                        if not isinstance(metric, dict) or metric.get("status") not in STATUSES:
                            raise ValueError("invalid " + field + " metric/status")
                        if not all(k in metric for k in ("name", "unit", "value")):
                            raise ValueError("metric requires name, unit and value")
                        if metric["value"] is not None:
                            require_number(metric["value"])
                    secondary = item["secondary"]
                    require_number(secondary.get("limit"))
                    if secondary.get("operator") not in {"<=", ">="}:
                        raise ValueError("invalid secondary operator")
                    if "meets_limit" not in secondary or (secondary["meets_limit"] is not None and
                                                          type(secondary["meets_limit"]) is not bool):
                        raise ValueError("meets_limit must be boolean or null")
        for comparison in row["comparisons_json"]:
            if comparison.get("status") not in {"analyzed", "proposed"}:
                raise ValueError("invalid comparison status")
            for field in ("arms", "varied", "held_fixed"):
                if not isinstance(comparison.get(field), list) or any(not isinstance(x, str) for x in comparison[field]):
                    raise ValueError("comparison " + field + " must be a list of strings")
            for field in ("estimated_cost_usd", "available_for_test_usd"):
                if field in comparison and comparison[field] is not None:
                    require_number(comparison[field])
            if "fits_budget" in comparison and type(comparison["fits_budget"]) is not bool:
                raise ValueError("fits_budget must be boolean")
    except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
        errors.append(str(exc))
    return row, errors


def require_number(value):
    if not isinstance(value, (int, float, Decimal)) or isinstance(value, bool):
        raise ValueError("JSON numeric field must be a number")
    return number(value)
