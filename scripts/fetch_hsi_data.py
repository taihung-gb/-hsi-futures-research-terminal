#!/usr/bin/env python3
"""
HSI Futures Research Terminal v8.3 (GitHub Actions Data Collector)
- Downloads 2 years of daily HSI data (^HSI via Yahoo Finance) as data/hsi_1d.csv
- Preserves and merges any existing data/hkex_hsi_oi.csv (never overwrites valid OI with 0 or NULL)
- Writes data/manifest.json for GitHub Pages auto-sync provenance
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

OUT_CSV = DATA_DIR / "hsi_1d.csv"
OI_CSV = DATA_DIR / "hkex_hsi_oi.csv" if (DATA_DIR / "hkex_hsi_oi.csv").exists() else ROOT / "hkex_hsi_oi.csv"
MANIFEST_JSON = DATA_DIR / "manifest.json"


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

    rows = []
    oi_matched = 0
    for _, r in raw.iterrows():
        dt = pd.to_datetime(r[date_col])
        dk = dt.strftime("%Y-%m-%d")
        o, h, l, c = float(r["Open"]), float(r["High"]), float(r["Low"]), float(r["Close"])
        if pd.isna(o) or pd.isna(h) or pd.isna(l) or pd.isna(c):
            continue
        h = max(h, o, c)
        l = min(l, o, c)
        vol = int(max(0, round(float(r["Volume"])))) if pd.notna(r["Volume"]) else 0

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
        "source": "yahoo_finance_spot_proxy",
        "note": "OHLCV 由 GitHub Actions 自動抓取 ^HSI 日線；OI 與結算價由 data/hkex_hsi_oi.csv 按日期嚴格合併（不補 0）",
        "updated_at_utc": now_utc,
        "first_bar_date": first_date,
        "latest_bar_date": latest_date,
        "rows": int(len(out_df)),
        "oi_rows": int(oi_matched),
    }
    MANIFEST_JSON.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {len(out_df)} bars ({first_date} ~ {latest_date}), OI matched: {oi_matched}")


if __name__ == "__main__":
    main()
