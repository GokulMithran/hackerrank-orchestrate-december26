"""Minimal in-memory engine stub implementing agent.engine_api.EngineAPI for offline agent tests."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from contracts.models import (AdLimit, AdRow, Allocation, CandidateMetrics, CaseRequest, ComparisonArm,
                              CompletedComparison, Delivery, Feasibility, MetricValue, Scope, SecondaryValue,
                              Segment, SolveResult)

D = Decimal


@dataclass
class Ctx:
    request: CaseRequest
    scopes: list
    deliveries: list
    ads: dict
    peer_ads: list = field(default_factory=list)
    peer_deliveries: list = field(default_factory=list)


def _cand(ad, scope, spend, outc, num, den, fundable, blockers=()):
    rate = D(100) * num / den if num is not None else None
    return CandidateMetrics(
        ad, scope, (f"delivery_{ad}_{scope}",), D(spend), outc,
        MetricValue("cost_per_outcome", D(spend) / outc if outc else None, "USD", "confirmed"),
        SecondaryValue("seven_day_uninstall_rate", rate, "percent", "confirmed" if num is not None else "pending",
                       "<=", D(10), (rate <= 10) if rate is not None else None, num, den),
        D(spend) / outc if outc else None, (f"outcome-report_{ad}", f"secondary-report_{ad}"), fundable, tuple(blockers))


class StubEngine:
    def __init__(self, question="Which ad should get the $100?"):
        self.req = CaseRequest("case_900", "campaign_99", question, date(2026, 6, 5), date(2026, 6, 7), D(100),
                               "cost_per_outcome", "first_order", None, None, "seven_day_uninstall_rate", "<=", D(10))
        self.scopes = [Scope("scope_1", "case_900", "US", "Seattle", "new users", "Facebook", "facebook_feed",
                             "mobile", "iOS", "en-US", "18+", True, D(60)),
                       Scope("scope_2", "case_900", "US", "Boston", "new users", "Facebook", "facebook_feed",
                             "mobile", "iOS", "en-US", "18+", False, None)]
        self.ads = {"ad_1": AdRow("ad_1", "campaign_99", "Order ahead in the app.", "Install Now",
                                  "media/does-not-exist/v.mp4", "campaign", "Brand"),
                    "ad_2": AdRow("ad_2", "campaign_99", "Skip the line.", "Install Now", "", "campaign", "Brand")}
        self.solve_calls = 0

    def load(self, case_id):
        deliveries = [Delivery(f"delivery_{ad}_scope_1", "scope_1", ad, date(2026, 5, 26),
                               1000, 50, 60, 300, spend)
                      for ad, spend in (("ad_1", D(60)), ("ad_2", D(50)))]
        return Ctx(self.req, self.scopes, deliveries, self.ads)

    def brief(self, ctx):
        return "Brief text"

    def candidates(self, ctx):
        return [_cand("ad_1", "scope_1", 60, 10, 1, 25, True), _cand("ad_2", "scope_1", 50, 10, 4, 20, False, ("secondary_fails",))]

    def limits(self, ctx):
        return [AdLimit("ad-limit_1", "scope_1", "ad_1", D(55), None, date(2026, 6, 1), date(2026, 6, 1), "ops cap", "current")]

    def funnel(self, ctx, delivery_id):
        return []

    def comparisons(self, ctx):
        arm = lambda a: ComparisonArm(a, (f"delivery_{a}",), ("ad_1",), ("scope_1",), D(60), 10,  # noqa: E731
                                      MetricValue("cost_per_outcome", D(6), "USD", "confirmed"),
                                      SecondaryValue("x", D(4), "percent", "confirmed", "<=", D(10), True, 1, 25), ())
        return [CompletedComparison("ab-test_7", (arm("arm_13"), arm("arm_14")), "random", "video vs text", "copy", date(2026, 6, 1))]

    def segments(self, ctx, delivery_id):
        return [Segment("video-segment_5", delivery_id, 3000, 4000, 690, 580, 36, date(2026, 5, 28))]

    def solve(self, ctx, cands, limits, policy):
        self.solve_calls += 1
        return SolveResult((Allocation("ad_1", "scope_1", D(55)),), D(45), ("ad_1 capped by ad-limit_1",))

    def feasibility(self, test, budget, allocated, as_of):
        cost = test.arms * (test.price_per_arm or 0) + test.fees
        avail = budget - allocated
        return Feasibility(cost, avail, cost <= avail, None, None)
