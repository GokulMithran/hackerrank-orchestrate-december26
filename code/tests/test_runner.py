from decimal import Decimal
from types import SimpleNamespace

import pytest

from contracts.models import Allocation, Plan
from runner import FingerprintMismatch, run_batch

REQS = [{"case_id": f"case_{i}", "budget_usd": "100"} for i in range(1, 6)]
FP = {"model": "m", "prompt": "v1", "prompt_sha": "x", "code": "abc", "dataset": "d", "run_class": "dev"}


def row(plan: Plan) -> dict:
    return {"case_id": plan.case_id, "n": str(len(plan.allocations)), "unallocated": str(plan.unallocated)}


def ok_case(calls):
    def fn(cid):
        calls.append(cid)
        plan = Plan(cid, (Allocation("ad_1", "scope_1", Decimal("60")),), Decimal("40"), [], [], [], [], "r")
        return SimpleNamespace(plan=plan, degraded=False, stop_reason="submitted", tool_path=["list_candidates"],
                               retrieved_ids=[cid], llm_calls=2, cost_usd=0.001, trace=[])
    return fn


def test_runs_all_in_input_order(tmp_path):
    calls = []
    out = run_batch(REQS, trace_dir=tmp_path, fp=FP, case_fn=ok_case(calls), concurrency=3, log=lambda *_: None,
                    plan_to_row=row)
    assert [t["case_id"] for t in out] == [r["case_id"] for r in REQS]
    assert sorted(calls) == sorted(r["case_id"] for r in REQS)


def test_resume_skips_done_without_duplicates(tmp_path):
    calls = []
    run_batch(REQS[:3], trace_dir=tmp_path, fp=FP, case_fn=ok_case(calls), log=lambda *_: None, plan_to_row=row)
    calls.clear()
    out = run_batch(REQS, trace_dir=tmp_path, fp=FP, case_fn=ok_case(calls), log=lambda *_: None, plan_to_row=row)
    assert sorted(calls) == ["case_4", "case_5"]
    assert len(out) == 5 and len({t["case_id"] for t in out}) == 5


def test_fingerprint_mismatch_aborts(tmp_path):
    run_batch(REQS[:1], trace_dir=tmp_path, fp=FP, case_fn=ok_case([]), log=lambda *_: None, plan_to_row=row)
    with pytest.raises(FingerprintMismatch):
        run_batch(REQS, trace_dir=tmp_path, fp=dict(FP, model="other"), case_fn=ok_case([]), log=lambda *_: None,
                  plan_to_row=row)


def test_case_exception_isolated_and_safe(tmp_path):
    def boom(cid):
        if cid == "case_2":
            raise RuntimeError("engine exploded")
        return ok_case([])(cid)
    out = run_batch(REQS, trace_dir=tmp_path, fp=FP, case_fn=boom, log=lambda *_: None, plan_to_row=row)
    bad = [t for t in out if t["case_id"] == "case_2"][0]
    assert bad["degraded"] and bad["row"]["n"] == "0" and bad["row"]["unallocated"] == "100"
    assert all(not t["degraded"] for t in out if t["case_id"] != "case_2")


def test_partial_trace_write_is_not_resumed(tmp_path):
    (tmp_path / "case_1.tmp").write_text("{garbage", encoding="utf-8")   # crash mid-write leaves only .tmp
    calls = []
    run_batch(REQS[:1], trace_dir=tmp_path, fp=FP, case_fn=ok_case(calls), log=lambda *_: None, plan_to_row=row)
    assert calls == ["case_1"]


def test_source_fingerprint_tracks_dirty_content(tmp_path, monkeypatch):
    import config
    from runner import code_revision
    source = tmp_path / "main.py"
    monkeypatch.setattr(config, "CODE_DIR", tmp_path)
    source.write_text("x = 1\n", encoding="utf-8")
    before = code_revision()
    source.write_text("x = 2\n", encoding="utf-8")
    assert code_revision() != before


def test_write_output_roundtrips_quotes_and_newlines(tmp_path):
    import csv as _csv
    import config
    from runner import write_output
    row = {h: "[]" for h in config.OUTPUT_HEADER}
    row.update(case_id="case_1", unallocated_budget_usd="5", rationale='He said "fund ad_1",\nthen stop.')
    write_output([{"row": row}], tmp_path / "o.csv")
    got = list(_csv.DictReader(open(tmp_path / "o.csv", encoding="utf-8", newline="")))
    assert got == [row]
