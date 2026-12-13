"""Batch runner: per-case isolation, atomic per-case traces, fingerprinted checkpoint/resume,
bounded concurrency, and CSV assembly in input order.

A trace is reused on resume only if its fingerprint (model, prompt, code revision, dataset hash, run
class) matches the current run; a mismatch aborts so incompatible runs are never mixed.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Optional

import config
from agent.prompts import PROMPT_VERSION, SYSTEM
from contracts.models import Plan


class FingerprintMismatch(RuntimeError):
    pass


def read_requests(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def dataset_hash(data_dir: Path) -> str:
    h = hashlib.sha256()
    files = list(data_dir.glob("*.sqlite")) + list(data_dir.glob("*.csv"))
    files += list((data_dir / "campaign_briefs").glob("*.md"))
    files += [p for p in (data_dir / "media").rglob("*") if p.is_file()]
    for p in sorted(files):
        h.update(p.relative_to(data_dir).as_posix().encode())
        with p.open("rb") as source:
            for block in iter(lambda: source.read(1 << 20), b""):
                h.update(block)
    return h.hexdigest()[:16]


def code_revision() -> str:
    digest = hashlib.sha256()
    files = list(config.CODE_DIR.glob("*.py")) + list(config.CODE_DIR.glob("requirements.txt"))
    for package in ("agent", "contracts", "engine", "media", "output", "providers", "tools"):
        files.extend((config.CODE_DIR / package).rglob("*.py"))
    for path in sorted(files):
        digest.update(path.relative_to(config.CODE_DIR).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def fingerprint(model: str, run_class: str, data_dir: Path, offline: bool) -> dict[str, str]:
    return {"model": "offline-engine" if offline else model, "prompt": PROMPT_VERSION,
            "prompt_sha": hashlib.sha256(SYSTEM.encode()).hexdigest()[:12], "code": code_revision(),
            "dataset": dataset_hash(data_dir), "effort": os.environ.get("AGENT_EFFORT", "low"),
            "run_class": run_class}


def _atomic_write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, default=str, indent=1), encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def safe_empty_plan(case_id: str, budget: str, reason: str) -> Plan:
    """Last-resort row when even the engine fails: nothing funded, nothing invented."""
    b = Decimal(budget)
    return Plan(case_id, (), b, [], [], [], [{"source_id": case_id, "detail": f"budget ${b}"}],
                f"No allocation: the evidence could not be processed for this case ({reason}). "
                f"The full ${b} stays unallocated until the records can be retrieved and checked.")


def run_batch(requests: list[dict[str, str]], *, trace_dir: Path, fp: dict[str, str],
              case_fn: Callable[[str], Any], concurrency: int = 4, log: Callable[[str], None] = print,
              plan_to_row: Optional[Callable[[Plan], dict[str, str]]] = None) -> list[dict[str, Any]]:
    trace_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(trace_dir / ".run.lock.sqlite", timeout=1)
    try:
        conn.execute("BEGIN IMMEDIATE")
        return _run_batch(requests, trace_dir, fp, case_fn, concurrency, log, plan_to_row)
    finally:
        conn.close()


def _run_batch(requests, trace_dir, fp, case_fn, concurrency, log, plan_to_row):
    """Run each case (skipping matching checkpoints) and return trace dicts in input order."""
    from output.contract import _validate
    validate = plan_to_row is None
    if validate:
        from output.writer import plan_to_row
    budgets = {r["case_id"]: Decimal(r["budget_usd"]) for r in requests}
    if len(budgets) != len(requests):
        raise ValueError("request case IDs must be unique")

    def checked_row(row, case_id):
        if row.get("case_id") != case_id:
            raise ValueError("row case_id does not match request")
        if validate and (errors := _validate(row, budgets)):
            raise ValueError("; ".join(errors))
        return row

    pending, done = [], {}
    for r in requests:
        p = trace_dir / f"{r['case_id']}.json"
        if p.exists():
            t = json.loads(p.read_text(encoding="utf-8"))
            if t.get("fingerprint") != fp:
                raise FingerprintMismatch(f"{p.name} was produced by a different run configuration "
                                          f"({t.get('fingerprint')} != {fp}); use a new --trace-dir")
            if t.get("case_id") != r["case_id"]:
                raise ValueError(f"{p.name} contains a checkpoint for another case")
            checked_row(t["row"], r["case_id"])
            done[r["case_id"]] = t
        else:
            pending.append(r)
    log(f"{len(done)} cases resumed from checkpoints, {len(pending)} to run")
    lock = threading.Lock()

    def one(r: dict[str, str]) -> dict[str, Any]:
        cid = r["case_id"]
        t0 = time.time()
        extra = {}
        try:
            res = case_fn(cid)
            plan, extra = res.plan, {"degraded": res.degraded, "stop_reason": res.stop_reason,
                                     "tool_path": res.tool_path, "retrieved_ids": res.retrieved_ids,
                                     "llm_calls": res.llm_calls, "cost_usd": res.cost_usd,
                                     "events": [asdict(e) for e in res.trace]}
            row = checked_row(plan_to_row(plan), cid)
        except Exception as e:
            plan = safe_empty_plan(cid, r["budget_usd"], type(e).__name__)
            extra = {"tool_path": [], "retrieved_ids": [cid], "llm_calls": 0, "cost_usd": 0.0, "events": [],
                     **extra, "degraded": True, "stop_reason": f"case_error:{type(e).__name__}"}
            row = checked_row(plan_to_row(plan), cid)
        t = {"case_id": cid, "fingerprint": fp, "elapsed_s": round(time.time() - t0, 2), **extra,
             "row": row}
        _atomic_write(trace_dir / f"{cid}.json", t)
        with lock:
            done[cid] = t
            log(f"[{len(done)}/{len(requests)}] {cid} {'DEGRADED ' + t['stop_reason'] if t['degraded'] else 'ok'} "
                f"${t['cost_usd']:.4f} {t['elapsed_s']}s")
        return t

    with ThreadPoolExecutor(max_workers=max(1, min(8, concurrency))) as ex:
        for f in as_completed([ex.submit(one, r) for r in pending]):
            f.result()
    return [done[r["case_id"]] for r in requests]


def write_output(traces: list[dict[str, Any]], path: Path) -> None:
    """Rows were produced by output.writer.plan_to_row when each case finished; write them in input order."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=config.OUTPUT_HEADER, lineterminator="\n", extrasaction="raise")
        w.writeheader()
        for t in traces:
            w.writerow(t["row"])
    os.replace(tmp, path)
