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
import subprocess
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
    for p in sorted(list(data_dir.glob("*.sqlite")) + list(data_dir.glob("*.csv")) + list((data_dir / "campaign_briefs").glob("*.md"))):
        h.update(p.name.encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()[:16]


def code_revision() -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=config.CODE_DIR, capture_output=True, text=True,
                             timeout=10).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "."], cwd=config.CODE_DIR, capture_output=True,
                               text=True, timeout=10).stdout.strip()
        return (sha[:12] or "nogit") + ("+dirty" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return "nogit"


def fingerprint(model: str, run_class: str, data_dir: Path, offline: bool) -> dict[str, str]:
    return {"model": "offline-engine" if offline else model, "prompt": PROMPT_VERSION,
            "prompt_sha": hashlib.sha256(SYSTEM.encode()).hexdigest()[:12], "code": code_revision(),
            "dataset": dataset_hash(data_dir), "run_class": run_class}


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
    """Run each case (skipping matching checkpoints) and return trace dicts in input order."""
    if plan_to_row is None:
        from output.writer import plan_to_row
    trace_dir.mkdir(parents=True, exist_ok=True)
    pending, done = [], {}
    for r in requests:
        p = trace_dir / f"{r['case_id']}.json"
        if p.exists():
            t = json.loads(p.read_text(encoding="utf-8"))
            if t.get("fingerprint") != fp:
                raise FingerprintMismatch(f"{p.name} was produced by a different run configuration "
                                          f"({t.get('fingerprint')} != {fp}); use a new --trace-dir")
            done[r["case_id"]] = t
        else:
            pending.append(r)
    log(f"{len(done)} cases resumed from checkpoints, {len(pending)} to run")
    lock = threading.Lock()

    def one(r: dict[str, str]) -> dict[str, Any]:
        cid = r["case_id"]
        t0 = time.time()
        try:
            res = case_fn(cid)
            plan, extra = res.plan, {"degraded": res.degraded, "stop_reason": res.stop_reason,
                                     "tool_path": res.tool_path, "retrieved_ids": res.retrieved_ids,
                                     "llm_calls": res.llm_calls, "cost_usd": res.cost_usd,
                                     "events": [asdict(e) for e in res.trace]}
        except Exception as e:  # isolate: one case never stops the batch
            plan = safe_empty_plan(cid, r["budget_usd"], f"{type(e).__name__}: {str(e)[:120]}")
            extra = {"degraded": True, "stop_reason": f"case_error:{type(e).__name__}", "tool_path": [],
                     "retrieved_ids": [], "llm_calls": 0, "cost_usd": 0.0, "events": []}
        t = {"case_id": cid, "fingerprint": fp, "elapsed_s": round(time.time() - t0, 2), **extra,
             "row": plan_to_row(plan)}
        _atomic_write(trace_dir / f"{cid}.json", t)
        with lock:
            done[cid] = t
            log(f"[{len(done)}/{len(requests)}] {cid} {'DEGRADED ' + t['stop_reason'] if t['degraded'] else 'ok'} "
                f"${t['cost_usd']:.4f} {t['elapsed_s']}s")
        return t

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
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
