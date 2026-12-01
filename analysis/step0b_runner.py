"""
WuWei Core — Step 0b Audit Runner v2 (Offline Only, ZERO MT5 Calls)
===================================================================
STRICTLY READ-ONLY on bot codebase & logs. Does NOT touch MT5 API, does NOT modify bot code,
does NOT place orders, does NOT start/stop the live bot.

Includes all Step 0b analyses + v2 upgrades:
  1. True Server Initial Risk Audit (ONLY actual broker fill price + server-rounded S/L + true server quote_fx):
     - Reconciles every ticket against Step 0 (261201_Step0Report.md), lists all differing tickets & exact cause
     - Re-flags cap breaches against exact equity at entry from live_trade.log
  2. Clustered Exposure Audit ("Phơi nhiễm dồn cục"):
     - Event-sweep across every open/close timestamp counting simultaneous same-direction positions
       by currency (USD, GBP, JPY, AUD, NZD, EUR) and by asset group (CRYPTO, OIL, INDEX)
     - Lists every cluster of >= 3 simultaneous same-direction trades, total R of each cluster,
       and identifies which trades entered from a cached hourly signal (backed by shadow_signals.jsonl)
  3. Close-Time Statistics by UTC Hour:
     - Full 24-hour UTC close breakdown + dedicated US macro news window analysis (13:00-15:00 UTC & 13:00-15:59 UTC)
  4. When M1 CSVs are exported into analysis/data/:
     - Auto timezone offset calibration (3 real trades vs M1)
     - Live-parity backtest diff, 14 Reversal Exit M1 replay (USD & R vs 5/14 breakeven),
       R-multiple by signal channel, and reference trailing 2.0/2.5 & 2.5/3.0 ATR sensitivity.

Outputs: export/YYMMDD_Step0b/YYMMDD_Step0bReport_v2.md (sanitized, zero secrets).

Usage:
    python analysis/step0b_runner.py
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

WORKDIR = Path(__file__).resolve().parent.parent
if str(WORKDIR) not in sys.path:
    sys.path.insert(0, str(WORKDIR))

from config.settings import AppSettings, get_settings
from analysis.live_parity_backtest import (
    AUDIT_LOG_PATH,
    DATA_DIR,
    REAL_TRADES_CSV,
    WINDOW_END,
    WINDOW_START,
    LiveParityBacktester,
    SimTrade,
    compute_quote_fx_from_spec,
    find_symbol_data_file,
    load_equity_timeline_from_live_log,
    load_ohlc_dataframe,
    lookup_equity_at,
)

SHADOW_LOG_PATH = WORKDIR / "logs" / "shadow_signals.jsonl"
STEP0_REPORT_PATH = WORKDIR / "export" / "261201_Step0" / "261201_Step0Report.md"

TODAY_YYMMDD = datetime.now().strftime("%y%m%d")
EXPORT_DIR = WORKDIR / "export" / f"{TODAY_YYMMDD}_Step0b"
REPORT_PATH = EXPORT_DIR / f"{TODAY_YYMMDD}_Step0bReport_v3.md"

# 3 diverse real trades for empirical timezone offset calibration
CALIBRATION_TICKETS = ["4254798084", "4253591565", "4257986767"]

# Exness broker price precision (digits) verified against [sl ...] deal comments
BROKER_DIGITS: Dict[str, int] = {
    "EURUSD": 5, "GBPUSD": 5, "AUDUSD": 5, "NZDUSD": 5, "EURGBP": 5,
    "USDCAD": 5, "USDCHF": 5,
    "USDJPY": 3, "GBPJPY": 3, "AUDJPY": 3, "EURJPY": 3,
    "XAUUSD": 3, "XAGUSD": 3, "USOIL": 3, "UKOIL": 3,
    "BTCUSD": 2, "ETHUSD": 2, "US500": 2, "USTEC": 2,
    "US30": 1, "DE30": 1,
}

# Still-open positions at snapshot end (2026-12-01 23:10) for exact concurrency tracking
OPEN_SNAPSHOT_TRADES = [
    {"pos_id": "4271081772", "symbol": "US500", "side": "BUY", "volume": 0.52, "open_time": "2026-12-01 20:00:25"},
    {"pos_id": "4271081775", "symbol": "UKOIL", "side": "BUY", "volume": 0.01, "open_time": "2026-12-01 20:00:25"},
]

TRACKED_CURRENCIES = ["USD", "GBP", "JPY", "AUD", "NZD", "EUR"]
GROUP_MAP = {
    "BTCUSD": "CRYPTO", "ETHUSD": "CRYPTO",
    "USOIL": "OIL", "UKOIL": "OIL",
    "US30": "INDEX", "US500": "INDEX", "USTEC": "INDEX", "DE30": "INDEX",
}


# ==============================================================================
# 1. TRUE SERVER INITIAL RISK & DIFF VS STEP 0
# ==============================================================================

def parse_execution_audit_fills() -> Dict[str, Dict[str, Any]]:
    """Parse [ORDER_FILLED] & preceding [ORDER_SUBMITTED] from execution_audit.log."""
    fills: Dict[str, Dict[str, Any]] = {}
    if not AUDIT_LOG_PATH.exists():
        return fills
    lines = AUDIT_LOG_PATH.read_text(encoding="utf-8", errors="ignore").splitlines()
    pat_fil = re.compile(
        r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] \[ORDER_FILLED\] Ticket=#(\d+) \| (BUY|SELL) ([\d.]+)L (\S+) @ ([\d.]+) \| SL=([\d.]+)"
    )
    pat_sub = re.compile(r"@ ([\d.]+) \| SL=([\d.]+)")
    for i, line in enumerate(lines):
        if line < "[2026-11-27 00:00":
            continue
        m = pat_fil.match(line)
        if not m:
            continue
        ts_s, tk, side, vol_s, bsym, px_s, sl_s = m.groups()
        gsym = bsym[:-1] if bsym.endswith("m") else bsym
        sub_px = float(px_s)
        if i > 0 and "[ORDER_SUBMITTED]" in lines[i - 1]:
            ms = pat_sub.search(lines[i - 1])
            if ms:
                sub_px = float(ms.group(1))
        digits = BROKER_DIGITS.get(gsym, 5)
        fills[tk] = {
            "fill_time": ts_s,
            "ticket": tk,
            "symbol": gsym,
            "side": side,
            "volume": float(vol_s),
            "submitted_price": sub_px,
            "fill_price": float(px_s),
            "raw_sl": float(sl_s),
            "server_sl": round(float(sl_s), digits),
            "digits": digits,
        }
    return fills


def parse_step0_risk_map() -> Dict[str, float]:
    """Read Step 0 reported initial risk (USD) per ticket from 261201_Step0Report.md for exact diff."""
    out: Dict[str, float] = {}
    if not STEP0_REPORT_PATH.exists():
        return out
    pat = re.compile(r"^\|\s*\d+\s*\|\s*`[^`]+`\s*\|\s*`(\d+)`\s*\|(?:[^|]+\|){9}\s*\*\*([\d.]+)\*\*\s*\|")
    for line in STEP0_REPORT_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = pat.match(line)
        if m:
            out[m.group(1)] = float(m.group(2))
    return out


def build_true_server_risk_and_r_tables(
    real_df: pd.DataFrame,
    settings: AppSettings,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Requirement 1:
    Compute initial dollar risk using EXCLUSIVELY:
      - Actual broker fill price (`result.price` from [ORDER_FILLED])
      - Actual server S/L (`round(sl, broker_digits)` as sent via mt5.order_send)
      - True server quote_fx:
          * 1.0 for USD-quoted instruments (EURUSD, GBPUSD, AUDUSD, NZDUSD, XAUUSD, XAGUSD, USOIL, UKOIL, BTCUSD, ETHUSD, US30, US500, USTEC)
          * Exact broker-realized quote_fx = profit / ((exit - entry) * vol * contract_size)
            for non-USD-quoted pairs (*JPY, EURGBP) verified directly from Exness deal settlement.
    Also builds the diff table against Step 0.
    """
    fills = parse_execution_audit_fills()
    step0_risk = parse_step0_risk_map()
    eq_times, eq_vals = load_equity_timeline_from_live_log()

    real_map = {str(r.pos_id): r for r in real_df.itertuples(index=False)}

    # Gather all tickets: 42 closed (including #4248774689 opened 11-27 14:00) + 2 open at snapshot
    all_tickets = list(real_map.keys())
    for ot in OPEN_SNAPSHOT_TRADES:
        if ot["pos_id"] not in real_map:
            all_tickets.append(ot["pos_id"])

    # Sort chronologically by actual fill_time
    def _sort_key(tk: str) -> str:
        if tk in fills:
            return fills[tk]["fill_time"]
        if tk in real_map:
            return str(real_map[tk].open_time)
        return "9999"

    all_tickets.sort(key=_sort_key)

    rows = []
    diff_rows = []
    for tk in all_tickets:
        f = fills.get(tk)
        rm = real_map.get(tk)

        if f:
            sym = f["symbol"]
            side = f["side"]
            vol = f["volume"]
            open_time = f["fill_time"]
            fill_px = f["fill_price"]
            sub_px = f["submitted_price"]
            raw_sl = f["raw_sl"]
            server_sl = f["server_sl"]
        elif rm is not None:
            sym = rm.symbol
            side = rm.side
            vol = float(rm.volume)
            open_time = str(rm.open_time)
            fill_px = float(rm.entry_price)
            sub_px = fill_px
            raw_sl = float(rm.initial_sl)
            server_sl = round(raw_sl, BROKER_DIGITS.get(sym, 5))
        else:
            continue

        spec = settings.symbols[sym]
        cs = spec.contract_size
        yaml_qfx = compute_quote_fx_from_spec(sym, spec, fill_px)

        # Determine true server quote_fx
        is_usd_quoted = sym.endswith("USD") or sym in ("US30", "US500", "USTEC", "USOIL", "UKOIL")
        if is_usd_quoted:
            true_qfx = 1.0
            qfx_src = "USD_QUOTE (1.0)"
        else:
            # Non-USD quote (*JPY, EURGBP): extract exact broker settlement quote_fx from real MT5 deal
            if rm is not None and abs(float(rm.exit_price) - fill_px) > 1e-9:
                signed_diff = (float(rm.exit_price) - fill_px) if side == "BUY" else (fill_px - float(rm.exit_price))
                true_qfx = float(rm.profit) / (signed_diff * vol * cs)
                qfx_src = "MT5_SETTLEMENT_FX"
            else:
                true_qfx = yaml_qfx
                qfx_src = "YAML_FALLBACK"

        sl_dist = abs(fill_px - server_sl)
        true_init_risk = round(sl_dist * cs * vol * true_qfx, 2)

        ts_dt = datetime.strptime(open_time, "%Y-%m-%d %H:%M:%S")
        eq = lookup_equity_at(ts_dt, eq_times, eq_vals) or 9092.47

        is_crypto = "BTC" in sym.upper() or "ETH" in sym.upper()
        # Check if opened BEFORE 2026-11-27 23:00 (old config: risk_per_trade_pct=0.0035, max_usd=50.0)
        is_pre_upgrade = ts_dt < WINDOW_START
        if is_pre_upgrade:
            std_cap = min(eq * 0.0035, 25.0 if is_crypto else 50.0)
            pb_cap = min(eq * 0.0020, 25.0 if is_crypto else 50.0)
        else:
            cap_usd = settings.risk.crypto_max_usd_risk if is_crypto else settings.risk.max_usd_risk_per_trade
            std_cap = min(eq * settings.risk.risk_per_trade_pct, cap_usd)
            pb_cap = min(eq * settings.risk.pullback_risk_pct, cap_usd)

        at_min_lot = vol <= spec.min_lot + 1e-6
        exceeds_std = true_init_risk > std_cap * 1.01
        exceeds_pb = true_init_risk > pb_cap * 1.01
        if exceeds_std:
            flag = "EXCEEDS_STD_CAP"
        elif exceeds_pb and at_min_lot:
            flag = "MIN_LOT_EXCEEDS_PB_CAP"
        elif exceeds_pb:
            flag = "ABOVE_PB_OK_FOR_STD"
        else:
            flag = "OK"

        # Closed trade outcome
        if rm is not None:
            close_time = str(rm.close_time)
            exit_px = float(rm.exit_price)
            net_pnl = round(float(rm.net_pnl), 2)
            profit = round(float(rm.profit), 2)
            swap = round(float(rm.swap), 2)
            comm = str(rm.exit_comment)
            if "Reversal" in comm:
                exit_cat = "WuWei Reversal Exit"
            elif "TIME_STOP" in comm or "FRIDAY" in comm:
                exit_cat = "WuWei TIME_STOP"
            elif comm.startswith("[sl"):
                exit_cat = "Trailing S/L (Win)" if net_pnl > 0 else "Hard S/L (Loss)"
            else:
                exit_cat = comm
            r_mult = round(net_pnl / true_init_risk, 3) if true_init_risk > 1e-6 else 0.0
        else:
            close_time = ""
            exit_px = np.nan
            net_pnl = np.nan
            profit = np.nan
            swap = 0.0
            comm = "OPEN_AT_SNAPSHOT"
            exit_cat = "OPEN"
            r_mult = np.nan

        s0_val = step0_risk.get(tk)
        rows.append({
            "pos_id": tk,
            "symbol": sym,
            "side": side,
            "volume": vol,
            "min_lot": spec.min_lot,
            "open_time": open_time,
            "close_time": close_time,
            "submitted_price": sub_px,
            "entry_price": fill_px,
            "raw_sl": raw_sl,
            "initial_sl": server_sl,
            "sl_dist": round(sl_dist, 5),
            "contract_size": cs,
            "yaml_qfx": round(yaml_qfx, 6),
            "true_qfx": round(true_qfx, 6),
            "qfx_src": qfx_src,
            "equity_at_entry": round(eq, 2),
            "init_risk_usd": true_init_risk,
            "step0_risk_usd": s0_val if s0_val is not None else np.nan,
            "std_cap": round(std_cap, 2),
            "pb_cap": round(pb_cap, 2),
            "risk_pct_eq": round(true_init_risk / eq * 100.0, 3),
            "flag": flag,
            "exit_price": exit_px,
            "profit": profit,
            "swap": swap,
            "net_pnl": net_pnl,
            "r_multiple": r_mult,
            "exit_category": exit_cat,
            "exit_comment": comm,
            "channel": "PENDING_M1",
        })

        # Track discrepancies vs Step 0
        if s0_val is None:
            diff_rows.append({
                "pos_id": tk, "symbol": sym, "step0_risk": None, "v2_risk": true_init_risk,
                "delta": None,
                "cause": "Vắng mặt ở bảng Step 0 (mở lúc 27/11 14:00 trước mốc lọc 27/11 23:00; đóng trong tuần 30/11).",
            })
        elif abs(true_init_risk - s0_val) >= 0.01:
            causes = []
            if abs(true_qfx - yaml_qfx) / max(yaml_qfx, 1e-9) > 0.001:
                causes.append(f"quote_fx thật trên sàn ({true_qfx:.6f}) khác YAML tĩnh ({yaml_qfx:.6f})")
            if abs(server_sl - raw_sl) > 1e-7:
                causes.append(f"làm tròn S/L theo digits sàn ({raw_sl:.5f} -> {server_sl})")
            if not causes:
                causes.append("làm tròn số thập phân")
            diff_rows.append({
                "pos_id": tk, "symbol": sym, "step0_risk": s0_val, "v2_risk": true_init_risk,
                "delta": round(true_init_risk - s0_val, 2),
                "cause": "; ".join(causes),
            })

    return pd.DataFrame(rows), pd.DataFrame(diff_rows)


# ==============================================================================
# 2. CACHED SIGNAL FORENSICS + CLUSTERED EXPOSURE AUDIT ("PHƠI NHIỄM DỒN CỤC")
# ==============================================================================

def classify_entry_origin(all_df: pd.DataFrame) -> Dict[str, Dict[str, Any]]:
    """
    Forensically classify every trade's entry timing & cached-signal status using
    execution_audit.log open_time + logs/shadow_signals.jsonl same-hour blocks:
      - CACHED_SIGNAL: entered off :00 (minute > 0) AND shadow_signals.jsonl shows same (symbol, side)
        was blocked earlier in that exact hour (SECTOR_CAP / CORRELATION_FILTER / USD_CLUSTER_CAP)
        before firing mid-hour from cached sig_ev (live_trade.py:316-318, 345-349).
      - LIVE_INTRABAR_DC20: entered off :00 (minute > 0) with 0 shadow blocks in that hour
        (intra-bar live breakout live_trade.py:350-359).
      - CLOSED_BAR_H1: entered at minute :00 (within 0-59s of H1 candle close).
    """
    hour_blocks: Dict[Tuple[str, str], Dict[str, Any]] = {}
    if SHADOW_LOG_PATH.exists():
        with open(SHADOW_LOG_PATH, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    ts = rec.get("timestamp", "")
                    if ts < "2026-11-27T12:00":
                        continue
                    key = (rec.get("symbol", ""), ts[:13])
                    if key not in hour_blocks:
                        hour_blocks[key] = {"count": 0, "blocked_by": set(), "channels": set(), "sides": set()}
                    hb = hour_blocks[key]
                    hb["count"] += 1
                    hb["blocked_by"].add(rec.get("blocked_by", ""))
                    hb["channels"].add(str(rec.get("candidate_channel", "")).replace("SignalChannel.", ""))
                    hb["sides"].add(rec.get("candidate_side", ""))
                except Exception:
                    pass

    origin_map: Dict[str, Dict[str, Any]] = {}
    for r in all_df.itertuples(index=False):
        t = datetime.strptime(r.open_time, "%Y-%m-%d %H:%M:%S")
        if t.minute == 0:
            origin_map[r.pos_id] = {
                "origin": "CLOSED_BAR_H1 (:00)",
                "is_cached": False,
                "shadow_blocks": 0,
                "shadow_channel": "",
            }
        else:
            hk = (r.symbol, t.strftime("%Y-%m-%dT%H"))
            hb = hour_blocks.get(hk)
            if hb and r.side in hb["sides"]:
                ch = "/".join(sorted(hb["channels"]))
                bb = "/".join(sorted(hb["blocked_by"]))
                origin_map[r.pos_id] = {
                    "origin": f"CACHED_SIGNAL ({ch}, sau {hb['count']}x {bb})",
                    "is_cached": True,
                    "shadow_blocks": hb["count"],
                    "shadow_channel": ch,
                }
            else:
                origin_map[r.pos_id] = {
                    "origin": "LIVE_INTRABAR_DC20 (off-:00)",
                    "is_cached": False,
                    "shadow_blocks": 0,
                    "shadow_channel": "DC20_BREAKOUT",
                }
    return origin_map


def get_position_exposures(symbol: str, side: str) -> List[Tuple[str, str]]:
    """
    Map a position (symbol, BUY/SELL) to all directional exposures:
      - Currencies: USD, GBP, JPY, AUD, NZD, EUR (LONG / SHORT)
      - Asset groups: CRYPTO, OIL, INDEX (LONG / SHORT)
    """
    exposures: List[Tuple[str, str]] = []
    s = symbol.upper()
    is_buy = side.upper() == "BUY"

    # Asset groups
    if s in GROUP_MAP:
        exposures.append((f"GROUP:{GROUP_MAP[s]}", "LONG" if is_buy else "SHORT"))

    # Currency exposure for 6-char FX pairs (exclude BTCUSD, ETHUSD, XAUUSD, XAGUSD from FX currency buckets)
    fx_ccys = set(TRACKED_CURRENCIES)
    if len(s) == 6 and s[:3] in fx_ccys and s[3:] in fx_ccys:
        base, quote = s[:3], s[3:]
        exposures.append((f"CCY:{base}", "LONG" if is_buy else "SHORT"))
        exposures.append((f"CCY:{quote}", "SHORT" if is_buy else "LONG"))

    return exposures


def analyze_clustered_exposure(
    all_df: pd.DataFrame,
    origin_map: Dict[str, Dict[str, Any]],
) -> Tuple[pd.DataFrame, List[Dict[str, Any]]]:
    """
    Requirement 2:
    Sweep through every open/close timestamp across all 44 trades (42 closed + 2 open):
      - Compute max concurrent same-direction positions for each currency (USD, GBP, JPY, AUD, NZD, EUR)
        and each group (CRYPTO, OIL, INDEX).
      - Merge contiguous intervals where count >= 3 into distinct cluster episodes, recording:
        start_time, end_time, peak_count, all member tickets involved, Total R of the cluster,
        and which member trades entered from CACHED_SIGNAL.
    """
    # Build trade intervals
    trades = []
    for r in all_df.itertuples(index=False):
        t_open = datetime.strptime(r.open_time, "%Y-%m-%d %H:%M:%S")
        t_close = datetime.strptime(r.close_time, "%Y-%m-%d %H:%M:%S") if r.close_time else WINDOW_END
        trades.append({
            "pos_id": r.pos_id,
            "symbol": r.symbol,
            "side": r.side,
            "open_time": t_open,
            "close_time": t_close,
            "r_multiple": r.r_multiple,
            "net_pnl": r.net_pnl,
            "exit_category": r.exit_category,
            "exposures": get_position_exposures(r.symbol, r.side),
            "origin": origin_map.get(r.pos_id, {}).get("origin", ""),
            "is_cached": origin_map.get(r.pos_id, {}).get("is_cached", False),
        })

    # Collect all event timestamps
    event_ts = sorted({tr["open_time"] for tr in trades} | {tr["close_time"] for tr in trades})

    all_buckets = [f"CCY:{c}" for c in TRACKED_CURRENCIES] + ["GROUP:CRYPTO", "GROUP:OIL", "GROUP:INDEX"]
    peak_stats: Dict[Tuple[str, str], Dict[str, Any]] = {
        (b, d): {"bucket": b, "dir": d, "max_concurrent": 0, "peak_time": None, "hours_ge_3": 0.0, "episodes_ge_3": 0}
        for b in all_buckets for d in ("LONG", "SHORT")
    }

    # Track contiguous episodes with count >= 3 per (bucket, dir)
    active_episode: Dict[Tuple[str, str], Optional[Dict[str, Any]]] = {(b, d): None for b in all_buckets for d in ("LONG", "SHORT")}
    episodes: List[Dict[str, Any]] = []

    for i in range(len(event_ts) - 1):
        t0 = event_ts[i]
        t1 = event_ts[i + 1]
        dur_hrs = (t1 - t0).total_seconds() / 3600.0
        if dur_hrs <= 0:
            continue

        # Active trades during [t0, t1)
        active = [tr for tr in trades if tr["open_time"] <= t0 < tr["close_time"]]
        bucket_members: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
        for tr in active:
            for (b, d) in tr["exposures"]:
                bucket_members[(b, d)].append(tr)

        for key in peak_stats:
            members = bucket_members.get(key, [])
            cnt = len(members)
            if cnt > peak_stats[key]["max_concurrent"]:
                peak_stats[key]["max_concurrent"] = cnt
                peak_stats[key]["peak_time"] = t0.strftime("%Y-%m-%d %H:%M")

            if cnt >= 3:
                peak_stats[key]["hours_ge_3"] += dur_hrs
                ep = active_episode[key]
                if ep is None:
                    ep = {
                        "bucket": key[0],
                        "direction": key[1],
                        "start_time": t0,
                        "end_time": t1,
                        "peak_count": cnt,
                        "peak_time": t0,
                        "members": {m["pos_id"]: m for m in members},
                    }
                    active_episode[key] = ep
                else:
                    ep["end_time"] = t1
                    if cnt > ep["peak_count"]:
                        ep["peak_count"] = cnt
                        ep["peak_time"] = t0
                    for m in members:
                        ep["members"][m["pos_id"]] = m
            else:
                if active_episode[key] is not None:
                    episodes.append(active_episode[key])
                    peak_stats[key]["episodes_ge_3"] += 1
                    active_episode[key] = None

    # Flush any still-open episodes
    for key, ep in active_episode.items():
        if ep is not None:
            episodes.append(ep)
            peak_stats[key]["episodes_ge_3"] += 1

    # Enrich episodes with Total R, Net PnL, and cached member list
    for ep in episodes:
        mems = sorted(ep["members"].values(), key=lambda x: x["open_time"])
        ep["members_list"] = mems
        ep["duration_hrs"] = round((ep["end_time"] - ep["start_time"]).total_seconds() / 3600.0, 2)
        closed_mems = [m for m in mems if not pd.isna(m["r_multiple"])]
        ep["total_r"] = round(sum(m["r_multiple"] for m in closed_mems), 2)
        ep["total_pnl"] = round(sum(m["net_pnl"] for m in closed_mems), 2)
        ep["cached_members"] = [m for m in mems if m["is_cached"]]

    episodes.sort(key=lambda x: x["start_time"])
    peak_df = pd.DataFrame(list(peak_stats.values()))
    peak_df["hours_ge_3"] = peak_df["hours_ge_3"].round(2)
    return peak_df, episodes


# ==============================================================================
# 3. UTC CLOSE-TIME STATISTICS (US MACRO NEWS 13:00-15:00 UTC)
# ==============================================================================

def build_utc_close_stats(closed_df: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Requirement 3:
    Convert local close_time (UTC+7) -> UTC (minus 7 hours) and aggregate by UTC hour,
    plus compute dedicated US macro news window stats (13:00-15:00 UTC and 13:00-15:59 UTC).
    """
    df = closed_df.copy()
    df["close_dt_local"] = pd.to_datetime(df["close_time"])
    df["close_dt_utc"] = df["close_dt_local"] - timedelta(hours=7)
    df["close_hour_utc"] = df["close_dt_utc"].dt.hour

    rows = []
    for h in range(24):
        grp = df[df["close_hour_utc"] == h]
        if grp.empty:
            continue
        w = int((grp["net_pnl"] > 0).sum())
        l = int((grp["net_pnl"] < 0).sum())
        n_rev = int((grp["exit_category"] == "WuWei Reversal Exit").sum())
        n_hsl = int((grp["exit_category"] == "Hard S/L (Loss)").sum())
        n_tsl = int((grp["exit_category"] == "Trailing S/L (Win)").sum())
        n_tst = int((grp["exit_category"] == "WuWei TIME_STOP").sum())
        vn_h = (h + 7) % 24
        rows.append({
            "utc_hour": f"{h:02d}:00–{h:02d}:59",
            "vn_hour": f"{vn_h:02d}:00–{vn_h:02d}:59",
            "is_us_news": "US_NEWS (13-15)" if h in (13, 14) else ("US_15_OPEN" if h == 15 else ""),
            "trades": len(grp),
            "wins": w,
            "losses": l,
            "win_rate": round(w / len(grp) * 100.0, 1),
            "net_pnl": round(float(grp["net_pnl"].sum()), 2),
            "total_r": round(float(grp["r_multiple"].sum()), 2),
            "avg_r": round(float(grp["r_multiple"].mean()), 3),
            "exit_mix": f"Trail:{n_tsl} / HardSL:{n_hsl} / Rev:{n_rev}" + (f" / Time:{n_tst}" if n_tst else ""),
        })

    hourly_df = pd.DataFrame(rows)

    def _window_summary(sub: pd.DataFrame) -> Dict[str, Any]:
        if sub.empty:
            return {"n": 0, "w": 0, "l": 0, "wr": 0.0, "pnl": 0.0, "sum_r": 0.0, "avg_r": 0.0, "rev": 0, "hsl": 0, "tsl": 0}
        w = int((sub["net_pnl"] > 0).sum())
        l = int((sub["net_pnl"] < 0).sum())
        return {
            "n": len(sub),
            "w": w,
            "l": l,
            "wr": round(w / len(sub) * 100.0, 1),
            "pnl": round(float(sub["net_pnl"].sum()), 2),
            "sum_r": round(float(sub["r_multiple"].sum()), 2),
            "avg_r": round(float(sub["r_multiple"].mean()), 3),
            "rev": int((sub["exit_category"] == "WuWei Reversal Exit").sum()),
            "hsl": int((sub["exit_category"] == "Hard S/L (Loss)").sum()),
            "tsl": int((sub["exit_category"] == "Trailing S/L (Win)").sum()),
        }

    us_13_15 = df[df["close_hour_utc"].isin([13, 14])]         # 13:00 - 15:00 UTC (20:00 - 22:00 VN)
    us_13_16 = df[df["close_hour_utc"].isin([13, 14, 15])]     # 13:00 - 15:59 UTC (20:00 - 22:59 VN, incl 15:00 ISM)
    other_hrs = df[~df["close_hour_utc"].isin([13, 14, 15])]

    summary = {
        "us_13_15": _window_summary(us_13_15),
        "us_13_16": _window_summary(us_13_16),
        "other": _window_summary(other_hrs),
        "us_trades_df": df[df["close_hour_utc"].isin([13, 14, 15])].sort_values("close_dt_utc"),
    }
    return hourly_df, summary


# ==============================================================================
# 4. M1 CALIBRATION, PARITY, 14 REVERSAL REPLAY & TRAILING SENSITIVITY (WHEN M1 PRESENT)
# ==============================================================================

def calibrate_timezone_offset(
    real_df: pd.DataFrame,
    raw_m1: Dict[str, pd.DataFrame],
) -> Tuple[Optional[int], List[Dict[str, Any]]]:
    cal_rows = real_df[real_df["pos_id"].astype(str).isin(CALIBRATION_TICKETS)].copy()
    cal_rows = cal_rows[cal_rows["symbol"].isin(raw_m1.keys())]
    if len(cal_rows) < 3:
        cal_rows = real_df[real_df["symbol"].isin(raw_m1.keys())].head(3).copy()
    if cal_rows.empty:
        return None, []

    best_offset = None
    best_score = (-1, -float("inf"), -float("inf"))
    for offset_h in range(-12, 13):
        exact_in_range = 0
        range_errs = []
        open_errs = []
        matched_cnt = 0
        for r in cal_rows.itertuples(index=False):
            df = raw_m1[r.symbol]
            t_local = pd.to_datetime(r.open_time).floor("min")
            t_server = t_local - timedelta(hours=offset_h)
            bar = df[df["timestamp"] == t_server]
            if bar.empty:
                bar = df[(df["timestamp"] >= t_server - timedelta(minutes=1)) & (df["timestamp"] <= t_server + timedelta(minutes=1))]
            if bar.empty:
                continue
            matched_cnt += 1
            b_low = float(bar["low"].min())
            b_high = float(bar["high"].max())
            b_open = float(bar["open"].iloc[0])
            if b_low <= r.entry_price <= b_high:
                exact_in_range += 1
                dist_hl = 0.0
            else:
                dist_hl = min(abs(r.entry_price - b_low), abs(r.entry_price - b_high))
            range_errs.append(dist_hl / max(r.entry_price, 1e-6))
            open_errs.append(abs(b_open - r.entry_price) / max(r.entry_price, 1e-6))
        if matched_cnt == len(cal_rows):
            score = (exact_in_range, -float(np.mean(range_errs)), -float(np.mean(open_errs)))
            if score > best_score:
                best_score = score
                best_offset = offset_h

    details = []
    if best_offset is not None:
        for r in cal_rows.itertuples(index=False):
            df = raw_m1[r.symbol]
            t_local = pd.to_datetime(r.open_time).floor("min")
            t_server = t_local - timedelta(hours=best_offset)
            bar = df[df["timestamp"] == t_server]
            if bar.empty:
                bar = df[(df["timestamp"] >= t_server - timedelta(minutes=1)) & (df["timestamp"] <= t_server + timedelta(minutes=1))]
            b0 = bar.iloc[0] if not bar.empty else None
            if b0 is not None:
                in_bar = float(b0["low"]) <= r.entry_price <= float(b0["high"])
                diff_px = r.entry_price - float(b0["open"])
                details.append({
                    "pos_id": str(r.pos_id),
                    "symbol": r.symbol,
                    "side": r.side,
                    "log_time_local": str(r.open_time),
                    "m1_time_server": b0["timestamp"].strftime("%Y-%m-%d %H:%M:%S"),
                    "entry_price": r.entry_price,
                    "m1_ohlc": f"O={b0['open']:.5g} H={b0['high']:.5g} L={b0['low']:.5g} C={b0['close']:.5g}",
                    "in_hl": "YES" if in_bar else f"NEAR (diff_O={diff_px:+.5g})",
                })
    return best_offset, details


def match_parity_trades(
    target_df: pd.DataFrame,
    parity_trades: List[SimTrade],
    tolerance_minutes: int = 65,
) -> Tuple[pd.DataFrame, List[SimTrade]]:
    """
    Match simulated parity trades against real trades opened in [WINDOW_START, WINDOW_END]
    by (symbol, side, |sim_open - real_open| <= +/- 1 H1 bar).
    """
    used_sim = set()
    match_rows = []
    channels = []
    for r in target_df.itertuples(index=False):
        t_real = pd.to_datetime(r.open_time)
        if t_real < WINDOW_START:
            channels.append("PRE_WINDOW")
            match_rows.append({
                "pos_id": r.pos_id, "symbol": r.symbol, "side": r.side,
                "real_open": r.open_time, "sim_open": "(pre-existing)", "channel": "PRE_WINDOW",
                "real_lot": r.volume, "sim_lot": r.volume, "real_pnl": r.net_pnl, "sim_pnl": np.nan,
                "real_exit": r.exit_category, "sim_exit": "-", "status": "PRE_WINDOW",
                "note": "Opened before 27/11 23:00 (seeded)",
            })
            continue
        best_idx = None
        best_dt = timedelta(minutes=9999)
        for idx, st in enumerate(parity_trades):
            if idx in used_sim:
                continue
            if st.symbol == r.symbol and st.side == r.side:
                dt = abs(st.open_time - t_real)
                if dt <= timedelta(minutes=tolerance_minutes) and dt < best_dt:
                    best_dt = dt
                    best_idx = idx
        if best_idx is not None:
            used_sim.add(best_idx)
            st = parity_trades[best_idx]
            channels.append(st.channel)
            match_rows.append({
                "pos_id": r.pos_id, "symbol": r.symbol, "side": r.side,
                "real_open": r.open_time, "sim_open": st.open_time.strftime("%Y-%m-%d %H:%M"),
                "channel": st.channel, "real_lot": r.volume, "sim_lot": st.volume,
                "real_pnl": r.net_pnl, "sim_pnl": st.pnl_usd,
                "real_exit": r.exit_category, "sim_exit": st.exit_reason or "OPEN",
                "status": "MATCHED", "note": f"Δt={int(best_dt.total_seconds())}s, Δlot={st.volume - r.volume:+.2f}",
            })
        else:
            channels.append("UNMATCHED")
            match_rows.append({
                "pos_id": r.pos_id, "symbol": r.symbol, "side": r.side,
                "real_open": r.open_time, "sim_open": "-", "channel": "UNMATCHED",
                "real_lot": r.volume, "sim_lot": np.nan, "real_pnl": r.net_pnl, "sim_pnl": np.nan,
                "real_exit": r.exit_category, "sim_exit": "-", "status": "REAL_ONLY",
                "note": "Không phát sinh trong cửa sổ ±1 nến H1 (chênh spread/warmup/state)",
            })
    target_df["channel"] = channels
    extra_sim = [st for idx, st in enumerate(parity_trades) if idx not in used_sim]
    return pd.DataFrame(match_rows), extra_sim


def replay_14_reversal_exits_with_r(
    closed_df: pd.DataFrame,
    m1_cal: Dict[str, pd.DataFrame],
    settings: AppSettings,
    act_mult: float = 1.5,
    dist_mult: float = 1.5,
) -> pd.DataFrame:
    rev = closed_df[closed_df["exit_comment"] == "WuWei Reversal Exit"].copy()
    out = []
    for r in rev.itertuples(index=False):
        sym = r.symbol
        is_crypto = "BTC" in sym.upper() or "ETH" in sym.upper()
        sl_mult = settings.risk.crypto_sl_atr_mult if is_crypto else settings.risk.stop_loss_atr_mult
        atr_est = abs(r.entry_price - r.initial_sl) / sl_mult
        spec = settings.symbols[sym]
        pip_size = spec.pip_size
        is_long = r.side == "BUY"

        df = m1_cal.get(sym)
        if df is None or df.empty:
            continue
        sub = df[df["timestamp"] >= pd.to_datetime(r.close_time)]
        if sub.empty:
            continue

        cur_sl = float(r.initial_sl)
        first_event = "NEITHER"
        trail_active = False
        exit_px = float(sub.iloc[-1]["close"])
        exit_time = sub.iloc[-1]["timestamp"].to_pydatetime()
        exit_reason = "OPEN_AT_END"

        act_dist = act_mult * atr_est
        trail_dist = dist_mult * atr_est

        for bar in sub.itertuples(index=False):
            tb = bar.timestamp.to_pydatetime()
            h, l, c = float(bar.high), float(bar.low), float(bar.close)
            if is_long and l <= cur_sl:
                if first_event == "NEITHER":
                    first_event = "HIT_SL_FIRST"
                exit_px, exit_time = cur_sl, tb
                exit_reason = "TRAILING_SL" if trail_active else "ORIGINAL_SL"
                break
            if (not is_long) and h >= cur_sl:
                if first_event == "NEITHER":
                    first_event = "HIT_SL_FIRST"
                exit_px, exit_time = cur_sl, tb
                exit_reason = "TRAILING_SL" if trail_active else "ORIGINAL_SL"
                break

            fav = (h - r.entry_price) if is_long else (r.entry_price - l)
            if fav >= act_dist and first_event == "NEITHER":
                first_event = f"HIT_+{act_mult}ATR_FIRST"
            close_fav = (c - r.entry_price) if is_long else (r.entry_price - c)
            if close_fav >= act_dist:
                trail_active = True
                if is_long:
                    cand = round(c - trail_dist, BROKER_DIGITS.get(sym, 5))
                    if cand > cur_sl + pip_size:
                        cur_sl = cand
                else:
                    cand = round(c + trail_dist, BROKER_DIGITS.get(sym, 5))
                    if cand < cur_sl - pip_size:
                        cur_sl = cand

        diff = (exit_px - r.entry_price) if is_long else (r.entry_price - exit_px)
        cf_pnl = round(diff * r.volume * spec.contract_size * r.true_qfx + float(r.swap), 2)
        cf_r = round(cf_pnl / r.init_risk_usd, 3) if r.init_risk_usd > 1e-6 else 0.0
        recovered = first_event.startswith("HIT_+") or cf_pnl >= 0
        out.append({
            "pos_id": r.pos_id, "symbol": sym, "side": r.side, "volume": r.volume,
            "init_risk": r.init_risk_usd, "actual_pnl": r.net_pnl, "actual_r": r.r_multiple,
            "first_event": first_event, "cf_exit_reason": exit_reason,
            "cf_exit_time": exit_time.strftime("%Y-%m-%d %H:%M"),
            "cf_pnl": cf_pnl, "cf_r": cf_r,
            "delta_usd": round(cf_pnl - r.net_pnl, 2),
            "delta_r": round(cf_r - r.r_multiple, 3),
            "recovered": recovered,
        })
    return pd.DataFrame(out)


def simulate_trailing_variants_on_real_entries(
    closed_df: pd.DataFrame,
    m1_cal: Dict[str, pd.DataFrame],
    settings: AppSettings,
    variants: List[Tuple[float, float]] = [(1.5, 1.5), (2.0, 2.5), (2.5, 3.0)],
) -> pd.DataFrame:
    summary = []
    for act_m, dist_m in variants:
        pnls, r_mults = [], []
        wins, losses = 0, 0
        for r in closed_df.itertuples(index=False):
            sym = r.symbol
            df = m1_cal.get(sym)
            if df is None or df.empty:
                continue
            sub = df[df["timestamp"] >= pd.to_datetime(r.open_time)]
            if sub.empty:
                continue
            is_crypto = "BTC" in sym.upper() or "ETH" in sym.upper()
            sl_mult = settings.risk.crypto_sl_atr_mult if is_crypto else settings.risk.stop_loss_atr_mult
            atr_est = abs(r.entry_price - r.initial_sl) / sl_mult
            spec = settings.symbols[sym]
            pip_size = spec.pip_size
            is_long = r.side == "BUY"

            cur_sl = float(r.initial_sl)
            exit_px = float(sub.iloc[-1]["close"])
            act_dist, trail_dist = act_m * atr_est, dist_m * atr_est

            for bar in sub.itertuples(index=False):
                h, l, c = float(bar.high), float(bar.low), float(bar.close)
                if is_long and l <= cur_sl:
                    exit_px = cur_sl
                    break
                if (not is_long) and h >= cur_sl:
                    exit_px = cur_sl
                    break
                close_fav = (c - r.entry_price) if is_long else (r.entry_price - c)
                if close_fav >= act_dist:
                    if is_long:
                        cand = round(c - trail_dist, BROKER_DIGITS.get(sym, 5))
                        if cand > cur_sl + pip_size:
                            cur_sl = cand
                    else:
                        cand = round(c + trail_dist, BROKER_DIGITS.get(sym, 5))
                        if cand < cur_sl - pip_size:
                            cur_sl = cand

            diff = (exit_px - r.entry_price) if is_long else (r.entry_price - exit_px)
            pnl = round(diff * r.volume * spec.contract_size * r.true_qfx + float(r.swap), 2)
            rm = pnl / r.init_risk_usd if r.init_risk_usd > 1e-6 else 0.0
            pnls.append(pnl)
            r_mults.append(rm)
            if pnl > 0:
                wins += 1
            elif pnl < 0:
                losses += 1

        if pnls:
            s_pnl, s_r = pd.Series(pnls), pd.Series(r_mults)
            gw, gl = float(s_pnl[s_pnl > 0].sum()), abs(float(s_pnl[s_pnl < 0].sum()))
            pf = round(gw / gl, 2) if gl > 0 else 999.0
            summary.append({
                "variant": f"{act_m:.1f} / {dist_m:.1f} ATR",
                "trades": len(pnls), "wins": wins, "losses": losses,
                "win_rate": round(wins / len(pnls) * 100.0, 1),
                "net_pnl": round(float(s_pnl.sum()), 2),
                "total_r": round(float(s_r.sum()), 2),
                "avg_r": round(float(s_r.mean()), 3),
                "avg_win": round(float(s_pnl[s_pnl > 0].mean()), 2) if wins else 0.0,
                "avg_loss": round(float(s_pnl[s_pnl < 0].mean()), 2) if losses else 0.0,
                "pf": pf,
            })
    return pd.DataFrame(summary)


# ==============================================================================
# 5. MAIN REPORT GENERATOR
# ==============================================================================

def main() -> None:
    settings = get_settings()
    real_df = pd.read_csv(REAL_TRADES_CSV)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    excluded = [s.upper() for s in getattr(settings.system, "excluded_symbols", [])]
    active_17 = [s for s in settings.symbols.keys() if s.upper() not in excluded]

    # 1. True Server Initial Risk + Diff vs Step 0
    all_df, diff_df = build_true_server_risk_and_r_tables(real_df, settings)
    closed_df = all_df[all_df["exit_category"] != "OPEN"].copy()

    # 2. Entry origin forensics + Clustered Exposure ("Phơi nhiễm dồn cục")
    origin_map = classify_entry_origin(all_df)
    all_df["entry_origin"] = [origin_map[tk]["origin"] for tk in all_df["pos_id"]]
    peak_df, episodes = analyze_clustered_exposure(all_df, origin_map)

    # 3. UTC Close-Time Statistics (US News 13:00-15:00 UTC)
    utc_hourly_df, utc_summary = build_utc_close_stats(closed_df)

    # 4. Optional M1 analyses if analysis/data/ has CSVs
    raw_m1: Dict[str, pd.DataFrame] = {}
    for sym in active_17:
        fp = find_symbol_data_file(sym, "M1")
        if fp is not None:
            raw_m1[sym] = load_ohlc_dataframe(fp)

    has_m1 = len(raw_m1) > 0
    tz_offset, tz_details = None, []
    match_df, extra_sim = pd.DataFrame(), []
    cf14_df, trail_ref_df = pd.DataFrame(), pd.DataFrame()

    if has_m1:
        tz_offset, tz_details = calibrate_timezone_offset(closed_df, raw_m1)
        shift_h = tz_offset if tz_offset is not None else 0
        m1_cal = {}
        h1_cal = {}
        for sym, df in raw_m1.items():
            d = df.copy()
            d["timestamp"] = d["timestamp"] + timedelta(hours=shift_h)
            m1_cal[sym] = d
            h1_fp = find_symbol_data_file(sym, "H1")
            if h1_fp is not None:
                dh = load_ohlc_dataframe(h1_fp)
                dh["timestamp"] = dh["timestamp"] + timedelta(hours=shift_h)
                h1_cal[sym] = dh
        if len(m1_cal) == len(active_17):
            from core.types import Position, PositionSide
            # Seed pre-existing open position EURGBP #4248774689 (opened 2026-11-27 14:00:15, active at 23:00)
            init_pos = {
                "EURGBP": Position(
                    symbol="EURGBP",
                    side=PositionSide.SHORT,
                    volume=0.22,
                    entry_price=0.83637,
                    entry_time=datetime(2026, 11, 27, 14, 0, 15),
                    current_price=0.83486,
                    stop_loss=0.83708,
                    take_profit=None,
                    atr_at_entry=0.000355,
                )
            }
            bt = LiveParityBacktester(
                settings, m1_cal,
                start_time=datetime(2026, 11, 27, 23, 16, 0),
                h1_data=h1_cal,
                initial_open_positions=init_pos,
            )
            parity_closed = bt.run()
            parity_all = [t for t in (parity_closed + list(bt.open_sim_trades.values())) if t.channel != "PRE_WINDOW"]
            match_df, extra_sim = match_parity_trades(closed_df, parity_all)
        cf14_df = replay_14_reversal_exits_with_r(closed_df, m1_cal, settings, act_mult=1.5, dist_mult=1.5)
        trail_ref_df = simulate_trailing_variants_on_real_entries(closed_df, m1_cal, settings)

    # Render Markdown Report v2
    lines: List[str] = []
    lines.append("# WUWEI CORE — BÁO CÁO BƯỚC 0b (v3): KIỂM CHỨNG PARITY, HIỆU CHUẨN MÚI GIỜ, REPLAY 14 LỆNH & CỔNG 0")
    lines.append("")
    lines.append(f"- **Ngày xuất:** `{datetime.now().strftime('%Y-%m-%d %H:%M')}` (UTC+7)")
    lines.append("- **Quy tắc:** Chỉ đọc & phân tích offline (`analysis/step0b_runner.py`). Không sửa code bot, không dừng/khởi động bot, không đặt lệnh.")
    lines.append("- **Tài khoản / Server / Token:** `[REDACTED]`")
    lines.append("- **Trạng thái dữ liệu M1 tại `analysis/data/`:** " + (f"**{len(raw_m1)}/17 mã sẵn sàng**" if has_m1 else "**0/17 mã (chờ bạn chạy `python analysis/export_m1.py`)**"))
    lines.append("")
    lines.append("## 0. LỊCH SỬ THAY ĐỔI `risk_per_trade_pct` TRONG TUẦN 27/11–01/12 (TỪ `git log` & CONFIG)")
    lines.append("")
    lines.append("| Mốc thời gian | Nguồn | `risk_per_trade_pct` | `pullback_risk_pct` | `max_usd_risk` (FX / Crypto) | Ghi chú |")
    lines.append("| :--- | :--- | :---: | :---: | :---: | :--- |")
    lines.append("| `2026-10-24` → `2026-11-13` | Git commit `bcfa0c4`..`548b970` | `0.0100` (1.00%) | *(chưa có)* | `50.0` / *(chung)* | Bản gốc trên git HEAD trước Tuần 48 |")
    lines.append("| Trước `2026-11-27 22:46` | Working tree trước nâng cấp | `0.0035` (0.35%) | `0.0020` (0.20%) | `50.0` / `25.0` | Áp dụng khi mở `#4248774689` (`EURGBP`, `27/11 14:00`) |")
    lines.append("| **`2026-11-27 22:46–22:51`** | Chỉnh sửa `default_config.yaml` & `settings.py` (commit `v1.0.0-baseline`) | **`0.0075` (0.75%)** | **`0.0035` (0.35%)** | **`85.0` / `45.0`** | Bot PID `2184` khởi động lúc `27/11 23:16:09` với cấu hình này |")
    lines.append("| `2026-11-27 23:16` → `2026-12-01 23:59` | Không có chỉnh sửa nào thêm (`LastWriteTime = 27/11 22:51:23`) | **Cố định `0.0075`** | **Cố định `0.0035`** | **Cố định `85.0` / `45.0`** | **KHÔNG đổi trong suốt 41/42 lệnh tuần 27/11 23:16–01/12** |")
    lines.append("")

    # --- SECTION 1: TRUE SERVER INITIAL RISK & DIFF VS STEP 0 ---
    lines.append("## 1. RỦI RO BAN ĐẦU THEO GIÁ KHỚP THẬT + S/L THẬT TRÊN SERVER & ĐỐI CHIẾU STEP 0")
    lines.append("")
    lines.append("- **Phương pháp chuẩn hóa tuyệt đối (v2):**")
    lines.append("  1. **Giá vào (`entry_price`):** Lấy trực tiếp `result.price` từ dòng `[ORDER_FILLED]` trong `execution_audit.log` (loại bỏ chênh lệch giữa giá gửi `[ORDER_SUBMITTED]` và giá khớp thật).")
    lines.append("  2. **S/L thật trên server (`server_sl`):** Lấy từ `[ORDER_FILLED]` và làm tròn đúng `digits` sàn Exness (`mt5_connector.py:351`: 5 chữ số cho FX thường, 3 cho `*JPY`/`XAG`/`USOIL`/`UKOIL`, 2 cho Crypto/`US500`, 1 cho `US30`).")
    lines.append("  3. **Tỷ giá quy đổi `quote_fx` thật trên server:** `1.0` cho mọi mã định giá USD; với các mã phi-USD (`*JPY`, `EURGBP`) trích trực tiếp tỷ giá quyết toán thực tế của sàn (`profit / ((exit - entry) * vol * contract_size)`) thay vì `tick_value` tĩnh bị lỗi thời trong `default_config.yaml` (`0.67` cho JPY tương ứng USDJPY `149.25` thay vì thực tế `~159.8`, và `1.32` cho EURGBP thay vì thực tế `~1.303–1.309`).")
    lines.append("")

    n_std_exc = int((all_df["flag"] == "EXCEEDS_STD_CAP").sum())
    n_min_pb = int((all_df["flag"] == "MIN_LOT_EXCEEDS_PB_CAP").sum())
    n_abv_pb = int((all_df["flag"] == "ABOVE_PB_OK_FOR_STD").sum())
    min_pb_rows = all_df[all_df["flag"] == "MIN_LOT_EXCEEDS_PB_CAP"]
    min_pb_desc = ", ".join(f"`{r.symbol}` `#{r.pos_id}`: `{r.init_risk_usd:.2f} USD`" for r in min_pb_rows.itertuples(index=False))
    lines.append(
        f"**Kết quả đánh dấu lại trần rủi ro ({len(all_df)} lệnh: {len(closed_df)} đóng + {len(all_df)-len(closed_df)} đang mở):** "
        f"Vượt trần Standard (`EXCEEDS_STD_CAP`): **{n_std_exc}** lệnh | "
        f"Ở `min_lot` nhưng vượt trần Pullback (`MIN_LOT_EXCEEDS_PB_CAP`): **{n_min_pb}** lệnh ({min_pb_desc}) | "
        f"Nằm trong `(PB, STD]` (`ABOVE_PB_OK_FOR_STD`): **{n_abv_pb}** lệnh | "
        f"Rủi ro TB ({len(all_df)} lệnh): **`{all_df['init_risk_usd'].mean():.2f} USD`** (`{all_df['risk_pct_eq'].mean():.2f}%` Equity)."
    )
    lines.append("")

    lines.append(f"### 1.1. Danh sách {len(diff_df)} ticket có rủi ro ban đầu KHÁC Step 0 & Nguồn chênh lệch")
    lines.append("")
    if not diff_df.empty:
        lines.append("| Ticket | Mã | Rủi ro Step 0 (USD) | Rủi ro thật v2 (USD) | Chênh lệch (USD) | Nguyên nhân chênh lệch |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :--- |")
        for r in diff_df.itertuples(index=False):
            s0_s = f"{r.step0_risk:.2f}" if not pd.isna(r.step0_risk) else "*(thiếu ở Step 0)*"
            d_s = f"{r.delta:+.2f}" if not pd.isna(r.delta) else "-"
            lines.append(f"| `{r.pos_id}` | {r.symbol} | {s0_s} | **{r.v2_risk:.2f}** | **{d_s}** | {r.cause} |")
    lines.append("")
    lines.append("*Nhận xét nguồn chênh chính:* Step 0 đã **thổi phồng rủi ro ban đầu thêm `+6.8%` đến `+7.2%`** trên toàn bộ 7 lệnh `*JPY` (`GBPJPY`, `AUDJPY`, `USDJPY`) do dùng `tick_value=0.67` tĩnh trong YAML thay vì tỷ giá thực `~0.00625–0.00627` trên sàn Exness; tương tự thổi phồng `+0.9%` đến `+1.3%` trên 3 lệnh `EURGBP`. Ngoài ra lệnh `#4248774689` (`EURGBP`, mở `27/11 14:00`) bị sót ở bảng Step 0 do mốc lọc `27/11 23:00` nay đã được đưa đầy đủ vào v2.")
    lines.append("")

    lines.append("### 1.2. Bảng rủi ro ban đầu chuẩn hóa theo giá khớp thật & S/L thật (44 lệnh)")
    lines.append("")
    lines.append("| # | Giờ khớp thật | Ticket | Mã | Chiều | Lot (Min) | Giá khớp thật | S/L server | `|E-SL|` | QuoteFX thật | Equity thực | **Risk thật (USD)** | Trần STD/PB | Đánh dấu mới | Net PnL | **R thật** |")
    lines.append("| :-: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :---: | :---: |")
    for idx, r in enumerate(all_df.itertuples(index=False), 1):
        pnl_s = f"{r.net_pnl:+.2f}" if not pd.isna(r.net_pnl) else "OPEN"
        r_s = f"**{r.r_multiple:+.2f}R**" if not pd.isna(r.r_multiple) else "OPEN"
        fl_s = f"**{r.flag}**" if r.flag != "OK" else "OK"
        lines.append(
            f"| {idx} | `{r.open_time}` | `{r.pos_id}` | {r.symbol} | {r.side} | {r.volume:.2f} ({r.min_lot:.2f}) | {r.entry_price:.5g} | {r.initial_sl:.5g} | {r.sl_dist:.4g} | {r.true_qfx:.5g} | {r.equity_at_entry:,.2f} | **{r.init_risk_usd:.2f}** | {r.std_cap:.1f}/{r.pb_cap:.1f} | {fl_s} | {pnl_s} | {r_s} |"
        )
    lines.append("")

    # --- SECTION 2: CLUSTERED EXPOSURE ("PHƠI NHIỄM DỒN CỤC") ---
    lines.append("## 2. PHƠI NHIỄM DỒN CỤC (THEO ĐỒNG TIỀN & NHÓM TÀI SẢN)")
    lines.append("")
    lines.append("- **Quy ước tính hướng phơi nhiễm:** Với cặp FX `BASEQUOTE`: `BUY` = `LONG BASE` + `SHORT QUOTE`; `SELL` = `SHORT BASE` + `LONG QUOTE`. Với nhóm tài sản: `CRYPTO` (`BTCUSD`, `ETHUSD`), `OIL` (`USOIL`, `UKOIL`), `INDEX` (`US30`, `US500`, `USTEC`).")
    lines.append("- **Phân biệt lệnh vào từ tín hiệu cache:** Đối chiếu dấu vết phút vào lệch `:00` (`minute > 0`) với `logs/shadow_signals.jsonl` trong cùng khung giờ `HH:00..HH:MM` (khi mã & chiều đó bị chặn bởi `SECTOR_CAP`/`CORRELATION_FILTER` ở đầu giờ rồi tự động khớp giữa giờ từ `last_signal_events[sym]` tại `live_trade.py:316-318, 345-349`).")
    lines.append("")
    lines.append("### 2.1. Mức phơi nhiễm đồng thời cực đại theo từng Đồng tiền & Nhóm")
    lines.append("")
    lines.append("| Đồng tiền / Nhóm | Hướng | Số lệnh đồng thời tối đa | Thời điểm đạt đỉnh | Số giờ giữ `>= 3` lệnh | Số cụm `>= 3` lệnh |")
    lines.append("| :--- | :---: | :-: | :---: | :-: | :-: |")
    for r in peak_df[peak_df["max_concurrent"] > 0].sort_values(["max_concurrent", "hours_ge_3"], ascending=False).itertuples(index=False):
        pk_s = f"**{r.max_concurrent}**" if r.max_concurrent >= 3 else str(r.max_concurrent)
        lines.append(f"| `{r.bucket}` | {r.dir} | {pk_s} | `{r.peak_time}` | {r.hours_ge_3:.2f}h | {r.episodes_ge_3} |")
    lines.append("")

    lines.append(f"### 2.2. Danh sách chi tiết các cụm từ 3 lệnh trở lên cùng hướng ({len(episodes)} cụm phát hiện)")
    lines.append("")
    if episodes:
        lines.append("| Cụm # | Đồng tiền / Nhóm | Hướng | Thời gian tồn tại (UTC+7) | Thời lượng | Đỉnh số lệnh | Tổng PnL cụm (USD) | **Tổng R cụm** | Lệnh vào từ tín hiệu CACHE trong cụm |")
        lines.append("| :-: | :--- | :---: | :--- | :-: | :-: | :---: | :---: | :--- |")
        for idx, ep in enumerate(episodes, 1):
            cached_str = ", ".join(f"`#{m['pos_id']}` ({m['symbol']})" for m in ep["cached_members"]) if ep["cached_members"] else "Không có"
            lines.append(
                f"| **#{idx}** | `{ep['bucket']}` | **{ep['direction']}** | `{ep['start_time'].strftime('%m-%d %H:%M')}` → `{ep['end_time'].strftime('%m-%d %H:%M')}` | {ep['duration_hrs']:.1f}h | **{ep['peak_count']}** | {ep['total_pnl']:+.2f} | **{ep['total_r']:+.2f}R** | {cached_str} |"
            )
        lines.append("")
        lines.append("#### Chi tiết từng lệnh thành viên trong mỗi cụm `>= 3` lệnh")
        lines.append("")
        for idx, ep in enumerate(episodes, 1):
            lines.append(f"**Cụm #{idx} — `{ep['bucket']} {ep['direction']}` (`{ep['start_time'].strftime('%Y-%m-%d %H:%M')}` → `{ep['end_time'].strftime('%Y-%m-%d %H:%M')}`, Đỉnh: {ep['peak_count']} lệnh, Tổng R: `{ep['total_r']:+.2f}R`, Tổng PnL: `{ep['total_pnl']:+.2f} USD`):**")
            lines.append("")
            lines.append("| Ticket | Mã | Chiều | Mở lệnh | Đóng lệnh | Net PnL | R thật | Lý do đóng | Nguồn vào lệnh (Cache / H1 / Live) |")
            lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- |")
            for m in ep["members_list"]:
                r_s = f"{m['r_multiple']:+.2f}R" if not pd.isna(m["r_multiple"]) else "OPEN"
                p_s = f"{m['net_pnl']:+.2f}" if not pd.isna(m["net_pnl"]) else "OPEN"
                ct_s = m["close_time"].strftime("%m-%d %H:%M") if m["exit_category"] != "OPEN" else "OPEN"
                orig_s = f"**{m['origin']}**" if m["is_cached"] else m["origin"]
                lines.append(f"| `{m['pos_id']}` | {m['symbol']} | {m['side']} | `{m['open_time'].strftime('%m-%d %H:%M')}` | `{ct_s}` | {p_s} | {r_s} | {m['exit_category']} | {orig_s} |")
            lines.append("")
    else:
        lines.append("- Không ghi nhận cụm nào có từ 3 vị thế mở đồng thời cùng hướng.")
        lines.append("")

    # --- SECTION 3: UTC CLOSE-TIME STATS & US NEWS WINDOW ---
    lines.append("## 3. THỐNG KÊ THEO GIỜ UTC ĐÓNG LỆNH & KIỂM TRA GIỜ RA TIN MỸ (13:00–15:00 UTC)")
    lines.append("")
    lines.append("*Quy đổi: `UTC = Giờ máy (UTC+7) - 7 giờ`. Khung giờ ra tin vĩ mô Mỹ chuẩn **`13:00–15:00 UTC`** tương ứng **`20:00–22:00 giờ VN`** (và mở rộng **`13:00–15:59 UTC`** = `20:00–22:59 VN`, bao gồm mốc `15:00 UTC` = `22:00 VN` ra tin ISM/mở cửa Mỹ mùa đông).*")
    lines.append("")
    u1315 = utc_summary["us_13_15"]
    u1316 = utc_summary["us_13_16"]
    uoth = utc_summary["other"]
    lines.append("### 3.1. Đối chiếu khung giờ tin Mỹ vs Các khung giờ còn lại")
    lines.append("")
    lines.append("| Khung giờ đóng lệnh (UTC) | Khung giờ VN | Số lệnh | Thắng / Thua | Win Rate | Net PnL (USD) | Tổng R | Avg R | Phân bổ thoát (Trail / HardSL / Rev) |")
    lines.append("| :--- | :---: | :-: | :-: | :-: | :---: | :---: | :---: | :---: |")
    lines.append(f"| **Tin Mỹ `13:00–14:59 UTC`** | `20:00–21:59` | {u1315['n']} | {u1315['w']} / {u1315['l']} | {u1315['wr']:.1f}% | **{u1315['pnl']:+.2f}** | **{u1315['sum_r']:+.2f}R** | {u1315['avg_r']:+.3f}R | {u1315['tsl']} / {u1315['hsl']} / {u1315['rev']} |")
    lines.append(f"| **Tin Mỹ mở rộng `13:00–15:59 UTC`** | `20:00–22:59` | {u1316['n']} | {u1316['w']} / {u1316['l']} | {u1316['wr']:.1f}% | **{u1316['pnl']:+.2f}** | **{u1316['sum_r']:+.2f}R** | {u1316['avg_r']:+.3f}R | {u1316['tsl']} / {u1316['hsl']} / {u1316['rev']} |")
    lines.append(f"| **Các giờ khác (`00–12, 16–23 UTC`)** | Ngoài 20–23h | {uoth['n']} | {uoth['w']} / {uoth['l']} | {uoth['wr']:.1f}% | {uoth['pnl']:+.2f} | {uoth['sum_r']:+.2f}R | {uoth['avg_r']:+.3f}R | {uoth['tsl']} / {uoth['hsl']} / {uoth['rev']} |")
    lines.append("")

    lines.append("### 3.2. Chi tiết theo từng giờ UTC đóng lệnh (42 lệnh đóng)")
    lines.append("")
    lines.append("| Giờ UTC đóng | Giờ VN tương ứng | Khung tin | Số lệnh | W / L | Win Rate | Net PnL (USD) | Tổng R | Avg R | Chi tiết cơ chế thoát |")
    lines.append("| :---: | :---: | :---: | :-: | :-: | :-: | :---: | :---: | :---: | :--- |")
    for r in utc_hourly_df.itertuples(index=False):
        tag = f"**{r.is_us_news}**" if r.is_us_news else "-"
        lines.append(f"| `{r.utc_hour}` | `{r.vn_hour}` | {tag} | {r.trades} | {r.wins}/{r.losses} | {r.win_rate:.1f}% | {r.net_pnl:+.2f} | **{r.total_r:+.2f}R** | {r.avg_r:+.3f}R | {r.exit_mix} |")
    lines.append("")

    us_tdf = utc_summary["us_trades_df"]
    if not us_tdf.empty:
        lines.append("### 3.3. Danh sách lệnh đóng trong khung `13:00–15:59 UTC` (`20:00–22:59 VN`)")
        lines.append("")
        lines.append("| Giờ đóng (UTC) | Giờ đóng (VN) | Ticket | Mã | Chiều | Net PnL (USD) | R thật | Lý do đóng |")
        lines.append("| :---: | :---: | :--- | :---: | :---: | :---: | :---: | :--- |")
        for r in us_tdf.itertuples(index=False):
            lines.append(f"| `{r.close_dt_utc.strftime('%m-%d %H:%M:%S')}` | `{r.close_time[5:]}` | `{r.pos_id}` | {r.symbol} | {r.side} | {r.net_pnl:+.2f} | **{r.r_multiple:+.2f}R** | {r.exit_category} |")
        lines.append("")

    # --- SECTION 4: R-MULTIPLE SUMMARY (USING TRUE SERVER RISK) ---
    lines.append("## 4. TỔNG HỢP R-MULTIPLE THEO LÝ DO ĐÓNG (TÍNH BẰNG RỦI RO THẬT TRÊN SERVER)")
    lines.append("")
    lines.append("| Lý do đóng | Số lệnh | W / L | Win Rate | Tổng PnL (USD) | **Tổng R thật** | Avg R thật | R tốt nhất / tệ nhất |")
    lines.append("| :--- | :-: | :-: | :-: | :---: | :---: | :---: | :---: |")
    for cat, grp in closed_df.groupby("exit_category"):
        w = int((grp["net_pnl"] > 0).sum())
        l = int((grp["net_pnl"] < 0).sum())
        lines.append(
            f"| **{cat}** | {len(grp)} | {w} / {l} | {w/len(grp)*100:.1f}% | {grp['net_pnl'].sum():+.2f} | **{grp['r_multiple'].sum():+.2f}R** | {grp['r_multiple'].mean():+.3f}R | {grp['r_multiple'].max():+.2f}R / {grp['r_multiple'].min():+.2f}R |"
        )
    tw, tl = int((closed_df["net_pnl"] > 0).sum()), int((closed_df["net_pnl"] < 0).sum())
    lines.append(
        f"| **TỔNG CỘNG** | **{len(closed_df)}** | **{tw} / {tl}** | **{tw/len(closed_df)*100:.1f}%** | **{closed_df['net_pnl'].sum():+.2f}** | **{closed_df['r_multiple'].sum():+.2f}R** | **{closed_df['r_multiple'].mean():+.3f}R** | **{closed_df['r_multiple'].max():+.2f}R / {closed_df['r_multiple'].min():+.2f}R** |"
    )
    lines.append("")

    # --- SECTION 5: M1-DEPENDENT MODULES (TIMEZONE CALIBRATION, 14 REVERSAL REPLAY, PARITY, TRAILING REF) ---
    lines.append("## 5. CÁC MỤC CẦN DỮ LIỆU M1 (HIỆU CHUẨN MÚI GIỜ, PARITY, REPLAY 14 LỆNH REVERSAL & TRAILING THAM KHẢO)")
    lines.append("")
    if has_m1:
        if tz_offset is not None and tz_details:
            lines.append(f"- **Độ lệch múi giờ thực nghiệm:** `local_time = m1_server_time + ({tz_offset:+d} giờ)`.")
            lines.append("| Ticket | Mã | Giờ Log (UTC+7) | Giờ M1 (Server) | Giá vào | Nến M1 OHLC | Khớp |")
            lines.append("| :--- | :---: | :---: | :---: | :---: | :--- | :---: |")
            for d in tz_details:
                lines.append(f"| `{d['pos_id']}` | {d['symbol']} | `{d['log_time_local']}` | `{d['m1_time_server']}` | {d['entry_price']} | `{d['m1_ohlc']}` | **{d['in_hl']}** |")
            lines.append("")
        if not cf14_df.empty:
            n_rec = int(cf14_df["recovered"].sum())
            lines.append(f"- **Replay 14 lệnh Reversal Exit (Trailing 1.5/1.5):** Hồi phục **`{n_rec}/14`** (ngưỡng hòa `5/14`) | Thực: `{cf14_df['actual_pnl'].sum():+.2f} USD` (`{cf14_df['actual_r'].sum():+.2f}R`) → Giả định: `{cf14_df['cf_pnl'].sum():+.2f} USD` (`{cf14_df['cf_r'].sum():+.2f}R`) | Chênh: **`{cf14_df['delta_usd'].sum():+.2f} USD` (`{cf14_df['delta_r'].sum():+.2f}R`)**.")
            lines.append("")
            lines.append("| Ticket | Mã | Chiều | Thực (USD/R) | Sự kiện trước | Thoát giả định | Giả định (USD/R) | Chênh (USD/R) | Hồi phục |")
            lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :-: |")
            for r in cf14_df.itertuples(index=False):
                lines.append(f"| `{r.pos_id}` | {r.symbol} | {r.side} | {r.actual_pnl:+.2f}/{r.actual_r:+.2f}R | {r.first_event} | {r.cf_exit_reason} | {r.cf_pnl:+.2f}/{r.cf_r:+.2f}R | **{r.delta_usd:+.2f}/{r.delta_r:+.2f}R** | {'YES' if r.recovered else 'NO'} |")
            lines.append("")
        if not match_df.empty:
            elig = match_df[match_df["status"] != "PRE_WINDOW"]
            n_matched = int((elig["status"] == "MATCHED").sum())
            pct_matched = (n_matched / len(elig) * 100.0) if len(elig) > 0 else 0.0
            lines.append(f"### 5.2. Đối chiếu Live-Parity Backtest (CỔNG 0: **{n_matched}/{len(elig)} = {pct_matched:.1f}%**, ngưỡng yêu cầu >= 90%)")
            lines.append(f"- Lệnh thật trong cửa sổ 27/11 23:00–01/12: **{len(elig)}** | Khớp (±1 nến H1, cùng mã & chiều): **{n_matched}** | Chưa khớp (`REAL_ONLY`): **{len(elig) - n_matched}** | Lệnh phát sinh thêm ở mô phỏng (`SIM_ONLY`): **{len(extra_sim)}**.")
            lines.append("")
            lines.append("| Ticket | Mã | Chiều | Mở thực | Mở mô phỏng | Kênh | Lot (Thực/Sim) | PnL (Thực/Sim) | Thoát (Thực/Sim) | Trạng thái | Ghi chú |")
            lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |")
            for r in match_df.itertuples(index=False):
                sl_s = f"{r.sim_lot:.2f}" if not pd.isna(r.sim_lot) else "-"
                sp_s = f"{r.sim_pnl:+.2f}" if not pd.isna(r.sim_pnl) else "-"
                lines.append(f"| `{r.pos_id}` | {r.symbol} | {r.side} | `{r.real_open}` | `{r.sim_open}` | `{r.channel}` | {r.real_lot:.2f}/{sl_s} | {r.real_pnl:+.2f}/{sp_s} | {r.real_exit}/{r.sim_exit} | **{r.status}** | {r.note} |")
            lines.append("")
            if extra_sim:
                lines.append(f"#### Lệnh phát sinh thêm ở mô phỏng (`SIM_ONLY`: {len(extra_sim)} lệnh)")
                lines.append("| Mã | Chiều | Mở mô phỏng | Kênh | Lot | PnL Sim | Thoát Sim |")
                lines.append("| :---: | :---: | :---: | :---: | :-: | :---: | :--- |")
                for st in extra_sim:
                    lines.append(f"| {st.symbol} | {st.side} | `{st.open_time.strftime('%Y-%m-%d %H:%M')}` | `{st.channel}` | {st.volume:.2f} | {st.pnl_usd:+.2f} | {st.exit_reason or 'OPEN'} |")
                lines.append("")
            lines.append("### 5.3. R-multiple theo Kênh tín hiệu (từ Live-Parity Backtest)")
            lines.append("| Kênh | Số lệnh | W / L | Win Rate | Net PnL | Tổng R | Avg R |")
            lines.append("| :--- | :-: | :-: | :-: | :---: | :---: | :---: |")
            for ch, grp in closed_df.groupby("channel"):
                w = int((grp["net_pnl"] > 0).sum())
                l = int((grp["net_pnl"] < 0).sum())
                lines.append(f"| `{ch}` | {len(grp)} | {w}/{l} | {w/len(grp)*100:.1f}% | {grp['net_pnl'].sum():+.2f} | **{grp['r_multiple'].sum():+.2f}R** | {grp['r_multiple'].mean():+.3f}R |")
            lines.append("")
        if not trail_ref_df.empty:
            lines.append("### Tham khảo Trailing `2.0/2.5` & `2.5/3.0 ATR` (không kết luận do cỡ mẫu nhỏ)")
            lines.append("| Cấu hình | Số lệnh | W / L | WR | Net PnL | Tổng R | Avg R | PF |")
            lines.append("| :--- | :-: | :-: | :-: | :---: | :---: | :---: | :-: |")
            for r in trail_ref_df.itertuples(index=False):
                lines.append(f"| **{r.variant}** | {r.trades} | {r.wins}/{r.losses} | {r.win_rate:.1f}% | {r.net_pnl:+.2f} | {r.total_r:+.2f}R | {r.avg_r:+.3f}R | {r.pf:.2f} |")
            lines.append("")
    else:
        lines.append("- *Thư mục `analysis/data/` hiện có 0/17 file M1 CSV. Sau khi bạn chạy `python analysis/export_m1.py`, chạy lại `python analysis/step0b_runner.py` sẽ tự động điền toàn bộ mục 5 (Hiệu chuẩn múi giờ 3 lệnh, Parity Backtest, Replay 14 lệnh Reversal Exit, R-multiple theo Kênh, và Trailing 2.0/2.5 & 2.5/3.0 ATR).*")
        lines.append("")

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote Step 0b v2 report to: {REPORT_PATH} ({REPORT_PATH.stat().st_size:,} bytes)")
    print(f"Diffs vs Step 0: {len(diff_df)} tickets | Total R (true server risk, 42 closed): {closed_df['r_multiple'].sum():+.2f}R")
    print(f"Clusters >= 3 same-direction positions found: {len(episodes)}")
    for idx, ep in enumerate(episodes, 1):
        print(f"  Cluster #{idx}: {ep['bucket']} {ep['direction']} | {ep['start_time'].strftime('%m-%d %H:%M')}..{ep['end_time'].strftime('%m-%d %H:%M')} | peak={ep['peak_count']} | TotalR={ep['total_r']:+.2f}R | cached={[m['pos_id'] for m in ep['cached_members']]}")
    print(f"US News 13:00-15:00 UTC: N={u1315['n']} | PnL={u1315['pnl']:+.2f} | R={u1315['sum_r']:+.2f}R")
    print(f"US News 13:00-15:59 UTC: N={u1316['n']} | PnL={u1316['pnl']:+.2f} | R={u1316['sum_r']:+.2f}R")


if __name__ == "__main__":
    main()
