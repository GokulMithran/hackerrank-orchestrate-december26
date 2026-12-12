"""Deterministic stratified pilot selection from request-row features only (no outputs, no gold).

Strata = objective x question feature (test/comparison, video/timestamp, bundle/option, peer/competitor,
cap/limit/stock, plain). Picks round-robin across strata with a fixed seed and writes the chosen ids and
the reason (stratum) to docs/pilot_cases.md, as required by the lead (record every inspected scored case).
"""
from __future__ import annotations

import csv
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402

FEATURES = [
    ("test", re.compile(r"\b(test|a/b|comparison|arm|experiment)\b", re.I)),
    ("video", re.compile(r"\b(video|opening|timestamp|frame|scene|seconds?)\b", re.I)),
    ("bundle", re.compile(r"\b(bundle|option|package|overlap)\b", re.I)),
    ("peer", re.compile(r"\b(peer|competitor|rival)\b", re.I)),
    ("limit", re.compile(r"\b(cap|limit|stock|capacity|closed|reopen)\w*", re.I)),
]


def stratum(row: dict) -> str:
    feat = next((n for n, rx in FEATURES if rx.search(row["question"])), "plain")
    return f"{row['objective']}/{feat}"


def select(rows: list[dict], n: int, seed: int = 20261212) -> list[tuple[str, str]]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[stratum(r)].append(r)
    rng = random.Random(seed)
    for g in groups.values():
        rng.shuffle(g)
    order = sorted(groups)
    out: list[tuple[str, str]] = []
    while len(out) < n and any(groups.values()):
        for k in order:
            if groups[k] and len(out) < n:
                out.append((groups[k].pop()["case_id"], k))
    return out


def main() -> int:
    scored = list(csv.DictReader(open(config.DATA_DIR / "marketing_requests.csv", encoding="utf-8")))
    sample = list(csv.DictReader(open(config.DATA_DIR / "sample_marketing_requests.csv", encoding="utf-8")))
    s_pick, x_pick = select(scored, 30), select(sample, 5)
    lines = ["# Pilot cases (deterministic stratified selection, seed 20261212)", "",
             "Selected by `code/tools/pilot_select.py` from request-row features only (objective x question keywords).",
             "Purpose: pilot smoke test of cost, fallback rate and validity (D-008). No per-case tuning.", "",
             "| case_id | set | stratum (reason) |", "|---|---|---|"]
    lines += [f"| {c} | scored | {k} |" for c, k in s_pick] + [f"| {c} | sample | {k} |" for c, k in x_pick]
    out = config.REPO_ROOT / "docs" / "pilot_cases.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(",".join(c for c, _ in s_pick))
    print(",".join(c for c, _ in x_pick))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
