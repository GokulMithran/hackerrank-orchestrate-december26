"""Evaluate arbitrary output CSVs independently of the production solution."""
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import csv
import json

from evaluation.data import Data, source_ids
from evaluation.checks import (contract, budget, eligibility, caps, temporal, snapshot,
                               metrics, funding, citations, comparisons, timestamps, coherence)

CHECKS = [budget, eligibility, caps, temporal, snapshot, metrics, funding,
          citations, comparisons, timestamps, coherence]


@dataclass(frozen=True)
class Verdict:
    case_id: str
    verdict: str
    critical_failures: list[str]
    semantic_notes: list[str]
    steps: list[str]
    semantic_verdict: str = "unreviewed"


def run(output_csv: Path, requests_csv: Path, data_dir: Path, trace_dir: Path | None = None,
        semantic_reviews: dict | None = None) -> list[Verdict]:
    _, requests = contract.read_csv(requests_csv)
    ids = [r["case_id"] for r in requests]
    if len(ids) != len(set(ids)):
        raise ValueError("request case IDs must be unique")
    with open(Path(data_dir) / "sample_output.csv", encoding="utf-8-sig", newline="") as handle:
        expected_header = next(csv.reader(handle, strict=True))
    global_errors = []
    try:
        header, rows = contract.read_csv(output_csv)
        if header != expected_header:
            global_errors.append("header differs from dataset/sample_output.csv")
    except (csv.Error, UnicodeError, OSError) as exc:
        rows = []
        global_errors.append(f"CSV cannot be parsed: {exc}")
    counts = Counter(r.get("case_id") for r in rows)
    by_id = {r.get("case_id"): r for r in rows}
    extras = set(counts) - set(ids)
    if extras:
        global_errors.append("unexpected case IDs: " + ", ".join(sorted(str(x) for x in extras)))
    data = Data(data_dir)
    verdicts = []
    for request in requests:
        case_id = request["case_id"]
        errors = list(global_errors)
        steps, notes = ["C1"], []
        if counts[case_id] != 1:
            errors.append(f"expected exactly one row, found {counts[case_id]}")
        raw = by_id.get(case_id)
        row = None
        if raw is not None:
            row, parse_errors = contract.parse(raw)
            errors.extend(parse_errors)
        failures = ["C1: " + e for e in errors]
        if not failures:
            case = data.case(request, row)
            for index, module in enumerate(CHECKS, 2):
                code = f"C{index}"
                steps.append(code)
                try:
                    failures.extend(code + ": " + e for e in module.check(case))
                except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
                    failures.append(f"{code}: invalid value prevents check: {exc}")
            notes.extend(coherence.notes(case))
        else:
            notes.append("C2–C12 skipped: output contract failed")
        degraded = False
        if trace_dir is not None:
            trace_path = Path(trace_dir) / (case_id + ".json")
            if trace_path.is_file():
                try:
                    trace = json.loads(trace_path.read_text(encoding="utf-8"))
                    if not isinstance(trace, dict) or trace.get("case_id") != case_id:
                        raise ValueError("trace case_id mismatch")
                    degraded = trace.get("degraded") is True
                    if degraded:
                        notes.append("Trace degraded: " + str(trace.get("stop_reason", "unspecified")))
                    retrieved = trace.get("retrieved_ids", [])
                    if not isinstance(retrieved, list) or any(not isinstance(x, str) for x in retrieved):
                        raise ValueError("retrieved_ids must be a list of strings")
                    if row is not None and not errors:
                        failures.extend("C12: " + e for e in coherence.check_placement_trace(case, trace))
                        missing = source_ids(row) - set(retrieved) - {case_id}
                        if missing:
                            notes.append("Trace does not record retrieval of: " + ", ".join(sorted(missing)))
                        trace_case = case
                        original_row = trace_case.row
                        trace_case.row = {"retrieved": [{"source_id": x} for x in retrieved]}
                        try:
                            notes.extend("Trace: " + e for e in citations.check(trace_case))
                        finally:
                            trace_case.row = original_row
                except (ValueError, OSError, TypeError) as exc:
                    notes.append(f"Trace notes skipped: {exc}")
            else:
                notes.append("Trace absent; trace-based notes skipped")
        review = (semantic_reviews or {}).get(case_id, {})
        semantic = _review_status(review, notes)
        verdicts.append(Verdict(case_id, "fail" if failures else "degraded" if degraded else "pass",
                                failures, notes, steps, semantic))
    return verdicts


def _review_status(review, notes):
    if not review:
        return "unreviewed"
    checks = ("request_intent", "evidence_support", "allocation_explanation",
              "comparison_and_experiment", "creative_and_media")
    verdicts = [review.get(key) for key in checks]
    if not review.get("detail") or any(v not in {"pass", "fail", "uncertain", "not_applicable"} for v in verdicts):
        raise ValueError("semantic review needs all rubric items and an evidence-based rationale")
    if any(review[k] == "not_applicable" for k in checks[:3]):
        raise ValueError("request intent, evidence and decision explanation must be reviewed")
    notes.append("Semantic review: " + review["detail"])
    return "fail" if "fail" in verdicts else "uncertain" if "uncertain" in verdicts else "pass"
