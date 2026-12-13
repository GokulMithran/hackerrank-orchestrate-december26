"""Thin facade over the deterministic engine (owned by Codex). The agent depends only on this
interface, so it can be tested with a stub and the engine can evolve behind it."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from threading import local
from typing import Any, Protocol

import config
from contracts.models import (AdLimit, CandidateMetrics, CompletedComparison, Feasibility, RequestPolicy,
                              Segment, Snapshot, SolveResult, TestSpec)


class EngineAPI(Protocol):
    def load(self, case_id: str) -> Any: ...                       # -> engine.db.CaseContext
    def brief(self, ctx: Any) -> str: ...
    def candidates(self, ctx: Any) -> list[CandidateMetrics]: ...
    def limits(self, ctx: Any) -> list[AdLimit]: ...
    def funnel(self, ctx: Any, delivery_id: str) -> list[Snapshot]: ...
    def comparisons(self, ctx: Any) -> list[CompletedComparison]: ...
    def segments(self, ctx: Any, delivery_id: str) -> list[Segment]: ...
    def solve(self, ctx: Any, cands: list[CandidateMetrics], limits: list[AdLimit], policy: RequestPolicy) -> SolveResult: ...
    def feasibility(self, test: TestSpec, budget: Decimal, allocated: Decimal, as_of: date) -> Feasibility: ...


class Engine:
    """Production facade binding to code/engine/* (implemented in WO-1)."""

    def __init__(self, data_dir: Path = config.DATA_DIR):
        self.data_dir = data_dir
        self._workers = local()

    @property
    def conn(self):
        from engine import db
        if not hasattr(self._workers, "connection"):
            self._workers.connection = db.connect(self.data_dir)
        return self._workers.connection

    def load(self, case_id):
        from engine import db
        return db.load_case(self.conn, case_id, self.data_dir)

    def brief(self, ctx):
        from engine import db
        return db.load_brief(ctx.request.campaign_id, self.data_dir)

    def candidates(self, ctx):
        from engine import metrics
        return metrics.candidates(self.conn, ctx)

    def limits(self, ctx):
        from engine import limits
        return limits.applicable_limits(self.conn, [s.scope_id for s in ctx.scopes], ctx.request.as_of)

    def funnel(self, ctx, delivery_id):
        from engine import snapshots
        return snapshots.funnel(self.conn, delivery_id, ctx.request.as_of)

    def comparisons(self, ctx):
        from engine import evidence
        return evidence.comparisons(self.conn, ctx)

    def segments(self, ctx, delivery_id):
        from engine import evidence
        return evidence.segments(self.conn, delivery_id, ctx.request.as_of)

    def solve(self, ctx, cands, limits, policy):
        from engine import allocate
        return allocate.solve(ctx, cands, limits, policy)

    def feasibility(self, test, budget, allocated, as_of):
        from engine import feasibility
        return feasibility.assess(test, budget, allocated, as_of)
