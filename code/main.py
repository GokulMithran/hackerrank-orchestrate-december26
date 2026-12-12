"""CLI entry point.

Examples (from the repo root):
  python code/main.py --offline                                  # engine-only, no API calls
  python code/main.py --sample --offline                         # sample requests, engine-only
  python code/main.py --cases case_1,case_2 --run-class dev      # paid (requires ANTHROPIC_API_KEY)
  python code/main.py --run-class final --concurrency 4          # full scored run -> ./output.csv

Paid runs are bounded by the persistent ledger (code/.ledger) and per-run-class ceilings in config.py.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config  # noqa: E402
import runner  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", action="store_true", help="use sample_marketing_requests.csv")
    ap.add_argument("--cases", default="", help="comma-separated case ids (subset)")
    ap.add_argument("--run-class", default="dev", choices=sorted(config.CEILINGS))
    ap.add_argument("--offline", action="store_true", help="engine-only plans, no model calls")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--trace-dir", default=None)
    ap.add_argument("--out", default=None, help="CSV path (default: ./output.csv for full scored runs)")
    ap.add_argument("--dry-run", action="store_true", help="print plan of work and cost ceiling, then exit")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    req_file = config.DATA_DIR / ("sample_marketing_requests.csv" if a.sample else "marketing_requests.csv")
    reqs = runner.read_requests(req_file)
    if a.cases:
        want = [c.strip() for c in a.cases.split(",") if c.strip()]
        missing = set(want) - {r["case_id"] for r in reqs}
        if missing:
            print(f"unknown case ids: {sorted(missing)}", file=sys.stderr)
            return 2
        reqs = [r for r in reqs if r["case_id"] in want]

    fp = runner.fingerprint(config.MODEL_ID, a.run_class, config.DATA_DIR, a.offline)
    tag = "offline" if a.offline else f"{a.run_class}-{config.MODEL_ID}"
    trace_dir = Path(a.trace_dir) if a.trace_dir else config.TRACE_DIR / tag
    full = not a.sample and not a.cases
    out = Path(a.out) if a.out else (config.OUTPUT_CSV if full else trace_dir / "output.csv")
    print(f"{len(reqs)} cases | mode={tag} | traces={trace_dir} | out={out} | fingerprint={fp}")

    if a.dry_run and a.offline:
        return 0
    from agent.engine_api import Engine
    engine = Engine()
    if a.offline:
        from agent.fallback import fallback_plan
        from agent.loop import CaseResult
        from agent.tools import ToolRegistry

        def case_fn(cid):
            reg = ToolRegistry(engine, engine.load(cid))
            return CaseResult(plan=fallback_plan(reg, "offline mode"), degraded=True, stop_reason="offline")
    else:
        from agent.loop import run_case
        from providers.anthropic_provider import AnthropicProvider
        from providers.ledger import Ledger
        ledger = Ledger()
        t = ledger.totals()[a.run_class]
        print(f"ledger {a.run_class}: spent ${t['spent']} reserved ${t['reserved']} of ${t['ceiling']}")
        if a.dry_run:
            return 0
        provider = AnthropicProvider(ledger)

        def case_fn(cid):
            return run_case(cid, provider, engine, run_class=a.run_class)

    if a.dry_run:
        return 0
    traces = runner.run_batch(reqs, trace_dir=trace_dir, fp=fp, case_fn=case_fn, concurrency=a.concurrency)
    runner.write_output(traces, out)
    deg = sum(1 for t in traces if t["degraded"])
    cost = sum(t["cost_usd"] for t in traces)
    print(f"wrote {out} ({len(traces)} rows); degraded={deg}; model cost=${cost:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
