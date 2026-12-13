"""CSV serialization in the official public output shape."""
import csv
import json
from decimal import Decimal
from pathlib import Path

import config
from contracts.models import Plan


def _decimal(value):
    if not value.is_finite():
        raise ValueError("Non-finite Decimal is not valid output")
    return int(value) if value == value.to_integral_value() else float(value.quantize(Decimal("0.01")))


def _default(value):
    if isinstance(value, Decimal):
        return _decimal(value)
    raise TypeError("Unsupported JSON type: " + type(value).__name__)


def plan_to_row(plan: Plan) -> dict[str, str]:
    cells = {
        "allocations_json": [{"ad_variant_id": a.ad_id, "scope": {"scope_id": a.scope_id},
                              "allocation_usd": a.amount} for a in plan.allocations],
        "decision_metrics_json": plan.decision_metrics,
        "creative_recommendations_json": plan.creative_recommendations,
        "comparisons_json": plan.comparisons,
        "evidence_refs_json": plan.evidence_refs,
    }
    result = {"case_id": plan.case_id,
              "unallocated_budget_usd": str(_decimal(plan.unallocated)), "rationale": plan.rationale}
    result.update({key: json.dumps(value, separators=(",", ":"), ensure_ascii=False,
                                   allow_nan=False, default=_default) for key, value in cells.items()})
    return {key: result[key] for key in config.OUTPUT_HEADER}


def write_csv(plans: list[Plan], path: Path) -> None:
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=config.OUTPUT_HEADER, lineterminator="\n")
        writer.writeheader()
        for plan in plans:
            writer.writerow(plan_to_row(plan))
