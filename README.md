# Volume Scanner (Upstox 15m): dry volume -> opening spike

Zone-Scanner style page, hosted on GitHub Pages. All settings are changed **on the page** (Settings button) and apply instantly.

Logic:
1. Opening 15m candle (09:15-09:30) turnover >= X Cr (default 20)
2. Previous N sessions DRY on 15m (default N = 2): each day's avg volume <= 0.5 x baseline avg and its biggest candle <= 0.6 x baseline peak (baseline = the 10 sessions before the dry days)
3. Opening volume >= 5 x the biggest 15m candle of the dry days

Page features: Matches / Near miss, sort (Turnover / Spike / Dryness), All / F&O / Nifty 500 / Rs 100+, Watchlist (star), Alerts (browser notification + beep), Settings (saved in your browser).

## Files (all in the repo root, except the workflow)
- `upstox_screener.py`  - backend: fetches Upstox candles, writes `site/data.json`
- `frontend.py`         - the page (HTML/JS) that `upstox_screener.py` publishes
- `screener.py`         - shared logic/helpers
- `requirements.txt`
- `.github/workflows/upstox-volume.yml` - runs every 15 min, 09:30-16:15 IST, Mon-Fri

## Setup
1. Pages: Settings -> Pages -> Source: **GitHub Actions** (free plan: repo must be public)
2. Secret: Settings -> Secrets and variables -> Actions -> `UPSTOX_TOKEN`
   (optional: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`)
3. Actions -> Upstox Volume Screener -> Run workflow
4. Open https://<user>.github.io/<repo>/

## Universe (what gets scanned)
Default `union` = **Nifty 500 + F&O stocks + every NSE stock priced above Rs 100** (`price_min`).
The page has four toggles: **All / F&O / Nifty 500 / Rs 100+**. The Rs 100+ button uses the price in Settings
(*Rs toggle: min stock price*, default 100). Stocks outside Nifty 500 / F&O only exist in the data above the
workflow's `price_min`, so the page cannot go below it for them.
To save API calls, a batch LTP pass runs first (price + day volume). A stock whose whole-day turnover is below
the data floor cannot have a big opening candle, so its candles are not fetched.

## How the settings work
The backend sends raw numbers for every stock whose opening turnover is above a **data floor** (default 5 Cr,
workflow input `floor_cr`). The page does the filtering in your browser, so changing turnover / dry days / ratios /
spike needs no re-run. You cannot set "Min turnover" below the data floor.
The values given to the workflow (`min_turnover_cr`, `dry_days`, ...) are only the page defaults + the rules for Telegram alerts.

## If GitHub's schedule is late or skipped (reliable trigger)
GitHub's `schedule` is best-effort and can be late or skipped. A free external timer can start the workflow on time:
1. GitHub -> Settings -> Developer settings -> Personal access tokens -> **Fine-grained tokens** -> Generate:
   only repository `bot10`, permission **Actions: Read and write**, short expiry. Copy the token (keep it secret).
2. Create a free job on https://cron-job.org
   - URL: `https://api.github.com/repos/<user>/<repo>/actions/workflows/upstox-volume.yml/dispatches`
   - Request method: **POST**; body: `{"ref":"main"}`
   - Headers: `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`,
     `X-GitHub-Api-Version: 2022-11-28`, `User-Agent: cron-job.org`
   - Schedule: time zone Asia/Kolkata, Mon-Fri, hours 9-15, minutes 2,17,32,47
   - A successful call returns HTTP 204.
Keep the GitHub schedule too; it is only a backup. The page now shows **STALE data** with a red banner when, during
market hours, the data is not from today or is more than 40 minutes old.

## Notes
- Market closed / holiday: the page shows the last session with a banner.
- The Upstox access token expires daily; update the secret each morning (or the page shows "token reject").
- Nifty 500 list comes from NSE; if blocked, put the CSV at `data/nifty500.csv` in the repo.
- Rate limit: 6 requests/second (`--rps`).
- For learning/research only, not investment advice.
