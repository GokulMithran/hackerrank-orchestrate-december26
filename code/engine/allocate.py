"""Deterministic allocation with explicit, typed request-policy constraints.

Scope caps are shared across ads; ad limits apply to their recorded (scope, ad)
pair, never to unrelated scopes. Positive fulfillment capacity is informational:
the supplied contract gives no authoritative capacity-to-spend conversion.
"""
from collections import defaultdict
from decimal import Decimal, ROUND_FLOOR
from itertools import combinations
import re

from contracts.models import Allocation, RequestPolicy, SolveResult
from engine.economics import project, signed_projection, signed_reservation_kind
from engine.limits import current_cap
from engine.metrics import meets

NULL_SCOPE_CAP_MEANS_UNBOOKABLE = False
EXPLICIT_LOCAL_CAP = re.compile(r"(\d+(?:\.\d+)?)%\s+[^.!?]{0,60}\bcap in every funded (?:market|scope)\b", re.I)


def _scope_cap(scope, budget):
    if scope.max_spend is not None:
        return scope.max_spend
    return Decimal(0) if NULL_SCOPE_CAP_MEANS_UNBOOKABLE else budget


def _allowed(ctx, cand, policy, bundled=False, reservation=False):
    scope = next((s for s in ctx.scopes if s.scope_id == cand.scope_id), None)
    ad = ctx.ads.get(cand.ad_id)
    if (scope is None or scope.case_id != ctx.request.case_id or scope.eligible is not True
            or ad is None or ad.ad_source != "campaign" or ad.campaign_id != ctx.request.campaign_id
            or cand.scope_id in policy.closed_scope_ids or cand.ad_id in policy.excluded_ad_ids):
        return False
    visible = {d.delivery_id for d in ctx.deliveries if d.delivery_date <= ctx.request.as_of
               and d.ad_id == cand.ad_id and d.scope_id == cand.scope_id}
    if not cand.delivery_ids or not set(cand.delivery_ids) <= visible:
        return False
    # A bundle is checked on its projected pooled secondary, but still requires settled evidence.
    if bundled:
        if (cand.primary.status != "confirmed" or cand.primary.value is None
                or cand.secondary.status != "confirmed" or cand.rank_value is None
                or any(b != "secondary_fails_limit" for b in cand.blockers)):
            return False
    elif reservation:
        if (cand.outcomes is None or cand.spend <= 0 or cand.secondary.meets_limit is not True
                or any(b != "primary_unavailable" for b in cand.blockers)):
            return False
    elif not cand.fundable or cand.primary.status != "confirmed" or cand.secondary.meets_limit is not True:
        return False
    if policy.min_outcomes is not None and (cand.outcomes is None or cand.outcomes < policy.min_outcomes):
        return False
    worst = policy.worst_case
    if worst and (worst.ad_id is None or worst.ad_id == cand.ad_id):
        if worst.denominator <= 0 or min(worst.adjudicated_adverse, worst.unresolved) < 0:
            return False
        if not meets(Decimal(100) * (worst.adjudicated_adverse + worst.unresolved),
                     ctx.request.secondary_operator, ctx.request.secondary_limit_pct * worst.denominator):
            return False
    if not bundled and policy.per_scope_secondary_limit_pct is not None:
        sec = cand.secondary
        if sec.numerator is None or not sec.denominator or not meets(
                Decimal(100) * sec.numerator, ctx.request.secondary_operator,
                policy.per_scope_secondary_limit_pct * sec.denominator):
            return False
    return True


def _fits(ctx, amounts, limits):
    scopes = {s.scope_id: s for s in ctx.scopes}
    by_scope = defaultdict(Decimal)
    total = Decimal(0)
    for (ad_id, scope_id), amount in amounts.items():
        if amount < 0 or scope_id not in scopes:
            return False
        by_scope[scope_id] += amount
        total += amount
        cap = current_cap(limits, scope_id, ad_id)
        if cap is not None and amount > cap:
            return False
    return total <= ctx.request.budget and all(
        amount <= _scope_cap(scopes[sid], ctx.request.budget) for sid, amount in by_scope.items())


def funded_booking_headroom(ctx, allocations, limits):
    """Room under explicit current caps after this allocation, before applying a new budget."""
    scopes = {scope.scope_id: scope for scope in ctx.scopes}
    rollout_by_scope = defaultdict(Decimal)
    rollout_by_pair = defaultdict(Decimal)
    for allocation in allocations:
        rollout_by_scope[allocation.scope_id] += allocation.amount
        rollout_by_pair[allocation.ad_id, allocation.scope_id] += allocation.amount
    current = [limit for limit in limits
               if limit.effective_on <= ctx.request.as_of and limit.reported_on <= ctx.request.as_of]
    result = {}
    for ad_id, scope_id in rollout_by_pair:
        maximum = scopes[scope_id].max_spend
        limit = current_cap(current, scope_id, ad_id)
        room = []
        if maximum is not None or NULL_SCOPE_CAP_MEANS_UNBOOKABLE:
            room.append((maximum or Decimal(0)) - rollout_by_scope[scope_id])
        if limit is not None:
            room.append(limit - rollout_by_pair[ad_id, scope_id])
        result[ad_id, scope_id] = (max(Decimal(0), min(room)).quantize(Decimal('0.01'), rounding=ROUND_FLOOR)
                                   if room else None)
    return result


def _bundle_solve(ctx, cands, limits, policy):
    by_pair = {(c.ad_id, c.scope_id): c for c in cands if _allowed(ctx, c, policy, bundled=True)}
    options = sorted(policy.options, key=lambda o: o.name)
    if len({o.name for o in options}) != len(options):
        raise ValueError("Booking option names must be unique")
    best_score = (Decimal(0), Decimal(0))
    best_amounts, best_names, best_items = {}, (), ()
    has_overlap = bool(re.search(r"\bbundle overlaps?\b", ctx.request.question, re.I))
    local_cap_match = EXPLICIT_LOCAL_CAP.search(ctx.request.question)
    local_cap = Decimal(local_cap_match[1]) if local_cap_match else None
    for size in range(1, len(options) + 1):
        for subset in combinations(options, size):
            names = {o.name for o in subset}
            if any(names.intersection(o.excludes) for o in subset):
                continue
            if has_overlap:
                pairs = [(item.ad_id, item.scope_id) for option in subset for item in option.items]
                if len(pairs) != len(set(pairs)):
                    continue
            amounts = defaultdict(Decimal)
            by_scope = defaultdict(lambda: [0, 0])
            count = numerator = denominator = 0
            valid = True
            for option in subset:
                if not option.items:
                    valid = False
                for item in option.items:
                    if ((item.ad_id, item.scope_id) not in by_pair or item.spend <= 0 or item.outcomes < 0
                            or item.adverse is None or item.adverse_denominator is None
                            or not 0 <= item.adverse <= item.adverse_denominator or item.adverse_denominator <= 0):
                        valid = False
                        break
                    amounts[item.ad_id, item.scope_id] += item.spend
                    count += item.outcomes
                    numerator += item.adverse
                    denominator += item.adverse_denominator
                    by_scope[item.scope_id][0] += item.adverse
                    by_scope[item.scope_id][1] += item.adverse_denominator
            if not valid or not denominator or not _fits(ctx, amounts, limits):
                continue
            if not meets(Decimal(100) * numerator, ctx.request.secondary_operator,
                         ctx.request.secondary_limit_pct * denominator):
                continue
            if local_cap is not None and any(Decimal(100) * n > local_cap * d for n, d in by_scope.values()):
                continue
            if policy.per_scope_secondary_limit_pct is not None and any(
                    not meets(Decimal(100) * n, ctx.request.secondary_operator,
                              policy.per_scope_secondary_limit_pct * d) for n, d in by_scope.values()):
                continue
            spend = sum(amounts.values(), Decimal(0))
            score = (Decimal(count), -spend)
            if policy.economics:
                spec = policy.economics
                score = (count * (spec.value_per_outcome - spec.incentive_per_outcome) - spend, -spend)
                if spec.mutually_exclusive and len(subset) > 1:
                    continue
            if score > best_score:
                best_score, best_amounts = score, amounts
                best_names = tuple(o.name for o in subset)
                best_items = tuple(item for option in subset for item in option.items)
    allocations = tuple(Allocation(ad, scope, amount) for (ad, scope), amount in sorted(best_amounts.items()))
    spent = sum((a.amount for a in allocations), Decimal(0))
    return SolveResult(allocations, ctx.request.budget - spent,
                       ("Enumerated indivisible options with pooled projected secondary checks.",),
                       "; ".join(best_names) or None, best_items)


def _economic_bookings(ctx, cands, limits, policy):
    spec = policy.economics
    candidates = {(c.ad_id, c.scope_id): c for c in cands if _allowed(ctx, c, policy)}
    offers = []
    for ad, scope, price in spec.reservation_prices:
        cand = candidates.get((ad, scope))
        if cand is not None and price > 0 and _fits(ctx, {(ad, scope): price}, limits):
            value = (price * cand.outcomes / cand.spend).to_integral_value(rounding=ROUND_FLOOR)
            if ctx.request.objective == "net_value" or (spec.value_per_outcome > 0 and ctx.request.objective != "max_confirmed_outcomes"):
                value = project(spec, cand, price)
            if value > 0:
                offers.append((ad, scope, price, value))
    best_score, best = (Decimal(0), Decimal(0)), {}
    for size in range(1, (min(1, len(offers)) if spec.mutually_exclusive else len(offers)) + 1):
        for subset in combinations(offers, size):
            if len({(o[0], o[1]) for o in subset}) != len(subset):
                continue
            amounts = {(ad, scope): price for ad, scope, price, _ in subset}
            score = (sum((o[3] for o in subset), Decimal(0)), -sum(amounts.values(), Decimal(0)))
            if _fits(ctx, amounts, limits) and score > best_score:
                best_score, best = score, amounts
    allocations = tuple(Allocation(ad, scope, price) for (ad, scope), price in sorted(best.items()))
    return SolveResult(allocations, ctx.request.budget - sum(best.values(), Decimal(0)),
                       ("Ranked indivisible reservations by the requested projected outcome or net contribution.",),
                       "; ".join(ad + "/" + scope for ad, scope in sorted(best)) or None)


def _signed_reservations(ctx, cands, limits, policy, kind):
    current = {(limit.ad_id, limit.scope_id): limit for limit in limits if limit.role == "current"}
    offers = []
    for candidate in cands:
        if not _allowed(ctx, candidate, policy, reservation=True):
            continue
        pair = candidate.ad_id, candidate.scope_id
        projection = signed_projection(ctx.request, kind, candidate, current.get(pair))
        if projection and _fits(ctx, {pair: projection.price}, limits):
            offers.append(projection)

    def score(offer):
        return (-(offer.net_value if kind == "net" else offer.outcomes),
                offer.price, offer.ad_id, offer.scope_id)

    offers.sort(key=score)
    best = offers[0] if offers and score(offers[0])[0] < 0 else None
    allocations = (Allocation(best.ad_id, best.scope_id, best.price),) if best else ()
    available = ctx.request.budget - (best.price if best else Decimal(0))
    return SolveResult(allocations, available, ("Compared current signed indivisible offers.",),
                       best.source_id if best else None, reservations=tuple(offers))


def solve(ctx, cands, limits, policy: RequestPolicy) -> SolveResult:
    if not ctx.request.budget.is_finite() or ctx.request.budget < 0:
        raise ValueError("Budget must be finite and nonnegative")
    # Ignore any accidentally supplied future/unreported limit even for direct API callers.
    limits = [r for r in limits if r.reported_on <= ctx.request.as_of and r.effective_on <= ctx.request.as_of]
    if kind := signed_reservation_kind(ctx.request):
        return _signed_reservations(ctx, cands, limits, policy, kind)
    if policy.options:
        return _bundle_solve(ctx, cands, limits, policy)
    if policy.economics and policy.economics.reservation_prices:
        return _economic_bookings(ctx, cands, limits, policy)
    eligible = [c for c in cands if _allowed(ctx, c, policy)]

    def rank(c):
        if policy.economics:
            spec = policy.economics
            if c.outcomes is None or c.spend <= 0:
                return Decimal("-Infinity")
            return (c.outcomes * (spec.value_per_outcome - spec.incentive_per_outcome) - c.spend) / c.spend
        return c.rank_value if c.rank_value is not None else Decimal("-Infinity")

    def key(c):
        sec = c.secondary
        margin = (sec.limit - sec.value if sec.operator == "<=" else sec.value - sec.limit)
        return -rank(c), -margin, c.ad_id, c.scope_id

    eligible.sort(key=key)
    scopes = {s.scope_id: s for s in ctx.scopes}
    scope_spend, pair_spend = defaultdict(Decimal), defaultdict(Decimal)
    remaining = ctx.request.budget
    allocations, notes = [], []
    for cand in eligible:
        if remaining <= 0:
            break
        if (policy.economics or ctx.request.objective in ("net_value", "max_confirmed_outcomes")) and rank(cand) <= 0:
            continue
        scope = scopes[cand.scope_id]
        cap = current_cap(limits, cand.scope_id, cand.ad_id)
        pair = (cand.ad_id, cand.scope_id)
        amount = min(remaining, _scope_cap(scope, ctx.request.budget) - scope_spend[cand.scope_id],
                     remaining if cap is None else cap - pair_spend[pair])
        amount = amount.quantize(Decimal("0.01"), rounding=ROUND_FLOOR)
        if amount <= 0:
            continue
        allocations.append(Allocation(cand.ad_id, cand.scope_id, amount))
        scope_spend[cand.scope_id] += amount
        pair_spend[pair] += amount
        remaining -= amount
        if scope.max_spend is None:
            notes.append(cand.scope_id + ": cap_source=ad_limit_or_budget")
        if policy.economics and policy.economics.mutually_exclusive:
            break
    return SolveResult(tuple(allocations), remaining, tuple(notes))
