# 0004: Profit-first bar for stock strategies (supersedes 0003)

## Status
Accepted 2026-11-30 (owner chose "Profit-first, 40% cap" after seeing G5 and G6). Supersedes ADR 0003.

## Context
- ADR 0003 (CAGR ≥ SPY + 3, Sharpe ≥ 0.9 × SPY's, drop < 40%) still demanded a near-SPY Sharpe. In G2–G4 every
  leveraged design failed it on the 2023–26 Sharpe alone, although they earned far more.
- The owner's goal: more profit over a year of untouched money, accepting bumpier rides, but no blow-ups.
- G5 scored 21 strategies year by year under three bars; the owner reviewed all three before choosing.

## Decision
A stock strategy passes if, scored by calendar year (each year its own test, money untouched, all reinvested):
- its median year ≥ SPY's median year + 5 points,
- it beats SPY in at least 60% of the years it has,
- no calendar year loses more than 40%.
Grids are still judged by every version being reported; adoption still needs a pre-registered forward paper test.

## Alternatives considered
- **Keep ADR 0003.** Would reject anything leveraged on the 2023–26 Sharpe; the owner wants more profit than that.
- **Profit-first with no loss limit.** Would admit 3× strategies with −51% to −64% years. Rejected by the owner.
- **The original 2026-11-24 bar** (Sharpe > SPY, drop < 35%). Nothing on stocks has ever passed it.

## Consequences
- Under this bar G5's passes are: 25% crypto trend + 75% SPY, 50% momentum + 50% vol sleeve, vol target 25% and
  30%, and 100% crypto trend (the last fails in the weekly-check sensitivity run).
- F2 (G4's 30/70 version) failed this bar (beat SPY in 5 of 10 years) and is withdrawn; F3 replaces it.
- Bigger single-year losses than SPY's are now acceptable, up to −40%. The 30%-from-peak stop on forward arms stays.
- The bar is not to be moved again because of a near-miss; changing it needs a new ADR before any test.
