"""G6 (docs/RESEARCH.md): dividend / income ETFs, and what reinvesting the dividends is worth.

  uv run python -m trader.backtest.g6_dividends

Total return = dividend-adjusted bars (already in data/bars). Price-only = split-adjusted bars fetched once from
Alpaca into data/bars_split/g6.parquet. Writes data/results/g6_dividends.json.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import numpy as np
import polars as pl

from trader.alpaca.client import client_from_settings
from trader.config import get_settings
from trader.data.bars import load_bars

START, TEST = date(2017, 3, 1), date(2023, 1, 1)
GROUPS = {
    "high yield": ["SCHD", "VYM", "HDV", "SPYD"],
    "dividend growth": ["DGRO", "VIG", "NOBL"],
    "covered call": ["QYLD", "XYLD", "JEPI", "DIVO"],
    "very high yield / credit": ["SDIV", "PFF", "HYG"],
    "real estate": ["VNQ", "O"],
    "cash yield": ["SGOV", "BIL"],
}
SYMS = ["SPY"] + [x for v in GROUPS.values() for x in v]
COST = 5e-4


def nyday(df: pl.DataFrame) -> pl.DataFrame:
    return df.with_columns(pl.col("t").dt.convert_time_zone("America/New_York").dt.date().alias("day"))


def price_only(s) -> pl.DataFrame:
    path = s.data_dir / "bars_split" / "g6.parquet"
    if path.exists():
        return pl.read_parquet(path)
    rows = []
    with client_from_settings(s) as client:
        for sym, b in client.bars(SYMS, "1Day", "2016-01-01", (date.today() - timedelta(days=1)).isoformat(), feed=s.data_feed,
                                  adjustment="split"):
            rows.append({"symbol": sym, "t": b["t"], "close": float(b["c"])})
    df = pl.DataFrame(rows).with_columns(pl.col("t").str.to_datetime(time_unit="us", time_zone="UTC"))
    path.parent.mkdir(parents=True, exist_ok=True)
    df.write_parquet(path)
    return df


def years_of(days: list[date]) -> list[tuple[str, int, int]]:
    out, a = [], 0
    for i in range(1, len(days)):
        if i == len(days) - 1 or days[i + 1].year != days[i].year:
            out.append((str(days[i].year), a, i))
            a = i
    return out


def period_stats(v: np.ndarray) -> dict:
    r = v[1:] / v[:-1] - 1
    yrs = len(r) / 252
    return {"cagr": float((v[-1] / v[0]) ** (1 / yrs) - 1), "sharpe": float(r.mean() / r.std() * np.sqrt(252)),
            "max_dd": float(np.max(1 - v / np.maximum.accumulate(v)))}


def main() -> None:
    s = get_settings()
    tr = nyday(load_bars(s.data_dir / "bars", "1Day").filter(pl.col("symbol").is_in(SYMS)).select("symbol", "t", "close")
               .collect())
    po = nyday(price_only(s))
    spy_days = sorted(d for d in tr.filter(pl.col("symbol") == "SPY")["day"].to_list() if d >= START)
    res = {}
    for sym in SYMS:
        a = tr.filter(pl.col("symbol") == sym).select("day", pl.col("close").alias("tr"))
        b = po.filter(pl.col("symbol") == sym).select("day", pl.col("close").alias("px"))
        d = a.join(b, on="day").filter(pl.col("day") >= START).sort("day")
        if d.height < 200:
            print(f"{sym}: too little data ({d.height} days)")
            continue
        days, trc, px = d["day"].to_list(), d["tr"].to_numpy(), d["px"].to_numpy()
        # implied dividend per share on each day: total-return move minus price move, in today's price units
        # Kept signed: the two feeds disagree by small amounts on ordinary days, and clipping at zero would count
        # every positive mismatch as a dividend (it inflated SCHD's yield from 3.4% to 6.1% a year).
        div = px[1:] * ((trc[1:] / trc[:-1]) / (px[1:] / px[:-1]) - 1)
        sh = 200 * (1 - COST) / px[0]
        reinvest = 200 * (1 - COST) * trc / trc[0]
        cash = np.concatenate([[0.0], np.cumsum(div * sh)])
        cashout = sh * px + cash
        yrs = {}
        for label, i, j in years_of(days):
            label = label + (" (part)" if i == 0 and days[0] > date(int(label), 1, 5) else "")
            yrs[label] = {"ret": float(trc[j] / trc[i] - 1), "price_only": float(px[j] / px[i] - 1),
                          "yield": float((trc[j] / trc[i]) / (px[j] / px[i]) - 1),
                          "drop": float(np.max(1 - trc[i:j + 1] / np.maximum.accumulate(trc[i:j + 1])))}
        cut = next((k for k, x in enumerate(days) if x >= TEST), None)
        res[sym] = {"first": str(days[0]), "years": yrs, "reinvest_200": float(reinvest[-1]),
                    "cashout_200": float(cashout[-1]), "price_only_200": float(200 * (1 - COST) * px[-1] / px[0]),
                    "train": period_stats(trc[: cut + 1]) if cut and cut > 252 else None,
                    "test": period_stats(trc[cut:]) if cut is not None else None}
    spy = res["SPY"]

    def score(sym: str) -> dict:
        ys = [y for y in res[sym]["years"] if y.split()[0] in {k.split()[0] for k in spy["years"]}]
        mine = [res[sym]["years"][y]["ret"] for y in ys]
        bench = [next(v["ret"] for k, v in spy["years"].items() if k.split()[0] == y.split()[0]) for y in ys]
        med, beats, worst = float(np.median(mine)), sum(a > b for a, b in zip(mine, bench)), min(mine)
        need = float(np.median(bench)) + 0.05
        a = med >= need and beats >= 0.6 * len(ys) and worst >= -0.40
        c = None
        v = res[sym]
        if v["train"] and v["test"]:
            c = all(v[p]["cagr"] >= spy[p]["cagr"] + 0.03 and v[p]["sharpe"] >= 0.9 * spy[p]["sharpe"] and v[p]["max_dd"] < 0.40
                    for p in ("train", "test"))
        return {"years": len(ys), "median_year": med, "spy_median_same_years": float(np.median(bench)), "beats": beats,
                "worst_year": worst, "A": a, "B": med >= need and beats >= 0.6 * len(ys), "C": c,
                "avg_yield": float(np.mean([res[sym]["years"][y]["yield"] for y in ys]))}

    print(f"\n{'ETF':<6}{'from':>11}{'yield/yr':>9}{'median yr':>10}{'SPY same':>9}{'beats':>8}{'worst':>7}"
          f"{'$200 reinvest':>14}{'cash out':>10}{'price only':>11}{'A':>3}{'B':>3}{'C':>3}")
    for grp, syms in [("benchmark", ["SPY"])] + list(GROUPS.items()):
        print(f"-- {grp}")
        for sym in syms:
            if sym not in res:
                continue
            sc = score(sym)
            res[sym]["score"] = sc
            yn = lambda x: "-" if sym == "SPY" or x is None else ("Y" if x else "n")  # noqa: E731
            r = res[sym]
            print(f"{sym:<6}{r['first']:>11}{sc['avg_yield']:>9.1%}{sc['median_year']:>10.0%}{sc['spy_median_same_years']:>9.0%}"
                  f"{sc['beats']:>5}/{sc['years']:<2}{sc['worst_year']:>7.0%}{r['reinvest_200']:>14,.0f}{r['cashout_200']:>10,.0f}"
                  f"{r['price_only_200']:>11,.0f}{yn(sc['A']):>3}{yn(sc['B']):>3}{yn(sc['C']):>3}")
    print("\nper-year total return:")
    labels = [k.split()[0] for k in spy["years"]]
    print(f"{'':<6}" + "".join(f"{y:>7}" for y in labels))
    for sym, r in res.items():
        by = {k.split()[0]: v["ret"] for k, v in r["years"].items()}
        print(f"{sym:<6}" + "".join(f"{by[y]:>7.0%}" if y in by else f"{'':>7}" for y in labels))
    (s.data_dir / "results").mkdir(exist_ok=True)
    json.dump(res, open(s.data_dir / "results" / "g6_dividends.json", "w"), default=float, indent=1)


if __name__ == "__main__":
    main()
