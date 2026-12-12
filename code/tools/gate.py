"""Final-run gate (decision D-008). Evaluates the lead's conditions from recorded evidence and prints a
table; exit code 0 only if every condition holds. It never starts a run and never spends money.

Usage (from repo root):
  python code/tools/gate.py --pilot-traces code/traces/pilot-claude-haiku-5-5 \
      --pilot-verdicts evaluation/pilot_verdicts.json --pytest-ok --sample-regression docs/sample_regression.md \
      --final-cases 500
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402

RETRY_MARGIN = Decimal("1.30")          # +30% for retries/revisions/variance
FINAL_CAP = Decimal("5.00")
MAX_FALLBACK = Decimal("0.10")
MIN_SEMANTIC = Decimal("0.95")


@dataclass
class Cond:
    name: str
    ok: bool
    detail: str


def load_traces(d: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(d.glob("*.json"))]


def evaluate(traces: list[dict], verdicts: list[dict], *, pytest_ok: bool, sample_regression_ok: bool,
             final_cases: int, open_critical_defects: int = 0) -> list[Cond]:
    conds: list[Cond] = []
    n = len(traces)
    conds.append(Cond("pilot traces present", n > 0, f"{n} traces"))
    crit = [v for v in verdicts if v.get("critical_failures")]
    conds.append(Cond("critical invariants 100%", bool(verdicts) and not crit,
                      f"{len(verdicts) - len(crit)}/{len(verdicts)} cases without critical failures"
                      + (f"; first: {crit[0]['case_id']}: {crit[0]['critical_failures'][0]}" if crit else "")))
    sem_ok = sum(1 for v in verdicts if not v.get("semantic_notes"))
    sem_rate = Decimal(sem_ok) / Decimal(len(verdicts)) if verdicts else Decimal(0)
    conds.append(Cond("semantic checks >= 95%", sem_rate >= MIN_SEMANTIC, f"{sem_rate:.3f}"))
    deg = sum(1 for t in traces if t.get("degraded"))
    fb = Decimal(deg) / Decimal(n) if n else Decimal(1)
    conds.append(Cond("pilot fallback <= 10%", fb <= MAX_FALLBACK, f"{deg}/{n} = {fb:.3f}"))
    cost = sum((Decimal(str(t.get("cost_usd", 0))) for t in traces), Decimal(0))
    per_case = cost / n if n else Decimal(0)
    proj = (per_case * final_cases * RETRY_MARGIN).quantize(Decimal("0.01"))
    conds.append(Cond("projected final cost <= $5", n > 0 and proj <= FINAL_CAP,
                      f"pilot ${cost:.4f} over {n} cases -> ${per_case:.5f}/case x {final_cases} x {RETRY_MARGIN} = ${proj}"))
    fps = {json.dumps(t.get("fingerprint"), sort_keys=True) for t in traces}
    dirty = any("+dirty" in (t.get("fingerprint") or {}).get("code", "") for t in traces)
    conds.append(Cond("config frozen (one fingerprint, clean tree)", len(fps) == 1 and not dirty,
                      f"{len(fps)} fingerprint(s); dirty={dirty}"))
    conds.append(Cond("unit + mutation + resume + budget tests pass", pytest_ok, "pytest run supplied by caller"))
    conds.append(Cond("sample regression passes or documented", sample_regression_ok, "see docs/sample_regression.md"))
    conds.append(Cond("no open critical defects", open_critical_defects == 0, f"{open_critical_defects} open"))
    return conds


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot-traces", required=True)
    ap.add_argument("--pilot-verdicts", required=True, help="JSON list of Verdict dicts from the evaluator")
    ap.add_argument("--pytest-ok", action="store_true")
    ap.add_argument("--sample-regression", default=None, help="path to a doc whose first line contains 'PASS' or 'DOCUMENTED'")
    ap.add_argument("--final-cases", type=int, default=500)
    ap.add_argument("--open-critical-defects", type=int, default=0)
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    sr_ok = False
    if a.sample_regression and Path(a.sample_regression).exists():
        first = Path(a.sample_regression).read_text(encoding="utf-8").splitlines()[:1]
        sr_ok = bool(first) and ("PASS" in first[0] or "DOCUMENTED" in first[0])
    conds = evaluate(load_traces(Path(a.pilot_traces)), json.loads(Path(a.pilot_verdicts).read_text(encoding="utf-8")),
                     pytest_ok=a.pytest_ok, sample_regression_ok=sr_ok, final_cases=a.final_cases,
                     open_critical_defects=a.open_critical_defects)
    for c in conds:
        print(f"[{'PASS' if c.ok else 'FAIL'}] {c.name}: {c.detail}")
    ok = all(c.ok for c in conds)
    print("GATE:", "OPEN — final run authorised by D-008 conditions" if ok else "CLOSED — do not start the final run")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
