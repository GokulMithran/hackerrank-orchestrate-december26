from collections import defaultdict
from decimal import Decimal
import re

from evaluation.data import number, pair
from evaluation.checks import reservations


def check(case):
    signed = reservations.check(case)
    if signed is not None:
        return signed
    errors = []
    question = case.request.get("question", "")
    minimum = re.search(r"\b(?:require|need|needs) at least (\d+) confirmed\b", question, re.I)
    projections = {pair(metric): metric["booking_projection"] for metric in case.row["decision_metrics_json"]
                   if "booking_projection" in metric}
    combined = bool(re.search(r"\b(?:pooled|combined projected|account-wide)\b", question, re.I))
    projected_by_scope = defaultdict(lambda: [0, 0])
    for item in case.row["allocations_json"]:
        key = pair(item)
        m = case.metrics(*key)
        forecast = projections.get(key)
        if forecast and combined:
            entries = [(p["secondary_numerator"], p["secondary_denominator"]) for p in forecast]
            stated = {Decimal(n.replace(",", "")) for n in re.findall(r"(?<![\w])\d[\d,]*(?:\.\d+)?", question)}
            if (sum(number(p["allocation_usd"]) for p in forecast) != number(item["allocation_usd"])
                    or any(p.get("source_id") != case.case_id or p.get("status") != "projected"
                           or any(number(p[f]) not in stated for f in ("allocation_usd", "qualifying_outcomes",
                                                                      "secondary_numerator", "secondary_denominator"))
                           for p in forecast)
                    or any(not 0 <= n <= d or d == 0 for n, d in entries)):
                errors.append(f"{'/'.join(key)} has an unsupported booking forecast")
            for n, d in entries:
                projected_by_scope[key[1]][0] += n
                projected_by_scope[key[1]][1] += d
        if (m.primary is None or m.primary_status != "confirmed" or m.secondary_status != "confirmed"
                or (m.meets is not True and not (forecast and combined))):
            errors.append(f"{'/'.join(key)} funded with undefined/pending primary or failing/pending secondary")
        if minimum and (m.outcomes is None or m.outcomes < int(minimum[1])):
            errors.append(f"{'/'.join(key)} does not meet the stated confirmed-outcome minimum")
        if case.request["objective"] == "net_value" and m.primary is not None and m.primary <= 0:
            errors.append(f"{'/'.join(key)} funded with nonpositive historical net contribution")
    if projected_by_scope:
        if len(projections) != len(case.row["allocations_json"]):
            errors.append("a pooled booking requires projections for every funded placement")
        limit = number(case.request["secondary_limit_pct"])
        operator = case.request["secondary_operator"]
        def passes(n, d, threshold):
            return 100 * n <= d * threshold if operator == "<=" else 100 * n >= d * threshold
        n = sum(x[0] for x in projected_by_scope.values())
        d = sum(x[1] for x in projected_by_scope.values())
        if not passes(n, d, limit):
            errors.append("pooled booking forecast violates the secondary limit")
        per_market = re.search(r"(\d+(?:\.\d+)?)%\s+[^.!?]{0,60}\bcap in every funded market", question, re.I)
        if per_market and any(not passes(n, d, Decimal(per_market[1])) for n, d in projected_by_scope.values()):
            errors.append("booking forecast violates the per-market secondary limit")
    return errors
