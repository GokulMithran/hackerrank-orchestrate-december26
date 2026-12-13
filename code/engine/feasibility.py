"""Proposed tests do not reduce rollout unallocated budget."""
from datetime import date, timedelta
from decimal import Decimal

from contracts.models import Feasibility, TestSpec


def assess(test: TestSpec, budget: Decimal, allocated: Decimal, as_of: date) -> Feasibility:
    if (test.arms <= 0 or test.fees < 0 or (test.price_per_arm is not None and test.price_per_arm < 0)
            or any(v is not None and v < 0 for v in (test.delivery_days, test.reporting_days))):
        raise ValueError("Test prices, fees and durations must be nonnegative; arms must be positive")
    available = budget - allocated
    cost = None if test.price_per_arm is None else test.arms * test.price_per_arm + test.fees
    timeline = (None if test.delivery_days is None or test.reporting_days is None else
                test.delivery_days + test.reporting_days)
    deadline = (None if test.result_deadline is None or timeline is None else
                as_of + timedelta(days=timeline) <= test.result_deadline)
    return Feasibility(cost, available, None if cost is None else cost <= available, deadline, timeline)
