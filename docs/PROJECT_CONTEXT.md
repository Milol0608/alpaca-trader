# Project context: source of truth

**Last updated: 2026-11-25 (K7–K13, G1–G4, D1/D2 deciders; nothing new passes; growth bar ADR 0003).** This file is the single source of truth for both trading bots. Read the raw version
before answering: https://raw.githubusercontent.com/Milol0608/alpaca-trader/main/docs/PROJECT_CONTEXT.md.
If anything said in chat contradicts this file, the file wins until it's updated. Ideas discussed in chat are
proposals until they're written here.

## Owner and ground rules
- The owner decides everything involving money. Assistants explain, build and test, and never give personalized
  investment advice or claim a strategy will make money.
- **Fake money only today.** Both bots run in paper or shadow mode. Live trading is hard-locked in code behind
  three conditions (MODE=live, a typed confirmation phrase, a passed forward-test gate file younger than 30 days).
- **Honesty rules.** The benchmark is the market (buy-and-hold SPY for stocks, market prices for Kalshi). Costs are
  counted. No look-ahead: decisions use only data available at decision time. Walk-forward or out-of-sample tests
  only. Keep the number of strategies tried small, because every extra one makes the best backtest look better than
  the future. A result that looks too good is treated as a bug until proven otherwise; that has happened twice.
- No Anthropic or LLM API key: scoring and parsing are local (regex, statistics, small local models).
- Keys live only in a local `.env` (gitignored) and GitHub secrets. Never paste keys in chat.

## Version 1 (owner, 2026-11-24): the system as it runs today
The owner named today's state **v1 of the whole trading system, both bots**. Git tag `v1` in both repos
(kalshi-forecaster at 0b262d2, alpaca-trader at the commit that adds this section). Later changes are v1.x / v2
and should say what they change against this list.

| part | v1 behaviour |
|---|---|
| Kalshi hosting | GitHub Actions, hourly, triggered by cron-job.org; Neon Postgres. Paper/shadow only; live trading locked. |
| Kalshi taker bot | `nbm-blend-v1` (NBM forecast blended with the market) on daily-high markets, $100 paper bankroll, ¼ Kelly, ≤5% per market, ≤10% per city-day, ≤25% open, 3¢ minimum edge, 30% kill switch. Rarely finds a trade. |
| Kalshi maker bot | **B1** (K2): at 8pm local standard time the evening before, a 1-contract buy-YES at the best bid on daily-high buckets priced 65–95¢; fills checked against the real trade tape; held to settlement. ADR 0006. |
| Kalshi maker arms (v1.1, 2026-11-25) | ADR 0007: B1 also at ¼ Kelly, and the D1c decider (frozen trees + GFS/ECMWF) at ¼ Kelly, each on its own $100 paper bankroll. Pre-registered as F1; review 2027-02-25. |
| Kalshi settlement/report | Settles from any recorded result; report lists open positions and the B1 maker section. |
| Alpaca bot | Momentum 12-1, top 20 of the 500 most-traded US stocks (> $5, ETFs excluded), equal weight, rebalanced on the first run of each month, weekdays 10:00 New York. $200 paper account. No stops or targets. |
| Research | Pre-registered tests K1–K8, R1–R7, C1, S1–S2 in docs/RESEARCH.md. Survivors: B1 only (Kalshi). Nothing beats SPY risk-adjusted on stocks. |

**Pending owner decisions at v1:** ~~B1 at ¼ Kelly instead of 1 contract~~ (now tested forward as F1, 2026-11-25); 70/30 SPY/momentum as a second paper
strategy; V1 gap logger (unmerged branch); K7/K8 screens in progress (results go to v1.x).

## Owner decisions (2026-11-24)
- **Stock bar since 2026-11-30 (ADR 0004, supersedes 0003): profit-first.** Scored by calendar year: median year ≥
  SPY's + 5 pts, beats SPY in ≥ 60% of years, no year below −40%. Forward test F3 (25% crypto trend + 75% SPY;
  50% momentum + 50% vol sleeve) is built (`trader/f3.py`, jobs in the daily `paper` workflow, one new $200 paper
  account per arm), plus a third arm **8a** (100% crypto trend) added by the owner although it failed the bar (ADR 0005).
  Alpaca allows 3 paper accounts: 8a, 8b (secrets added 2026-12-02) and 4b. The momentum account was deleted by
  accident on 2026-12-03; the owner gave its slot to 4b (real $200 paper account, keys in `ALPACA_PAPER_*`), and
  momentum 12-1 is now only a simulated line in the report-only daily report. The original bar below is history.
- **The goal every test is judged against:** beat buy-and-hold SPY after costs, *risk-adjusted* (higher Sharpe),
  out of sample, with a **worst drop under 35%** (about SPY's own worst in the test period). For Kalshi: beat the
  market price after real fees, out of sample. "X% in a month" is not a goal; a backtest showing it is a bug.
- **Sports:** no sports for trading. **Tennis is allowed as research only.** If the research is good, a thorough
  test gets built before anything runs, still with no paper slot without the owner's approval.
- **Research backlog:** the owner's brief (Nov 24, "research and test backlog") is worked in priority order. Each
  experiment is pre-registered in `docs/RESEARCH.md` (hypothesis and pass bar *before* running), and only passing
  items get a paper or shadow slot, after owner approval.
- **Real money:** not before the 1–2 month review. Suggested start then: $400–500 plus $25–50 a month, the owner's
  call. Separate accounts if friends join, and legal advice before any pooling.

## Bot 1: kalshi-forecaster (https://github.com/Milol0608/kalshi-forecaster, public)

### What Kalshi is and what we trade
- Kalshi is a US-regulated (CFTC) prediction market. Each contract pays **$1 if YES** happens, $0 otherwise, and
  trades between 1¢ and 99¢. The price is roughly the market's probability.
- We trade only **daily high-temperature markets** for 24 US cities (e.g. "Will NYC's high be 44–45°F on Nov 25?").
  Each city-day is an *event* with several buckets that together cover every possible temperature: exactly one
  bucket settles YES.
- **Settlement source:** the official NWS daily climate report for a named station: Central Park (KNYC), Chicago
  Midway (KMDW), Houston Hobby (KHOU), Dallas DFW, DC Reagan (DCA), and so on. Since Aug 2026 Kalshi's rules name
  The Weather Company, using the same stations. The "day" is **midnight to midnight local standard time** (it ignores
  daylight saving).
- **Fees:** taker fee = round up(0.07 × contracts × price × (1 − price)), so it's largest at 50¢. No settlement fee.
  Maker (resting) orders on these series pay 0%.
- No sports, no leverage.

### How the bot works (each hourly run)
1. **Scan:** reads all open temperature markets, prices and order books from Kalshi's production API (read-only, no
   keys needed in shadow).
2. **Parse rules:** a regex parser (no AI) reads each market's rules for station, date and bucket range, and
   cross-checks that the event's buckets cover all temperatures exactly once.
3. **Weather:** downloads NOAA's National Blend of Models (NBM) station bulletin (free, public domain), plus the GFS
   and ECMWF ensembles from Open-Meteo for the old model. Official observed highs come from the IEM archive.
4. **Forecast:** turns NBM's forecast high and its uncertainty into a probability for each bucket, calibrated per
   station on past data. That's then **mixed with the market's own price** (a logistic blend that leans about 80% on
   the market). It only forecasts days that haven't started yet.
5. **Shadow trade:** buys when `edge = our probability − ask price − fee ≥ 3¢`. Sizes with quarter-Kelly, capped at
   5% of bankroll per market, 10% per city-day and 25% total. Walks the real order book for realistic fills.
   **Kill switch** at a 30% drawdown from peak.
6. **Settle:** after the NWS report comes out (usually the next morning), it settles positions with real fee math.
7. **Report:** Brier score and log loss against the market, P&L net of fees, drawdown, and run health.
- Everything is logged in Postgres (Neon free tier) with no look-ahead: each decision records exactly what data it
  used and when.

### Hosting
GitHub Actions, started hourly by a cron-job.org job (GitHub's own scheduler never fired), using a token limited to
starting that repo's runs. Free Neon Postgres. Runs with the owner's laptop off. The report flags gaps over 2 hours.

### What the testing showed
- Full backtest: 24 cities, about 44,000 settled markets. Trained before Mar 2026, tested Mar–Nov 2026.
- **Our own model (`ens-v1.1`, GFS + ECMWF):** clearly worse than the market (Brier 0.132 vs 0.105). Trading it lost
  the whole bankroll in simulation. It's retired from trading and only logs forecasts now.
- **NBM alone:** better than our model, still worse than the market.
- **NBM + market blend (`nbm-blend-v1`, now trading):** Brier +0.0008 better than the market, statistically real but
  tiny. Simulated $100 → $151 with a 71% worst drawdown, and the 30% kill switch would have stopped it in Apr 2026.
  The 8am version was inconsistent. Verdict: **a candidate, not proven.** It's judged by forward shadow results.
- What's probably happening: the blend's gain comes from pushing the market's own prices further from 50%, which
  hints that the market slightly underprices outcomes near 0% and 100%. That edge is smaller than taker fees plus the
  spread, which is why market making (0% maker fee) is the next idea.

### Status 2026-11-24
10 open shadow positions ($24.99 of the $100 fake bankroll), opened by the old model on 2026-11-23. None settled yet,
P&L $0.00. Since the NBM blend took over, it has found no trades (its prices are too close to the market's).

### Open ideas
Walk-forward tuning of min edge and bet size; exiting at 8am when the forecast flips; a daily loss limit; a kill switch
that pauses rather than stops; market making with resting orders (0% maker fee); other Kalshi categories.

## Bot 2: alpaca-trader (https://github.com/Milol0608/alpaca-trader, public)
- **What it does:** systematic US stock strategies, paper-traded on Alpaca. The paper account has $200, cash only:
  no shorting, no margin, long-only, fractional shares, $1 minimum order.
- **Data:**
  - Alpaca free plan, SIP (whole market) daily and hourly bars since 2016. Only the latest 15 minutes are withheld.
  - About 14,600 stocks, including delisted ones (to avoid survivorship bias), stored locally as Parquet.
  - Monthly point-in-time universe: the 500 most-traded stocks priced ≥ $5, plus 40 ETFs, including SH (1x inverse
    S&P) as the long-only way to hold a falling market.
- **Backtest engine:** decides after the close and trades at the next open. 5 bps cost per side. A strategy only sees
  data up to its decision day. Delistings are cashed out. Tested for money conservation.
- **Baselines, Mar 2017 – Nov 2026, $200 start, after costs:**

  | strategy | ends at | CAGR | worst drop | Sharpe |
  |---|---|---|---|---|
  | **SPY buy-and-hold** | **$699** | **13.7%** | 34% | **0.80** |
  | momentum 12-1, top 20 | $1,535 | 23.4% | 60% | 0.69 |
  | reversal 5d | $487 | 9.6% | 66% | 0.43 |
  | low volatility | $456 | 8.9% | 28% | 0.69 |
  | trend ETFs | $375 | 6.7% | 22% | 0.61 |

  None beats SPY risk-adjusted. Momentum earns more, with leverage-like risk.
- **Paper trading (live from 2026-11-24, 10:00 New York):**
  - **First run 2026-11-24 succeeded:** 20 orders sent, all 20 filled (about $9.33–9.87 each). Equity $195.73
    and cash $4.22 shortly after the open.
  - The owner chose momentum 12-1, top 20 (about $9.80 each, $196 invested, 2% cash buffer), among stocks Alpaca
    allows as fractional shares.
  - It rebalances when the account is empty or on the first weekday run of each month. Weekdays 10:00 New York on
    GitHub Actions, started by cron-job.org.
  - Guards: paper host only, no order over 15% of equity, orders under $1 skipped, never spends more cash than it
    has, and tagged orders, so a double trigger can't trade twice.
  - First planned buys (dry run): MRNA, SNDK, AXTI, TWST, MU, TXG, DELL, AAOI, LITE, MRVL, HPE, ASX, OKTA, RVMD, STX,
    INTC, AMD, VLO, MPC, WDC. Heavy in semiconductors and tech, which is what 12-month momentum picks after a tech run.
  - All five baselines are forward-tracked as simulated $200 portfolios from 2026-11-23. Results are on each run's
    GitHub summary page.
- **Planned next:**
  1. Hourly data and intraday strategies (the owner wants intraday and daily tested).
  2. Walk-forward tuning.
  3. News signals from **SEC EDGAR** (official filings: 8-K events, Form 4 insider trades), **GDELT** (global news
     volume and tone, history since 2015) and **press-release wires** (collected from now on). Scored locally (no
     LLM). Kept only if they beat the price-only baseline out of sample. SEC requests carry a contact email (set,
     kept private).
- **Timeline:** both bots paper/shadow-trade for 1–2 months, then the owner reviews the results and decides.

## Research results so far (details in docs/RESEARCH.md)
- **R1 momentum + low vol: FAIL.** $540 vs SPY's $699, Sharpe 0.72 vs 0.80. It halves momentum's drop (34%) but
  gives up most of the return.
- **R2 momentum + SPY 200-day crash filter: FAIL, badly.** $241 (cash) or $111 (SH). It sells at the lows and misses
  V-shaped rebounds: Apr 2026 momentum +43%, filter −3%.
- **K1 Kalshi favorite-longshot bias: REAL but only a maker could use it.**
  - Longshots are overpriced by about 1–1.5¢ and favorites underpriced, out of sample.
  - Taking it (paying the fee) loses about 0.4–1¢ per contract.
  - As a maker, the upper bound is +1.5–2.5¢ per contract.
  - The gap may be shrinking: about −1.5¢ in late 2025, −0.3¢ to −0.8¢ in Oct–Nov 2026.
- **K2 Kalshi maker orders, replayed on the real trade tape (9,384 markets): favorites PASS, longshots FAIL.**
  - Buying YES at the best bid at 8pm the evening before, on favorites priced 65–95¢, filled 89% of the time under
    the strict fill rule.
  - It made +7.1¢ per contract (95% CI +3.0 to +11.1), and +5.4¢ in Jul–Nov alone.
  - Selling longshots as a maker: +0.47¢, CI includes zero, about 0 in recent months.
  - Makers pay no fee in weather. Verified from the API: weather series are `quadratic`; Fed/CPI/NFL are
    `quadratic_with_maker_fees`.
  - It's small: about 1.5 markets a day, roughly $15–30 a month at 5–10 contracts.
  - **Owner approved (2026-11-24); shadow-running since 2026-11-24** as the `maker` step in the Kalshi hourly
    pipeline (Trading-bot ADR 0006): 1 contract per qualifying bucket, fills judged from the real trade tape,
    kept apart from the taker bankroll. Review after about 100 fills (6–8 weeks): keep going only if the fill rate
    is within 10 points of 89% and net ¢ per contract is positive.
- **R3 intraday SPY momentum: FAIL.** No signal even before costs: 48.2% sign agreement, −14% a year net.
- **R4 insider open-market buys: FAIL.** $2,233 and Sharpe 1.06 at 5 bps per side, but the worst drop was 44% and
  turnover 194× a year in small caps. At a realistic 15 bps it's $351 (below SPY); at 30 bps it's $21.
- **R5 insider buys in large caps (top-500, $50k+, 63-day hold): FAIL.** $463 vs SPY's $699, Sharpe 0.47, worst
  drop 50%. The insider line is closed: the effect only exists where costs eat it.
- **C1 crypto slow trend (BTC + ETH above their 140-day average): FAIL.** Worst drop 61% (BTC alone: 84%). Since
  2023 it lost to SPY ($356 vs $398, Sharpe 0.59 vs 1.23). Crypto can't meet the 35% drop limit.
- **Kalshi settlement hardened (2026-11-24):** positions now settle from any recorded result, not only in the run
  that first records it. The report lists each open position with its market close time.
- **Research report:** Trading-bot/reports/Quick edge ideas for small bots.md.
  - **Shortlist:** (1) Kalshi favorites as maker (= K2 B1), (2) daily low temperature with NBM, maker only,
    (3) insider buys v2 (liquid names, low turnover, 30 bps), (4) TSA nowcast as maker (tiny depth),
    (5) a read-only Kalshi vs Polymarket US gap logger.
  - **Skip:** taker strategies, cheap longshots, crypto day trading, overnight/turn-of-month/PEAD/dividend capture,
    matched betting, CME weather and live tennis.
  - **Base rate:** most retail traders lose (82–84% of Polymarket wallets; 97% of persistent Brazilian day traders).
- **K3 daily lows, favorites maker rule: PASS** (416 fills, +5.47¢, CI [+1.80, +9.28], Jul–Nov +2.05¢). The edge
  is shrinking month to month. It can join the live maker shadow, **pending owner approval**.
- **K4 TSA and K5 gas, same rule: NOT ENOUGH DATA** (31 and 54 fills, both negative since July). Don't add. Both
  branches are unmerged.
- **V1 Kalshi vs Polymarket US gap logger:** built and off by default, on an unmerged branch. First snapshot: 0
  qualifying gaps out of 519 games. Enabling 4 weeks of logging is pending an owner decision.
- **R6 stop-losses / profit targets (weekly, 10–15% stops, 25–30% targets): FAIL**, all 11 variants below plain
  momentum and SPY. **R7 SEC-filings news score: FAIL.** Monthly momentum stays unchanged on paper.
- **S1 Kalshi sizing (chosen on Dec–Jul, judged on Aug–Nov):** only B1 highs survive (test edge +4.7¢, down from
  +11.8¢). Lows' edge is **gone since August** (−0.4¢), so the earlier "add lows" proposal is withdrawn. Recommended
  next paper step: B1 at ¼ Kelly instead of 1 contract, re-checked after 100 fills. Needs owner approval.
- **S2 Alpaca portfolio rules:** all fail. 70/30 SPY/momentum is closest (full Sharpe 0.81 vs 0.80, drop 36%).
- **K7–K12 new markets (2026-11-25):** favourites are underpriced on Kalshi hourly temperature too (+8.2¢ on 8
  unseen cities, PASS), but resting bids lose (−5.0¢/fill, adverse selection) and buying at the ask loses after fee
  (−0.9¢). Gold, 15-min Bitcoin, index hourly, Polymarket US temperature and sports: fail or too few.
- **K13 bucket-sum arbitrage (2026-11-25): FAIL.** Buying every bucket of a daily-high event costs ~$1.07–1.09
  (overround, narrowing); only 28 of 13,445 snapshots were +1¢ after fees (1 since Aug), none tape-confirmed. Closed.
- **G1 B1 capacity (2026-11-25):** B1 is a small-account edge: ~$300–1,000. From $3k up it loses money (big orders
  fill mostly on losers). More Kalshi budget does not mean more profit.
- **G2–G4 growth tests (ADR 0003 growth bar: CAGR ≥ SPY+3, Sharpe ≥ 0.9× SPY, drop < 40%): all FAIL** on test
  Sharpe. Leverage gives more money with bigger drops (G4: $200 → $1,218 vs SPY $699) but no better ratio.
- **G5 year-by-year tournament (2026-11-25):** 21 versions × 10 calendar years. Under the profit-first bar (A: median
  year ≥ SPY+5, beats SPY ≥ 6/10 years, no year < −40%), 5 pass. Most robust: **25% crypto trend + 75% SPY**
  (median 36% vs SPY 18%, 8/10, worst −18%; also passes ADR 0003, but only with daily checks) and **50% momentum +
  50% vol-targeted S&P** (median 31%, 8/10, worst −21%). **Decided 2026-11-30:** profit-first bar (ADR 0004).
  Pending: where forward paper arms run.
- **G6 dividend / income ETFs (2026-11-30): 0 of 19 pass.** Best (SCHD/DGRO/VIG) ≈ $630 vs SPY $698 from $200;
  the highest yields (QYLD, SDIV) lost 30–68% of price. Dividends are already reinvested in every backtest.
- **N1–N3 new strategies (2026-11-30): all FAIL.** Coin-rotation momentum never beat the simple BTC+ETH trend slice;
  memecoins didn't reliably help; stop-loss / take-profit exits cut returns; BTC→memecoin lead-lag lost from 2025.
  Weekend-BTC → Monday crypto stocks averaged +0.9% to +2.1% a trade but on too few trades to prove (lead only).
- **Re-scored without 2017 (owner's request, 2026-11-30):** only 4b (50% momentum + 50% vol-targeted S&P) and 8b
  (25% crypto trend + 75% SPY) pass on 2018+; from 2022 only 4b clearly does. 4b is the most robust strategy we have.
- **D1 Kalshi decider (trained model, with/without forecasts): FAIL.** With forecasts it made $26.51 vs B1's $13.20
  on Aug–Nov at 1 contract, but its 95% range includes zero. B1 stays. Could be shadow-logged.
- **D2 stock decider: D2a (no news) FAIL**, worse than plain momentum. **D2b (GDELT news) not run:** GDELT blocked
  us. **D2c (Wikipedia page views as the news signal) FAIL:** a little better than D2a on 2023+, far under SPY.
- **Strategy review v4:** Trading-bot/reports/Strategy review v4.xlsx (deciders, money, combinations, new markets).
- **Strategy review workbook:** Trading-bot/reports/Strategy review.xlsx (all strategies, yearly and monthly).
- **Next in the backlog:** the Kalshi liquidity rule, the tracked-portfolio cap, tennis as research only, and
  possibly a long-short momentum test (needs a $2k margin account).

## How to use this in a phone chat
Discuss and explore ideas, questions and trade-offs. Anything decided should be written back into this file (via the
desktop session) to become true. Mark guesses as guesses, and say plainly when something hasn't been tested.
