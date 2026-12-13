"""Test-only CSV and SQLite fixtures; never alter the kickoff dataset."""
import csv
import json
from pathlib import Path
import sqlite3

from evaluation.checks.contract import HEADER
from evaluation.data import TABLES

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "dataset"


def read_rows(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, strict=True))


def sample_rows():
    rows = read_rows(DATA / "sample_output.csv")
    for row in rows:
        for key in HEADER:
            if key.endswith("_json"):
                row[key] = json.loads(row[key])
    return rows


def write_rows(path, rows, header=HEADER):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                             for k, v in row.items()})
    return path


def one_case(directory, row, request):
    return (write_rows(directory / "output.csv", [row]),
            write_rows(directory / "requests.csv", [request], list(request)))


def tiny_dataset(directory, *, zero_denominator=False):
    """Two deliveries with unequal denominators and superseding/future reports.

    Expected: spend=60, outcomes=12, CPA=5, secondary=5/100=5%.
    Mean per-delivery CPA=9 and mean secondary percentage is about 18.729%.
    """
    directory.mkdir()
    tables = {
        "ads": [dict(ad_id="ad_1", campaign_id="campaign_1", ad_copy="Fixture", cta="Go",
                     media_path="", ad_source="campaign", brand="Fixture")],
        "case_scopes": [dict(scope_id="scope_1", case_id="case_1", eligible=1, max_spend_usd=None)],
        "delivery_report": [dict(delivery_id=f"delivery_{i}", scope_id="scope_1", ad_id="ad_1",
                                 delivery_date="2026-01-01", spend_usd=spend)
                            for i, spend in [(1, 30), (2, 30)]],
        "outcome_reports": [dict(report_id=rid, delivery_id=did, event="order", stage="outcome",
                                 count=count, reported_on=when, settles_on=None)
                            for rid, did, count, when in [
                                ("outcome_1_old", "delivery_1", 100, "2026-01-02"),
                                ("outcome_1", "delivery_1", 2, "2026-01-03"),
                                ("outcome_1_future", "delivery_1", 200, "2026-01-11"),
                                ("outcome_2", "delivery_2", 10, "2026-01-03")]],
        "secondary_reports": [dict(report_id=f"secondary_{i}", delivery_id=f"delivery_{i}",
                                   metric="return_rate", numerator=num, denominator=0 if zero_denominator else den,
                                   reported_on="2026-01-08", settles_on=None, window_days=7)
                              for i, num, den in [(1, 1, 3), (2, 4, 97)]],
        "ad_limits": [dict(limit_id=lid, scope_id="scope_1", ad_id="ad_1", max_spend_usd=cap,
                           remaining_capacity=None, effective_on=effective, reported_on=reported)
                      for lid, cap, effective, reported in [
                          ("limit_old", 1, "2026-01-01", "2026-01-01"),
                          ("limit_current", 70, "2026-01-05", "2026-01-05"),
                          ("limit_future_effective", 0, "2026-01-11", "2026-01-09"),
                          ("limit_future_reported", 0, "2026-01-06", "2026-01-11")]],
        "ab_tests": [dict(comparison_id="test_1", arm_id=f"arm_{i}", delivery_id=f"delivery_{i}",
                          reported_on="2026-01-09") for i in (1, 2)],
        "video_segment_metrics": [dict(segment_report_id="segment_1", delivery_id="delivery_1",
                                       segment_start_ms=1000, segment_end_ms=3000, reported_on="2026-01-09")],
    }
    for table in TABLES:
        with sqlite3.connect(directory / (table + ".sqlite")) as connection:
            keys = list(tables[table][0])
            connection.execute('CREATE TABLE "' + table + '" (' + ",".join('"' + k + '"' for k in keys) + ')')
            connection.executemany('INSERT INTO "' + table + '" VALUES (' + ",".join("?" for _ in keys) + ')',
                                   [tuple(r[k] for k in keys) for r in tables[table]])
    request = dict(case_id="case_1", campaign_id="campaign_1", as_of="2026-01-10", budget_usd="100",
                   objective="cost_per_outcome", success_event="order", secondary_metric="return_rate",
                   secondary_operator="<=", secondary_limit_pct="5", outcome_value_usd="20", incentive_cost_usd="2")
    row = dict(case_id="case_1", allocations_json=[] if zero_denominator else [
        dict(ad_variant_id="ad_1", scope={"scope_id": "scope_1"}, allocation_usd=60)],
        unallocated_budget_usd="100" if zero_denominator else "40", decision_metrics_json=[dict(
            ad_variant_id="ad_1", scope={"scope_id": "scope_1"}, spend_usd=60, qualifying_outcomes=12,
            primary=dict(name="cost_per_outcome", value=5, unit="USD", status="confirmed"),
            secondary=dict(name="return_rate", value=None if zero_denominator else 5, unit="percent",
                           status="unavailable" if zero_denominator else "confirmed", operator="<=", limit=5,
                           meets_limit=None if zero_denominator else True))],
        creative_recommendations_json=[], comparisons_json=[], evidence_refs_json=[
            {"source_id": "outcome_1", "detail": "Latest visible snapshot"}], rationale="Fixture plan")
    write_rows(directory / "sample_output.csv", [row])
    return directory, request, row
