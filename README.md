# Upstox Volume Screener (15m): dry volume -> opening spike

Finds Nifty 500 / F&O stocks where
1. today's first 15m candle (09:15-09:30) has turnover >= 20 Cr
2. the previous 2 sessions were DRY on the 15m chart (flat, near-zero volume vs the 10 sessions before them)
3. the opening candle volume is >= 5x the biggest 15m candle of those dry sessions

Results are published as a mobile-friendly page on GitHub Pages (each stock links to its TradingView chart).

## Setup (new repo, e.g. `volume-screener`)
1. Add these files with the exact paths:
   - `upstox_screener.py`, `screener.py`, `requirements.txt`, `README.md`
   - `.github/workflows/upstox-volume.yml`
2. Settings -> Pages -> Build and deployment -> Source: **GitHub Actions**
   (Free GitHub plan: Pages works only for a PUBLIC repo.)
3. Settings -> Secrets and variables -> Actions -> New repository secret: `UPSTOX_TOKEN`
   (optional: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`)
4. Actions -> Upstox Volume Screener -> Run workflow
   (use date = `latest` when the market is closed)
5. It then runs Mon-Fri at 09:50 IST. Page: https://<your-user>.github.io/<repo>/

## Notes
- The Upstox access token expires daily; update the secret each morning, or the run fails with "token rejected".
  The read-only Analytics Token may not be accepted for intraday candles; if so, use the normal access token.
- Nifty 500 list is downloaded from NSE. If that is blocked from GitHub, put the CSV at `data/nifty500.csv` in the repo.
- Rate limit: default 6 requests/second (`--rps`). Live mode first checks today's opening turnover for every stock,
  then fetches history only for stocks that pass 20 Cr, so it needs far fewer API calls.
- Tuning flags: `--dry-days`, `--dry-avg`, `--dry-peak`, `--min-spike-prev`, `--min-turnover-cr`, `--universe`.
- In live mode the funnel's "dry" count is among stocks that already passed the turnover filter.
- For learning/research only, not investment advice.
