"""
WuWei Core — Read-Only MT5 M1 Historical Data Exporter (Step 0b)
================================================================
STRICTLY READ-ONLY DATA EXPORT:
- ONLY uses: mt5.initialize(), mt5.copy_rates_range(), mt5.shutdown()
- NO order_send, NO positions_get, NO history_deals_get, NO account_info, NO symbol_select.
- Exports M1 OHLCV bars for all 17 active symbols from 2026-11-23 00:00 to 2026-12-02 00:00
  into analysis/data/<SYMBOL>_M1.csv.

Run manually by user:
    python analysis/export_m1.py
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

WORKDIR = Path(__file__).resolve().parent.parent
OUT_DIR = WORKDIR / "analysis" / "data"

# 17 active symbols (21 configured minus excluded: EURJPY, USDCAD, USDCHF, DE30)
ACTIVE_SYMBOLS = [
    "XAUUSD",
    "XAGUSD",
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "AUDUSD",
    "NZDUSD",
    "GBPJPY",
    "EURGBP",
    "AUDJPY",
    "US30",
    "US500",
    "USTEC",
    "USOIL",
    "UKOIL",
    "BTCUSD",
    "ETHUSD",
]

DATE_FROM = datetime(2026, 11, 23, 0, 0, 0)
DATE_TO = datetime(2026, 12, 2, 0, 0, 0)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    if not mt5.initialize():
        print("[ERROR] mt5.initialize() failed. Ensure MT5 terminal is open and logged in.")
        sys.exit(1)

    exported = 0
    failed = []
    try:
        for sym in ACTIVE_SYMBOLS:
            # Try Exness 'm' suffix first, then raw generic symbol (using ONLY copy_rates_range)
            rates = mt5.copy_rates_range(f"{sym}m", mt5.TIMEFRAME_M1, DATE_FROM, DATE_TO)
            used_name = f"{sym}m"
            if rates is None or len(rates) == 0:
                rates = mt5.copy_rates_range(sym, mt5.TIMEFRAME_M1, DATE_FROM, DATE_TO)
                used_name = sym

            if rates is None or len(rates) == 0:
                print(f"[MISS] {sym}: no M1 bars returned for {DATE_FROM} -> {DATE_TO}")
                failed.append(sym)
                continue

            df = pd.DataFrame(rates)
            df_out = pd.DataFrame({
                "time_epoch": df["time"].astype("int64"),
                "timestamp": pd.to_datetime(df["time"], unit="s").dt.strftime("%Y-%m-%d %H:%M:%S"),
                "open": df["open"].astype(float),
                "high": df["high"].astype(float),
                "low": df["low"].astype(float),
                "close": df["close"].astype(float),
                "tick_volume": df["tick_volume"].astype(int),
                "spread": df["spread"].astype(int),
                "real_volume": df["real_volume"].astype(int),
            })
            out_path = OUT_DIR / f"{sym}_M1.csv"
            df_out.to_csv(out_path, index=False)
            exported += 1
            print(
                f"[OK] {sym:6s} ({used_name:7s}) -> {out_path.name:16s} | "
                f"{len(df_out):6d} bars | {df_out['timestamp'].iloc[0]} .. {df_out['timestamp'].iloc[-1]}"
            )
    finally:
        mt5.shutdown()

    print(f"\nDone: {exported}/{len(ACTIVE_SYMBOLS)} symbols exported to {OUT_DIR}.")
    if failed:
        print(f"Missing symbols ({len(failed)}): {failed}")


if __name__ == "__main__":
    main()
