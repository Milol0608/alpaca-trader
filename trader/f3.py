"""F3 forward paper test (docs/RESEARCH.md, ADR 0004): one arm per Alpaca paper account.

  uv run python -m trader.f3 --arm 8b [--dry-run]
  uv run python -m trader.f3 --arm 4b [--dry-run]

8a: 100% BTC+ETH trend, 50/50, each coin held while above its 140-day average, else cash (added by the owner on
    2026-11-30 although it failed the profit-first bar without 2017; ADR 0005). Same trading rule as 8b.
8b: 25% BTC+ETH trend (each held while its last daily close is above its 140-day average; Coinbase candles, the
    same source as the backtest) + 75% SPY. Trades when the account is empty, when a coin's signal flips, and on the
    first run of each month (back to 12.5 / 12.5 / 75).
4b: 50% momentum 12-1 top 20 (picks from the month's first close) + 50% vol-targeted S&P sleeve (25% target,
    20-day SPY volatility, cap 2x via SPY/SSO, rest BIL). Trades when the account is empty or on the first run of
    each week.
The workflow maps each arm's own paper keys onto ALPACA_PAPER_KEY_ID / ALPACA_PAPER_SECRET_KEY. Paper only.
"""

from __future__ import annotations

import argparse
import logging
import math
import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import numpy as np
import polars as pl

from trader.alpaca.client import client_from_settings
from trader.backtest import strategies as st
from trader.backtest.engine import Window, build_context
from trader.backtest.g_growth import exposure_weights
from trader.config import Mode, get_settings
from trader.data.universe import load_etfs
from trader.live.data import fetch_daily, live_inputs
from trader.live.rebalance import already_ran_today, execute, plan

NY = ZoneInfo("America/New_York")
COINS = {"BTC/USD": "BTC-USD", "ETH/USD": "ETH-USD"}  # Alpaca pair -> Coinbase product
CRYPTO_SMA_DAYS = 140
COINBASE = "https://api.exchange.coinbase.com/products/{p}/candles"
SLEEVE_ETFS = ["SPY", "SSO", "BIL"]
MAX_ORDER_PCT = 0.80  # 8b holds up to 75% SPY in one order; still catches an all-in-one-symbol bug
log = logging.getLogger("f3")


# ---------------------------------------------------------------- pure rules (tested)

def coin_on(closes: list[float], days: int = CRYPTO_SMA_DAYS) -> bool | None:
    """Last daily close above the mean of the last `days` closes. None if there isn't enough history."""
    if len(closes) < days:
        return None
    c = np.array(closes[-days:], dtype=float)
    return bool(c[-1] > c.mean())


def weights_8a(on: dict[str, bool]) -> dict[str, float]:
    return {pair: 0.5 for pair, ok in on.items() if ok}


def weights_8b(on: dict[str, bool]) -> dict[str, float]:
    w = {pair: 0.125 for pair, ok in on.items() if ok}
    w["SPY"] = 0.75
    return w


def sleeve_weights(spy_closes: np.ndarray, target: float = 0.25, lookback: int = 20, cap: float = 2.0) -> dict[str, float]:
    c = np.asarray(spy_closes[-lookback - 1:], dtype=float)
    vol = float(np.std(np.diff(np.log(c))) * math.sqrt(252))
    return exposure_weights(min(cap, target / max(vol, 1e-6)))


def weights_4b(picks: dict[str, float], sleeve: dict[str, float]) -> dict[str, float]:
    out = {k: 0.5 * v for k, v in picks.items()}
    for k, v in sleeve.items():
        out[k] = out.get(k, 0.0) + 0.5 * v
    return {k: v for k, v in out.items() if v > 0}


def norm_symbol(p: dict) -> str:
    """Alpaca reports crypto positions as BTCUSD; orders use BTC/USD."""
    s = p["symbol"]
    if p.get("asset_class") == "crypto" and "/" not in s and s.endswith("USD"):
        return s[:-3] + "/USD"
    return s


def last_fill_day(orders: list[dict], tag: str) -> date | None:
    days = [datetime.fromisoformat(o["filled_at"].replace("Z", "+00:00")).astimezone(NY).date()
            for o in orders if (o.get("client_order_id") or "").startswith(f"{tag}-") and o.get("filled_at")]
    return max(days) if days else None


def first_fill_day(orders: list[dict], tag: str) -> date | None:
    days = [datetime.fromisoformat(o["filled_at"].replace("Z", "+00:00")).astimezone(NY).date()
            for o in orders if (o.get("client_order_id") or "").startswith(f"{tag}-") and o.get("filled_at")]
    return min(days) if days else None


def due_8b(held: set[str], last: date | None, on: dict[str, bool], today: date) -> tuple[bool, str]:
    """Also used by 8a. An 8a account with every coin off holds only cash, which is correct, not 'empty'."""
    want = {p for p, ok in on.items() if ok}
    held_coins = held & set(COINS)
    if not held and want:
        return True, "the account holds nothing"
    if held_coins != want:
        return True, f"crypto signal changed (hold {sorted(held_coins) or 'none'}, want {sorted(want) or 'none'})"
    if last is None or (last.year, last.month) < (today.year, today.month):
        return True, f"first run of {today:%B}"
    return False, f"no signal change; already rebalanced this month ({last})"


def due_4b(held: set[str], last: date | None, today: date) -> tuple[bool, str]:
    if not held:
        return True, "the account holds nothing"
    if last is None or last.isocalendar()[:2] < today.isocalendar()[:2]:
        return True, "first run of the week"
    return False, f"already rebalanced this week ({last})"


# ---------------------------------------------------------------- data

def coinbase_closes(product: str, today: date, days: int = CRYPTO_SMA_DAYS + 10) -> list[float]:
    """Daily closes for complete UTC days up to yesterday."""
    end = datetime(today.year, today.month, today.day, tzinfo=timezone.utc)
    start = end - timedelta(days=days)
    with httpx.Client(timeout=30, headers={"User-Agent": "alpaca-trader research"}) as http:
        r = http.get(COINBASE.format(p=product), params={"granularity": 86400, "start": start.isoformat(),
                                                         "end": end.isoformat()})
        r.raise_for_status()
    rows = sorted((int(t), float(c)) for t, _lo, _hi, _o, c, _v in r.json())
    return [c for t, c in rows if t < end.timestamp()]


def momentum_picks(ctx, etfs: set[str], fractionable: set[str], today: date) -> dict[str, float]:
    """Picks as of the month's first trading close before today (the backtest's monthly refresh); on the month's
    first trading day that is the prior month's last close."""
    first_this_month = next((k for k, d in enumerate(ctx.days) if (d.year, d.month) == (today.year, today.month)), None)
    i = first_this_month if first_this_month is not None else len(ctx.days) - 1
    w = Window(ctx.days[i], ctx.days[: i + 1], ctx.symbols, ctx.close[: i + 1], ctx.open[: i + 1], ctx.volume[: i + 1],
               ctx.allowed(i) & fractionable, ctx._index)
    return st.momentum(etfs, force=True)(w) or {}


# ---------------------------------------------------------------- run

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", choices=["8a", "8b", "4b"], required=True)
    ap.add_argument("--dry-run", action="store_true", help="plan orders but don't send them")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    s = get_settings()
    if s.mode is not Mode.PAPER:
        raise SystemExit("trader.f3 only runs with MODE=paper")
    tag = f"f3{args.arm}"
    today = datetime.now(NY).date()
    label = {"8a": "100% crypto trend (BTC+ETH)", "8b": "25% crypto trend + 75% SPY",
             "4b": "50% momentum + 50% vol-targeted S&P"}[args.arm]
    lines = [f"# F3 arm {args.arm}: {label} — {today} ({'dry run' if args.dry_run else 'paper orders'})", ""]

    with client_from_settings(s, allow_orders=True) as client:
        clock = client.clock()
        acct = client.account()
        positions = client.positions()
        orders = client.orders(status="all", limit=500)
        equity, cash = float(acct["equity"]), float(acct["cash"])
        held = {norm_symbol(p): (float(p["qty"]), float(p["current_price"])) for p in positions}
        last = last_fill_day(orders, tag)
        lines += [f"**Account:** equity ${equity:.2f}, cash ${cash:.2f}, {len(positions)} positions. "
                  f"Market {'open' if clock.get('is_open') else 'closed'}.", ""]
        end = today - timedelta(days=1)

        if args.arm in ("8a", "8b"):
            on = {pair: coin_on(coinbase_closes(prod, today)) for pair, prod in COINS.items()}
            if any(v is None for v in on.values()):
                raise SystemExit(f"not enough crypto history for the {CRYPTO_SMA_DAYS}-day average: {on}")
            lines.append("Crypto signals (last close vs 140-day average): "
                         + ", ".join(f"{p} {'ON' if v else 'off'}" for p, v in on.items()))
            due, why = due_8b(set(held), last, on, today)
            weights = weights_8a(on) if args.arm == "8a" else weights_8b(on)
            spy_hist = fetch_daily(client, ["SPY"], today - timedelta(days=400), end, s.data_feed)
        else:
            etfs = load_etfs(s.etfs_file)
            due, why = due_4b(set(held), last, today)
            weights = {}
            if due or args.dry_run:
                history, universe, assets = live_inputs(client, today, etfs, feed=s.data_feed, size=s.universe_size,
                                                        min_price=s.universe_min_price, lookback=s.universe_lookback_days)
                ctx = build_context(history, universe, today - timedelta(days=400), end)
                fractionable = set(assets.filter(assets["fractionable"])["symbol"].to_list())
                picks = momentum_picks(ctx, set(etfs) | set(SLEEVE_ETFS), fractionable, today)
                spy = fetch_daily(client, ["SPY"], today - timedelta(days=60), end, s.data_feed)["close"].to_numpy()
                sleeve = sleeve_weights(spy)
                weights = weights_4b(picks, sleeve)
                lines.append(f"Sleeve: {', '.join(f'{k} {v:.0%}' for k, v in sleeve.items())}; momentum picks: "
                             f"{len(picks)}.")
            spy_hist = fetch_daily(client, ["SPY"], today - timedelta(days=400), end, s.data_feed)

        if not due and not args.dry_run:
            lines.append(f"No trade today: {why}.")
        elif not clock.get("is_open") and not args.dry_run:
            lines.append(f"Market closed now, no orders ({why}).")
        elif already_ran_today(client, tag, today):
            lines.append("Already traded today (a second trigger), nothing sent.")
        else:
            p = plan(equity, cash, held, weights, max_order_pct=MAX_ORDER_PCT)
            lines += [f"Rebalancing ({why}).", "", "| side | symbol | amount | reason |", "|---|---|---|---|"]
            lines += [f"| {o.side} | {o.symbol} | {'all' if o.close_all else (o.qty if o.qty else f'${o.notional:.2f}')} "
                      f"| {o.reason} |" for o in p.sells + p.buys]
            lines += [f"- skipped: {x}" for x in p.skipped]
            sent = execute(client, p, tag=tag, day=today, dry_run=args.dry_run, log=log.info,
                           max_order_pct=MAX_ORDER_PCT)
            n = len(p.sells) + len(p.buys) if args.dry_run else len(sent)
            lines.append(f"\n{'Planned' if args.dry_run else 'Sent'} {n} orders.")

        start = first_fill_day(orders, tag)
        if start is not None and spy_hist.height:
            d = spy_hist.with_columns(pl.col("t").dt.convert_time_zone("America/New_York").dt.date().alias("d"))
            base = d.filter(pl.col("d") < start)
            if base.height:
                spy_ret = float(d["close"][-1] / base["close"][-1] - 1)
                lines.append(f"\nSince the first trade on {start}: account {equity / 200 - 1:+.1%} (from $200), "
                             f"SPY {spy_ret:+.1%} (to the close of {d['d'][-1]}).")

    text = "\n".join(lines)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")


if __name__ == "__main__":
    main()
