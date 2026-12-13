from evaluation.data import number, pair


def check(case):
    errors = []
    for item in case.row["decision_metrics_json"]:
        key = pair(item)
        metrics = case.metrics(*key)
        for field, expected in (("spend_usd", metrics.spend), ("qualifying_outcomes", metrics.outcomes)):
            if field in item:
                actual = item[field]
                if (actual is None) != (expected is None) or (actual is not None and number(actual) != expected):
                    errors.append(f"{'/'.join(key)} {field}: {actual} != latest-visible pooled {expected}")
    return errors
