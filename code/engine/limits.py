"""Limit visibility and effective-date versioning, keyed by (scope, ad)."""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from contracts.models import AdLimit
from engine.db import decimal_or_none


def applicable_limits(conn, scope_ids, as_of) -> list[AdLimit]:
    groups = defaultdict(list)
    for scope_id in sorted(set(scope_ids)):
        for row in conn.execute("SELECT * FROM ad_limits WHERE scope_id=? AND reported_on<=? "
                                "ORDER BY effective_on, reported_on, limit_id",
                                (scope_id, as_of.isoformat())):
            groups[(scope_id, row["ad_id"])].append(row)
    result = []
    for rows in groups.values():
        effective = [r for r in rows if r["effective_on"] <= as_of.isoformat()]
        current_id = effective[-1]["limit_id"] if effective else None
        for r in rows:
            role = ("future" if r["effective_on"] > as_of.isoformat() else
                    "current" if r["limit_id"] == current_id else "superseded")
            result.append(AdLimit(r["limit_id"], r["scope_id"], r["ad_id"],
                                  decimal_or_none(r["max_spend_usd"]), r["remaining_capacity"],
                                  date.fromisoformat(r["effective_on"]), date.fromisoformat(r["reported_on"]),
                                  r["reason"], role))
    return result


def current_cap(limits, scope_id, ad_id) -> Decimal | None:
    rows = [r for r in limits if r.role == "current" and r.scope_id == scope_id and r.ad_id == ad_id]
    if not rows:
        return None
    row = max(rows, key=lambda r: (r.effective_on, r.reported_on, r.limit_id))
    return Decimal(0) if row.remaining_capacity == 0 else row.max_spend
