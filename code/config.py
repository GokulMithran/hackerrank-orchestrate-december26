"""Central configuration. No secrets here; credentials come from the environment."""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent
REPO_ROOT = CODE_DIR.parent
DATA_DIR = Path(os.environ.get("ORCH_DATA_DIR", REPO_ROOT / "dataset"))
MEDIA_DIR = DATA_DIR / "media"
OUTPUT_CSV = REPO_ROOT / "output.csv"
TRACE_DIR = CODE_DIR / "traces"
LEDGER_PATH = CODE_DIR / ".ledger" / "ledger.jsonl"
CACHE_DIR = CODE_DIR / ".cache"

OUTPUT_HEADER = [
    "case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
    "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
]

# Ledger ceilings (USD) approved by the technical lead (decisions D-004, D-020 and D-023).
# The $6 reserve is excluded from automatic spending.
CEILINGS = {
    "pilot": Decimal("0.68"),
    "dev": Decimal("1.82"),
    "final": Decimal("5.00"),
    "eval": Decimal("1.50"),
}
GLOBAL_CEILING = Decimal("9.00")          # sum of the four ceilings; reserve excluded
PER_CASE_CEILING = Decimal("0.03")

MODEL_ID = os.environ.get("AGENT_MODEL", "claude-haiku-5-5")

# USD per million tokens, verified on platform.claude.com/docs/en/about-claude/pricing (2026-12-12).
# Haiku 5.5 has a higher tier for prompts over 100K tokens.
PRICES = {
    "claude-haiku-5-5": {
        "threshold": 100_000,
        "low": {"in": Decimal("0.10"), "cache_write": Decimal("0.125"), "cache_read": Decimal("0.01"), "out": Decimal("0.50")},
        "high": {"in": Decimal("0.50"), "cache_write": Decimal("0.625"), "cache_read": Decimal("0.05"), "out": Decimal("2.50")},
    },
    "claude-sonnet-5-5": {
        "threshold": None,
        "low": {"in": Decimal("2"), "cache_write": Decimal("2.50"), "cache_read": Decimal("0.10"), "out": Decimal("10")},
    },
    "claude-opus-5-5": {
        "threshold": None,
        "low": {"in": Decimal("4"), "cache_write": Decimal("5"), "cache_read": Decimal("0.20"), "out": Decimal("20")},
    },
}

MAX_TOOL_CALLS = 8
MAX_REVISIONS = 4
CASE_WALL_SECONDS = 90
