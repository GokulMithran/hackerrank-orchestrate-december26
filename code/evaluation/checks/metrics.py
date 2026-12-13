from decimal import Decimal, ROUND_HALF_UP
from evaluation.data import number, pair


def matches(actual, expected):
    if actual is None or expected is None:
        return actual is None and expected is None
    rounded = expected.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return abs(number(actual) - rounded) <= Decimal("0.01")


def check(case):
    errors = []
    for item in case.row["decision_metrics_json"]:
        key = pair(item)
        m = case.metrics(*key)
        prefix = "/".join(key)
        for field, value, status, name in (
            ("primary", m.primary, m.primary_status, case.request["objective"]),
            ("secondary", m.secondary, m.secondary_status, case.request["secondary_metric"]),
        ):
            reported = item[field]
            if reported["name"] != name:
                errors.append(f"{prefix} {field}: metric name does not match request")
            if not matches(reported["value"], value):
                errors.append(f"{prefix} {field}: {reported['value']} != pooled value {value}")
            if reported["status"] != status:
                errors.append(f"{prefix} {field}: status {reported['status']} != {status}")
        secondary = item["secondary"]
        if secondary["operator"] != case.request["secondary_operator"] or number(secondary["limit"]) != number(case.request["secondary_limit_pct"]):
            errors.append(f"{prefix}: secondary operator/limit differs from request")
        if secondary["meets_limit"] is not m.meets or (secondary["status"] == "pending" and secondary["meets_limit"] is True):
            errors.append(f"{prefix}: meets_limit differs from unrounded evidence ({m.meets})")
        for field, expected in (("numerator", m.numerator), ("denominator", m.denominator)):
            if field in secondary and not matches(secondary[field], expected):
                errors.append(f"{prefix}: secondary {field} differs from pooled evidence")
    return errors
