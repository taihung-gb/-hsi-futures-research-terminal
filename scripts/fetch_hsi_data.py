#!/usr/bin/env python3
"""
HSI Futures Research Terminal v8.4 (GitHub Actions Auto OHLCV + HKEX OI Collector)
- Downloads 2 years of daily HSI bars (^HSI via Yahoo Finance) -> data/hsi_1d.csv
- Automatically fetches missing recent HSI Futures OI & Settlement Price from HKEX
  Daily Market Report: https://www.hkex.com.hk/eng/stat/dmstat/dayrpt/hsif{YYMMDD}.htm
- Appends newly fetched valid OI/Settlement into data/hkex_hsi_oi.csv (merge-on-null;
  never overwrites existing valid OI, blocks OI=0 and |OI-Close|<=3% anomalies)
- Writes data/manifest.json for GitHub Pages auto-sync provenance
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

OUT_CSV = DATA_DIR / "hsi_1d.csv"
OI_CSV = DATA_DIR / "hkex_hsi_oi.csv" if (DATA_DIR / "hkex_hsi_oi.csv").exists() else ROOT / "hkex_hsi_oi.csv"
OUT_OI_CSV = DATA_DIR / "hkex_hsi_oi.csv"
MANIFEST_JSON = DATA_DIR / "manifest.json"

# HKEX_OI_MODE: "total" (all months combined, ~135k-180k) or "front_month" (active front month)
OI_MODE = os.environ.get("HKEX_OI_MODE", "total").strip().lower()
HKEX_LOOKBACK_BARS = int(os.environ.get("HKEX_LOOKBACK_BARS", "10"))


def load_oi_map() -> dict[str, dict[str, str]]:
    oi_map: dict[str, dict[str, str]] = {}
    if not OI_CSV.exists():
        return oi_map
    df = pd.read_csv(OI_CSV)
    df.columns = [str(c).strip().lower() for c in df.columns]
    date_col = next((c for c in ["date", "timestamp", "trading_date"] if c in df.columns), None)
    oi_col = next((c for c in ["open_interest", "oi"] if c in df.columns), None)
    st_col = next((c for c in ["settlement_price", "settlement", "settle"] if c in df.columns), None)
    tag_col = next((c for c in ["oi_tag", "tag"] if c in df.columns), None)
    if not date_col:
        return oi_map

    for _, row in df.iterrows():
        dk = str(row[date_col]).strip()[:10]
        if not dk or dk == "nan":
            continue
        oi_val = ""
        if oi_col and pd.notna(row[oi_col]):
            try:
                iv = int(float(str(row[oi_col]).replace(",", "").strip()))
                if iv > 0:
                    oi_val = str(iv)
            except ValueError:
                pass
        st_val = ""
        if st_col and pd.notna(row[st_col]):
            try:
                fv = float(str(row[st_col]).replace(",", "").strip())
                if fv > 0:
                    st_val = f"{fv:.2f}".rstrip("0").rstrip(".")
            except ValueError:
                pass
        tag_val = ""
        if tag_col and pd.notna(row[tag_col]):
            tag_val = str(row[tag_col]).strip().upper()
        oi_map[dk] = {"oi": oi_val, "settle": st_val, "tag": tag_val}
    return oi_map


def save_oi_map(oi_map: dict[str, dict[str, str]]) -> None:
    rows = []
    for dk in sorted(oi_map.keys()):
        rec = oi_map[dk]
        if not rec.get("oi") and not rec.get("settle"):
            continue
        rows.append({
            "date": dk,
            "open_interest": rec.get("oi", ""),
            "settlement_price": rec.get("settle", ""),
            "oi_tag": rec.get("tag", ""),
        })
    if rows:
        pd.DataFrame(rows).to_csv(OUT_OI_CSV, index=False, encoding="utf-8")


def parse_hkex_hsif_report(raw_html: str, ref_close: float | None = None) -> dict[str, str] | None:
    """
    Parse HKEX Daily Market Report (hsifYYMMDD.htm) for Hang Seng Index Futures.
    Extracts front-month settlement price and open interest (total or front_month).
    """
    pre_blocks = re.findall(r"<pre[^>]*>(.*?)</pre>", raw_html, flags=re.I | re.S)
    text = "\n".join(pre_blocks) if pre_blocks else re.sub(r"<[^>]+>", " ", raw_html)
    text = html_lib.unescape(text)
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]

    # Parse contract-month rows (e.g. DEC-26, JAN-27) and TOTAL row
    month_pat = re.compile(r"^\s*([A-Z]{3}-\d{2})\s+(.+)$")
    total_pat = re.compile(r"^\s*TOTAL\s+(.+)$", re.I)

    contracts = []
    total_oi = None

    for ln in lines:
        m = month_pat.match(ln)
        if m:
            code = m.group(1)
            body = m.group(2)
            # Extract signed/unsigned numbers (ignore '-' placeholders)
            tokens = re.findall(r"[+-]?\d[\d,]*(?:\.\d+)?", body)
            if len(tokens) < 3:
                continue

            # In HKEX hsif combined/day summary, last 2 numeric tokens are OPEN INTEREST and CHGE IN OI
            # Guard: OI must be an unsigned positive integer (>= 100)
            oi_tok = tokens[-2].replace(",", "")
            if not re.fullmatch(r"\d+", oi_tok):
                continue
            oi_int = int(oi_tok)

            # Find settlement price candidate: numeric token closest to ref_close (within +-8%)
            # or a 5-digit price in [10000, 45000] excluding the trailing volume/OI/OI-change tokens
            # HKEX欄位嚴格位置: [AHT開高低收量][日市開高低量 結算 變動][合約高低 量 OI OI變]
            # 結算價 = tokens[9]; 合約高低(tokens[11],tokens[12])絕不可當結算
            if len(tokens) >= 16:
                _sv = float(tokens[9].replace(",", ""))
                contracts.append({"code": code, "oi": oi_int,
                                  "settle": _sv if 10000 <= _sv <= 45000 else None})
                continue
            price_candidates = []
            for tok in tokens[:-3]:
                if tok.startswith("+") or tok.startswith("-"):
                    continue
                val = float(tok.replace(",", ""))
                if 10000 <= val <= 45000:
                    price_candidates.append(val)

            settle_val = None
            if price_candidates:
                if ref_close and ref_close > 0:
                    in_band = [v for v in price_candidates if abs(v - ref_close) / ref_close <= 0.08]
                    # Settlement price is typically the rightmost valid price before change/volume/OI
                    settle_val = in_band[-1] if in_band else None
                else:
                    settle_val = price_candidates[-1]

            contracts.append({
                "code": code,
                "oi": oi_int,
                "settle": settle_val,
            })
            continue

        mt = total_pat.match(ln)
        if mt:
            tokens = re.findall(r"[+-]?\d[\d,]*(?:\.\d+)?", mt.group(1))
            if len(tokens) >= 2:
                cand = tokens[-2].replace(",", "")
                if re.fullmatch(r"\d+", cand) and int(cand) > 0:
                    total_oi = int(cand)

    if not contracts:
        return None

    # Front month = contract with largest OI among the first 2 listed months (handles roll cleanly)
    top_front = max(contracts[:2], key=lambda x: x["oi"])
    front_oi = top_front["oi"]
    sum_oi = sum(c["oi"] for c in contracts)
    chosen_total_oi = total_oi if (total_oi and total_oi >= front_oi) else sum_oi

    chosen_oi = front_oi if OI_MODE == "front_month" else chosen_total_oi
    chosen_settle = top_front["settle"]

    # Strict anti-corruption checks (never accept OI=0 or price-as-OI)
    if not chosen_oi or chosen_oi <= 0:
        return None
    if ref_close and ref_close > 0 and abs(chosen_oi - ref_close) / ref_close <= 0.03:
        print(f"  [Guard] Blocked suspicious OI={chosen_oi} too close to Close={ref_close}")
        return None

    return {
        "oi": str(chosen_oi),
        "settle": f"{chosen_settle:.2f}".rstrip("0").rstrip(".") if chosen_settle else "",
        "tag": "AUTO",
        "contract": top_front["code"],
        "front_oi": str(front_oi),
        "total_oi": str(chosen_total_oi),
    }


def fetch_hkex_oi_for_date(date_str: str, ref_close: float | None = None) -> dict[str, str] | None:
    """Fetch HKEX hsifYYMMDD.htm for YYYY-MM-DD; returns None if holiday or not yet published."""
    yymmdd = date_str[2:4] + date_str[5:7] + date_str[8:10]
    url = f"https://www.hkex.com.hk/eng/stat/dmstat/dayrpt/hsif{yymmdd}.htm"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,*/*",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw_bytes = resp.read()
        raw_html = raw_bytes.decode("utf-8", errors="replace")
        parsed = parse_hkex_hsif_report(raw_html, ref_close=ref_close)
        if parsed:
            print(
                f"  [HKEX OK] {date_str} ({url}): OI={parsed['oi']} "
                f"(mode={OI_MODE}, front={parsed['front_oi']}, total={parsed['total_oi']}), "
                f"Settle={parsed['settle']} ({parsed['contract']})"
            )
        else:
            print(f"  [HKEX WARN] {date_str}: downloaded report but could not parse OI/Settlement.")
        return parsed
    except urllib.error.HTTPError as e:
        print(f"  [HKEX SKIP] {date_str}: HTTP {e.code} ({url})")
        return None
    except Exception as e:
        print(f"  [HKEX SKIP] {date_str}: {e}")
        return None


def main() -> None:
    print("Fetching ^HSI 2y daily bars from Yahoo Finance...")
    raw = yf.download("^HSI", period="2y", interval="1d", auto_adjust=False, progress=False)
    if raw is None or raw.empty:
        raise RuntimeError("yfinance returned empty dataset for ^HSI")

    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = [c[0] for c in raw.columns]

    raw = raw.reset_index()
    date_col = "Date" if "Date" in raw.columns else raw.columns[0]
    oi_map = load_oi_map()

    # Build clean OHLCV list first
    ohlcv_rows = []
    for _, r in raw.iterrows():
        dt = pd.to_datetime(r[date_col])
        dk = dt.strftime("%Y-%m-%d")
        o, h, l, c = float(r["Open"]), float(r["High"]), float(r["Low"]), float(r["Close"])
        if pd.isna(o) or pd.isna(h) or pd.isna(l) or pd.isna(c):
            continue
        h = max(h, o, c)
        l = min(l, o, c)
        vol = int(max(0, round(float(r["Volume"])))) if pd.notna(r["Volume"]) else 0
        ohlcv_rows.append((dk, o, h, l, c, vol))

    # Auto-fetch missing OI / Settlement from HKEX for the most recent N trading days
    hkex_added = 0
    recent_slice = ohlcv_rows[-HKEX_LOOKBACK_BARS:] if HKEX_LOOKBACK_BARS > 0 else []
    print(f"Checking HKEX daily reports for recent {len(recent_slice)} trading days (mode={OI_MODE})...")
    for dk, _, _, _, c, _ in recent_slice:
        existing = oi_map.get(dk, {})
        if existing.get("oi") and existing.get("settle"):
            continue
        fetched = fetch_hkex_oi_for_date(dk, ref_close=c)
        if fetched:
            merged_oi = existing.get("oi") or fetched["oi"]
            merged_st = existing.get("settle") or fetched["settle"]
            merged_tag = existing.get("tag") or fetched["tag"]
            oi_map[dk] = {"oi": merged_oi, "settle": merged_st, "tag": merged_tag}
            hkex_added += 1

    if hkex_added > 0:
        save_oi_map(oi_map)
        print(f"Updated {OUT_OI_CSV} with {hkex_added} new HKEX OI/Settlement day(s).")

    rows = []
    oi_matched = 0
    for dk, o, h, l, c, vol in ohlcv_rows:
        extra = oi_map.get(dk, {})
        oi_str = extra.get("oi", "")
        st_str = extra.get("settle", "")
        tag_str = extra.get("tag", "")
        if oi_str:
            oi_matched += 1
        rows.append({
            "timestamp": dk,
            "open": f"{o:.2f}",
            "high": f"{h:.2f}",
            "low": f"{l:.2f}",
            "close": f"{c:.2f}",
            "volume": vol,
            "open_interest": oi_str,
            "settlement_price": st_str,
            "oi_tag": tag_str,
        })

    out_df = pd.DataFrame(rows).drop_duplicates(subset=["timestamp"], keep="last").sort_values("timestamp")
    out_df.to_csv(OUT_CSV, index=False, encoding="utf-8")

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    latest_date = str(out_df["timestamp"].iloc[-1]) if not out_df.empty else None
    first_date = str(out_df["timestamp"].iloc[0]) if not out_df.empty else None

    manifest = {
        "version": f"gh_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M')}",
        "source": "yahoo_finance_spot_proxy+hkex_dmstat",
        "note": f"OHLCV 由 GitHub Actions 抓取 ^HSI 日線；OI 與結算價自動抓取 HKEX hsif 日報 (mode={OI_MODE}) 並合併 data/hkex_hsi_oi.csv（不補 0）",
        "updated_at_utc": now_utc,
        "first_bar_date": first_date,
        "latest_bar_date": latest_date,
        "rows": int(len(out_df)),
        "oi_rows": int(oi_matched),
        "hkex_auto_fetched": int(hkex_added),
    }
    MANIFEST_JSON.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {len(out_df)} bars ({first_date} ~ {latest_date}), OI matched: {oi_matched}, newly fetched: {hkex_added}")


if __name__ == "__main__":
    main()
