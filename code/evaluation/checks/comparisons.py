from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
import re
from evaluation.data import number, visible
from evaluation.checks.metrics import matches


def check(case):
    errors = _check_settlement_gate(case)
    available = number(case.request["budget_usd"]) - sum(
        (number(a["allocation_usd"]) for a in case.row["allocations_json"]), Decimal(0))
    for item in case.row["comparisons_json"]:
        if item["status"] == "analyzed":
            comparison = item.get("comparison_id")
            rows = [r for r in case.data.tables["ab_tests"] if r["comparison_id"] == comparison]
            if not rows:
                errors.append(f"{comparison}: comparison does not exist")
                continue
            expected = {r["arm_id"] for r in rows}
            if set(item["arms"]) != expected or len(item["arms"]) != len(expected):
                errors.append(f"{comparison}: must include all recorded arms exactly once")
            if any(not visible(r, case.cutoff) or not case.belongs("ab_tests", r) for r in rows):
                errors.append(f"{comparison}: comparison is future-dated or outside this case")
                continue
            if "arm_results" in item:
                errors.extend(_check_arm_results(case, comparison, rows, item["arm_results"]))
            design = " ".join(r.get("assignment_method", "") + " " + r.get("changed_element", "") for r in rows)
            if (re.search(r"\b(?:audience expansion|unlinked roster|different advertised|"
                          r"cup composition and featured flavor|cannot clear household overlap|"
                          r"CTA difference|contains repeat shoppers)\b", design, re.I)
                    and re.search(r"\b(?:alone caused|alone drove|isolated (?:causal )?effect|"
                                  r"proved (?:that )?the .* caused)\b", item.get("finding", ""), re.I)):
                errors.append(f"{comparison}: finding attributes a change to one element despite recorded confounding")
        else:
            if "comparison_id" not in item or item["comparison_id"] is not None:
                errors.append("proposed comparison_id must be null")
            if not isinstance(item.get("decision_rule"), str) or not item["decision_rule"].strip():
                errors.append("proposed test requires a non-empty decision_rule")
            fields = ("estimated_cost_usd", "available_for_test_usd", "fits_budget")
            if any(f in item for f in fields):
                if any(item.get(f) is None for f in fields):
                    errors.append("test feasibility requires cost, available budget and fits_budget")
                    continue
                cost, stated = number(item[fields[0]]), number(item[fields[1]])
                if cost < 0 or stated < 0 or abs(stated - available) > Decimal("0.01"):
                    errors.append("test cost/available budget is negative or available differs from rollout remainder")
                if item["fits_budget"] is not (cost <= stated):
                    errors.append("fits_budget contradicts estimated cost <= available budget")
            if "test_terms" in item:
                errors.extend(_check_test_terms(case, item))
    return errors


def _check_settlement_gate(case):
    proposals = [item for item in case.row["comparisons_json"] if item["status"] == "proposed"]
    if not proposals:
        return []
    question = case.request.get("question", "")
    match = re.search(r"\bfor (ad_\d+) only if (?:the )?current cohort has (?:a )?settled count of (zero|0)\b",
                      question, re.I)
    if not match:
        return []
    ad = match[1].lower()
    scopes = {d["scope_id"] for d in case.data.deliveries.values()
              if d["ad_id"] == ad and d["scope_id"] in case.scopes and visible(d, case.cutoff)
              and case.data.scopes[d["scope_id"]]["eligible"] == 1}
    if not scopes or any(case.metrics(ad, scope).outcomes != 0 for scope in scopes):
        return [f"{ad}: proposed follow-up requires a confirmed zero count in the eligible cohort"]
    contradicted = r"\b(?:not a settled zero|still unsettled|still pending|remains unsettled)\b"
    if any(re.search(contradicted, text, re.I) for text in (
            case.row["rationale"], *(item.get("decision_rule") or "" for item in proposals))):
        return [f"{ad}: proposed follow-up or rationale contradicts the confirmed zero count"]
    return []


def _check_arm_results(case, comparison, rows, results):
    arms = defaultdict(list)
    for row in rows:
        arms[row["arm_id"]].append(row["delivery_id"])
    if not isinstance(results, list) or len(results) != len(arms) or {r.get("arm_id") for r in results} != set(arms):
        return [f"{comparison}: structured results must cover every arm once"]
    errors = []
    for result in results:
        arm = result["arm_id"]
        ids = arms[arm]
        deliveries = [case.data.deliveries[d] for d in ids]
        if any(not visible(delivery, case.cutoff) for delivery in deliveries):
            errors.append(f"{comparison}/{arm}: arm delivery is later than the cutoff")
            continue
        m = case.metrics_for_deliveries(deliveries)
        if (sorted(result["delivery_ids"]) != sorted(ids)
                or not matches(result.get("spend_usd"), m.spend)
                or not matches(result.get("qualifying_outcomes"), m.outcomes)
                or result["primary"]["status"] != m.primary_status
                or result["primary"]["name"] != case.request["objective"]
                or not matches(result["primary"]["value"], m.primary)
                or result["secondary"]["name"] != case.request["secondary_metric"]
                or result["secondary"]["status"] != m.secondary_status
                or result["secondary"]["meets_limit"] is not m.meets
                or not matches(result["secondary"]["value"], m.secondary)):
            errors.append(f"{comparison}/{arm}: arm deliveries, counts or metric values differ from source records")
    return errors


def _check_test_terms(case, item):
    t = item["test_terms"]
    errors = []
    if t["arms"] != len(item["arms"]):
        errors.append("test terms have a different arm count than the proposed design")
    if t.get("price_per_arm") is not None:
        price, fee = number(t["price_per_arm"]), number(t["fees"])
        if price < 0 or fee < 0 or number(item["estimated_cost_usd"]) != t["arms"] * price + fee:
            errors.append("test estimate differs from both arms plus fees")
        stated = {Decimal(p.replace(",", "")) for p in
                  re.findall(r"\$\s*(\d[\d,]*(?:\.\d+)?)", case.request.get("question", ""))}
        if stated and (price not in stated or (fee and fee not in stated)):
            errors.append("test terms contain prices absent from the request")
    if t.get("result_deadline"):
        deadline = date.fromisoformat(t["result_deadline"])
        if t.get("delivery_days") is not None and t.get("reporting_days") is not None:
            days = t["delivery_days"] + t["reporting_days"]
            if min(t["delivery_days"], t["reporting_days"]) < 0:
                errors.append("test duration cannot be negative")
            fits = date.fromisoformat(case.cutoff) + timedelta(days=days) <= deadline
            if item.get("fits_deadline") is not fits:
                errors.append("fits_deadline contradicts delivery plus reporting time")
    elif "fits_deadline" in item:
        errors.append("test feasibility gives a deadline verdict without a result deadline")
    return errors
