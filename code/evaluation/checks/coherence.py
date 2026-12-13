import re
from evaluation.data import number, pair, source_ids, visible


def check_placement_trace(case, trace):
    question = case.request.get("question", "")
    placement = r"\b(?:current|active|latest|live) (?:production |placement )?(?:handoff|trafficking note|sign-off)\b"
    if not re.search(placement, question, re.I):
        return []
    playback = re.search(r"\b(?:portion that (?:actually )?ran|same master|playback windows?|cuts? actually show)\b",
                         question, re.I)
    frames = {}
    for event in trace.get("events", []):
        summary = event.get("result_summary")
        if event.get("name") == "view_media" and isinstance(summary, dict) and summary.get("ok") is True:
            frames.setdefault(event["args"]["ad_id"], []).extend(summary.get("media_timestamps_ms", []))
    errors = []
    cited = source_ids(case.row)
    for allocation in case.row["allocations_json"]:
        ad, scope = pair(allocation)
        limit = case.limit(ad, scope)
        if not limit or limit["limit_id"] not in cited:
            errors.append(f"{ad}/{scope}: allocation lacks the effective placement approval citation")
        if not frames.get(ad):
            errors.append(f"{ad}/{scope}: allocation lacks successful inspection of the funded asset")
        elif playback:
            deliveries = {d["delivery_id"] for d in case.data.deliveries.values()
                          if d["ad_id"] == ad and d["scope_id"] == scope and visible(d, case.cutoff)}
            source_windows = [s for s in case.data.tables["video_segment_metrics"]
                              if s["delivery_id"] in deliveries and visible(s, case.cutoff)]
            if not any(start["segment_start_ms"] <= ms < start["segment_end_ms"]
                       for start in source_windows for ms in frames[ad] if type(ms) is int):
                errors.append(f"{ad}/{scope}: no inspected frame is inside the funded delivery's reported playback window")
    return errors


def check(case):
    funded = {a["ad_variant_id"] for a in case.row["allocations_json"]}
    rationale = case.row["rationale"]
    errors = []
    if funded:
        withheld = re.search(
            r"\brecommend\s+(?:leaving|keeping|holding)\s+(?:the\s+)?"
            r"\$\s*(\d[\d,]*(?:\.\d+)?)\b[^.!?]{0,60}\b(?:unallocated|unspent|uncommitted)\b", rationale, re.I)
        if withheld and number(withheld[1].replace(",", "")) == number(case.request["budget_usd"]):
            errors.append("rationale recommends withholding the full budget despite positive allocations")
    for match in re.finditer(r"\bfund(?:ed)?\s+(ad_\d+)\b", rationale, re.IGNORECASE):
        prefix = rationale[:match.start()]
        # A negated instruction is not an assertion of funding.
        if re.search(r"\b(?:not|never|don't|cannot|can't|avoid)\s+$", prefix, re.IGNORECASE):
            continue
        ad = match.group(1).lower()
        if ad not in funded:
            errors.append(f"rationale funds unallocated {ad}")
    errors.extend(_check_expansion(case))
    return errors


def _check_expansion(case):
    question = case.request.get("question", "")
    if not re.search(r"\bexpand\b[^.?!]{0,95}\b(?:new|extra|additional|more) (?:money|funds|budget|spend)\b",
                     question, re.I):
        return []
    by_scope, by_pair = {}, {}
    for allocation in case.row["allocations_json"]:
        ad, scope = pair(allocation)
        amount = number(allocation["allocation_usd"])
        by_scope[scope] = by_scope.get(scope, 0) + amount
        by_pair[ad, scope] = by_pair.get((ad, scope), 0) + amount
    rationale = case.row["rationale"]
    for claimed_scope in re.findall(r"\b(scope_\d+)\b[^.?!]{0,75}\b(?:can|could) (?:still )?expand\b",
                                   rationale, re.I):
        claimed_scope = claimed_scope.lower()
        maximum = case.data.scopes.get(claimed_scope, {}).get("max_spend_usd")
        if maximum is not None and by_scope.get(claimed_scope, 0) >= number(maximum):
            return [f"{claimed_scope}: rationale recommends expansion after the allocation reaches the scope cap"]
    prefix = "Additional spending room under current caps after these allocations is "
    for ad, scope, amount in re.findall(r"(ad_\d+) in (scope_\d+): (\d+(?:\.\d+)?) USD",
                                        rationale.partition(prefix)[2]):
        if (ad, scope) not in by_pair:
            return [f"{ad}/{scope}: reported headroom on an unfunded booking"]
        limits = []
        cap = case.data.scopes[scope]["max_spend_usd"]
        if cap is not None:
            limits.append(number(cap) - by_scope[scope])
        limit = case.limit(ad, scope)
        if limit and limit.get("remaining_capacity") == 0:
            limits.append(-by_pair[ad, scope])
        elif limit and limit["max_spend_usd"] is not None:
            limits.append(number(limit["max_spend_usd"]) - by_pair[ad, scope])
        if not limits or abs(number(amount) - max(0, min(limits))) >= number('0.01'):
            return [f"{ad}/{scope}: expansion room differs from applicable caps minus current allocations"]
    return []


def notes(case):
    has_proposal = any(c["status"] == "proposed" for c in case.row["comparisons_json"])
    if (has_proposal and re.search(r"\bcompleted\b", case.row["rationale"], re.IGNORECASE)) or any(c["status"] == "proposed" and re.search(r"\bcompleted\b", " ".join(
            v for v in c.values() if isinstance(v, str)), re.IGNORECASE)
           for c in case.row["comparisons_json"]):
        return ["C12: proposed test contains 'completed' wording; review semantics"]
    return []
