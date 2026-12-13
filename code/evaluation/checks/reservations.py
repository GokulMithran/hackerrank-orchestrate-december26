"""Reconstruct signed fixed-price offers independently from current limit rows."""
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_EVEN
import re

from evaluation.data import number, pair


def check(case):
    question = case.request.get("question", "").lower()
    objective = case.request["objective"]
    net = objective == "net_value" and "full-budget alternatives" in question and "at most one" in question
    blocks = objective == "max_confirmed_outcomes" and "at most one complete block" in question and "no partial" in question
    metrics = {pair(row): row for row in case.row["decision_metrics_json"]}
    if not (net or blocks):
        return ["reservation projection has no matching request"] if any(
            "reservation_projection" in row for row in metrics.values()) else None
    budget = number(case.request["budget_usd"])
    offers = {}
    for limit in case.data.tables["ad_limits"]:
        ad, scope = key = limit["ad_id"], limit["scope_id"]
        if (scope not in case.scopes or ad not in case.ads
                or case.data.ads[ad]["ad_source"] != "campaign" or case.data.scopes[scope]["eligible"] != 1
                or case.limit(ad, scope) != limit or limit.get("remaining_capacity") == 0):
            continue
        reason = limit["reason"]
        prefix = "Signed account finance terms for this full $" if net else "Signed indivisible booking for the next flight: $"
        if not reason.startswith(prefix):
            continue
        terms = reason.removeprefix(prefix)
        price = number(terms.split(" ", 1)[0])
        cap = case.data.scopes[scope]["max_spend_usd"]
        if (limit["max_spend_usd"] is None or price != number(limit["max_spend_usd"])
                or price <= 0 or price > budget or (cap is not None and price > number(cap)) or (net and price != budget)):
            continue
        historical = case.metrics(ad, scope)
        if historical.spend <= 0 or historical.outcomes is None or historical.meets is not True:
            continue
        outcomes = (historical.outcomes * price / historical.spend).to_integral_value(rounding=ROUND_FLOOR)
        if net:
            match = re.search(r"Contribution is \$([\d.]+) per qualifying order,.*before the per-order incentive\.", terms)
            if not match:
                continue
            contribution = number(match[1])
            value = outcomes * (contribution - number(case.request.get("incentive_cost_usd") or 0)) - price
            score = value
        else:
            contribution = value = None
            score = outcomes
        offers[key] = (price, outcomes, contribution, value, score, limit["limit_id"])

    def same(value, expected):
        return value is None if expected is None else number(value) == expected.quantize(
            Decimal(".01"), rounding=ROUND_HALF_EVEN)

    errors = []
    submitted = {key: row["reservation_projection"] for key, row in metrics.items() if "reservation_projection" in row}
    if set(submitted) != set(offers):
        errors.append("projected signed alternatives differ from the applicable settled quotes")
    for key in submitted.keys() & offers.keys():
        row = submitted[key]
        price, outcomes, unit, value, _, source = offers[key]
        if (row.get("status") != "projected" or row.get("source_id") != source
                or not same(row.get("price_usd"), price) or not same(row.get("qualifying_outcomes"), outcomes)
                or not same(row.get("contribution_per_outcome_usd"), unit) or not same(row.get("net_value_usd"), value)):
            errors.append(f"{'/'.join(key)} signed projection differs from price, settled outcomes or contribution terms")
    viable = {key: offer for key, offer in offers.items() if offer[4] > 0}
    winner = min(viable, key=lambda key: (-viable[key][4], viable[key][0], *key), default=None)
    expected = {winner: viable[winner][0]} if winner else {}
    actual = {pair(item): number(item["allocation_usd"]) for item in case.row["allocations_json"]}
    if expected != actual:
        errors.append("rollout does not book the strongest feasible positive signed reservation at its full price")
    return errors
