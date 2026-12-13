"""Explicit policy economics, with integer projected outcomes."""
from decimal import Decimal, ROUND_FLOOR
import re

from contracts.models import EconomicsSpec, ReservationProjection


def signed_reservation_kind(request):
    question = request.question.lower()
    if request.objective == "net_value" and "full-budget alternatives" in question and "at most one" in question:
        return "net"
    if request.objective == "max_confirmed_outcomes" and "at most one complete block" in question and "no partial" in question:
        return "outcomes"
    return None


def signed_projection(request, kind, candidate, limit):
    if limit is None or limit.max_spend is None or limit.max_spend <= 0:
        return None
    reason = limit.reason
    if kind == "net":
        signed = re.match(
            r"Signed account finance terms for this full \$(\d+(?:\.\d{1,2})?) booking\. "
            r"Contribution is \$(\d+(?:\.\d{1,2})?) per qualifying order, "
            r"after merchandise and fulfillment costs and before the per-order incentive\.", reason)
    else:
        signed = re.match(r"Signed indivisible booking for the next flight: \$(\d+(?:\.\d{1,2})?) total\b", reason)
    if signed is None:
        return None
    price = Decimal(signed[1])
    if price != limit.max_spend or (kind == "net" and price != request.budget):
        return None
    outcomes = int((price * candidate.outcomes / candidate.spend).to_integral_value(rounding=ROUND_FLOOR))
    contribution = Decimal(signed[2]) if kind == "net" else None
    incentive = request.incentive_cost or Decimal(0)
    net = outcomes * (contribution - incentive) - price if contribution is not None else None
    return ReservationProjection(candidate.ad_id, candidate.scope_id, limit.limit_id, price, outcomes, contribution, net)


def project(spec: EconomicsSpec, cand, price: Decimal) -> Decimal:
    if price < 0 or cand.spend <= 0 or cand.outcomes is None:
        raise ValueError("Projection requires nonnegative price and settled outcomes with positive spend")
    outcomes = (price * cand.outcomes / cand.spend).to_integral_value(rounding=ROUND_FLOOR)
    return outcomes * (spec.value_per_outcome - spec.incentive_per_outcome) - price
