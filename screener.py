#!/usr/bin/env python3
"""
NSE volume screener (15-minute)  ->  "dry volume yesterday, big opening candle today"

Conditions (all configurable from the command line):
  1. Today's FIRST 15m candle (09:15-09:30) turnover >= --min-turnover-cr  (default 20 Cr)
       turnover = volume x typical price ((H+L+C)/3)
  2. The previous --dry-days sessions (default 2) were DRY on the 15m chart, like a flat,
     almost-zero volume bar chart. For EACH of those sessions:
       - average 15m volume  <= --dry-avg  x baseline average       (default 0.5)
       - highest 15m candle  <= --dry-peak x baseline average peak  (default 0.6)
     baseline = the --base-days sessions before the dry window (default 10)
  3. Opening candle volume >= --min-spike-prev x the biggest 15m candle of the dry days
     (default 5x; the AGI Greenpac example looks like 20x+)
  4. (optional) opening volume >= --min-spike x baseline average 15m volume

Universe: Nifty 500 and/or F&O stocks (lists downloaded from NSE, cached in ./data).
Data    : Yahoo Finance via yfinance (15m bars, ~60 days history, may be delayed).
"""
import argparse
import datetime as dt
import os
import sys
import time
from pathlib import Path

import pandas as pd
import requests

IST = "Asia/Kolkata"
DATA_DIR = Path("data")
OUT_DIR = Path("results")

NSE_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "text/csv,*/*",
    "Referer": "https://www.nseindia.com/",
}
URLS = {
    "nifty500": ["https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
                 "https://archives.nseindia.com/content/indices/ind_nifty500list.csv",
                 "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv"],
    "fno": ["https://archives.nseindia.com/content/fo/fo_mktlots.csv"],
}
INDEX_NAMES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"}


# ----------------------------------------------------------------------------
# Universe
# ----------------------------------------------------------------------------
def _get_list_file(kind: str) -> Path:
    path = DATA_DIR / f"{kind}.csv"
    last_err = None
    for url in URLS[kind]:
        try:
            r = requests.get(url, headers=NSE_HEADERS, timeout=30)
            r.raise_for_status()
            DATA_DIR.mkdir(exist_ok=True)
            path.write_bytes(r.content)
            print(f"[{kind}] list downloaded from {url}")
            return path
        except Exception as e:  # noqa: BLE001
            last_err = e
    if path.exists():
        print(f"[{kind}] download failed ({last_err}); using cached {path}")
        return path
    sys.exit(f"[{kind}] download failed ({last_err}) and no cached file at {path}.\n"
             f"Download it manually from {URLS[kind][0]} and save it as {path} in the repo.")


def load_symbols(kind: str) -> set:
    path = _get_list_file(kind)
    df = pd.read_csv(path, skipinitialspace=True)
    df.columns = [c.strip() for c in df.columns]
    col = next((c for c in df.columns if c.lower() == "symbol"), None)
    if col is None:
        sys.exit(f"[{kind}] 'Symbol' column not found in {path}. Columns: {list(df.columns)}")
    if kind == "nifty500" and "Series" in df.columns:
        df = df[df["Series"].astype(str).str.strip().str.upper() == "EQ"]
    syms = df[col].astype(str).str.strip().str.upper()
    syms = syms[(syms != "") & (syms != "NAN") & (~syms.str.contains(" "))]
    return {s for s in syms if s not in INDEX_NAMES}


def build_universe(kind: str) -> list:
    if kind == "nifty500":
        u = load_symbols("nifty500")
    elif kind == "fno":
        u = load_symbols("fno")
    elif kind == "union":
        u = load_symbols("nifty500") | load_symbols("fno")
    else:  # intersection
        u = load_symbols("nifty500") & load_symbols("fno")
    return sorted(u)


# ----------------------------------------------------------------------------
# Data
# ----------------------------------------------------------------------------
def fetch_chunk(tickers: list, period: str) -> pd.DataFrame:
    import yfinance as yf  # only needed for the Yahoo flow
    for attempt in range(3):
        try:
            df = yf.download(tickers, period=period, interval="15m", group_by="ticker",
                             auto_adjust=False, threads=True, progress=False)
            if df is not None and not df.empty:
                return df
        except Exception as e:  # noqa: BLE001
            print(f"  download error ({e}), retry {attempt + 1}/3")
        time.sleep(3 * (attempt + 1))
    return pd.DataFrame()


def split_by_ticker(df: pd.DataFrame, tickers: list) -> dict:
    out = {}
    if df.empty:
        return out
    if isinstance(df.columns, pd.MultiIndex):
        level0 = set(df.columns.get_level_values(0))
        for t in tickers:
            if t in level0:
                sub = df[t].dropna(how="all")
                if not sub.empty:
                    out[t] = sub
    else:  # single ticker, flat columns
        out[tickers[0]] = df.dropna(how="all")
    return out


def normalize(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.copy()
    idx = df.index
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    df.index = idx.tz_convert(IST)
    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close", "Volume"])
    return df


# ----------------------------------------------------------------------------
# Core logic
# ----------------------------------------------------------------------------
def analyze(sym: str, raw: pd.DataFrame, target, a, live: bool):
    """Returns (result_dict | None, status)."""
    df = normalize(raw)
    if df.empty:
        return None, "nodata"
    dates = pd.Series(df.index.date, index=df.index)
    days = sorted(set(dates))
    tgt = target or days[-1]
    if tgt not in days:
        return None, "no_target"

    prior = [d for d in days if d < tgt]
    if len(prior) < a.dry_days + a.base_days:
        return None, "short_history"

    today = df[(dates == tgt).values]
    if today.index[0].time() != dt.time(9, 15):
        return None, "no_open_bar"
    if live and len(today) < 2:          # opening candle still forming
        return None, "open_bar_partial"

    dry_list = prior[-a.dry_days:]                                  # sessions that must be dry
    base_list = prior[-(a.dry_days + a.base_days):-a.dry_days]      # normal-activity baseline

    base = df[dates.isin(base_list).values]
    bdates = pd.Series(base.index.date, index=base.index)
    base_avg = float(base["Volume"].mean())
    base_peak = float(base["Volume"].groupby(bdates.values).max().mean())
    if base_avg <= 0 or base_peak <= 0:
        return None, "zero_volume"

    avg_ratios, peak_ratios, dry_max_vol = [], [], 0.0
    for d in dry_list:
        day = df[(dates == d).values]
        if len(day) < 20:                # a full NSE session has 25 x 15m bars
            return None, "prev_incomplete"
        avg_ratios.append(float(day["Volume"].mean()) / base_avg)
        peak_ratios.append(float(day["Volume"].max()) / base_peak)
        dry_max_vol = max(dry_max_vol, float(day["Volume"].max()))
    prev_close = float(df[(dates == dry_list[-1]).values]["Close"].iloc[-1])

    o = today.iloc[0]
    open_vol = float(o["Volume"])
    tp = (float(o["High"]) + float(o["Low"]) + float(o["Close"])) / 3.0
    turn_cr = open_vol * tp / 1e7
    spike_prev = open_vol / dry_max_vol if dry_max_vol > 0 else 9999.0

    res = {
        "Symbol": sym.replace(".NS", ""),
        "Date": str(tgt),
        "OpenTurnoverCr": round(turn_cr, 2),
        "OpenVol": int(open_vol),
        "SpikeVsPrevPeakX": round(min(spike_prev, 9999.0), 1),
        "SpikeX": round(open_vol / base_avg, 2),
        "PrevAvgRatio": round(max(avg_ratios), 2),
        "PrevPeakRatio": round(max(peak_ratios), 2),
        "GapPct": round((float(o["Open"]) / prev_close - 1) * 100, 2),
        "OpenCandlePct": round((float(o["Close"]) / float(o["Open"]) - 1) * 100, 2),
        "Close": round(float(o["Close"]), 2),
        "turn_ok": bool(turn_cr >= a.min_turnover_cr),
        "dry_ok": bool(all(r <= a.dry_avg for r in avg_ratios)
                       and all(r <= a.dry_peak for r in peak_ratios)),
        "spike_prev_ok": bool(spike_prev >= a.min_spike_prev),
        "spike_ok": bool(open_vol / base_avg >= a.min_spike),
    }
    return res, "ok"


# ----------------------------------------------------------------------------
# Output helpers
# ----------------------------------------------------------------------------
def to_md(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for _, row in df.iterrows():
        lines.append("| " + " | ".join(str(row[c]) for c in cols) + " |")
    return "\n".join(lines)


def notify_telegram(text: str):
    tok, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if tok and chat:
        try:
            requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                          data={"chat_id": chat, "text": text[:4000]}, timeout=20)
        except Exception as e:  # noqa: BLE001
            print(f"Telegram notify failed: {e}")


def write_summary(md: str):
    p = os.getenv("GITHUB_STEP_SUMMARY")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(md + "\n")


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
def parse():
    p = argparse.ArgumentParser(description="NSE dry-volume -> opening-spike screener (15m)")
    p.add_argument("--date", default="today", help="today | latest | YYYY-MM-DD")
    p.add_argument("--universe", default="union",
                   choices=["nifty500", "fno", "union", "intersection"])
    p.add_argument("--min-turnover-cr", type=float, default=20.0,
                   help="min opening 15m candle turnover in Rs crore")
    p.add_argument("--dry-days", type=int, default=2,
                   help="how many previous sessions must be dry (screenshot: 2)")
    p.add_argument("--dry-avg", type=float, default=0.5,
                   help="each dry day: avg 15m volume <= this x baseline avg")
    p.add_argument("--dry-peak", type=float, default=0.6,
                   help="each dry day: biggest 15m candle <= this x baseline avg daily peak")
    p.add_argument("--min-spike-prev", type=float, default=5.0,
                   help="opening volume >= this x biggest 15m candle of the dry days")
    p.add_argument("--min-spike", type=float, default=0.0,
                   help="optional: opening volume >= this x baseline avg 15m volume")
    p.add_argument("--base-days", type=int, default=10)
    p.add_argument("--period", default="1mo")
    p.add_argument("--chunk", type=int, default=50)
    p.add_argument("--limit", type=int, default=0, help="debug: only first N symbols")
    return p.parse_args()


def main():
    a = parse()
    now_ist = pd.Timestamp.now(tz=IST)
    today_ist = now_ist.date()

    if a.date == "today":
        target, live = today_ist, True
    elif a.date == "latest":
        target, live = None, False
    else:
        target = dt.date.fromisoformat(a.date)
        live = (target == today_ist)

    symbols = build_universe(a.universe)
    if a.limit:
        symbols = symbols[:a.limit]
    print(f"Universe '{a.universe}': {len(symbols)} symbols | target date: {a.date} "
          f"| now IST: {now_ist:%Y-%m-%d %H:%M}")

    tickers = [s + ".NS" for s in symbols]
    status_count, results = {}, []
    for i in range(0, len(tickers), a.chunk):
        chunk = tickers[i:i + a.chunk]
        print(f"Fetching {i + 1}-{i + len(chunk)} / {len(tickers)}")
        data = split_by_ticker(fetch_chunk(chunk, a.period), chunk)
        for t in chunk:
            if t not in data:
                status_count["no_data_from_yahoo"] = status_count.get("no_data_from_yahoo", 0) + 1
                continue
            try:
                res, st = analyze(t, data[t], target, a, live)
            except Exception as e:  # noqa: BLE001
                res, st = None, "error"
                print(f"  {t}: {e}")
            status_count[st] = status_count.get(st, 0) + 1
            if res:
                results.append(res)
        time.sleep(1)

    n_ok = len(results)
    n_turn = sum(r["turn_ok"] for r in results)
    n_dry = sum(r["dry_ok"] for r in results)
    n_both = sum(r["turn_ok"] and r["dry_ok"] for r in results)
    final = [r for r in results
             if r["turn_ok"] and r["dry_ok"] and r["spike_prev_ok"] and r["spike_ok"]]

    funnel = [
        f"Symbols scanned              : {len(tickers)}",
        f"Usable data                  : {n_ok}",
        f"Opening turnover >= {a.min_turnover_cr:g} Cr    : {n_turn}",
        f"Previous {a.dry_days} day(s) DRY         : {n_dry}",
        f"Turnover + dry               : {n_both}",
        f"Final (opening >= {a.min_spike_prev:g}x prev peak): {len(final)}",
        f"Skipped reasons              : {status_count}",
    ]
    print("\n".join(["", "=== FUNNEL ==="] + funnel))

    if status_count.get("no_target", 0) and n_ok == 0:
        msg = (f"No 15m bars found for {a.date}. Market holiday, session not started, "
               f"or Yahoo data not available yet.")
        print(msg)
        write_summary("### NSE Volume Screener\n" + msg)
        return

    show = ["Symbol", "Date", "OpenTurnoverCr", "OpenVol", "SpikeVsPrevPeakX", "SpikeX",
            "PrevAvgRatio", "PrevPeakRatio", "GapPct", "OpenCandlePct", "Close"]
    out = pd.DataFrame(final)[show] if final else pd.DataFrame(columns=show)
    out = out.sort_values("OpenTurnoverCr", ascending=False)

    OUT_DIR.mkdir(exist_ok=True)
    date_str = results[0]["Date"] if results else str(today_ist)
    csv_path = OUT_DIR / f"screener_{date_str}.csv"
    out.to_csv(csv_path, index=False)

    print(f"\n=== MATCHES ({len(out)}) ===")
    print(out.to_string(index=False) if len(out) else "None")

    # near misses: big opening turnover but previous day not dry enough
    near = [r for r in results if r["turn_ok"] and not r["dry_ok"]]
    near = sorted(near, key=lambda r: r["PrevAvgRatio"])[:10]
    if near:
        nm = pd.DataFrame(near)[["Symbol", "OpenTurnoverCr", "SpikeVsPrevPeakX", "PrevAvgRatio", "PrevPeakRatio"]]
        print("\nNear misses (turnover OK, prev day not dry enough - lowest PrevAvgRatio first):")
        print(nm.to_string(index=False))

    md = [f"### NSE Volume Screener - {date_str}", "", "```", *funnel, "```", ""]
    md.append(to_md(out) if len(out) else "_No matches._")
    write_summary("\n".join(md))

    if len(out):
        lines = [f"NSE dry-volume -> opening spike | {date_str}"]
        for _, r in out.head(20).iterrows():
            lines.append(f"{r.Symbol}: {r.OpenTurnoverCr} Cr, {r.SpikeVsPrevPeakX}x prev peak, "
                         f"prev-dry {r.PrevAvgRatio}, gap {r.GapPct}%")
        notify_telegram("\n".join(lines))


if __name__ == "__main__":
    main()
