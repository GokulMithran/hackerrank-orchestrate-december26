from tools.gate import evaluate

FP = {"model": "m", "code": "abc"}


def traces(n, degraded=0, cost=0.004, fp=FP):
    return [{"case_id": f"c{i}", "degraded": i < degraded, "cost_usd": cost, "llm_calls": 2, "fingerprint": fp} for i in range(n)]


def verdicts(n, crit=0, sem=0):
    return [{"case_id": f"c{i}", "critical_failures": ["C2: over"] if i < crit else [],
             "verdict": "fail" if i < crit else "pass",
             "semantic_verdict": "fail" if crit <= i < crit + sem else "pass",
             "semantic_notes": ["x"] if crit <= i < crit + sem else []} for i in range(n)]


def by_name(conds):
    return {c.name: c.ok for c in conds}


def test_all_good_opens_gate():
    cs = evaluate(traces(30), verdicts(30), pytest_ok=True, sample_regression_ok=True, final_cases=500)
    assert all(c.ok for c in cs)


def test_single_critical_failure_closes_gate_even_if_semantic_high():
    cs = evaluate(traces(30), verdicts(100, crit=1), pytest_ok=True, sample_regression_ok=True, final_cases=500)
    assert by_name(cs)["critical invariants 100%"] is False


def test_fallback_rate_over_10pct_closes():
    cs = evaluate(traces(30, degraded=4), verdicts(30), pytest_ok=True, sample_regression_ok=True, final_cases=500)
    assert by_name(cs)["pilot fallback <= 10%"] is False


def test_projected_cost_over_cap_closes():
    # 0.008 * 500 * 1.3 = 5.20 > 5
    cs = evaluate(traces(30, cost=0.008), verdicts(30), pytest_ok=True, sample_regression_ok=True, final_cases=500)
    assert by_name(cs)["projected final cost <= $5"] is False


def test_mixed_or_dirty_fingerprint_closes():
    t = traces(29) + traces(1, fp={"model": "m", "code": "abc+dirty"})
    cs = evaluate(t, verdicts(30), pytest_ok=True, sample_regression_ok=True, final_cases=500)
    assert by_name(cs)["config frozen (one fingerprint, clean tree)"] is False


def test_semantic_below_95_closes():
    cs = evaluate(traces(30), verdicts(30, sem=2), pytest_ok=True, sample_regression_ok=True, final_cases=500)
    assert by_name(cs)["semantic checks >= 95%"] is False


def test_missing_semantic_judgments_and_unmatched_verdicts_close_gate():
    review = verdicts(2)
    for item in review:
        item.pop("semantic_verdict")
    review[0]["case_id"] = "other"
    checks = by_name(evaluate(traces(2), review, pytest_ok=True, sample_regression_ok=True, final_cases=500))
    assert checks["semantic checks >= 95%"] is False
    assert checks["critical invariants 100%"] is False
