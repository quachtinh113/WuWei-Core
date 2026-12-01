"""
WuWei Core — Read-Only MT5 M1 & H1 Historical Data Exporter (Phase 0)
=====================================================================
STRICTLY READ-ONLY DATA EXPORT:
- ONLY calls: mt5.initialize() (NO login/password/server args),
              mt5.copy_rates_range(), mt5.shutdown().
- NO order_send, NO positions_get, NO history_deals_get, NO account_info, NO symbol_select.
- Exports for all 17 active symbols:
    1) M1: 2026-11-23 00:00 -> 2026-12-02 00:00 -> analysis/data/<SYMBOL>_M1.csv
    2) H1: 2024-01-01 00:00 -> now              -> analysis/data/<SYMBOL>_H1.csv
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

WORKDIR = Path(__file__).resolve().parent.parent
OUT_DIR = WORKDIR / "analysis" / "data"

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

M1_FROM = datetime(2026, 11, 23, 0, 0, 0)
M1_TO = datetime(2026, 12, 2, 0, 0, 0)

H1_FROM = datetime(2024, 1, 1, 0, 0, 0)
H1_TO = datetime.now()


def export_series(sym: str, tf_code: int, tf_label: str, d_from: datetime, d_to: datetime) -> bool:
    rates = mt5.copy_rates_range(f"{sym}m", tf_code, d_from, d_to)
    used_name = f"{sym}m"
    if rates is None or len(rates) == 0:
        rates = mt5.copy_rates_range(sym, tf_code, d_from, d_to)
        used_name = sym

    if rates is None or len(rates) == 0:
        print(f"[MISS] {sym:6s} {tf_label}: no bars returned ({d_from} -> {d_to})")
        return False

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
    out_path = OUT_DIR / f"{sym}_{tf_label}.csv"
    df_out.to_csv(out_path, index=False)
    print(
        f"[OK] {sym:6s} {tf_label} ({used_name:7s}) -> {out_path.name:16s} | "
        f"{len(df_out):6d} bars | {df_out['timestamp'].iloc[0]} .. {df_out['timestamp'].iloc[-1]}"
    )
    return True


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    if not mt5.initialize():
        print("[ERROR] mt5.initialize() failed. Ensure MT5 terminal is running.")
        sys.exit(1)

    m1_ok, h1_ok = 0, 0
    m1_miss, h1_miss = [], []
    try:
        for sym in ACTIVE_SYMBOLS:
            if export_series(sym, mt5.TIMEFRAME_M1, "M1", M1_FROM, M1_TO):
                m1_ok += 1
            else:
                m1_miss.append(sym)
            if export_series(sym, mt5.TIMEFRAME_H1, "H1", H1_FROM, H1_TO):
                h1_ok += 1
            else:
                h1_miss.append(sym)
    finally:
        mt5.shutdown()

    print(f"\nSummary: M1={m1_ok}/{len(ACTIVE_SYMBOLS)} | H1={h1_ok}/{len(ACTIVE_SYMBOLS)}")
    if m1_miss:
        print(f"M1 missing: {m1_miss}")
    if h1_miss:
        print(f"H1 missing: {h1_miss}")


if __name__ == "__main__":
    main()
