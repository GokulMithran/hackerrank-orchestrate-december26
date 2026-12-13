"""Synthetic in-memory records using the eight actual published table schemas."""
import sqlite3
from dataclasses import replace
from datetime import date
from decimal import Decimal

import config
import pytest
from contracts.models import CaseRequest
from engine.db import CaseContext, delivery_from_row

D = Decimal
CUTOFF = date(2026, 6, 5)


class Store:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        for path in sorted(config.DATA_DIR.glob("*.sqlite")):
            source = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                for (sql,) in source.execute("SELECT sql FROM sqlite_master WHERE type='table'"):
                    self.conn.execute(sql)
            finally:
                source.close()
        self.request = CaseRequest("request", "campaign", "synthetic request", CUTOFF, date(2026, 6, 10),
                                   D(100), "cost_per_outcome", "success", None, None, "guard", "<=", D(10))

    def insert(self, table, **values):
        keys = ",".join(values)
        self.conn.execute(f"INSERT INTO {table} ({keys}) VALUES ({','.join('?' for _ in values)})",
                          tuple(str(v) if isinstance(v, (Decimal, date)) else v for v in values.values()))

    def scope(self, sid="scope", cap=100, eligible=1, case_id="request"):
        self.insert("case_scopes", scope_id=sid, case_id=case_id, country="X", region="region",
                    audience="audience", platform="platform", channel="channel", eligible=eligible, max_spend_usd=cap)

    def ad(self, aid="ad", source="campaign", campaign="campaign"):
        self.insert("ads", ad_id=aid, campaign_id=campaign, ad_copy="copy", cta="cta", media_path="",
                    ad_source=source, brand="brand")

    def delivery(self, did="delivery", sid="scope", aid="ad", spend=100, when="2026-05-01"):
        self.insert("delivery_report", delivery_id=did, scope_id=sid, ad_id=aid, delivery_date=when,
                    impressions=1000, clicks=100, spend_usd=spend)

    def outcome(self, rid="outcome", did="delivery", count=10, when="2026-06-01", settles=None, event="success"):
        self.insert("outcome_reports", report_id=rid, delivery_id=did, event=event, stage="outcome",
                    count=count, reported_on=when, settles_on=settles)

    def secondary(self, rid="secondary", did="delivery", num=1, den=100, when="2026-06-01", settles=None):
        self.insert("secondary_reports", report_id=rid, delivery_id=did, metric="guard", numerator=num,
                    denominator=den, window_days=7, reported_on=when, settles_on=settles)

    def limit(self, lid="limit", sid="scope", aid="ad", cap=50, effective="2026-06-01", reported="2026-06-01", capacity=None):
        self.insert("ad_limits", limit_id=lid, scope_id=sid, ad_id=aid, max_spend_usd=cap,
                    remaining_capacity=capacity, effective_on=effective, reported_on=reported, reason="fixture")

    def candidate(self, aid="ad", sid="scope", spend=100, count=10, num=1, den=100):
        self.ad(aid)
        self.delivery(aid + "-delivery", sid, aid, spend)
        self.outcome(aid + "-outcome", aid + "-delivery", count)
        self.secondary(aid + "-secondary", aid + "-delivery", num, den)

    def context(self, **request_changes):
        from contracts.models import AdRow, Scope
        from engine.db import decimal_or_none
        scopes = []
        for row in self.conn.execute("SELECT * FROM case_scopes WHERE case_id=?", (self.request.case_id,)):
            data = dict(row)
            data["max_spend"] = decimal_or_none(data.pop("max_spend_usd"))
            data["eligible"] = bool(data["eligible"])
            scopes.append(Scope(**data))
        ads = {r["ad_id"]: AdRow(**dict(r)) for r in self.conn.execute("SELECT * FROM ads")}
        request = replace(self.request, **request_changes)
        deliveries = [delivery_from_row(r) for r in self.conn.execute("SELECT * FROM delivery_report")
                      if r["delivery_date"] <= request.as_of.isoformat() and r["scope_id"] in {s.scope_id for s in scopes}]
        return CaseContext(request, scopes, deliveries, ads, [a for a in ads.values() if a.ad_source == "peer"], [])


@pytest.fixture
def store():
    value = Store()
    try:
        yield value
    finally:
        value.conn.close()
