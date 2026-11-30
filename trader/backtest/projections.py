"""One table for every strategy tested (G5, G6, N1, plus SPY): what it made in the simulation, and 1-year
projections for the leaders. Writes data/results/projections.json (the workbook is built from it).

  uv run python -m trader.backtest.projections

"Simulated" columns come straight from the saved, pre-registered runs (each calendar year its own test). The
projections re-run the leaders through the same engine and rules (no changes), take their monthly returns from
Jan 2018 on (the 2017 crypto bubble is left out on purpose: it would inflate every crypto projection), and resample
12-month paths in 3-month blocks, paired with SPY on the same months.
"""

from __future__ import annotations

import json
from datetime import date

import numpy as np
import polars as pl

from trader.backtest import g5_tournament as g5
from trader.backtest import n_series as ns
from trader.backtest.engine import run
from trader.backtest.scorecard import monthly, window
from trader.config import get_settings
from trader.data.bars import load_bars

FROM = date(2018, 1, 1)
STRICT = date(2022, 1, 1)
PATHS, BLOCK, SEED = 5000, 3, 11
LEADERS = ["8b 25% crypto trend + 75% SPY", "4b 50% mom + sleeve 25%", "3c vol target 30% cap3", "3b vol target 25% cap3",
           "8a crypto trend 100%", "4a G4: 30% mom + sleeve 16% (F2)", "2c 3x S&P trend MA150", "5a 55 UPRO / 45 TMF",
           "1a momentum top 10", "R SPY"]
N1_BEST = "L28 top3 none +memes"


def month_returns_from_series(series: dict[date, float]) -> dict[tuple[int, int], float]:
    last: dict[tuple[int, int], float] = {}
    for d in sorted(series):
        last[(d.year, d.month)] = series[d]
    keys = sorted(last)
    return {k: last[k] / last[p] - 1 for p, k in zip(keys, keys[1:])}


def project(m: dict[tuple[int, int], np.ndarray], deposit: float = 0.0, months: int = 12,
            start: date = FROM) -> dict[str, dict]:
    """Paired block bootstrap: every strategy uses the same resampled months as SPY."""
    keys = sorted(set.intersection(*[set(v) for v in m.values()]))
    keys = [k for k in keys if k >= (start.year, start.month)]
    arr = {name: np.array([v[k] for k in keys]) for name, v in m.items()}
    rng = np.random.default_rng(SEED)
    n = len(keys)
    out = {name: [] for name in arr}
    for _ in range(PATHS):
        idx: list[int] = []
        while len(idx) < months:
            i = int(rng.integers(0, n - BLOCK + 1))
            idx += list(range(i, i + BLOCK))
        idx = idx[:months]
        for name, a in arr.items():
            x = 200.0
            for j in idx:
                x = x * (1 + a[j]) + deposit
            out[name].append(x)
    spy = np.array(out["R SPY"])
    put = 200 + deposit * months
    res = {}
    for name, v in out.items():
        a = np.array(v)
        p = np.percentile(a, [5, 25, 50, 75, 95])
        res[name] = {"put_in": put, "worst5": p[0], "p25": p[1], "typical": p[2], "p75": p[3], "best5": p[4],
                     "p_loss": float(np.mean(a < put)), "p_beat_spy": float(np.mean(a > spy)), "months_used": n}
    return res


def main() -> None:
    s = get_settings()
    R = s.data_dir / "results"
    g5r = json.load(open(R / "g5_tournament.json"))
    n1r = json.load(open(R / "n_series.json"))
    g6r = json.load(open(R / "g6_dividends.json"))

    # ---- simulated history, every tested strategy, from the saved runs
    rows = []
    spy_years = {k.split()[0]: v["ret"] for k, v in g5r["versions"]["R SPY"]["years"].items()}
    for name, v in g5r["versions"].items():
        yr = {k.split()[0]: x["ret"] for k, x in v["years"].items()}
        rows.append({"name": name, "group": "G5 tournament" if v["family"] != "ref" else "reference", "years": yr,
                     "bar_A": v["score"]["A"] if v["family"] != "ref" else None})
    for name, v in n1r["n1"].items():
        rows.append({"name": f"N1 {name.split()[0]} {name.split()[1]} {name.split()[2]} {' '.join(name.split()[3:])} (25% + 75% SPY)",
                     "group": "N1 crypto rotation", "years": v["years"], "bar_A": v["pass"]})
    for sym, v in g6r.items():
        if sym == "SPY":
            continue
        rows.append({"name": f"G6 {sym} (dividend / income)", "group": "G6 dividends",
                     "years": {k.split()[0]: x["ret"] for k, x in v["years"].items()},
                     "bar_A": bool(v.get("score", {}).get("A"))})
    for r in rows:
        ys = [y for y in r["years"] if y in spy_years]
        rets = [r["years"][y] for y in ys]
        r["from_2017"] = 200 * float(np.prod([1 + x for x in rets]))
        later = [r["years"][y] for y in ys if y >= "2018"]
        r["from_2018"] = 200 * float(np.prod([1 + x for x in later]))
        r["typical_year"] = float(np.median(rets))
        r["worst_year"] = min(rets)
        r["best_year"] = max(rets)
        r["beats_spy"] = f"{sum(r['years'][y] > spy_years[y] for y in ys)}/{len(ys)}"
        r["n_years"] = len(ys)

    # ---- projections for the leaders: re-run them, same engine and rules
    ctx, e, first, _ = g5.context(s)
    F = g5.plans(e)
    m: dict[str, dict] = {}
    for name in LEADERS:
        _fam, bps, f = F[name]
        r = run(ctx, f(), name, capital=200.0, cost_bps=float(bps), start_index=first)
        m[name] = monthly(*window(r, first))
        print(f"re-ran {name}: ${r.equity[-1]:,.0f}", flush=True)
    days, px = ns.load_coins()
    spy_df = (load_bars(s.data_dir / "bars", "1Day").filter(pl.col("symbol") == "SPY").select("t", "close").collect()
              .with_columns(pl.col("t").dt.convert_time_zone("America/New_York").dt.date().alias("d")))
    spy = dict(zip(spy_df["d"].to_list(), spy_df["close"].to_list()))
    lb, top, ex = 28, 3, "none"
    m[f"N1 {N1_BEST} (25% + 75% SPY)"] = month_returns_from_series(ns.mix_with_spy(ns.n1_sim(days, px, lb, top, ex, True), spy))
    proj = {"lump": project(m), "with_50_month": project(m, deposit=50.0),
            # stricter check asked for by the owner: after the 2020-21 crypto boom too
            "lump_2022": project(m, start=STRICT), "with_50_month_2022": project(m, deposit=50.0, start=STRICT)}
    for k, v in proj["lump_2022"].items():
        print("2022+ ", end="")
        print(f"{k:<46} worst5 ${v['worst5']:>5,.0f} typical ${v['typical']:>5,.0f} best5 ${v['best5']:>5,.0f} "
              f"P(loss) {v['p_loss']:.0%} P(>SPY) {v['p_beat_spy']:.0%}")
    json.dump({"rows": rows, "spy_years": spy_years, "projections": proj, "from": str(FROM), "paths": PATHS},
              open(R / "projections.json", "w"), default=float, indent=1)


if __name__ == "__main__":
    main()
