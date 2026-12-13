from collections import defaultdict
from decimal import Decimal
from evaluation.data import number, pair


def check(case):
    scopes, pairs = defaultdict(Decimal), defaultdict(Decimal)
    for item in case.row["allocations_json"]:
        ad, scope = pair(item)
        scopes[scope] += number(item["allocation_usd"])
        pairs[ad, scope] += number(item["allocation_usd"])
    errors = []
    for scope, total in scopes.items():
        record = case.data.scopes.get(scope)
        if record and record["max_spend_usd"] is not None and total > number(record["max_spend_usd"]):
            errors.append(f"{scope}: {total} exceeds scope cap {record['max_spend_usd']}")
    for (ad, scope), total in pairs.items():
        record = case.limit(ad, scope)
        if record and record["remaining_capacity"] == 0 and total > 0:
            errors.append(f"{ad}/{scope}: {record['limit_id']} has zero remaining capacity")
        elif record and record["max_spend_usd"] is not None and total > number(record["max_spend_usd"]):
            errors.append(f"{ad}/{scope}: {total} exceeds {record['limit_id']} cap {record['max_spend_usd']}")
    return errors
