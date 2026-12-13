"""Persistent, thread-safe cost ledger.

Every paid call must `reserve()` its worst-case cost first; the reservation is refused if it would
push the run class, the global total, or the case past its ceiling. After the response, `settle()`
replaces the reservation with the actual cost computed from provider-reported usage.
Unsettled reservations (e.g. after a crash) keep counting against the ceilings until settled.
State is an append-only JSONL file, so totals survive restarts and are auditable.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Optional

import config
from providers.base import Usage

_MTOK = Decimal(1_000_000)


class BudgetExceeded(RuntimeError):
    pass


def price_usage(model: str, usage: Usage) -> Decimal:
    table = config.PRICES[model]          # KeyError for unknown models: never guess a price
    tier = table["low"]
    thr = table.get("threshold")
    if thr is not None and usage.prompt_tokens > thr:
        tier = table["high"]
    cost = (Decimal(usage.input_tokens) * tier["in"]
            + Decimal(usage.cache_creation_input_tokens) * tier["cache_write"]
            + Decimal(usage.cache_read_input_tokens) * tier["cache_read"]
            + Decimal(usage.output_tokens) * tier["out"]) / _MTOK
    return cost.normalize() if cost else Decimal("0")


def worst_case_cost(model: str, prompt_tokens: int, max_tokens: int) -> Decimal:
    """Reserve as if every prompt token creates a five-minute cache entry."""
    return price_usage(model, Usage(cache_creation_input_tokens=prompt_tokens, output_tokens=max_tokens))


@dataclass(frozen=True)
class Reservation:
    id: str
    run_class: str
    case_id: str
    amount: Decimal


class Ledger:
    def __init__(self, path: Path = config.LEDGER_PATH, *, ceilings: Optional[dict[str, Decimal]] = None,
                 global_ceiling: Decimal = config.GLOBAL_CEILING,
                 per_case_ceiling: Decimal = config.PER_CASE_CEILING):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.ceilings = dict(ceilings or config.CEILINGS)
        self.global_ceiling = global_ceiling
        self.per_case_ceiling = per_case_ceiling
        self._lock = threading.Lock()
        self._spent: dict[str, Decimal] = {}
        self._calls: dict[str, int] = {}
        self._open: dict[str, Reservation] = {}
        self._case: dict[tuple[str, str], Decimal] = {}
        self._tokens: dict[str, dict[str, int]] = {}
        self._lock_db = self.path.with_suffix(self.path.suffix + ".lock.sqlite")

    @contextmanager
    def _transaction(self):
        # Keep the existing audit log and use SQLite only for its process-wide writer lock.
        with self._lock:
            conn = sqlite3.connect(self._lock_db, timeout=15)
            try:
                conn.execute("BEGIN IMMEDIATE")
                self._spent.clear()
                self._calls.clear()
                self._open.clear()
                self._case.clear()
                self._tokens.clear()
                self._load()
                yield
            finally:
                conn.close()

    # ------------------------------------------------------------ persistence
    def _load(self) -> None:
        if not self.path.exists():
            return
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            e = json.loads(line)
            if e["type"] == "reserve":
                r = Reservation(e["id"], e["run_class"], e["case_id"], Decimal(e["amount"]))
                self._open[r.id] = r
                self._add_case(r.run_class, r.case_id, r.amount)
            elif e["type"] == "settle":
                r = self._open.pop(e["id"], None)
                if r is not None:
                    self._add_case(r.run_class, r.case_id, -r.amount)
                if e.get("released"):
                    continue
                rc = e["run_class"]
                cost = Decimal(e["cost"])
                self._spent[rc] = self._spent.get(rc, Decimal("0")) + cost
                self._calls[rc] = self._calls.get(rc, 0) + 1
                self._add_case(rc, e["case_id"], cost)
                tok = self._tokens.setdefault(f'{rc}|{e.get("model","?")}', {})
                for k, v in (e.get("usage") or {}).items():
                    tok[k] = tok.get(k, 0) + int(v)

    def _append(self, entry: dict) -> None:
        entry["ts"] = time.time()
        with open(self.path, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def _add_case(self, rc: str, case_id: str, amt: Decimal) -> None:
        k = (rc, case_id)
        self._case[k] = self._case.get(k, Decimal("0")) + amt

    # ------------------------------------------------------------ accounting
    def _reserved(self, rc: Optional[str] = None) -> Decimal:
        return sum((r.amount for r in self._open.values() if rc is None or r.run_class == rc), Decimal("0"))

    def reserve(self, run_class: str, case_id: str, amount: Decimal) -> Reservation:
        if run_class not in self.ceilings:
            raise BudgetExceeded(f"unknown run class {run_class!r}")
        if not amount.is_finite() or amount <= 0:
            raise ValueError("reservation must be finite and positive")
        with self._transaction():
            rc_total = self._spent.get(run_class, Decimal("0")) + self._reserved(run_class) + amount
            if rc_total > self.ceilings[run_class]:
                raise BudgetExceeded(f"{run_class} ceiling {self.ceilings[run_class]} would be exceeded ({rc_total})")
            g_total = sum(self._spent.values(), Decimal("0")) + self._reserved() + amount
            if g_total > self.global_ceiling:
                raise BudgetExceeded(f"global ceiling {self.global_ceiling} would be exceeded ({g_total})")
            c_total = self._case.get((run_class, case_id), Decimal("0")) + amount
            if c_total > self.per_case_ceiling:
                raise BudgetExceeded(f"per-case ceiling {self.per_case_ceiling} would be exceeded for {case_id} ({c_total})")
            r = Reservation(uuid.uuid4().hex, run_class, case_id, amount)
            self._open[r.id] = r
            self._add_case(run_class, case_id, amount)
            self._append({"type": "reserve", "id": r.id, "run_class": run_class, "case_id": case_id, "amount": str(amount)})
            return r

    def settle(self, r: Reservation, usage: Usage, *, model: str) -> Decimal:
        cost = price_usage(model, usage)
        with self._transaction():
            if self._open.pop(r.id, None) is None:
                raise ValueError(f"reservation {r.id} not open")
            self._add_case(r.run_class, r.case_id, cost - r.amount)
            self._spent[r.run_class] = self._spent.get(r.run_class, Decimal("0")) + cost
            self._calls[r.run_class] = self._calls.get(r.run_class, 0) + 1
            tok = self._tokens.setdefault(f"{r.run_class}|{model}", {})
            u = {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                 "cache_creation_input_tokens": usage.cache_creation_input_tokens,
                 "cache_read_input_tokens": usage.cache_read_input_tokens}
            for k, v in u.items():
                tok[k] = tok.get(k, 0) + v
            self._append({"type": "settle", "id": r.id, "run_class": r.run_class, "case_id": r.case_id,
                          "model": model, "usage": u, "cost": str(cost)})
            if cost > r.amount:
                raise BudgetExceeded(f"provider usage exceeded the reservation for {r.case_id}")
        return cost

    def release(self, r: Reservation) -> None:
        """Cancel a reservation for a call that never reached the provider (no charge)."""
        with self._transaction():
            if self._open.pop(r.id, None) is not None:
                self._add_case(r.run_class, r.case_id, -r.amount)
                self._append({"type": "settle", "id": r.id, "run_class": r.run_class, "case_id": r.case_id,
                              "model": "none", "usage": {}, "cost": "0", "released": True})
                self._calls[r.run_class] = self._calls.get(r.run_class, 0)  # released calls are not counted

    def totals(self) -> dict[str, dict]:
        with self._transaction():
            out = {}
            for rc in self.ceilings:
                out[rc] = {"spent": self._spent.get(rc, Decimal("0")), "reserved": self._reserved(rc),
                           "calls": self._calls.get(rc, 0), "ceiling": self.ceilings[rc]}
            out["_tokens"] = {k: dict(v) for k, v in self._tokens.items()}
            return out
