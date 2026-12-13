from decimal import Decimal
from evaluation.data import number


def check(case):
    amounts = [number(a["allocation_usd"]) for a in case.row["allocations_json"]]
    total = sum(amounts, Decimal(0))
    budget = number(case.request["budget_usd"])
    errors = []
    if any(a <= 0 for a in amounts):
        errors.append("allocations must be strictly positive")
    if total > budget:
        errors.append(f"allocated {total} exceeds budget {budget}")
    if number(case.row["unallocated_budget_usd"]) != budget - total:
        errors.append("unallocated budget differs from budget minus rollout")
    return errors
