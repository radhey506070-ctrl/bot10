#!/usr/bin/env python3
"""
NSE volume screener on UPSTOX 15m candles  ->  results page for GitHub Pages

Logic (same as screener.py):
  1. Opening 15m candle (09:15-09:30) turnover >= --min-turnover-cr (default 20 Cr)
  2. Previous --dry-days sessions (default 2) were DRY on the 15m chart
  3. Opening volume >= --min-spike-prev x the biggest 15m candle of the dry sessions
Universe: Nifty 500 and/or F&O stocks.

Needs the env var UPSTOX_TOKEN (GitHub secret) for today's intraday candles.
Outputs: site/index.html, site/results.json, results/*.csv
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import gzip
import html
import json
import os
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import requests

import screener as S

BASE = "https://api.upstox.com/v3/historical-candle"
INSTR_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
SITE = Path("site")
OUT_DIR = Path("results")


# ----------------------------------------------------------------------------
# Upstox client
# ----------------------------------------------------------------------------
class RateLimiter:
    def __init__(self, rps: float):
        self.gap = 1.0 / max(rps, 0.5)
        self.lock = threading.Lock()
        self.next = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next)
            self.next = t + self.gap
        if t > now:
            time.sleep(t - now)


class Upstox:
    def __init__(self, token: str, rps: float):
        self.s = requests.Session()
        self.s.headers.update({"Accept": "application/json"})
        if token:
            self.s.headers["Authorization"] = f"Bearer {token}"
        self.rl = RateLimiter(rps)
        self.auth_failed = 0

    def _get(self, url: str):
        for attempt in range(4):
            self.rl.wait()
            try:
                r = self.s.get(url, timeout=30)
            except requests.RequestException:
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code == 429:               # rate limited -> back off
                time.sleep(5 * (attempt + 1))
                continue
            return r
        return None

    @staticmethod
    def _parse(r):
        """-> (DataFrame | None, http_status | None)"""
        if r is None:
            return None, None
        if r.status_code != 200:
            return None, r.status_code
        candles = (r.json().get("data") or {}).get("candles") or []
        if not candles:
            return None, 200
        df = pd.DataFrame(candles).iloc[:, :6]
        df.columns = ["ts", "Open", "High", "Low", "Close", "Volume"]
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        df = df.set_index("ts").sort_index().astype(float)
        df = df[~df.index.duplicated(keep="last")]
        return df, 200

    def today(self, key: str):
        """Today's 15m candles (needs token)."""
        r = self._get(f"{BASE}/intraday/{quote(key, safe='')}/minutes/15")
        if r is not None and r.status_code in (401, 403):
            self.auth_failed += 1
        return self._parse(r)

    def hist(self, key: str, to_date: str, from_date: str):
        """Historical 15m candles (max ~1 month per call)."""
        r = self._get(f"{BASE}/{quote(key, safe='')}/minutes/15/{to_date}/{from_date}")
        return self._parse(r)


# ----------------------------------------------------------------------------
# Universe (Upstox instrument master + NSE Nifty 500 list)
# ----------------------------------------------------------------------------
def load_instruments() -> list:
    r = requests.get(INSTR_URL, timeout=180)
    r.raise_for_status()
    return json.loads(gzip.decompress(r.content))


def build_universe(kind: str, instruments: list):
    eq, fno = {}, {}
    for i in instruments:
        seg, typ = i.get("segment"), i.get("instrument_type")
        if seg == "NSE_EQ" and typ == "EQ":
            eq[str(i.get("trading_symbol", "")).upper()] = i["instrument_key"]
        elif seg == "NSE_FO" and typ == "FUT" and i.get("underlying_type") == "EQUITY":
            fno[str(i.get("underlying_symbol", "")).upper()] = i["underlying_key"]

    notes = []
    n500 = {}
    if kind in ("nifty500", "union", "intersection"):
        syms = S.load_symbols("nifty500")
        n500 = {s: eq[s] for s in syms if s in eq}
        miss = len(syms) - len(n500)
        if miss:
            notes.append(f"{miss} Nifty 500 symbols not found in Upstox NSE_EQ list (renamed/new)")
    if kind == "nifty500":
        uni = n500
    elif kind == "fno":
        uni = fno
    elif kind == "union":
        uni = {**fno, **n500}
    else:
        uni = {s: k for s, k in n500.items() if s in fno}
    return uni, notes


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
def pmap(fn, items, workers):
    out = {}
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fn, it): it for it in items}
        for f in cf.as_completed(futs):
            it = futs[f]
            try:
                out[it] = f.result()
            except Exception as e:  # noqa: BLE001
                print(f"  {it}: {e}")
                out[it] = (None, None)
    return out


def opening_info(df, tgt):
    """(turnover_cr, bars_today) of the 09:15 candle on date tgt, else None."""
    d = S.normalize(df)
    if d.empty:
        return None
    mask = pd.Series(d.index.date, index=d.index).values == tgt
    day = d[mask]
    if day.empty or day.index[0].time() != dt.time(9, 15):
        return None
    o = day.iloc[0]
    tp = (float(o["High"]) + float(o["Low"]) + float(o["Close"])) / 3.0
    return float(o["Volume"]) * tp / 1e7, len(day)


def bump(d, k, n=1):
    d[k] = d.get(k, 0) + n


# ----------------------------------------------------------------------------
# Scan
# ----------------------------------------------------------------------------
def scan(a, uni, up, target, live):
    syms = sorted(uni)
    status, results = {}, []
    stats = {"usable": 0, "turn": 0}
    from_d = lambda d: (d - dt.timedelta(days=28)).isoformat()  # noqa: E731

    if live:
        # Stage 1: today's candles for everyone -> keep only big opening turnover
        data = pmap(lambda s: up.today(uni[s]), syms, a.workers)
        survivors = {}
        for s, tup in data.items():
            df, code = tup if tup else (None, None)
            if df is None:
                bump(status, f"intraday_http_{code}")
                continue
            info = opening_info(df, target)
            if info is None:
                bump(status, "no_open_bar")
                continue
            turn, nb = info
            if nb < 2:
                bump(status, "open_bar_partial")
                continue
            stats["usable"] += 1
            if turn >= a.min_turnover_cr:
                survivors[s] = df
        stats["turn"] = len(survivors)
        print(f"Stage 1: {stats['usable']} usable, {len(survivors)} with opening turnover >= {a.min_turnover_cr:g} Cr")

        # Stage 2: history only for the survivors
        yday = target - dt.timedelta(days=1)
        hist = pmap(lambda s: up.hist(uni[s], yday.isoformat(), from_d(yday)), list(survivors), a.workers)
        for s, tup in hist.items():
            hdf, code = tup if tup else (None, None)
            if hdf is None:
                bump(status, f"hist_http_{code}")
                continue
            raw = pd.concat([hdf, survivors[s]])
            raw = raw[~raw.index.duplicated(keep="last")].sort_index()
            res, st = S.analyze(s, raw, target, a, live=True)
            bump(status, st)
            if res:
                results.append(res)
    else:
        data = pmap(lambda s: up.hist(uni[s], target.isoformat(), from_d(target)), syms, a.workers)
        for s, tup in data.items():
            df, code = tup if tup else (None, None)
            if df is None:
                bump(status, f"hist_http_{code}")
                continue
            res, st = S.analyze(s, df, target, a, live=False)
            bump(status, st)
            if res:
                results.append(res)
        stats["usable"] = len(results)
        stats["turn"] = sum(r["turn_ok"] for r in results)
    return results, status, stats


# ----------------------------------------------------------------------------
# Page
# ----------------------------------------------------------------------------
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Volume Dry &rarr; Opening Spike</title>
<style>
 body{background:#0b141d;color:#dfe6ee;font-family:system-ui,Segoe UI,Roboto,sans-serif;margin:0;padding:16px}
 h1{text-align:center;margin:8px 0 4px;font-size:22px}
 .sub{text-align:center;color:#8ea0b3;font-size:13px;margin-bottom:14px}
 .wrap{overflow-x:auto;max-width:1000px;margin:0 auto}
 table{border-collapse:collapse;width:100%;min-width:620px}
 th,td{padding:8px 10px;border-bottom:1px solid #1f2d3b;text-align:right;font-size:14px;white-space:nowrap}
 th:first-child,td:first-child{text-align:left}
 th{color:#c9a227;font-weight:600;position:sticky;top:0;background:#0b141d}
 a{color:#7cc4ff;text-decoration:none}
 .pos{color:#3ddc97}.neg{color:#ff6b6b}
 pre{background:#0f1b27;border:1px solid #1f2d3b;border-radius:8px;padding:10px;font-size:12px;overflow-x:auto;max-width:1000px;margin:14px auto}
 h2{max-width:1000px;margin:18px auto 6px;font-size:15px;color:#c9a227}
 .empty{text-align:center;color:#8ea0b3;padding:26px}
</style></head><body>
<h1>Volume Dry &rarr; Opening Spike</h1>
<div class="sub">%%SUB%%</div>
<div class="wrap">%%TABLE%%</div>
%%NEAR%%
<h2>Funnel</h2><pre>%%FUNNEL%%</pre>
</body></html>"""

COLS = [("Symbol", "Stock"), ("OpenTurnoverCr", "Open turnover (Cr)"),
        ("SpikeVsPrevPeakX", "x prev peak"), ("PrevAvgRatio", "Prev avg ratio"),
        ("PrevPeakRatio", "Prev peak ratio"), ("GapPct", "Gap %"),
        ("OpenCandlePct", "Open candle %"), ("Close", "Close")]


def html_table(df: pd.DataFrame, empty_msg: str) -> str:
    if df.empty:
        return f'<div class="empty">{html.escape(empty_msg)}</div>'
    head = "".join(f"<th>{h}</th>" for _, h in COLS if _ in df.columns)
    rows = []
    for r in df.to_dict("records"):
        sym = str(r["Symbol"])
        link = f"https://www.tradingview.com/chart/?symbol=NSE%3A{quote(sym, safe='')}"
        tds = [f'<td><a href="{link}" target="_blank" rel="noopener">{html.escape(sym)}</a></td>']
        for c, _ in COLS[1:]:
            if c not in df.columns:
                continue
            v = r[c]
            cls = ""
            if c in ("GapPct", "OpenCandlePct"):
                cls = ' class="pos"' if v > 0 else (' class="neg"' if v < 0 else "")
            tds.append(f"<td{cls}>{v}</td>")
        rows.append("<tr>" + "".join(tds) + "</tr>")
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"


def write_site(sub: str, funnel: list, matches: pd.DataFrame, near: pd.DataFrame, empty_msg: str):
    SITE.mkdir(exist_ok=True)
    near_html = ""
    if len(near):
        near_html = ('<h2>Near misses (turnover OK, previous days not dry enough)</h2><div class="wrap">'
                     + html_table(near, "") + "</div>")
    page = (PAGE.replace("%%SUB%%", html.escape(sub))
                .replace("%%TABLE%%", html_table(matches, empty_msg))
                .replace("%%NEAR%%", near_html)
                .replace("%%FUNNEL%%", html.escape("\n".join(funnel))))
    (SITE / "index.html").write_text(page, encoding="utf-8")
    (SITE / "results.json").write_text(matches.to_json(orient="records"), encoding="utf-8")


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
def parse(argv=None):
    p = argparse.ArgumentParser(description="NSE dry-volume -> opening-spike screener (Upstox 15m)")
    p.add_argument("--date", default="today", help="today | latest | YYYY-MM-DD")
    p.add_argument("--universe", default="union", choices=["nifty500", "fno", "union", "intersection"])
    p.add_argument("--min-turnover-cr", type=float, default=20.0)
    p.add_argument("--dry-days", type=int, default=2)
    p.add_argument("--dry-avg", type=float, default=0.5)
    p.add_argument("--dry-peak", type=float, default=0.6)
    p.add_argument("--min-spike-prev", type=float, default=5.0)
    p.add_argument("--min-spike", type=float, default=0.0)
    p.add_argument("--base-days", type=int, default=10)
    p.add_argument("--rps", type=float, default=6.0, help="max Upstox requests per second")
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--limit", type=int, default=0, help="debug: only first N symbols")
    return p.parse_args(argv)


def run(a):
    now_ist = pd.Timestamp.now(tz=S.IST)
    today = now_ist.date()
    stamp = f"{now_ist:%d %b %Y, %I:%M %p} IST"
    token = os.getenv("UPSTOX_TOKEN", "").strip()

    instruments = load_instruments()
    uni, notes = build_universe(a.universe, instruments)
    if a.limit:
        uni = dict(list(sorted(uni.items()))[:a.limit])
    print(f"Universe '{a.universe}': {len(uni)} stocks")
    for n in notes:
        print("note:", n)
    if not uni:
        sys.exit("Universe is empty.")

    up = Upstox(token, a.rps)

    if a.date == "today":
        target, live = today, True
        if not token:
            sys.exit("UPSTOX_TOKEN is not set (needed for today's intraday candles).")
    elif a.date == "latest":
        probe = uni.get("RELIANCE") or next(iter(uni.values()))
        df, _ = up.hist(probe, today.isoformat(), (today - dt.timedelta(days=10)).isoformat())
        if df is None:
            sys.exit("Could not determine the latest session (probe request failed).")
        target, live = S.normalize(df).index[-1].date(), False
    else:
        target = dt.date.fromisoformat(a.date)
        live = False

    results, status, stats = scan(a, uni, up, target, live)

    final = [r for r in results
             if r["turn_ok"] and r["dry_ok"] and r["spike_prev_ok"] and r["spike_ok"]]
    n_dry = sum(r["dry_ok"] for r in results)
    n_both = sum(r["turn_ok"] and r["dry_ok"] for r in results)
    funnel = [
        f"Stocks in universe           : {len(uni)}",
        f"Usable data                  : {stats['usable']}",
        f"Opening turnover >= {a.min_turnover_cr:g} Cr    : {stats['turn']}",
        f"Previous {a.dry_days} day(s) DRY         : {n_dry}",
        f"Turnover + dry               : {n_both}",
        f"Final (opening >= {a.min_spike_prev:g}x prev peak): {len(final)}",
        f"Skipped / failed             : {status}",
    ] + [f"note: {n}" for n in notes]
    print("\n".join(["", "=== FUNNEL ==="] + funnel))

    sub = f"Session {target} | updated {stamp} | {len(uni)} stocks | {len(final)} match"
    cols = [c for c, _ in COLS]

    if live and up.auth_failed and stats["usable"] == 0:
        msg = ("UPSTOX_TOKEN was rejected (expired or not allowed for intraday candles). "
               "Generate a fresh access token and update the GitHub secret.")
        print(msg)
        write_site(sub, funnel, pd.DataFrame(columns=cols), pd.DataFrame(columns=cols), msg)
        S.write_summary("### Volume screener\n" + msg)
        sys.exit(1)

    if stats["usable"] == 0:
        msg = (f"No 15m data for {target}: market holiday, session not started, "
               f"or data not available yet.")
        print(msg)
        write_site(sub, funnel, pd.DataFrame(columns=cols), pd.DataFrame(columns=cols), msg)
        S.write_summary("### Volume screener\n" + msg)
        return

    out = pd.DataFrame(final)[cols] if final else pd.DataFrame(columns=cols)
    out = out.sort_values("OpenTurnoverCr", ascending=False)
    near = sorted([r for r in results if r["turn_ok"] and not r["dry_ok"]],
                  key=lambda r: r["PrevAvgRatio"])[:10]
    near_df = pd.DataFrame(near)[cols] if near else pd.DataFrame(columns=cols)

    write_site(sub, funnel, out, near_df, "Koi stock match nahi hua")
    OUT_DIR.mkdir(exist_ok=True)
    out.to_csv(OUT_DIR / f"upstox_screener_{target}.csv", index=False)

    print(f"\n=== MATCHES ({len(out)}) ===")
    print(out.to_string(index=False) if len(out) else "None")
    S.write_summary("\n".join([f"### Volume screener - {target}", "", "```", *funnel, "```", "",
                               S.to_md(out) if len(out) else "_No matches._"]))
    if len(out):
        lines = [f"Volume dry -> opening spike | {target}"]
        for _, r in out.head(20).iterrows():
            lines.append(f"{r.Symbol}: {r.OpenTurnoverCr} Cr, {r.SpikeVsPrevPeakX}x prev peak, gap {r.GapPct}%")
        S.notify_telegram("\n".join(lines))


if __name__ == "__main__":
    run(parse())
