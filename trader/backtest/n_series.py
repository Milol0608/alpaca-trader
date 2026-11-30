"""N1-N3 (docs/RESEARCH.md): new strategies in small corners, run exactly as pre-registered.

  uv run python -m trader.backtest.n_series

N1 crypto momentum across Alpaca coins (with/without memecoins, stop / take-profit exits) as a 25% slice next to SPY;
N2 BTC-leads-memecoins; N3 weekend BTC move -> Monday crypto stocks. Writes data/results/n_series.json.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl

from trader.backtest.crypto_trend import candles
from trader.config import get_settings
from trader.data.bars import load_bars

COINS = ("AAVE ADA ARB AVAX BAT BCH BONK BTC CRV DOGE DOT ETH FIL GRT HYPE LDO LINK LTC ONDO PEPE POL RENDER SHIB "
         "SKY SOL SUSHI TRUMP UNI WIF XRP XTZ YFI").split()
MEMES = {"DOGE", "SHIB", "PEPE", "BONK", "WIF", "TRUMP"}
START = date(2017, 3, 1)
C_COST, S_COST = 0.003, 0.001
SMA = 140


def load_coins() -> tuple[list[date], dict[str, dict[date, tuple[float, float]]]]:
    px = {}
    for c in COINS:
        d = candles(f"{c}-USD")
        px[c] = {r[0]: (float(r[1]), float(r[2])) for r in d.select("day", "open", "close").iter_rows()}
    days = sorted(set().union(*[set(v) for v in px.values()]))
    return days, px


# ---------------------------------------------------------------- N1

def n1_sim(days: list[date], px: dict, lookback: int, top: int, exits: str, memes: bool) -> dict[date, float]:
    """Daily value of a $1 crypto sleeve. Decide at Sunday's close, trade Monday's open."""
    hist: dict[str, list[float]] = {c: [] for c in px}
    units: dict[str, float] = {}
    entry: dict[str, float] = {}
    peak: dict[str, float] = {}
    cash, out, pending, sell_next = 1.0, {}, None, set()
    universe = [c for c in px if memes or c not in MEMES]
    for d in days:
        # trades at this day's open
        if sell_next or pending is not None:
            opens = {c: px[c][d][0] for c in px if d in px[c]}
            for c in list(sell_next):
                if c in units and c in opens:
                    v = units.pop(c) * opens[c]
                    cash += v * (1 - C_COST)
                    entry.pop(c, None)
                    peak.pop(c, None)
            sell_next = set()
            if pending is not None:
                val = cash + sum(u * opens.get(c, 0.0) for c, u in units.items())
                for c in list(units):
                    if c not in pending and c in opens:
                        cash += units.pop(c) * opens[c] * (1 - C_COST)
                        entry.pop(c, None)
                        peak.pop(c, None)
                for c, w in pending.items():
                    if c not in opens:
                        continue
                    want = w * val / opens[c]
                    delta = want - units.get(c, 0.0)
                    cash -= delta * opens[c] + abs(delta) * opens[c] * C_COST
                    units[c] = want
                    if c not in entry:
                        entry[c] = peak[c] = opens[c]
                pending = None
        for c in px:
            if d in px[c]:
                hist[c].append(px[c][d][1])
        # value at the close
        val = cash + sum(u * px[c][d][1] for c, u in units.items() if d in px[c])
        if d >= START:
            out[d] = val
        # daily exits
        for c in list(units):
            if d not in px[c]:
                continue
            cl = px[c][d][1]
            peak[c] = max(peak.get(c, cl), cl)
            if exits in ("stop", "both") and cl <= 0.75 * peak[c]:
                sell_next.add(c)
            if exits in ("tp", "both") and cl >= 1.5 * entry[c]:
                sell_next.add(c)
        # weekly decision at Sunday's close (trade Monday open)
        if d.weekday() == 6 and len(hist["BTC"]) >= SMA:
            b = hist["BTC"]
            if b[-1] <= np.mean(b[-SMA:]):
                pending = {}
            else:
                sc = {c: hist[c][-1] / hist[c][-1 - lookback] - 1 for c in universe
                      if len(hist[c]) >= SMA and d in px[c] and len(hist[c]) > lookback}
                pick = sorted(sc, key=lambda c: -sc[c])[:top]
                pending = {c: 1 / len(pick) for c in pick} if pick else {}
            sell_next -= set(pending)  # a rebalance overrides a same-day exit for coins kept
    return out


def btc_eth_trend(days: list[date], px: dict) -> dict[date, float]:
    """8b's crypto slice rebuilt here: BTC and ETH 50/50, each held while above its 140-day average, daily check."""
    hist = {c: [] for c in ("BTC", "ETH")}
    units, cash, out, pending = {}, 1.0, {}, None
    for d in days:
        if any(d not in px[c] for c in hist):
            continue
        if pending is not None:
            opens = {c: px[c][d][0] for c in hist if d in px[c]}
            val = cash + sum(u * opens[c] for c, u in units.items())
            for c in hist:
                want = pending[c] * val / 2 / opens[c]
                delta = want - units.get(c, 0.0)
                cash -= delta * opens[c] + abs(delta) * opens[c] * C_COST
                units[c] = want
            pending = None
        for c in hist:
            hist[c].append(px[c][d][1])
        if d >= START:
            out[d] = cash + sum(u * px[c][d][1] for c, u in units.items())
        if len(hist["BTC"]) >= SMA:
            on = {c: float(hist[c][-1] > np.mean(hist[c][-SMA:])) for c in hist}
            held = {c: float(units.get(c, 0) > 0) for c in hist}
            if on != held:
                pending = on
    return out


def mix_with_spy(crypto: dict[date, float], spy: dict[date, float], w: float = 0.25) -> dict[date, float]:
    """w crypto / (1-w) SPY, rebalanced on each month's first calendar day. SPY is flat on days it doesn't trade."""
    days = sorted(crypto)
    c_val, s_val, out = w, 1 - w, {}
    last_spy = None
    prev = None
    for d in days:
        if prev is not None:
            c_val *= crypto[d] / crypto[prev] if crypto[prev] > 0 else 1.0
            if d in spy and last_spy is not None:
                s_val *= spy[d] / last_spy
        if d in spy:
            last_spy = spy[d]
        if prev is not None and d.month != prev.month:
            tot = c_val + s_val
            cost = abs(tot * w - c_val) * C_COST + abs(tot * (1 - w) - s_val) * S_COST
            tot -= cost
            c_val, s_val = tot * w, tot * (1 - w)
        if last_spy is None:
            prev = d
            continue
        out[d] = c_val + s_val
        prev = d
    return out


def yearly(series: dict[date, float]) -> dict[str, float]:
    days = sorted(series)
    out, a = {}, days[0]
    for i, d in enumerate(days):
        if i == len(days) - 1 or days[i + 1].year != d.year:
            out[str(d.year)] = series[d] / series[a] - 1
            a = d
    return out


def half_return(series: dict[date, float], lo: date | None, hi: date | None) -> float:
    ds = [d for d in sorted(series) if (lo is None or d >= lo) and (hi is None or d < hi)]
    return series[ds[-1]] / series[ds[0]] - 1


def score(yr: dict[str, float], spy_yr: dict[str, float]) -> dict:
    ys = [y for y in yr if y in spy_yr]
    mine, bench = [yr[y] for y in ys], [spy_yr[y] for y in ys]
    med, beats, worst = float(np.median(mine)), sum(a > b for a, b in zip(mine, bench)), min(mine)
    ok = med >= float(np.median(bench)) + 0.05 and beats >= 0.6 * len(ys) and worst >= -0.40
    return {"median_year": med, "beats": beats, "n_years": len(ys), "worst_year": worst, "pass": ok}


# ---------------------------------------------------------------- N2 / N3 helpers

def boot_ci(x: list[float], n: int = 4000, seed: int = 3) -> tuple[float, float]:
    if len(x) < 2:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    a = np.array(x)
    m = [rng.choice(a, len(a)).mean() for _ in range(n)]
    return float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))


def trade_stats(trades: list[tuple[date, float]], split: date) -> dict:
    v = [r for _, r in trades]
    lo, hi = boot_ci(v)
    a = [r for d, r in trades if d < split]
    b = [r for d, r in trades if d >= split]
    ok = len(v) >= 40 and float(np.mean(v)) > 0 and lo > 0 and a and b and np.mean(a) > 0 and np.mean(b) > 0
    return {"trades": len(v), "mean": float(np.mean(v)) if v else 0.0, "ci": [lo, hi],
            "first_half": float(np.mean(a)) if a else None, "second_half": float(np.mean(b)) if b else None,
            "n_first": len(a), "n_second": len(b), "pass": bool(ok)}


def n2(days: list[date], px: dict) -> dict:
    res = {}
    for x in (0.03, 0.05, 0.08):
        for h in (1, 3, 5):
            trades, busy_until = [], None
            for i in range(3, len(days) - h - 1):
                d = days[i]
                if busy_until is not None and d < busy_until:
                    continue
                d0 = days[i - 3]
                if d not in px["BTC"] or d0 not in px["BTC"]:
                    continue
                btc = px["BTC"][d][1] / px["BTC"][d0][1] - 1
                basket = [m for m in MEMES if d0 in px[m] and d in px[m] and days[i + 1] in px[m] and days[i + 1 + h] in px[m]]
                if btc <= x or not basket:
                    continue
                meme3 = float(np.mean([px[m][d][1] / px[m][d0][1] - 1 for m in basket]))
                if meme3 >= btc:
                    continue
                buy, sell = days[i + 1], days[i + 1 + h]
                r = float(np.mean([px[m][sell][0] / px[m][buy][0] - 1 for m in basket])) - 2 * C_COST
                trades.append((d, r))
                busy_until = sell
            res[f"X{x:.0%} H{h}"] = trade_stats(trades, date(2025, 1, 1))
    return res


def n3(px: dict, s) -> dict:
    tick = ["MSTR", "MARA", "RIOT", "CLSK", "COIN"]
    bars = (load_bars(s.data_dir / "bars", "1Day").filter(pl.col("symbol").is_in(tick)).select("symbol", "t", "open", "close")
            .collect().with_columns(pl.col("t").dt.convert_time_zone("America/New_York").dt.date().alias("d")))
    oc = {(r[0], r[1]): (r[2], r[3]) for r in bars.select("symbol", "d", "open", "close").iter_rows()}
    stock_days = sorted({d for _, d in oc})
    baskets = {"all": tick, "MSTR+COIN": ["MSTR", "COIN"], "miners": ["MARA", "RIOT", "CLSK"]}
    res, drops = {}, []
    for x in (0.02, 0.04, 0.06):
        for name, syms in baskets.items():
            trades = []
            for sd in stock_days:
                if sd < date(2020, 9, 1) or sd.weekday() not in (0, 1):
                    continue
                prev = max((d for d in stock_days if d < sd), default=None)
                if prev is None or prev.weekday() != 4 or (sd - prev).days not in (3, 4):
                    continue  # first trading day after a Friday close (Monday, or Tuesday after a Monday holiday)
                fri, sun = prev, prev + timedelta(days=2)
                if fri not in px["BTC"] or sun not in px["BTC"]:
                    continue
                wk = px["BTC"][sun][1] / px["BTC"][fri][1] - 1
                avail = [t for t in syms if (t, sd) in oc]
                if not avail:
                    continue
                r = float(np.mean([oc[(t, sd)][1] / oc[(t, sd)][0] - 1 for t in avail])) - 2 * S_COST
                if name == "all" and x == 0.02 and wk < -0.04:
                    drops.append((sd, r))
                if wk > x:
                    trades.append((sd, r))
            res[f"X{x:.0%} {name}"] = trade_stats(trades, date(2023, 7, 1))
    res["(not judged) weekend BTC < -4%: Monday basket open->close"] = trade_stats(drops, date(2023, 7, 1))
    return res


def median_pass(rows: dict) -> dict:
    judged = {k: v for k, v in rows.items() if not k.startswith("(")}
    vs = list(judged.values())
    med = {m: float(np.median([v[m] for v in vs])) for m in ("mean", "trades")}
    lo = float(np.median([v["ci"][0] for v in vs]))
    fh = float(np.median([v["first_half"] for v in vs if v["first_half"] is not None]))
    sh = float(np.median([v["second_half"] for v in vs if v["second_half"] is not None]))
    ok = med["trades"] >= 40 and med["mean"] > 0 and lo > 0 and fh > 0 and sh > 0
    return {"median_mean": med["mean"], "median_trades": med["trades"], "median_ci_low": lo, "median_first_half": fh,
            "median_second_half": sh, "share_pass": sum(v["pass"] for v in vs) / len(vs), "PASS": bool(ok)}


def main() -> None:
    s = get_settings()
    days, px = load_coins()
    spy_df = (load_bars(s.data_dir / "bars", "1Day").filter(pl.col("symbol") == "SPY").select("t", "close").collect()
              .with_columns(pl.col("t").dt.convert_time_zone("America/New_York").dt.date().alias("d")))
    spy = dict(zip(spy_df["d"].to_list(), spy_df["close"].to_list()))
    spy_series = {d: v for d, v in spy.items() if d >= START}
    spy_yr = yearly(spy_series)

    print("N1: 25% crypto slice + 75% SPY, by calendar year")
    ref = mix_with_spy(btc_eth_trend(days, px), spy)
    ref_yr = yearly(ref)
    ref_sc = score(ref_yr, spy_yr)
    print(f"  {'SPY':<38}" + "".join(f"{v:>7.0%}" for v in spy_yr.values()))
    print(f"  {'8b ref (BTC+ETH trend)':<38}" + "".join(f"{v:>7.0%}" for v in ref_yr.values())
          + f"   median {ref_sc['median_year']:.0%} beats {ref_sc['beats']}/{ref_sc["n_years"]} worst {ref_sc['worst_year']:.0%}")
    n1 = {}
    for memes in (True, False):
        for lb in (14, 28):
            for top in (3, 5):
                for ex in ("none", "stop", "tp", "both"):
                    k = f"L{lb} top{top} {ex:<4} {'+memes' if memes else 'no memes'}"
                    sl = n1_sim(days, px, lb, top, ex, memes)
                    m = mix_with_spy(sl, spy)
                    yr = yearly(m)
                    sc = score(yr, spy_yr)
                    sc["beats_8b_median"] = sc["median_year"] > ref_sc["median_year"]
                    sc["first_half"] = half_return(m, None, date(2023, 1, 1))
                    sc["second_half"] = half_return(m, date(2023, 1, 1), None)
                    sc["slice_final"] = sl[max(sl)]
                    n1[k] = {"memes": memes, "exits": ex, "years": yr, **sc}
                    print(f"  {k:<38}" + "".join(f"{v:>7.0%}" for v in yr.values())
                          + f"   median {sc['median_year']:.0%} beats {sc['beats']}/{sc["n_years"]} worst {sc['worst_year']:.0%}"
                          + f" {'PASS' if sc['pass'] else ''}", flush=True)
    vs = list(n1.values())
    med = {m: float(np.median([v[m] for v in vs])) for m in ("median_year", "beats", "worst_year")}
    spy_med = float(np.median(list(spy_yr.values())))
    share = sum(v["pass"] for v in vs) / len(vs)
    n1_pass = (med["median_year"] >= spy_med + 0.05 and med["beats"] >= 0.6 * vs[0]["n_years"] and med["worst_year"] >= -0.40
               and med["median_year"] > ref_sc["median_year"] and share >= 2 / 3)

    def grp_med(f, key):
        return float(np.median([v[key] for v in vs if f(v)]))
    memes_help = all(grp_med(lambda v: v["memes"], h) > grp_med(lambda v: not v["memes"], h) for h in ("first_half", "second_half"))
    exits = {e: all(grp_med(lambda v, e=e: v["exits"] == e, h) > grp_med(lambda v: v["exits"] == "none", h)
                    for h in ("first_half", "second_half")) for e in ("stop", "tp", "both")}
    print(f"\nN1 grid: median variant: median year {med['median_year']:.0%}, beats {med['beats']:.0f}, worst "
          f"{med['worst_year']:.0%}; {share:.0%} pass; SPY median {spy_med:.0%}; 8b median {ref_sc['median_year']:.0%}"
          f" -> {'PASS' if n1_pass else 'FAIL'}")
    print(f"  memecoins help (both halves): {memes_help};  exits help: {exits}")
    for g, f in (("+memes", lambda v: v["memes"]), ("no memes", lambda v: not v["memes"])):
        print(f"  {g:<9} median half returns: before 2023 {grp_med(f, 'first_half'):+.0%}, from 2023 {grp_med(f, 'second_half'):+.0%}")
    for e in ("none", "stop", "tp", "both"):
        f = lambda v, e=e: v["exits"] == e  # noqa: E731
        print(f"  exits {e:<5} median half returns: before 2023 {grp_med(f, 'first_half'):+.0%}, from 2023 {grp_med(f, 'second_half'):+.0%}")

    print("\nN2: BTC leads memecoins (net of 2 x 30 bps)")
    r2 = n2(days, px)
    for k, v in r2.items():
        fh = "-" if v["first_half"] is None else f"{v['first_half']:+.2%}"
        sh = "-" if v["second_half"] is None else f"{v['second_half']:+.2%}"
        print(f"  {k:<10} trades {v['trades']:>3}  mean {v['mean']:+.2%}  CI [{v['ci'][0]:+.2%}, {v['ci'][1]:+.2%}]  "
              f"halves {fh} / {sh}  {'PASS' if v['pass'] else ''}")
    m2 = median_pass(r2)
    print(f"  -> N2 {'PASS' if m2['PASS'] else 'FAIL'}: {m2}")

    print("\nN3: weekend BTC move -> Monday crypto stocks open->close (net of 2 x 10 bps)")
    r3 = n3(px, s)
    for k, v in r3.items():
        fh = "-" if v["first_half"] is None else f"{v['first_half']:+.2%}"
        sh = "-" if v["second_half"] is None else f"{v['second_half']:+.2%}"
        print(f"  {k:<58} trades {v['trades']:>3}  mean {v['mean']:+.2%}  CI [{v['ci'][0]:+.2%}, {v['ci'][1]:+.2%}]  "
              f"halves {fh} / {sh}  {'PASS' if v['pass'] else ''}")
    m3 = median_pass(r3)
    print(f"  -> N3 {'PASS' if m3['PASS'] else 'FAIL'}: {m3}")

    out = Path(s.data_dir) / "results"
    out.mkdir(exist_ok=True)
    json.dump({"n1": n1, "n1_ref_8b": {"years": ref_yr, **ref_sc}, "n1_grid": {**med, "share": share, "PASS": n1_pass,
               "memes_help": memes_help, "exits_help": exits}, "n2": r2, "n2_grid": m2, "n3": r3, "n3_grid": m3,
               "spy_years": spy_yr}, open(out / "n_series.json", "w"), default=float, indent=1)


if __name__ == "__main__":
    main()
