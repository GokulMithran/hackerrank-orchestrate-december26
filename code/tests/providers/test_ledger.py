import threading
from decimal import Decimal

import pytest

from providers.base import Usage
from providers.ledger import BudgetExceeded, Ledger, price_usage

CEIL = {"pilot": Decimal("0.50"), "dev": Decimal("2.00"), "final": Decimal("5.00"), "eval": Decimal("1.50")}


def make(tmp_path, **kw):
    return Ledger(tmp_path / "ledger.jsonl", ceilings=CEIL, global_ceiling=Decimal("9.00"),
                  per_case_ceiling=kw.get("per_case", Decimal("0.03")))


def test_reserve_refuses_over_run_ceiling(tmp_path):
    led = make(tmp_path, per_case=Decimal("1"))
    led.reserve("pilot", "c1", Decimal("0.40"))
    with pytest.raises(BudgetExceeded):
        led.reserve("pilot", "c2", Decimal("0.20"))


def test_reserve_refuses_over_case_ceiling(tmp_path):
    led = make(tmp_path)
    led.reserve("final", "c1", Decimal("0.02"))
    with pytest.raises(BudgetExceeded):
        led.reserve("final", "c1", Decimal("0.02"))


def test_reserve_refuses_over_global_ceiling(tmp_path):
    led = Ledger(tmp_path / "l.jsonl", ceilings=CEIL, global_ceiling=Decimal("0.10"), per_case_ceiling=Decimal("1"))
    led.reserve("dev", "c1", Decimal("0.08"))
    with pytest.raises(BudgetExceeded):
        led.reserve("final", "c2", Decimal("0.05"))


def test_concurrent_reservations_never_exceed(tmp_path):
    led = make(tmp_path, per_case=Decimal("1"))
    ok = []

    def worker(i):
        try:
            led.reserve("pilot", f"c{i}", Decimal("0.06"))
            ok.append(i)
        except BudgetExceeded:
            pass

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(ok) == 8  # 8 * 0.06 = 0.48 <= 0.50; the 9th would be 0.54


def test_settle_uses_actual_usage(tmp_path):
    led = make(tmp_path)
    r = led.reserve("final", "c1", Decimal("0.02"))
    u = Usage(input_tokens=10_000, output_tokens=2_000, cache_creation_input_tokens=4_000, cache_read_input_tokens=20_000)
    cost = led.settle(r, u, model="claude-haiku-5-5")
    # 10k*0.10 + 4k*0.125 + 20k*0.01 + 2k*0.50 per MTok
    assert cost == Decimal("0.0027")
    t = led.totals()
    assert t["final"]["spent"] == Decimal("0.0027") and t["final"]["reserved"] == Decimal("0")


def test_persists_across_instances(tmp_path):
    led = make(tmp_path)
    r = led.reserve("dev", "c1", Decimal("0.02"))
    led.settle(r, Usage(input_tokens=100_000 - 1, output_tokens=0), model="claude-haiku-5-5")
    led2 = make(tmp_path)
    assert led2.totals()["dev"]["spent"] == Decimal("0.0099999")
    assert led2.totals()["dev"]["calls"] == 1


def test_existing_instances_share_budget_and_releases_survive_restart(tmp_path):
    first = make(tmp_path, per_case=Decimal("1"))
    second = make(tmp_path, per_case=Decimal("1"))
    reservation = first.reserve("pilot", "c1", Decimal("0.40"))
    with pytest.raises(BudgetExceeded):
        second.reserve("pilot", "c2", Decimal("0.20"))
    first.release(reservation)
    assert second.totals()["pilot"]["calls"] == 0
    second.reserve("pilot", "c2", Decimal("0.20"))


def test_unsettled_reservation_counts_after_restart(tmp_path):
    led = make(tmp_path, per_case=Decimal("1"))
    led.reserve("pilot", "c1", Decimal("0.45"))     # crash before settle
    led2 = make(tmp_path, per_case=Decimal("1"))
    with pytest.raises(BudgetExceeded):
        led2.reserve("pilot", "c2", Decimal("0.10"))


def test_over_100k_prompt_uses_high_tier():
    u = Usage(input_tokens=90_000, output_tokens=1_000, cache_read_input_tokens=20_000)
    # prompt = 110k > 100k -> high tier: 90k*0.50 + 20k*0.05 + 1k*2.50 per MTok
    assert price_usage("claude-haiku-5-5", u) == Decimal("0.0485")


def test_unknown_model_price_refused():
    with pytest.raises(KeyError):
        price_usage("unknown-model", Usage(input_tokens=1, output_tokens=1))
