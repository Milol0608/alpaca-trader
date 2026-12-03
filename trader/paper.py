"""Daily report run (GitHub Actions, weekdays 10:00 New York). REPORT ONLY since 2026-12-03.

  uv run python -m trader.paper [--dry-run]

The momentum paper account this used to trade was deleted on 2026-12-03; its slot now runs F3 arm 4b (trader.f3).
1. Fetch fresh daily data and this month's point-in-time universe (trader.live.data). Keys are used for data only.
2. Forward-track the baselines (SPY, momentum 12-1, reversal, low vol, trend ETFs) as simulated $200 portfolios from
   TRACK_START on the same fresh data, so each is judged on days after it was chosen, not on history.
3. Write a summary (printed, and to the GitHub run page). No account is read and no order can be placed.
Paper only: refuses to run in any other mode. --dry-run is accepted (and changes nothing) so the workflow input works.
"""

from __future__ import annotations

import argparse
import logging
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo


from trader.alpaca.client import client_from_settings
from trader.backtest import strategies as st
from trader.backtest.engine import Window, build_context, run
from trader.config import Mode, get_settings
from trader.data.universe import load_etfs
from trader.live.data import live_inputs

NY = ZoneInfo("America/New_York")
TAG = "mom"                       # client_order_id prefix for the momentum paper account
TRACK_START = date(2026, 11, 23)  # forward tracking decides at this day's close, trades from Nov 24
log = logging.getLogger("paper")


def momentum_weights(ctx, etfs: set[str], fractionable: set[str]) -> dict[str, float]:
    """Today's momentum picks, among stocks Alpaca allows as fractional shares. Dollar-amount
    orders are rejected on the others, and $10 positions need fractions (42% of tradable stocks
    aren't fractionable)."""
    i = len(ctx.days) - 1
    w = Window(ctx.days[i], ctx.days, ctx.symbols, ctx.close, ctx.open, ctx.volume,
               ctx.allowed(i) & fractionable, ctx._index)
    return st.momentum(etfs, force=True)(w) or {}


def rebalance_due(orders: list[dict], positions: list[dict], today: date) -> tuple[bool, str]:
    if not positions:
        return True, "the account holds nothing"
    ours = [o for o in orders if (o.get("client_order_id") or "").startswith(f"{TAG}-") and o.get("status") == "filled"]
    if not ours:
        return True, "no momentum rebalance on record"
    last = max(datetime.fromisoformat(o["filled_at"].replace("Z", "+00:00")).astimezone(NY).date()
               for o in ours if o.get("filled_at"))
    if (last.year, last.month) < (today.year, today.month):
        return True, f"first run of {today:%B} (last rebalance {last})"
    return False, f"already rebalanced this month ({last})"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="plan orders but don't send them")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    s = get_settings()
    if s.mode is not Mode.PAPER:
        raise SystemExit("trader.paper only runs with MODE=paper")
    today = datetime.now(NY).date()
    etfs = load_etfs(s.etfs_file)
    lines = [f"# Paper run {today} (report only{', dry run' if args.dry_run else ''})", ""]

    # Report only. The momentum paper account was deleted on 2026-12-03 and its slot runs F3 arm 4b (trader.f3,
    # owner's choice). These keys are used for market data only; no account is read and no order can be placed.
    with client_from_settings(s, allow_orders=False) as client:
        history, universe, _assets = live_inputs(client, today, etfs, feed=s.data_feed, size=s.universe_size,
                                                 min_price=s.universe_min_price, lookback=s.universe_lookback_days)
        ctx = build_context(history, universe, today - timedelta(days=400), today - timedelta(days=1))
    lines.append("Report only: the momentum account was deleted on 2026-12-03; its slot now runs F3 arm 4b.")

    # ---- forward tracking of every baseline from TRACK_START ----
    first = next((k for k, d in enumerate(ctx.days) if d >= TRACK_START), None)
    lines += ["", f"## Simulated forward tracking since {TRACK_START} ($200 each, 5 bps costs)", ""]
    if first is None or first >= len(ctx.days) - 1:
        lines.append("Not enough trading days since the start yet.")
    else:
        e = set(etfs)
        plans = {"SPY (benchmark)": st.buy_hold("SPY", also_on=TRACK_START),
                 "momentum 12-1 (simulated)": st.momentum(e, also_on=TRACK_START),
                 "reversal 5d": st.reversal(e, also_on=TRACK_START),
                 "low vol 60d": st.low_vol(e, also_on=TRACK_START),
                 "trend ETFs 200d": st.trend_etfs(e, also_on=TRACK_START)}
        lines += ["| strategy | value | return |", "|---|---|---|"]
        for name, f in plans.items():
            r = run(ctx, f, name, capital=200.0, cost_bps=5.0, start_index=first)
            v = float(r.equity[-1])
            lines.append(f"| {name} | ${v:.2f} | {v / 200 - 1:+.1%} |")
        lines.append(f"\nThrough the close of {ctx.days[-1]}. Simulated fills at the next open.")

    text = "\n".join(lines)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")


if __name__ == "__main__":
    main()
