#!/usr/bin/env python3
"""
NSE volume scanner on UPSTOX 15m candles  ->  data.json + interactive page (GitHub Pages)

Universe (default "union"):  Nifty 500  +  F&O stocks  +  EVERY NSE stock priced above --price-min (Rs 100)

Backend (this file) collects, for every stock whose opening 15m candle turnover is >= --floor-cr:
   - opening candle volume / turnover / gap / live price
   - per-session 15m volume stats (sum, bars, peak) for the last 15 sessions
The page (frontend.py) applies all thresholds IN THE BROWSER, so every setting (turnover, dry days,
dry ratios, spike, price filter ...) can be changed on the page without re-running.

To keep API calls low, one batch-LTP pass runs first (500 stocks per call): it gives the price (for the
"price above 100" rule) and the day's volume so far. A stock whose whole-day turnover is still below the
floor cannot have a big opening candle, so it is skipped without fetching candles.

Needs env var UPSTOX_TOKEN (GitHub secret).
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import gzip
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
from frontend import INDEX_HTML

BASE = "https://api.upstox.com/v3/historical-candle"
QUOTE_URL = "https://api.upstox.com/v3/market-quote/ltp"
INSTR_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
SITE = Path("site")
OUT_DIR = Path("results")
KEEP_SESSIONS = 15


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
            if r.status_code in (401, 403):
                self.auth_failed += 1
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

    def quotes(self, keys: list) -> dict:
        """Batch LTP V3 -> {instrument_key: (last_price, day_volume | None, prev_close | None)}"""
        out = {}
        for i in range(0, len(keys), 150):
            chunk = keys[i:i + 150]
            r = self._get(f"{QUOTE_URL}?instrument_key=" + ",".join(quote(k, safe="") for k in chunk))
            if r is None or r.status_code != 200:
                print("LTP request failed:", None if r is None else r.status_code)
                continue
            for v in (r.json().get("data") or {}).values():
                tok = v.get("instrument_token")
                if tok and v.get("last_price") is not None:
                    out[tok] = (float(v["last_price"]), v.get("volume"), v.get("cp"))
        return out

    def today(self, key: str):
        """Today's 15m candles."""
        return self._parse(self._get(f"{BASE}/intraday/{quote(key, safe='')}/minutes/15"))

    def hist(self, key: str, to_date: str, from_date: str):
        """Historical 15m candles (max ~1 month per call)."""
        return self._parse(self._get(f"{BASE}/{quote(key, safe='')}/minutes/15/{to_date}/{from_date}"))


# ----------------------------------------------------------------------------
# Universe (Upstox instrument master + NSE Nifty 500 list)
# ----------------------------------------------------------------------------
def load_instruments() -> list:
    r = requests.get(INSTR_URL, timeout=180)
    r.raise_for_status()
    return json.loads(gzip.decompress(r.content))


def _is_fund(i: dict) -> bool:
    name, sym = str(i.get("name", "")).upper(), str(i.get("trading_symbol", "")).upper()
    return "BEES" in sym or any(t in name for t in ("ETF", "LIQUID", " FUND"))


def build_universe(kind: str, instruments: list):
    """-> (uni {symbol: key}, n500 set, fno set, notes)"""
    eq, eq_plain, fno_map = {}, {}, {}
    for i in instruments:
        seg, typ = i.get("segment"), i.get("instrument_type")
        if seg == "NSE_EQ" and typ == "EQ":
            sym = str(i.get("trading_symbol", "")).upper()
            eq[sym] = i["instrument_key"]
            if not _is_fund(i):
                eq_plain[sym] = i["instrument_key"]
        elif seg == "NSE_FO" and typ == "FUT" and i.get("underlying_type") == "EQUITY":
            fno_map[str(i.get("underlying_symbol", "")).upper()] = i["underlying_key"]

    notes = []
    try:
        syms = S.load_symbols("nifty500")
    except SystemExit:
        syms = set()
        notes.append("Nifty 500 list download nahi hui (NSE block kar raha hai), isliye Nifty 500 toggle khaali rahega. "
                     "Repo mein data/nifty500.csv upload karo.")
    n500 = {s: eq[s] for s in syms if s in eq}
    miss = len(syms) - len(n500)
    if miss:
        notes.append(f"{miss} Nifty 500 symbols not found in Upstox NSE_EQ list (renamed/new)")

    if kind == "union":
        uni = {**eq_plain, **fno_map, **n500}
    elif kind == "price":
        uni = dict(eq_plain)
    elif kind == "nifty500":
        uni = dict(n500) if n500 else dict(fno_map)
    elif kind == "fno":
        uni = dict(fno_map)
    else:  # intersection
        uni = {s: k for s, k in n500.items() if s in fno_map} if n500 else dict(fno_map)
    return uni, set(n500), set(fno_map), notes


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


def make_row(sym, raw, target, n500, fno):
    """Per-stock raw numbers for the page. None if the data is unusable."""
    d = S.normalize(raw)
    if d.empty:
        return None
    dates = pd.Series(d.index.date, index=d.index).values
    today = d[dates == target]
    if today.empty or today.index[0].time() != dt.time(9, 15):
        return None
    prior = d[dates < target]
    if prior.empty:
        return None
    pdates = pd.Series(prior.index.date, index=prior.index).values
    stats = [[int(v.sum()), int(v.count()), int(v.max())]
             for _, v in prior["Volume"].groupby(pdates)]
    stats = stats[-KEEP_SESSIONS:]
    o = today.iloc[0]
    vol = float(o["Volume"])
    tp = (float(o["High"]) + float(o["Low"]) + float(o["Close"])) / 3.0
    prev_close = float(prior["Close"].iloc[-1])
    last = float(today["Close"].iloc[-1])
    return {
        "s": sym,
        "n5": int(sym in n500),
        "fo": int(sym in fno),
        "turn": round(vol * tp / 1e7, 2),
        "ov": int(vol),
        "gap": round((float(o["Open"]) / prev_close - 1) * 100, 2),
        "oc": round((float(o["Close"]) / float(o["Open"]) - 1) * 100, 2),
        "ltp": round(last, 2),
        "chg": round((last / prev_close - 1) * 100, 2),
        "d": stats,
        "_t": today.index[-1],
    }


# ----------------------------------------------------------------------------
# Scan
# ----------------------------------------------------------------------------
def prefilter(a, uni, up, n500, fno, use_volume):
    """Stage 0: one batch-LTP pass -> price rule + (necessary) day-turnover rule. -> (symbols, info)"""
    q = up.quotes(list(uni.values()))
    info = {"universe": len(uni), "quoted": len(q)}
    guarded = a.universe in ("union", "price")

    if not q:
        print("Quotes unavailable: skipping the price/volume prefilter.")
        base = [s for s in uni if not guarded or s in n500 or s in fno]
        info.update(member=len(base), liquid=len(base), skipped=True)
        return sorted(base), info

    def member(s, price):
        if a.universe == "union":
            return s in n500 or s in fno or price > a.price_min
        if a.universe == "price":
            return price > a.price_min
        return True

    members, liquid = [], []
    for s, key in uni.items():
        t = q.get(key)
        if t is None:                      # no quote: keep only if it belongs to a named list
            if guarded and not (s in n500 or s in fno):
                continue
            members.append(s)
            liquid.append(s)
            continue
        price, vol, _ = t
        if not member(s, price):
            continue
        members.append(s)
        if use_volume and isinstance(vol, (int, float)) and price * vol / 1e7 < a.floor_cr:
            continue                       # whole-day turnover is below the floor -> opening candle is too
        liquid.append(s)
    if members and not liquid:
        print("Day-volume prefilter removed everything -> ignoring it.")
        liquid = members
    info.update(member=len(members), liquid=len(liquid))
    return sorted(liquid), info


def scan(a, uni, up, target, live, n500, fno, use_volume):
    """-> frames {symbol: combined raw df} for stocks with opening turnover >= floor"""
    syms, pre = prefilter(a, uni, up, n500, fno, use_volume)
    print(f"Stage 0: {pre['universe']} in universe, {pre['quoted']} quoted, {pre['member']} pass the universe/price rule, "
          f"{pre['liquid']} to fetch")
    status, frames = {}, {}
    stats = {"usable": 0, "floor": 0, "pre": pre}
    from_d = lambda d: (d - dt.timedelta(days=28)).isoformat()  # noqa: E731

    if live:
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
            if turn >= a.floor_cr:
                survivors[s] = df
        print(f"Stage 1: {stats['usable']} usable, {len(survivors)} with opening turnover >= {a.floor_cr:g} Cr")
        yday = target - dt.timedelta(days=1)
        hist = pmap(lambda s: up.hist(uni[s], yday.isoformat(), from_d(yday)), list(survivors), a.workers)
        for s, tup in hist.items():
            hdf, code = tup if tup else (None, None)
            if hdf is None:
                bump(status, f"hist_http_{code}")
                continue
            raw = pd.concat([hdf, survivors[s]])
            frames[s] = raw[~raw.index.duplicated(keep="last")].sort_index()
    else:
        data = pmap(lambda s: up.hist(uni[s], target.isoformat(), from_d(target)), syms, a.workers)
        for s, tup in data.items():
            df, code = tup if tup else (None, None)
            if df is None:
                bump(status, f"hist_http_{code}")
                continue
            info = opening_info(df, target)
            if info is None:
                bump(status, "no_open_bar")
                continue
            stats["usable"] += 1
            if info[0] >= a.floor_cr:
                frames[s] = df
    stats["floor"] = len(frames)
    return frames, status, stats


def latest_session(up, uni, today):
    probe = uni.get("RELIANCE") or next(iter(uni.values()))
    df, _ = up.hist(probe, today.isoformat(), (today - dt.timedelta(days=10)).isoformat())
    if df is None:
        return None
    return S.normalize(df).index[-1].date()


# ----------------------------------------------------------------------------
# Output
# ----------------------------------------------------------------------------
def write_site(data: dict):
    SITE.mkdir(exist_ok=True)
    (SITE / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (SITE / "data.json").write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")


def prev_notified(target) -> set:
    """Symbols already alerted today (read from the previously deployed data.json)."""
    repo = os.getenv("GITHUB_REPOSITORY", "")
    if "/" not in repo:
        return set()
    owner, name = repo.split("/", 1)
    try:
        j = requests.get(f"https://{owner}.github.io/{name}/data.json", timeout=15).json()
        if j.get("target") == str(target):
            return set(j.get("notified", []))
    except Exception:  # noqa: BLE001
        pass
    return set()


def parse(argv=None):
    p = argparse.ArgumentParser(description="NSE dry-volume -> opening-spike scanner (Upstox 15m)")
    p.add_argument("--date", default="today", help="today | latest | YYYY-MM-DD")
    p.add_argument("--universe", default="union",
                   choices=["union", "price", "nifty500", "fno", "intersection"],
                   help="union = Nifty 500 + F&O + all NSE stocks above --price-min")
    p.add_argument("--price-min", type=float, default=100.0,
                   help="NSE stocks above this price are scanned even if they are not in Nifty 500 / F&O")
    p.add_argument("--floor-cr", type=float, default=5.0,
                   help="data floor: stocks below this opening turnover are not sent to the page")
    p.add_argument("--min-turnover-cr", type=float, default=20.0, help="default on the page + Telegram")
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
    updated_text = f"{now_ist:%d %b %Y, %I:%M %p} IST"
    token = os.getenv("UPSTOX_TOKEN", "").strip()

    instruments = load_instruments()
    uni, n500, fno, notes = build_universe(a.universe, instruments)
    if a.limit:
        uni = dict(list(sorted(uni.items()))[:a.limit])
    print(f"Universe '{a.universe}': {len(uni)} stocks before the price/volume filters")
    for n in notes:
        print("note:", n)
    if not uni:
        sys.exit("Universe is empty.")

    up = Upstox(token, a.rps)
    banner = " ".join(n for n in notes if n.startswith("Nifty 500 list"))

    if a.date == "today":
        if not token:
            sys.exit("UPSTOX_TOKEN is not set.")
        target, live, use_volume = today, True, True
    elif a.date == "latest":
        target = latest_session(up, uni, today)
        if target is None:
            sys.exit("Could not determine the latest session (probe request failed).")
        live, use_volume = False, True
    else:
        target, live, use_volume = dt.date.fromisoformat(a.date), False, False

    frames, status, stats = scan(a, uni, up, target, live, n500, fno, use_volume)

    # market closed / holiday -> fall back to the last session so the page is still useful
    if live and stats["usable"] == 0 and not up.auth_failed:
        last = latest_session(up, uni, today)
        if last is not None:
            banner = (banner + " " if banner else "") + (
                f"Aaj ({today:%d %b}) market band hai ya data abhi nahi aaya. "
                f"Last session ({last:%d %b %Y}) ka data dikha rahe hain.")
            print(banner)
            target, live = last, False
            frames, status, stats = scan(a, uni, up, target, False, n500, fno, True)

    defaults = {"minTurn": a.min_turnover_cr, "dryDays": a.dry_days, "dryAvg": a.dry_avg,
                "dryPeak": a.dry_peak, "spikePrev": a.min_spike_prev, "spikeBase": a.min_spike,
                "baseDays": a.base_days, "priceMin": a.price_min, "refresh": 60}
    base_data = {"target": str(target), "live": live, "updated_text": updated_text,
                 "generated_iso": now_ist.isoformat(), "floor_cr": a.floor_cr, "price_min": a.price_min,
                 "defaults": defaults, "banner": banner, "scanned": stats["usable"],
                 "stocks": [], "notified": [], "status": status}

    if live and up.auth_failed and stats["usable"] == 0:
        msg = ("UPSTOX_TOKEN reject ho gaya (expire ya permission nahi). "
               "Naya access token bana ke GitHub secret update karo.")
        print(msg)
        base_data["error"] = msg
        write_site(base_data)
        S.write_summary("### Volume scanner\n" + msg)
        sys.exit(1)

    if stats["usable"] == 0:
        msg = f"{target}: 15m data nahi mila (market holiday ya data available nahi)."
        print(msg)
        base_data["error"] = msg
        write_site(base_data)
        S.write_summary("### Volume scanner\n" + msg)
        return

    rows, last_ts, results = [], None, []
    for s, raw in frames.items():
        row = make_row(s, raw, target, n500, fno)
        if row is None:
            continue
        ts = row.pop("_t")
        last_ts = ts if last_ts is None or ts > last_ts else last_ts
        rows.append(row)
        res, st = S.analyze(s, raw, target, a, live=live)
        bump(status, st)
        if res:
            results.append(res)

    final = [r for r in results
             if r["turn_ok"] and r["dry_ok"] and r["spike_prev_ok"] and r["spike_ok"]]
    final_syms = {r["Symbol"] for r in final}
    already = prev_notified(target)
    new_syms = sorted(final_syms - already)

    base_data.update({
        "stocks": rows,
        "last_candle": last_ts.tz_convert(S.IST).strftime("%H:%M") if last_ts is not None else "",
        "notified": sorted(already | final_syms),
        "status": status,
    })
    write_site(base_data)

    pre = stats["pre"]
    funnel = [
        f"Universe                     : {pre['universe']}",
        f"Quotes received              : {pre['quoted']}",
        f"Pass universe/price rule     : {pre['member']}  (Nifty 500 / F&O / price > {a.price_min:g})",
        f"Candles fetched (day turnover >= {a.floor_cr:g} Cr): {pre['liquid']}",
        f"Usable data                  : {stats['usable']}",
        f"Opening turnover >= {a.floor_cr:g} Cr (floor): {stats['floor']}",
        f"Stocks sent to page          : {len(rows)}",
        f"Match with default settings  : {len(final)}  (turnover>={a.min_turnover_cr:g}Cr, {a.dry_days} dry days, "
        f">={a.min_spike_prev:g}x dry peak)",
        f"Skipped / failed             : {status}",
    ] + [f"note: {n}" for n in notes]
    print("\n".join(["", "=== FUNNEL ==="] + funnel))

    cols = ["Symbol", "Date", "OpenTurnoverCr", "OpenVol", "SpikeVsPrevPeakX", "SpikeX",
            "PrevAvgRatio", "PrevPeakRatio", "GapPct", "OpenCandlePct", "Close"]
    out = pd.DataFrame(final)[cols] if final else pd.DataFrame(columns=cols)
    out = out.sort_values("OpenTurnoverCr", ascending=False)
    OUT_DIR.mkdir(exist_ok=True)
    out.to_csv(OUT_DIR / f"upstox_screener_{target}.csv", index=False)
    print(f"\n=== MATCHES with default settings ({len(out)}) ===")
    print(out.to_string(index=False) if len(out) else "None")
    S.write_summary("\n".join([f"### Volume scanner - {target}", "", "```", *funnel, "```", "",
                               S.to_md(out) if len(out) else "_No matches with default settings._"]))

    if new_syms and live:
        lines = [f"Volume dry -> opening spike | {target}"]
        for _, r in out[out["Symbol"].isin(new_syms)].head(20).iterrows():
            lines.append(f"{r.Symbol}: {r.OpenTurnoverCr} Cr, {r.SpikeVsPrevPeakX}x prev peak, gap {r.GapPct}%")
        S.notify_telegram("\n".join(lines))


if __name__ == "__main__":
    run(parse())
