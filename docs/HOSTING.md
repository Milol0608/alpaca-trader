# Hosting: daily paper run on GitHub Actions

The workflow `.github/workflows/paper.yml` runs on GitHub's free runners (public repo), with the laptop off.

## Trigger (cron-job.org)
GitHub's own `schedule:` never fired for the sister repo, so a free cron-job.org job starts each run:
- `POST https://api.github.com/repos/Milol0608/alpaca-trader/actions/workflows/paper.yml/dispatches`, body
  `{"ref":"main"}`, headers `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`,
  `X-GitHub-Api-Version: 2026-03-10`, `Content-Type: application/json`. Success is `200`.
- Crontab `0 8 * * 1-5` in America/Denver: weekdays 10:00 New York, 30 minutes after the open.
- Token: the same fine-grained token as kalshi-forecaster, with access to both repos and only Actions: Read and write.
  It expires 2027-02-22.

## Secrets (repository → Settings → Secrets and variables → Actions)
`ALPACA_PAPER_KEY_ID`, `ALPACA_PAPER_SECRET_KEY` (set by the owner with `gh secret set`), and `SEC_CONTACT_EMAIL`.
There are no live keys anywhere, and the workflow pins `MODE=paper`.

### F3 forward-test accounts (one paper account per arm)
1. In the Alpaca dashboard (paper mode), click the account number at the top left and open a new paper account
   for each arm, with a **$200** starting balance: **8a** (100% crypto trend) and **8b** (25% crypto trend + 75% SPY).
   Alpaca allows 3 paper accounts in all. Paper trading includes crypto. The third account runs **4b** (50% momentum
   + 50% vol-targeted S&P): the momentum account was deleted on 2026-12-03 and the owner gave its slot to 4b. 4b
   uses the old secret names `ALPACA_PAPER_KEY_ID` / `ALPACA_PAPER_SECRET_KEY`; set them to the new account's keys.
   The daily report job (`trader/paper.py`) is report-only now and uses the same keys for market data only.
2. In each new account, generate API keys.
3. Add them as repository secrets yourself (the values never go through chat or files):
   `gh secret set ALPACA_F3_8A_KEY_ID`, `gh secret set ALPACA_F3_8A_SECRET_KEY`,
   `gh secret set ALPACA_F3_8B_KEY_ID`, `gh secret set ALPACA_F3_8B_SECRET_KEY`,
   `gh secret set ALPACA_PAPER_KEY_ID`, `gh secret set ALPACA_PAPER_SECRET_KEY` (4b)
   (each prompts for the value).
4. Nothing else: the daily `paper` workflow runs all three arms as separate jobs. An arm without keys shows a notice and
   skips. Its first run buys the starting portfolio.

## Manual runs
- Actions → paper → Run workflow. Tick **dry_run** to plan orders without sending them.
- Or from a terminal: `gh workflow run paper --repo Milol0608/alpaca-trader -f dry_run=true`.

## Where to see results
Each run's summary page (Actions → paper → the run) shows the account, the orders, and the forward-tracking table.
Positions and orders are also visible in the Alpaca paper dashboard.
