from __future__ import annotations

from datetime import date

import numpy as np

from trader.f3 import coin_on, due_4b, due_8b, norm_symbol, sleeve_weights, weights_4b, weights_8b
from trader.live.rebalance import plan


def test_coin_signal_needs_full_history_and_compares_to_the_average() -> None:
    assert coin_on([1.0] * 10) is None
    assert coin_on(list(range(1, 141))) is True
    assert coin_on(list(range(140, 0, -1))) is False


def test_8b_weights_match_the_backtest() -> None:
    assert weights_8b({"BTC/USD": True, "ETH/USD": True}) == {"BTC/USD": 0.125, "ETH/USD": 0.125, "SPY": 0.75}
    assert weights_8b({"BTC/USD": False, "ETH/USD": True}) == {"ETH/USD": 0.125, "SPY": 0.75}  # rest stays cash


def test_sleeve_levers_up_when_calm_and_down_when_stormy() -> None:
    rng = np.random.default_rng(1)
    calm = 100 * np.exp(np.cumsum(rng.normal(0, 0.005, 30)))    # ~8% a year -> capped at 2x
    storm = 100 * np.exp(np.cumsum(rng.normal(0, 0.04, 30)))    # ~63% a year -> mostly BIL
    c, s = sleeve_weights(calm), sleeve_weights(storm)
    assert c == {"SSO": 1.0, "SPY": 0.0}
    vol = float(np.std(np.diff(np.log(storm[-21:]))) * np.sqrt(252))
    assert vol > 0.25 and abs(s["SPY"] - 0.25 / vol) < 1e-9 and abs(sum(s.values()) - 1) < 1e-9


def test_4b_is_half_momentum_half_sleeve() -> None:
    picks = {f"S{i}": 0.05 for i in range(20)}
    w = weights_4b(picks, {"SPY": 0.6, "BIL": 0.4})
    assert abs(sum(w.values()) - 1) < 1e-9 and w["SPY"] == 0.3 and w["S0"] == 0.025


def test_8b_trades_on_signal_flip_and_monthly() -> None:
    on = {"BTC/USD": True, "ETH/USD": False}
    assert due_8b(set(), None, on, date(2026, 12, 2))[0]
    assert due_8b({"SPY"}, date(2026, 12, 1), on, date(2026, 12, 2))[0]                    # BTC should be held
    assert not due_8b({"SPY", "BTC/USD"}, date(2026, 12, 1), on, date(2026, 12, 2))[0]
    assert due_8b({"SPY", "BTC/USD"}, date(2026, 11, 30), on, date(2026, 12, 1))[0]        # new month


def test_4b_trades_once_a_week() -> None:
    assert due_4b(set(), None, date(2026, 12, 2))[0]
    assert not due_4b({"SPY"}, date(2026, 11, 30), date(2026, 12, 2))[0]   # same ISO week (Mon -> Wed)
    assert due_4b({"SPY"}, date(2026, 11, 27), date(2026, 11, 30))[0]      # Fri -> next Mon


def test_crypto_positions_map_to_order_symbols() -> None:
    assert norm_symbol({"symbol": "BTCUSD", "asset_class": "crypto"}) == "BTC/USD"
    assert norm_symbol({"symbol": "SPY", "asset_class": "us_equity"}) == "SPY"


def test_8b_plan_fits_in_cash_with_the_higher_order_cap() -> None:
    p = plan(200.0, 200.0, {}, weights_8b({"BTC/USD": True, "ETH/USD": True}), max_order_pct=0.80)
    assert {o.symbol for o in p.buys} == {"SPY", "BTC/USD", "ETH/USD"}
    assert sum(o.notional for o in p.buys) <= 196.0 + 1e-9


def test_8a_is_all_crypto_and_cash_when_off() -> None:
    from trader.f3 import weights_8a
    assert weights_8a({"BTC/USD": True, "ETH/USD": True}) == {"BTC/USD": 0.5, "ETH/USD": 0.5}
    assert weights_8a({"BTC/USD": False, "ETH/USD": True}) == {"ETH/USD": 0.5}   # BTC's half stays cash
    assert weights_8a({"BTC/USD": False, "ETH/USD": False}) == {}


def test_8a_all_cash_with_both_coins_off_does_not_churn() -> None:
    off = {"BTC/USD": False, "ETH/USD": False}
    due, why = due_8b(set(), date(2026, 12, 1), off, date(2026, 12, 2))
    assert not due, why                                    # holding only cash is the right state
    assert due_8b(set(), date(2026, 12, 1), {"BTC/USD": True, "ETH/USD": False}, date(2026, 12, 2))[0]
