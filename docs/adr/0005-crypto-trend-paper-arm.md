# 0005: Owner adds 100% crypto trend (8a) to the forward paper test

## Status
Accepted 2026-11-30 (owner: "we will pass the 2nd 3rd and 4th up to paper right now"). Paper only.

## Context
- Under ADR 0004's profit-first bar, with 2017 left out at the owner's request, two strategies pass: 4b (50% momentum +
  50% vol-targeted S&P) and 8b (25% crypto trend + 75% SPY). Both were already registered as F3 arms.
- 8a (100% BTC+ETH trend) **fails** the bar on 2018+: typical year 48% but beat SPY in only 5 of 9 years, worst year
  −30%. From 2022 it beat SPY 2 of 5. Its 2023+ path: $200 → $587 (SPY $396), worst drop 35%, now 24% below peak.
- The owner wants it on paper anyway, alongside the two passes.

## Decision
- 8a runs as a third F3 arm in its own $200 Alpaca paper account (`ALPACA_F3_8A_*` secrets), with the same signal
  and trading rule as 8b's crypto part, but 50/50 BTC/ETH and cash when a coin is off.
- It is recorded as **an owner override, not a pass**. Its review uses the F3 rules: 12 months, ahead of SPY and no
  year worse than −40%, stopped early on a 30% fall from peak.

## Alternatives considered
- **Run only the two passing arms.** This follows the rule that only passes get a paper slot. The owner chose otherwise.
- **Put 8a in the 8b account.** Their holdings would overlap (both trade BTC/ETH), so results couldn't be separated.
  Rejected.

## Consequences
- Alpaca allows 3 paper accounts, so: momentum, 8a and 8b, with 4b simulated (2026-12-02, F3 amendment 2). The
  momentum account was deleted on 2026-12-03 and its slot now runs 4b as a real account (F3 amendment 3).
- If 8a does well on paper, that alone doesn't make it a pass: one year of crypto can be a boom year. It would
  still need a full year-by-year pass before any real money.
