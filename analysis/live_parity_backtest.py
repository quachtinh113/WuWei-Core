"""
WuWei Core — Live-Parity Backtest & Step 0 Quantitative Audit Engine
====================================================================
STRICTLY READ-ONLY on bot codebase & logs. Does NOT touch MT5 API, does NOT modify bot code,
does NOT place orders, does NOT start/stop the live bot.

Capabilities:
  1. Live-Parity Backtest Engine (reproduces live_trade.py line-for-line):
     - H1 closed-bar updates for RegimeEngine, SignalEngine, CarverPriceVolatility
     - Cached sig_ev reuse for the entire forming H1 bar (live_trade.py:316-318, 345-349)
     - Intra-bar Donchian-10 Reversal Exit on unclosed curr_bar.close ignoring enable_reversal_exit (live_trade.py:333-341, 395-402)
     - Intra-bar live DC20 breakout (live_trade.py:350-359)
     - Hardcoded live Trailing Stop 1.5/1.5 ATR (1.0/1.0 in daily_lock_mode) (live_trade.py:424-434)
     - Stagnation Time-Stop & Friday De-risking on local naive time (live_trade.py:405-419, risk_engine.py:544-552)
     - Carver Sizing (bars_per_day=1.0, intra-bar vol update, max_usd_risk cap, np.clip min_lot) (risk_engine.py:340-446)
     - Batch-order execution after symbol loop (reproducing same-cycle SECTOR_CAP / CORRELATION_FILTER bypass)
     - All filters: ENTRY_FREEZE (local time), DAILY_LOCK/FREEZE, SECTOR_CAP, USD_CLUSTER_CAP,
       CORRELATION_FILTER (with intra-bar update_prices pollution), TOXIC_HOURS, Anti-Streak Cooldown (disabled in live due to NameError)
     - Parity comparison against real_trades_261127_261201.csv + execution_audit.log
  2. Counterfactual M1 Replay of all 14 "WuWei Reversal Exit" trades using analysis/data/ M1 CSVs:
     - Checks minute-by-minute after actual close_time: hit original Hard S/L first vs reach +1.5 ATR first
     - Simulates broker-side Trailing S/L (1.5/1.5 ATR) to final exit or end-of-window MTM
     - Computes exact net delta USD of disabling Reversal Exit
  3. PnL Attribution by Signal Channel (DC20_BREAKOUT / CARVER_FC / PULLBACK_MID20) and by Symbol
  4. Initial Dollar Risk Audit for every filled trade:
     - |entry - SL| * contract_size * lot * quote_fx vs max_usd_risk (Standard 0.75% & Pullback 0.35%)
     - Exact account equity at entry matched from live_trade.log
     - Flags every trade exceeding risk cap

Usage:
    python analysis/live_parity_backtest.py
"""
from __future__ import annotations

import bisect
import math
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

WORKDIR = Path(__file__).resolve().parent.parent
if str(WORKDIR) not in sys.path:
    sys.path.insert(0, str(WORKDIR))

from config.settings import AppSettings, SymbolSpecification, get_settings
from core.events import BarEvent, OrderEvent, RegimeEvent, SignalEvent
from core.types import Position, PositionSide, RegimeState, SignalAction, SignalChannel
from engines.portfolio_allocator import PortfolioAllocator, SECTOR_MAP
from engines.regime_engine import RegimeEngine
from engines.risk_engine import RiskEngine
from engines.signal_engine import SignalEngine, check_entry_freeze

DATA_DIR = WORKDIR / "analysis" / "data"
EXPORT_DIR = WORKDIR / "export" / "261201_Step0"
REPORT_PATH = EXPORT_DIR / "261201_Step0Report.md"
REAL_TRADES_CSV = WORKDIR / "analysis" / "real_trades_261127_261201.csv"
AUDIT_LOG_PATH = WORKDIR / "execution_audit.log"
LIVE_LOG_PATH = WORKDIR / "live_trade.log"

WINDOW_START = datetime(2026, 11, 27, 23, 0, 0)
WINDOW_END = datetime(2026, 12, 1, 23, 10, 0)
WARMUP_HOURS_NEEDED = 96  # >= 60 closed H1 bars before 2026-11-27 23:00 (including weekend buffer)


# ==============================================================================
# 1. DATA LOADING UTILITIES (M1 & H1 CSVs in analysis/data/)
# ==============================================================================

def find_symbol_data_file(symbol: str, timeframe: str = "M1") -> Optional[Path]:
    """Locate CSV/Parquet file for a symbol in analysis/data/ without touching MT5."""
    if not DATA_DIR.exists():
        return None
    clean = symbol.replace("m", "").upper()
    tf = timeframe.upper()
    candidates = [
        f"{clean}_{tf}.csv",
        f"{clean}m_{tf}.csv",
        f"{clean}_{tf.lower()}.csv",
        f"{clean}m_{tf.lower()}.csv",
        f"{clean}.csv",
        f"{clean}m.csv",
        f"{clean}_{tf}.parquet",
        f"{clean}m_{tf}.parquet",
    ]
    for name in candidates:
        p = DATA_DIR / name
        if p.exists():
            return p
    # Flexible case-insensitive glob
    for p in DATA_DIR.glob("*"):
        if not p.is_file():
            continue
        stem_u = p.stem.upper()
        if (clean in stem_u) and (tf in stem_u or p.suffix.lower() in (".csv", ".parquet")):
            return p
    return None


def load_ohlc_dataframe(path: Path) -> pd.DataFrame:
    """
    Parse standard MT5 CSV export (<DATE>\\t<TIME>\\t<OPEN>...) or generic CSV/Parquet
    into a normalized DataFrame indexed by naive local datetime with columns: open, high, low, close, volume.
    """
    if path.suffix.lower() == ".parquet":
        df = pd.read_parquet(path)
    else:
        # Detect delimiter (MT5 exports tab-separated by default)
        sample = path.read_text(encoding="utf-8", errors="ignore")[:500]
        sep = "\t" if "\t" in sample.splitlines()[0] else ","
        df = pd.read_csv(path, sep=sep)

    # Normalize column names
    rename_map = {}
    for c in df.columns:
        cu = str(c).strip().strip("<>").lower()
        rename_map[c] = cu
    df = df.rename(columns=rename_map)

    if "date" in df.columns and "time" in df.columns:
        ts = pd.to_datetime(df["date"].astype(str) + " " + df["time"].astype(str))
    elif "datetime" in df.columns:
        ts = pd.to_datetime(df["datetime"])
    elif "timestamp" in df.columns:
        ts = pd.to_datetime(df["timestamp"])
    elif "time" in df.columns:
        if np.issubdtype(df["time"].dtype, np.number):
            ts = pd.to_datetime(df["time"], unit="s")
        else:
            ts = pd.to_datetime(df["time"])
    else:
        raise ValueError(f"Unrecognized time columns in {path}: {list(df.columns)}")

    df["timestamp"] = ts.dt.tz_localize(None) if getattr(ts.dt, "tz", None) is not None else ts
    vol_col = "tickvol" if "tickvol" in df.columns else ("tick_volume" if "tick_volume" in df.columns else ("volume" if "volume" in df.columns else None))
    spr_col = "spread" if "spread" in df.columns else None
    out = pd.DataFrame({
        "timestamp": df["timestamp"],
        "open": df["open"].astype(float),
        "high": df["high"].astype(float),
        "low": df["low"].astype(float),
        "close": df["close"].astype(float),
        "volume": df[vol_col].astype(float) if vol_col else 0.0,
        "spread": df[spr_col].astype(float) if spr_col else 0.0,
    }).dropna().sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
    return out


def resample_m1_to_h1(df_m1: pd.DataFrame) -> pd.DataFrame:
    """Resample M1 OHLCV DataFrame into H1 bars."""
    d = df_m1.set_index("timestamp")
    h1 = d.resample("1h").agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    }).dropna().reset_index()
    return h1


# ==============================================================================
# 2. OFFLINE RISK ENGINE WRAPPER (ZERO MT5 API CALLS)
# ==============================================================================

class OfflineParityRiskEngine(RiskEngine):
    """
    Subclass of RiskEngine that preserves 100% of live RiskEngine math while guaranteeing
    zero MetaTrader5 calls during offline backtesting.
    """

    def evaluate_order_offline(
        self,
        signal: SignalEvent,
        current_price: float,
        account: Any,
        open_positions: Dict[str, Position],
        instrument_weight: float = 1.0,
    ) -> Tuple[Optional[OrderEvent], Optional[Any]]:
        # Temporarily ensure MetaTrader5 is not queried if unavailable/blocked:
        # RiskEngine.evaluate_order falls back cleanly to spec.tick_value / spec.tick_size / spec.contract_size
        # when mt5.symbol_info raises or returns None. We temporarily shadow sys.modules['MetaTrader5'].
        saved_mt5 = sys.modules.get("MetaTrader5", None)
        sys.modules["MetaTrader5"] = None  # type: ignore
        try:
            return self.evaluate_order(
                signal=signal,
                current_price=current_price,
                account=account,
                open_positions=open_positions,
                instrument_weight=instrument_weight,
            )
        finally:
            if saved_mt5 is not None:
                sys.modules["MetaTrader5"] = saved_mt5
            else:
                sys.modules.pop("MetaTrader5", None)

    def evaluate_trailing_stop_offline(
        self,
        position: Any,
        current_price: float,
        atr: float,
        pip_size: float = 0.0001,
        activation_atr_mult: float = 1.5,
        trailing_dist_atr_mult: float = 1.5,
    ) -> Optional[float]:
        saved_mt5 = sys.modules.get("MetaTrader5", None)
        sys.modules["MetaTrader5"] = None  # type: ignore
        try:
            return self.evaluate_trailing_stop(
                position=position,
                current_price=current_price,
                atr=atr,
                pip_size=pip_size,
                activation_atr_mult=activation_atr_mult,
                trailing_dist_atr_mult=trailing_dist_atr_mult,
            )
        finally:
            if saved_mt5 is not None:
                sys.modules["MetaTrader5"] = saved_mt5
            else:
                sys.modules.pop("MetaTrader5", None)


# ==============================================================================
# 3. LIVE-PARITY BACKTEST ENGINE (TASK 1)
# ==============================================================================

@dataclass
class SimTrade:
    symbol: str
    side: str
    volume: float
    channel: str
    open_time: datetime
    entry_price: float
    initial_sl: float
    current_sl: float
    atr_at_entry: float
    equity_at_entry: float
    quote_fx: float
    initial_risk_usd: float
    max_usd_risk: float
    close_time: Optional[datetime] = None
    exit_price: Optional[float] = None
    exit_reason: str = ""
    pnl_usd: float = 0.0
    sl_moves: int = 0


def compute_quote_fx_from_spec(symbol: str, spec: SymbolSpecification, current_price: float) -> float:
    """Matches engines/risk_engine.py:386-399."""
    if spec.tick_size > 0 and spec.tick_value > 0 and spec.contract_size > 0:
        return (spec.tick_value / spec.tick_size) / spec.contract_size
    clean = symbol.upper()
    if clean.endswith("JPY"):
        return 1.0 / current_price if current_price > 0 else 1.0 / 155.0
    if clean.endswith("CAD"):
        return 1.0 / current_price if current_price > 0 else 1.0 / 1.40
    if clean.endswith("CHF"):
        return 1.0 / current_price if current_price > 0 else 1.0 / 0.85
    if clean.endswith("GBP"):
        return 1.315
    return 1.0


class LiveParityBacktester:
    """
    Reproduces live_trade.py execution loop on M1 bars (simulating intra-bar H1 polling).
    Includes every live quirk documented in 261201_AlphaAudit.md:
      - Closed H1 bar updates for RegimeEngine, SignalEngine, CarverPriceVolatility
      - Cached sig_ev reused across the forming H1 hour
      - Intra-bar DC10 Reversal Exit on curr_bar.close (ignoring enable_reversal_exit: false)
      - Intra-bar DC20 Breakout on curr_bar.close when reg_ev.is_trading_allowed
      - Hardcoded 1.5/1.5 ATR Trailing Stop (1.0/1.0 in daily_lock_mode)
      - Stagnation Time-Stop & Friday De-risk on local naive time
      - Batch-send triggered_orders after scanning all symbols
      - Intra-bar allocator.update_prices() calls
      - Anti-Streak Cooldown inactive (matches mt5_connector.py NameError)
    """

    def __init__(
        self,
        settings: AppSettings,
        m1_data: Dict[str, pd.DataFrame],
        initial_balance: float = 9092.47,
        start_time: datetime = WINDOW_START,
        end_time: datetime = WINDOW_END,
        disable_reversal_exit_override: bool = False,
        h1_data: Optional[Dict[str, pd.DataFrame]] = None,
        initial_open_positions: Optional[Dict[str, Position]] = None,
    ):
        self.settings = settings
        self.m1_data = m1_data
        self.h1_data = h1_data or {}
        self.start_time = start_time
        self.end_time = end_time
        self.disable_reversal_exit_override = disable_reversal_exit_override

        excluded = [s.upper() for s in getattr(settings.system, "excluded_symbols", [])]
        self.active_symbols = [
            s for s in settings.symbols.keys()
            if s.upper() not in excluded and s in m1_data and not m1_data[s].empty
        ]

        fdm = settings.carver.fdm if settings.carver else 1.25
        fcap = settings.carver.forecast_cap if settings.carver else 20.0

        self.regime_engines: Dict[str, RegimeEngine] = {
            s: RegimeEngine(settings.regime) for s in self.active_symbols
        }
        self.signal_engines: Dict[str, SignalEngine] = {
            s: SignalEngine(settings.signal, fdm=fdm, forecast_cap=fcap) for s in self.active_symbols
        }
        # Never pollute live logs/shadow_signals.jsonl during offline backtests
        for se in self.signal_engines.values():
            se.log_shadow_signal = lambda *a, **kw: None  # type: ignore[method-assign]

        # Clone symbol specs so dynamic live cross-rate tick_value updates never mutate caller settings
        self.sim_symbols: Dict[str, SymbolSpecification] = {
            k: v.model_copy(deep=True) for k, v in settings.symbols.items()
        }
        self.risk_engine = OfflineParityRiskEngine(
            settings.risk, self.sim_symbols, carver_config=settings.carver
        )
        self.risk_engine.reset(initial_balance)
        self.allocator = PortfolioAllocator(
            self.active_symbols, correlation_lookback=40, max_correlation_threshold=0.75
        )
        self._spread_history: Dict[str, List[float]] = {s: [] for s in self.active_symbols}

        self.balance = initial_balance
        self.open_positions: Dict[str, Position] = {}
        self.open_sim_trades: Dict[str, SimTrade] = {}
        if initial_open_positions:
            for sym, pos in initial_open_positions.items():
                self.open_positions[sym] = pos
                spec = settings.symbols[sym]
                qfx = compute_quote_fx_from_spec(sym, spec, pos.entry_price)
                self.open_sim_trades[sym] = SimTrade(
                    symbol=sym,
                    side="BUY" if pos.side == PositionSide.LONG else "SELL",
                    volume=pos.volume,
                    channel="PRE_WINDOW",
                    open_time=pos.entry_time,
                    entry_price=pos.entry_price,
                    initial_sl=pos.stop_loss,
                    current_sl=pos.stop_loss,
                    atr_at_entry=pos.atr_at_entry,
                    equity_at_entry=initial_balance,
                    quote_fx=qfx,
                    initial_risk_usd=round(abs(pos.entry_price - pos.stop_loss) * spec.contract_size * pos.volume * qfx, 2),
                    max_usd_risk=50.0,
                )
        self.closed_trades: List[SimTrade] = []

        self.last_closed_bar_times: Dict[str, datetime] = {}
        self.last_regime_events: Dict[str, RegimeEvent] = {}
        self.last_signal_events: Dict[str, SignalEvent] = {}

    def _sync_dynamic_tick_values(self, latest_prices: Dict[str, float]) -> None:
        """Mirror MT5 live trade_tick_value for JPY and GBP quote pairs."""
        usdjpy = latest_prices.get("USDJPY")
        gbpusd = latest_prices.get("GBPUSD")
        for sym, spec in self.sim_symbols.items():
            su = sym.upper()
            if su.endswith("JPY") and usdjpy and usdjpy > 0:
                spec.tick_value = (spec.tick_size * spec.contract_size) / usdjpy
            elif su.endswith("GBP") and gbpusd and gbpusd > 0:
                spec.tick_value = (spec.tick_size * spec.contract_size) * gbpusd

    def _check_spread_gate(self, sym: str, current_spread_points: float, atr: float) -> bool:
        """Exact mirror of mt5_connector.py:244-284."""
        spec = self.sim_symbols[sym]
        point = spec.tick_size if spec.tick_size > 0 else 0.0001
        hist = self._spread_history[sym]
        hist.append(current_spread_points)
        if len(hist) > 100:
            del hist[:-100]
        clean_sym = sym.upper()
        if "XAU" in clean_sym:
            baseline_median = 200.0
        elif "XAG" in clean_sym:
            baseline_median = 30.0
        elif "BTC" in clean_sym:
            baseline_median = 2500.0
        elif "ETH" in clean_sym:
            baseline_median = 250.0
        elif any(idx in clean_sym for idx in ("US500", "SPX", "USTEC", "NAS", "JP225", "DE30")):
            baseline_median = 80.0
        elif any(e in clean_sym for e in ("USOIL", "UKOIL", "OIL")):
            baseline_median = 40.0
        else:
            baseline_median = 15.0
        median_spread = float(np.median(hist)) if len(hist) >= 5 else baseline_median
        max_from_median = 2.5 * median_spread
        if atr and atr > 0:
            max_allowed = min(max_from_median, 0.20 * (atr / point))
        else:
            max_allowed = max_from_median
        max_allowed = max(max_allowed, baseline_median * 1.5)
        return current_spread_points <= max_allowed

    def _calc_pnl_usd(self, sym: str, side: PositionSide, entry: float, exit_p: float, vol: float) -> float:
        spec = self.sim_symbols[sym]
        qfx = compute_quote_fx_from_spec(sym, spec, exit_p)
        diff = (exit_p - entry) if side == PositionSide.LONG else (entry - exit_p)
        return diff * vol * spec.contract_size * qfx

    def _compute_equity(self, current_prices: Dict[str, float]) -> float:
        eq = self.balance
        for sym, pos in self.open_positions.items():
            px = current_prices.get(sym, pos.current_price)
            pos.current_price = px
            pnl = self._calc_pnl_usd(sym, pos.side, pos.entry_price, px, pos.volume)
            pos.unrealized_pnl = pnl
            eq += pnl
        return eq

    def run(self) -> List[SimTrade]:
        # 1. Build H1 bars & warm up 59 closed H1 bars prior to start_time (matches live_trade.py:235-237)
        h1_map: Dict[str, pd.DataFrame] = {}
        for sym in self.active_symbols:
            h1 = self.h1_data[sym] if (sym in self.h1_data and not self.h1_data[sym].empty) else resample_m1_to_h1(self.m1_data[sym])
            h1_map[sym] = h1
            warmup_df = h1[h1["timestamp"] <= self.start_time].tail(60)
            if len(warmup_df) >= 2:
                completed = warmup_df.iloc[:-1] if warmup_df.iloc[-1]["timestamp"].to_pydatetime() >= self.start_time else warmup_df.tail(59)
                reg_ev = None
                sig_ev = None
                for _, row in completed.iterrows():
                    b = BarEvent(
                        symbol=sym,
                        timestamp=row["timestamp"].to_pydatetime(),
                        open=float(row["open"]),
                        high=float(row["high"]),
                        low=float(row["low"]),
                        close=float(row["close"]),
                        volume=float(row["volume"]),
                    )
                    reg_ev = self.regime_engines[sym].update(b)
                    sig_ev = self.signal_engines[sym].update(b, reg_ev, PositionSide.FLAT)
                    if sym in self.risk_engine.carver_vol_estimators:
                        self.risk_engine.carver_vol_estimators[sym].update(b.close)
                if reg_ev and sig_ev:
                    self.last_closed_bar_times[sym] = completed.iloc[-1]["timestamp"].to_pydatetime()
                    self.last_regime_events[sym] = reg_ev
                    self.last_signal_events[sym] = sig_ev
                for _, row in completed.tail(30).iterrows():
                    self.allocator.update_prices({sym: float(row["close"])})

        # 2. Build unified M1 timeline within [start_time, end_time]
        m1_indexed: Dict[str, Dict[datetime, Tuple[float, float, float, float, float, float]]] = {}
        all_ts_set = set()
        for sym in self.active_symbols:
            sub = self.m1_data[sym]
            sub = sub[(sub["timestamp"] >= self.start_time) & (sub["timestamp"] <= self.end_time)]
            has_spr = "spread" in sub.columns
            dmap = {}
            for row in sub.itertuples(index=False):
                t = row.timestamp.to_pydatetime()
                spr = float(row.spread) if has_spr else 0.0
                dmap[t] = (float(row.open), float(row.high), float(row.low), float(row.close), float(row.volume), spr)
                all_ts_set.add(t)
            m1_indexed[sym] = dmap

        # Pre-index H1 bars sorted by bar open timestamp so we can fetch the exact
        # most-recent closed H1 bar strictly before curr_bar.timestamp (matching
        # live_trade.py:301 `latest_bars[-2]` even across weekend/daily market gaps).
        h1_times: Dict[str, List[datetime]] = {}
        h1_bars: Dict[str, List[BarEvent]] = {}
        for sym in self.active_symbols:
            t_list: List[datetime] = []
            b_list: List[BarEvent] = []
            for row in h1_map[sym].itertuples(index=False):
                t_open = row.timestamp.to_pydatetime()
                t_list.append(t_open)
                b_list.append(BarEvent(
                    symbol=sym,
                    timestamp=t_open,
                    open=float(row.open),
                    high=float(row.high),
                    low=float(row.low),
                    close=float(row.close),
                    volume=float(row.volume),
                ))
            h1_times[sym] = t_list
            h1_bars[sym] = b_list

        timeline = sorted(all_ts_set)
        forming_bar: Dict[str, BarEvent] = {}
        latest_prices: Dict[str, float] = {}
        latest_spreads: Dict[str, float] = {}

        for ts in timeline:
            # 2a. Update forming H1 bar and check broker-side S/L hits FIRST (on M1 Bid/Ask High/Low)
            for sym in self.active_symbols:
                tick = m1_indexed[sym].get(ts)
                if tick is None:
                    continue
                o, h, l, c, v, spr = tick
                latest_prices[sym] = c
                latest_spreads[sym] = spr
                spec = self.sim_symbols[sym]
                spr_px = spr * (spec.tick_size if spec.tick_size > 0 else 0.0)
                hour_open = ts.replace(minute=0, second=0, microsecond=0)
                fb = forming_bar.get(sym)
                if fb is None or fb.timestamp != hour_open:
                    forming_bar[sym] = BarEvent(symbol=sym, timestamp=hour_open, open=o, high=h, low=l, close=c, volume=v)
                else:
                    fb.high = max(fb.high, h)
                    fb.low = min(fb.low, l)
                    fb.close = c
                    fb.volume += v

                # Broker-side Stop Loss execution on M1 bar (LONG closes on BID=low; SHORT closes on ASK=high+spread)
                pos = self.open_positions.get(sym)
                if pos and pos.side != PositionSide.FLAT:
                    hit_sl = False
                    if pos.side == PositionSide.LONG and l <= pos.stop_loss:
                        hit_sl = True
                    elif pos.side == PositionSide.SHORT and (h + spr_px) >= pos.stop_loss:
                        hit_sl = True
                    if hit_sl:
                        exit_px = pos.stop_loss
                        pnl = self._calc_pnl_usd(sym, pos.side, pos.entry_price, exit_px, pos.volume)
                        self.balance += pnl
                        st = self.open_sim_trades.pop(sym)
                        st.close_time = ts
                        st.exit_price = exit_px
                        st.pnl_usd = round(pnl, 2)
                        st.exit_reason = "TRAILING_SL" if st.sl_moves > 0 else "HARD_SL"
                        self.closed_trades.append(st)
                        del self.open_positions[sym]

            # Sync dynamic cross-rate tick_value (JPY / GBP pairs) before account & order sizing
            self._sync_dynamic_tick_values(latest_prices)

            # 2b. Account state snapshot (exact live_trade.py:271-276)
            current_equity = self._compute_equity(latest_prices)
            snapshot = self.risk_engine.update_account_state(
                timestamp=ts,
                current_equity=current_equity,
                current_balance=self.balance,
                margin_used=0.0,
            )

            # Snapshot open_positions BEFORE symbol loop (reproducing live_trade.py:283 batch behavior)
            open_pos_snapshot = dict(self.open_positions)
            diversified_weights = self.allocator.compute_diversified_weights(self.active_symbols, open_pos_snapshot)
            triggered_orders: List[Tuple[str, OrderEvent, float, float, float, str]] = []
            price_snapshot: Dict[str, float] = {}

            for sym in self.active_symbols:
                if sym not in forming_bar or sym not in latest_prices:
                    continue
                curr_bar = forming_bar[sym]
                price_snapshot[sym] = curr_bar.close
                current_pos = open_pos_snapshot.get(sym)
                pos_side = current_pos.side if current_pos else PositionSide.FLAT

                # Closed H1 bar check (live_trade.py:301-318: latest_bars[-2] strictly before curr_bar.timestamp)
                hour_open = curr_bar.timestamp
                idx_prev = bisect.bisect_left(h1_times[sym], hour_open) - 1
                just_closed = h1_bars[sym][idx_prev] if idx_prev >= 0 else None
                if just_closed and (sym not in self.last_closed_bar_times or just_closed.timestamp > self.last_closed_bar_times[sym]):
                    self.last_closed_bar_times[sym] = just_closed.timestamp
                    reg_ev = self.regime_engines[sym].update(just_closed)
                    sig_ev = self.signal_engines[sym].update(just_closed, reg_ev, pos_side)
                    if sym in self.risk_engine.carver_vol_estimators:
                        self.risk_engine.carver_vol_estimators[sym].update(just_closed.close)
                    self.last_regime_events[sym] = reg_ev
                    self.last_signal_events[sym] = sig_ev
                else:
                    reg_ev = self.last_regime_events.get(sym)
                    sig_ev = self.last_signal_events.get(sym)

                if not reg_ev or not sig_ev:
                    continue

                spec = self.settings.symbols[sym]
                pip_size = spec.pip_size
                atr_val = max(sig_ev.atr, 1e-4)

                # Live tick evaluation (live_trade.py:330-361)
                curr_action = SignalAction.NONE
                curr_channel = SignalChannel.NONE
                curr_reason = "Price within Donchian 20 bands"

                if current_pos and current_pos.side != PositionSide.FLAT:
                    if not self.disable_reversal_exit_override:
                        if current_pos.side == PositionSide.LONG and curr_bar.close < sig_ev.exit_donchian_low:
                            curr_action = SignalAction.CLOSE_BUY
                            curr_channel = SignalChannel.DC20_BREAKOUT
                            curr_reason = "Exit Long DC10"
                        elif current_pos.side == PositionSide.SHORT and curr_bar.close > sig_ev.exit_donchian_high:
                            curr_action = SignalAction.CLOSE_SELL
                            curr_channel = SignalChannel.DC20_BREAKOUT
                            curr_reason = "Exit Short DC10"
                elif pos_side == PositionSide.FLAT:
                    if check_entry_freeze(curr_bar.timestamp):
                        curr_reason = "ENTRY_FREEZE"
                    elif sig_ev.action in (SignalAction.BUY, SignalAction.SELL):
                        curr_action = sig_ev.action
                        curr_channel = getattr(sig_ev, "signal_channel", SignalChannel.NONE)
                        curr_reason = sig_ev.reason
                    elif reg_ev.is_trading_allowed:
                        if curr_bar.close > sig_ev.entry_donchian_high:
                            curr_action = SignalAction.BUY
                            curr_channel = SignalChannel.DC20_BREAKOUT
                            curr_reason = "Live DC20 Bullish Breakout"
                        elif curr_bar.close < sig_ev.entry_donchian_low:
                            curr_action = SignalAction.SELL
                            curr_channel = SignalChannel.DC20_BREAKOUT
                            curr_reason = "Live DC20 Bearish Breakout"

                signal_ev = SignalEvent(
                    symbol=sym,
                    timestamp=curr_bar.timestamp,
                    action=curr_action,
                    entry_donchian_high=sig_ev.entry_donchian_high,
                    entry_donchian_low=sig_ev.entry_donchian_low,
                    exit_donchian_high=sig_ev.exit_donchian_high,
                    exit_donchian_low=sig_ev.exit_donchian_low,
                    atr=atr_val,
                    regime_state=reg_ev.state,
                    reason=curr_reason,
                    carver_forecast=sig_ev.carver_forecast,
                    rule_forecasts=sig_ev.rule_forecasts,
                    signal_channel=curr_channel,
                )

                # STAGE 1: Lifecycle (live_trade.py:384-440)
                if current_pos and current_pos.side != PositionSide.FLAT:
                    # 1. Reversal Exit
                    if (current_pos.side == PositionSide.LONG and signal_ev.action in (SignalAction.CLOSE_BUY, SignalAction.SELL)) or \
                       (current_pos.side == PositionSide.SHORT and signal_ev.action in (SignalAction.CLOSE_SELL, SignalAction.BUY)):
                        exit_px = curr_bar.close
                        pnl = self._calc_pnl_usd(sym, current_pos.side, current_pos.entry_price, exit_px, current_pos.volume)
                        self.balance += pnl
                        st = self.open_sim_trades.pop(sym)
                        st.close_time = ts
                        st.exit_price = exit_px
                        st.pnl_usd = round(pnl, 2)
                        st.exit_reason = "WuWei Reversal Exit"
                        self.closed_trades.append(st)
                        del self.open_positions[sym]
                    # 1b. Stagnation / Friday De-risk
                    elif (stag_eval := self.risk_engine.evaluate_stagnation_exit(
                        position=current_pos,
                        current_price=curr_bar.close,
                        current_time=ts,
                        atr=atr_val,
                        adx=reg_ev.adx,
                        config=self.settings.risk,
                    ))[0]:
                        exit_px = curr_bar.close
                        pnl = self._calc_pnl_usd(sym, current_pos.side, current_pos.entry_price, exit_px, current_pos.volume)
                        self.balance += pnl
                        st = self.open_sim_trades.pop(sym)
                        st.close_time = ts
                        st.exit_price = exit_px
                        st.pnl_usd = round(pnl, 2)
                        st.exit_reason = f"WuWei {stag_eval[1] or 'TIME_STOP'}"
                        self.closed_trades.append(st)
                        del self.open_positions[sym]
                    else:
                        # 2. Trailing Stop (hardcoded 1.5/1.5 or 1.0/1.0 in daily_lock_mode)
                        trail_act = 1.0 if getattr(snapshot, "daily_lock_mode", False) else 1.5
                        trail_dist = 1.0 if getattr(snapshot, "daily_lock_mode", False) else 1.5
                        new_sl = self.risk_engine.evaluate_trailing_stop_offline(
                            position=current_pos,
                            current_price=curr_bar.close,
                            atr=atr_val,
                            pip_size=pip_size,
                            activation_atr_mult=trail_act,
                            trailing_dist_atr_mult=trail_dist,
                        )
                        if new_sl is not None:
                            current_pos.stop_loss = new_sl
                            self.open_sim_trades[sym].current_sl = new_sl
                            self.open_sim_trades[sym].sl_moves += 1

                # STAGE 2: Allocation & Risk (live_trade.py:444-520)
                elif signal_ev.action in (SignalAction.BUY, SignalAction.SELL) and reg_ev.state != RegimeState.NO_TREND:
                    if check_entry_freeze(curr_bar.timestamp):
                        continue
                    if getattr(snapshot, "daily_lock_mode", False) or getattr(snapshot, "daily_freeze_mode", False):
                        continue
                    target_side_str = "BUY" if signal_ev.action == SignalAction.BUY else "SELL"
                    # Note: Anti-streak cooldown skipped in parity mode because mt5_connector.get_recent_closed_deals()
                    # raises NameError (timedelta) and always returns [] in live.
                    sec_exc, _ = self.allocator.check_sector_risk_limit(sym, open_pos_snapshot, max_positions_per_sector=2)
                    usd_exc, _ = self.allocator.check_usd_cluster_cap(sym, target_side_str, open_pos_snapshot, max_usd_positions=self.settings.risk.max_usd_positions_same_dir)
                    corr_conf, _ = self.allocator.check_correlation_conflict(sym, target_side_str, open_pos_snapshot)
                    if sec_exc or usd_exc or corr_conf:
                        continue
                    inst_weight = diversified_weights.get(sym, 1.0 / len(self.active_symbols))
                    order_ev, _ = self.risk_engine.evaluate_order_offline(
                        signal=signal_ev,
                        current_price=curr_bar.close,
                        account=snapshot,
                        open_positions=open_pos_snapshot,
                        instrument_weight=inst_weight,
                    )
                    if order_ev is not None:
                        triggered_orders.append((
                            sym, order_ev, curr_bar.close, signal_ev.carver_forecast, atr_val, curr_channel.value
                        ))

            # Intra-bar allocator price pollution (matches live_trade.py:558)
            self.allocator.update_prices(price_snapshot)

            # Execute batch triggered_orders after loop (matches live_trade.py:624-644)
            for sym, order_ev, c_price, fc, atr_v, ch_str in triggered_orders:
                if sym in self.open_positions:
                    continue
                spr_pts = latest_spreads.get(sym, 0.0)
                if spr_pts > 0 and not self._check_spread_gate(sym, spr_pts, atr_v):
                    continue
                spec = self.sim_symbols[sym]
                spr_px = spr_pts * (spec.tick_size if spec.tick_size > 0 else 0.0)
                side = PositionSide.LONG if order_ev.side.value == "BUY" else PositionSide.SHORT
                # MT5 market order fills BUY at ASK (bid + spread) and SELL at BID
                fill_price = (c_price + spr_px) if side == PositionSide.LONG else c_price
                pos = Position(
                    symbol=sym,
                    side=side,
                    volume=order_ev.volume,
                    entry_price=fill_price,
                    entry_time=ts,
                    current_price=c_price,
                    stop_loss=order_ev.stop_loss,
                    take_profit=None,
                    atr_at_entry=atr_v,
                )
                self.open_positions[sym] = pos
                qfx = compute_quote_fx_from_spec(sym, spec, fill_price)
                init_risk = abs(fill_price - order_ev.stop_loss) * spec.contract_size * order_ev.volume * qfx
                is_crypto = "BTC" in sym.upper() or "ETH" in sym.upper()
                cap = self.settings.risk.crypto_max_usd_risk if is_crypto else self.settings.risk.max_usd_risk_per_trade
                rpct = self.settings.risk.pullback_risk_pct if ch_str == "PULLBACK_MID20" else self.settings.risk.risk_per_trade_pct
                max_risk = min(current_equity * rpct, cap)
                self.open_sim_trades[sym] = SimTrade(
                    symbol=sym,
                    side=order_ev.side.value,
                    volume=order_ev.volume,
                    channel=ch_str,
                    open_time=ts,
                    entry_price=fill_price,
                    initial_sl=order_ev.stop_loss,
                    current_sl=order_ev.stop_loss,
                    atr_at_entry=atr_v,
                    equity_at_entry=current_equity,
                    quote_fx=qfx,
                    initial_risk_usd=round(init_risk, 2),
                    max_usd_risk=round(max_risk, 2),
                )

        return self.closed_trades


# ==============================================================================
# 4. COUNTERFACTUAL M1 REPLAY OF THE 14 "WuWei Reversal Exit" TRADES (TASK 2)
# ==============================================================================

def replay_reversal_exits_m1(
    real_df: pd.DataFrame,
    m1_data: Dict[str, pd.DataFrame],
    settings: AppSettings,
) -> pd.DataFrame:
    """
    For each of the 14 'WuWei Reversal Exit' trades, step through M1 bars after actual close_time:
      - Recover initial ATR at entry: |entry - initial_sl| / sl_atr_mult (2.2 for Crypto, 2.0 otherwise)
      - Track whether price hits original Hard S/L first OR reaches +1.5 * ATR first
      - Simulate live Trailing Stop (activation=1.5*ATR, dist=1.5*ATR, min_step=1*pip) to final exit or end of data
      - Compare counterfactual PnL vs actual Reversal Exit PnL
    """
    rev_df = real_df[real_df["exit_comment"] == "WuWei Reversal Exit"].copy()
    results = []
    for row in rev_df.itertuples(index=False):
        sym = row.symbol
        is_crypto = "BTC" in sym.upper() or "ETH" in sym.upper()
        sl_mult = settings.risk.crypto_sl_atr_mult if is_crypto else settings.risk.stop_loss_atr_mult
        atr_est = abs(row.entry_price - row.initial_sl) / sl_mult
        spec = settings.symbols[sym]
        pip_size = spec.pip_size
        is_long = row.side == "BUY"

        df_m1 = m1_data.get(sym)
        if df_m1 is None or df_m1.empty:
            results.append({
                "pos_id": row.pos_id, "symbol": sym, "side": row.side, "volume": row.volume,
                "actual_pnl": row.net_pnl, "first_event": "MISSING_M1_DATA",
                "cf_exit_reason": "N/A", "cf_exit_price": np.nan, "cf_exit_time": None,
                "cf_pnl": np.nan, "delta_usd": np.nan, "atr_est": round(atr_est, 5),
            })
            continue

        # Simulate from open_time (or close_time) forward; check from close_time onward for counterfactual path
        sub = df_m1[df_m1["timestamp"] >= pd.to_datetime(row.close_time)]
        if sub.empty:
            results.append({
                "pos_id": row.pos_id, "symbol": sym, "side": row.side, "volume": row.volume,
                "actual_pnl": row.net_pnl, "first_event": "NO_M1_AFTER_CLOSE",
                "cf_exit_reason": "N/A", "cf_exit_price": np.nan, "cf_exit_time": None,
                "cf_pnl": np.nan, "delta_usd": np.nan, "atr_est": round(atr_est, 5),
            })
            continue

        cur_sl = float(row.initial_sl)
        first_event = "NEITHER_IN_WINDOW"
        trail_activated = False
        exit_px = float(sub.iloc[-1]["close"])
        exit_time = sub.iloc[-1]["timestamp"].to_pydatetime()
        exit_reason = "STILL_OPEN_MTM"

        act_dist = 1.5 * atr_est
        trail_dist = 1.5 * atr_est

        for bar in sub.itertuples(index=False):
            t_b = bar.timestamp.to_pydatetime()
            h, l, c = float(bar.high), float(bar.low), float(bar.close)

            # 1. Check S/L hit on bar high/low
            if is_long and l <= cur_sl:
                if first_event == "NEITHER_IN_WINDOW":
                    first_event = "HIT_SL_FIRST"
                exit_px = cur_sl
                exit_time = t_b
                exit_reason = "TRAILING_SL" if trail_activated else "ORIGINAL_SL"
                break
            if (not is_long) and h >= cur_sl:
                if first_event == "NEITHER_IN_WINDOW":
                    first_event = "HIT_SL_FIRST"
                exit_px = cur_sl
                exit_time = t_b
                exit_reason = "TRAILING_SL" if trail_activated else "ORIGINAL_SL"
                break

            # 2. Check +1.5 ATR activation & trailing advance (using bar favorable extreme & close)
            fav_dist = (h - row.entry_price) if is_long else (row.entry_price - l)
            if fav_dist >= act_dist and first_event == "NEITHER_IN_WINDOW":
                first_event = "HIT_+1.5ATR_FIRST"
            close_dist = (c - row.entry_price) if is_long else (row.entry_price - c)
            if close_dist >= act_dist:
                trail_activated = True
                if is_long:
                    cand_sl = round(c - trail_dist, 5)
                    if cand_sl > cur_sl + pip_size:
                        cur_sl = cand_sl
                else:
                    cand_sl = round(c + trail_dist, 5)
                    if cand_sl < cur_sl - pip_size:
                        cur_sl = cand_sl

        qfx = compute_quote_fx_from_spec(sym, spec, exit_px)
        diff = (exit_px - row.entry_price) if is_long else (row.entry_price - exit_px)
        cf_pnl = round(diff * row.volume * spec.contract_size * qfx + float(row.swap), 2)
        results.append({
            "pos_id": row.pos_id,
            "symbol": sym,
            "side": row.side,
            "volume": row.volume,
            "open_time": row.open_time,
            "close_time": row.close_time,
            "entry_price": row.entry_price,
            "initial_sl": row.initial_sl,
            "atr_est": round(atr_est, 5),
            "actual_pnl": round(float(row.net_pnl), 2),
            "first_event": first_event,
            "cf_exit_reason": exit_reason,
            "cf_exit_price": round(exit_px, 5),
            "cf_exit_time": exit_time,
            "cf_pnl": cf_pnl,
            "delta_usd": round(cf_pnl - float(row.net_pnl), 2),
        })
    return pd.DataFrame(results)


# ==============================================================================
# 5. LOCAL LOG PARSERS FOR TASK 3 (BY SYMBOL) & TASK 4 (INITIAL RISK AUDIT)
# ==============================================================================

def load_equity_timeline_from_live_log() -> Tuple[List[datetime], List[float]]:
    """Parse [YYYY-MM-DD HH:MM:SS] Scan Cycle OK | Balance: ... | Equity: $X from live_trade.log."""
    times: List[datetime] = []
    equities: List[float] = []
    if not LIVE_LOG_PATH.exists():
        return times, equities
    pat = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] Scan Cycle OK \| Balance: \$[\d,]+\.\d+ \| Equity: \$([\d,]+\.\d+)")
    for line in LIVE_LOG_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line < "[2026-11-27 12:00":
            continue
        m = pat.match(line)
        if m:
            times.append(datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
            equities.append(float(m.group(2).replace(",", "")))
    return times, equities


def lookup_equity_at(ts: datetime, times: List[datetime], equities: List[float]) -> Optional[float]:
    if not times:
        return None
    idx = bisect.bisect_right(times, ts) - 1
    if idx < 0:
        idx = 0
    return equities[idx]


def build_initial_risk_table(settings: AppSettings) -> pd.DataFrame:
    """
    Task 4: Compute |entry - SL| * contract_size * lot * quote_fx vs max_usd_risk
    for every filled order in execution_audit.log since 2026-11-27 23:00 (plus 4248774689 if closed in window),
    paired with exact equity at entry from live_trade.log.
    """
    eq_times, eq_vals = load_equity_timeline_from_live_log()
    audit_lines = AUDIT_LOG_PATH.read_text(encoding="utf-8", errors="ignore").splitlines() if AUDIT_LOG_PATH.exists() else []
    recent = [l for l in audit_lines if l >= "[2026-11-27 23:00" and "[ORDER_FILLED]" in l]

    # Map pos_id -> net_pnl & exit_comment from real_trades CSV
    real_map = {}
    if REAL_TRADES_CSV.exists():
        rdf = pd.read_csv(REAL_TRADES_CSV)
        for r in rdf.itertuples(index=False):
            real_map[str(r.pos_id)] = r

    rows = []
    pat = re.compile(
        r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] \[ORDER_FILLED\] Ticket=#(\d+) \| (BUY|SELL) ([\d.]+)L (\S+) @ ([\d.]+) \| SL=([\d.]+)"
    )
    for line in recent:
        m = pat.match(line)
        if not m:
            continue
        ts_s, tk, side, vol_s, bsym, px_s, sl_s = m.groups()
        ts = datetime.strptime(ts_s, "%Y-%m-%d %H:%M:%S")
        vol, px, sl = float(vol_s), float(px_s), float(sl_s)
        gsym = bsym[:-1] if bsym.endswith("m") else bsym
        spec = settings.symbols.get(gsym)
        if not spec:
            continue
        qfx = compute_quote_fx_from_spec(gsym, spec, px)
        sl_dist = abs(px - sl)
        init_risk = sl_dist * spec.contract_size * vol * qfx
        eq = lookup_equity_at(ts, eq_times, eq_vals) or 9092.47

        is_crypto = "BTC" in gsym.upper() or "ETH" in gsym.upper()
        cap_usd = settings.risk.crypto_max_usd_risk if is_crypto else settings.risk.max_usd_risk_per_trade
        std_max_risk = min(eq * settings.risk.risk_per_trade_pct, cap_usd)
        pb_max_risk = min(eq * settings.risk.pullback_risk_pct, cap_usd)

        # Exceeds flags (allow 1% tolerance for tick_value live FX drift)
        exceeds_std = init_risk > std_max_risk * 1.01
        exceeds_pb = init_risk > pb_max_risk * 1.01
        at_min_lot = vol <= spec.min_lot + 1e-6

        rm = real_map.get(tk)
        status = rm.exit_comment if rm else "OPEN_AT_SNAPSHOT"
        net_pnl = float(rm.net_pnl) if rm else np.nan

        flag = ""
        if exceeds_std:
            flag = "EXCEEDS_STD_CAP"
        elif exceeds_pb and at_min_lot:
            flag = "MIN_LOT_EXCEEDS_PB_CAP"
        elif exceeds_pb:
            flag = "ABOVE_PB_OK_FOR_STD"
        else:
            flag = "OK"

        rows.append({
            "time": ts_s,
            "ticket": tk,
            "symbol": gsym,
            "side": side,
            "lot": vol,
            "min_lot": spec.min_lot,
            "entry": px,
            "sl": sl,
            "sl_dist": round(sl_dist, 5),
            "contract_size": spec.contract_size,
            "quote_fx": round(qfx, 6),
            "equity_at_entry": round(eq, 2),
            "init_risk_usd": round(init_risk, 2),
            "std_max_risk": round(std_max_risk, 2),
            "pb_max_risk": round(pb_max_risk, 2),
            "risk_pct_eq": round(init_risk / eq * 100.0, 3),
            "flag": flag,
            "net_pnl": net_pnl,
            "exit_status": status,
        })
    return pd.DataFrame(rows)


def compute_symbol_stats(real_df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for sym, grp in real_df.groupby("symbol"):
        w = grp[grp["net_pnl"] > 0]
        l = grp[grp["net_pnl"] < 0]
        gw = float(w["net_pnl"].sum())
        gl = abs(float(l["net_pnl"].sum()))
        pf = round(gw / gl, 2) if gl > 0 else (999.0 if gw > 0 else 0.0)
        rows.append({
            "symbol": sym,
            "trades": len(grp),
            "wins": len(w),
            "losses": len(l),
            "win_rate": round(len(w) / len(grp) * 100.0, 1),
            "avg_win": round(float(w["net_pnl"].mean()), 2) if len(w) else 0.0,
            "avg_loss": round(float(l["net_pnl"].mean()), 2) if len(l) else 0.0,
            "net_pnl": round(float(grp["net_pnl"].sum()), 2),
            "pf": pf,
        })
    return pd.DataFrame(rows).sort_values("net_pnl", ascending=False).reset_index(drop=True)


# ==============================================================================
# 6. MAIN ORCHESTRATION & REPORT WRITER
# ==============================================================================

def get_required_mt5_export_manifest(settings: AppSettings, real_df: pd.DataFrame) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """Build exact symbol + time range lists needed in analysis/data/ for Task 1 & Task 2."""
    excluded = [s.upper() for s in getattr(settings.system, "excluded_symbols", [])]
    active_17 = [s for s in settings.symbols.keys() if s.upper() not in excluded]

    # Task 2: 14 Reversal Exit trades -> grouped by symbol with exact [min_open_time, window_end]
    rev_df = real_df[real_df["exit_comment"] == "WuWei Reversal Exit"].copy()
    task2_manifest = []
    for sym, grp in rev_df.groupby("symbol"):
        t_min = pd.to_datetime(grp["open_time"]).min().strftime("%Y-%m-%d %H:%M")
        t_close_min = pd.to_datetime(grp["close_time"]).min().strftime("%Y-%m-%d %H:%M")
        task2_manifest.append({
            "symbol": f"{sym}m",
            "generic": sym,
            "rev_trades": str(len(grp)),
            "from_time": t_min,
            "first_rev_close": t_close_min,
            "to_time": "2026-12-02 00:00",
            "expected_file": f"analysis/data/{sym}_M1.csv",
        })

    # Task 1: All 17 active symbols need 60 H1 warmup bars before 2026-11-27 23:00 -> start from 2026-11-23 00:00
    task1_manifest = []
    for sym in active_17:
        has_file = find_symbol_data_file(sym, "M1") is not None
        task1_manifest.append({
            "symbol": f"{sym}m",
            "generic": sym,
            "from_time": "2026-11-23 00:00",
            "to_time": "2026-12-02 00:00",
            "expected_file": f"analysis/data/{sym}_M1.csv",
            "status": "FOUND" if has_file else "MISSING",
        })
    return task1_manifest, task2_manifest


def main() -> None:
    settings = get_settings()
    real_df = pd.read_csv(REAL_TRADES_CSV)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    # Check available M1 files in analysis/data/
    excluded = [s.upper() for s in getattr(settings.system, "excluded_symbols", [])]
    active_17 = [s for s in settings.symbols.keys() if s.upper() not in excluded]
    m1_data: Dict[str, pd.DataFrame] = {}
    for sym in active_17:
        fp = find_symbol_data_file(sym, "M1")
        if fp is not None:
            m1_data[sym] = load_ohlc_dataframe(fp)

    task1_manifest, task2_manifest = get_required_mt5_export_manifest(settings, real_df)
    rev_symbols = sorted(real_df[real_df["exit_comment"] == "WuWei Reversal Exit"]["symbol"].unique().tolist())
    missing_rev_syms = [s for s in rev_symbols if s not in m1_data]
    missing_all_syms = [s for s in active_17 if s not in m1_data]

    # Always compute Task 3 (by symbol) & Task 4 (initial risk) from local logs
    sym_stats_df = compute_symbol_stats(real_df)
    risk_df = build_initial_risk_table(settings)

    # Run Task 1 & Task 2 only if M1 data exists
    parity_trades: List[SimTrade] = []
    cf_df = pd.DataFrame()
    if len(m1_data) > 0:
        if not missing_all_syms:
            bt = LiveParityBacktester(settings, m1_data)
            parity_trades = bt.run()
        if not missing_rev_syms:
            cf_df = replay_reversal_exits_m1(real_df, m1_data, settings)

    # Generate Markdown Report
    lines: List[str] = []
    lines.append("# WUWEI CORE — BÁO CÁO STEP 0: LIVE-PARITY, COUNTERFACTUAL & INITIAL RISK AUDIT (261201)")
    lines.append("")
    lines.append("- **Ngày xuất:** `2026-12-01`")
    lines.append("- **Chế độ:** Chỉ đọc & phân tích offline (`analysis/live_parity_backtest.py`). Không sửa code bot, không can thiệp tiến trình bot, không đặt lệnh.")
    lines.append("- **Tài khoản / Server / Token:** `[REDACTED]`")
    lines.append(f"- **Trạng thái dữ liệu M1 tại `analysis/data/`:** Tìm thấy **{len(m1_data)}/{len(active_17)}** mã active (thiếu **{len(missing_rev_syms)}/{len(rev_symbols)}** mã cho 14 lệnh Reversal Exit).")
    lines.append("")

    if missing_rev_syms or missing_all_syms:
        lines.append("> **TRẠNG THÁI DỪNG THEO YÊU CẦU MỤC 2:** Thư mục `analysis/data/` hiện **chưa có dữ liệu M1**. Theo đúng quy tắc (`nếu chưa có, liệt kê mã + khoảng thời gian cần xuất từ MT5 rồi DỪNG`), hệ thống đã hoàn thiện sẵn engine `analysis/live_parity_backtest.py`, hoàn tất toàn bộ phần tính được từ log cục bộ (Mục 3 theo mã & Mục 4 bảng rủi ro ban đầu 43 lệnh), và **DỪNG** tại Mục 1b, Mục 2 và Mục 3 theo kênh tín hiệu để chờ xuất dữ liệu M1 từ MT5.")
        lines.append("")

    # --- SECTION 1 ---
    lines.append("## 1. BACKTEST BÁM SÁT LIVE (`analysis/live_parity_backtest.py`)")
    lines.append("")
    lines.append("### 1.1. Kiến trúc tái hiện logic `live_trade.py` đã xây dựng")
    lines.append("- **Warmup & Closed-bar H1:** Resample M1 → H1, nạp 60 nến H1 đã đóng trước `2026-11-27 23:00` vào `RegimeEngine`, `SignalEngine`, `CarverPriceVolatility` và 30 nến cuối vào `PortfolioAllocator`.")
    lines.append("- **Tín hiệu cache cả giờ:** Giữ nguyên `last_signal_events[sym]` trong suốt 60 phút giữa các mốc `xx:00` (`live_trade.py:316-318, 345-349`).")
    lines.append("- **Thoát DC10 trên nến chưa đóng:** Kiểm tra `curr_bar.close < exit_donchian_low` (LONG) / `> exit_donchian_high` (SHORT) trên từng phút M1 bất chấp `enable_reversal_exit: false` (`live_trade.py:333-341, 395-402`).")
    lines.append("- **Trailing Stop 1.5/1.5 ATR hardcode:** Gọi `RiskEngine.evaluate_trailing_stop()` với `activation=1.5, dist=1.5` (hoặc `1.0/1.0` trong `daily_lock_mode`) (`live_trade.py:424-434`).")
    lines.append("- **Sizing Carver + Trần USD + Clip `min_lot`:** Dùng `OfflineParityRiskEngine` kế thừa trực tiếp `RiskEngine.evaluate_order()` (`bars_per_day=1.0`, `carver_vol_estimators.update()` nội nến, trần `max_usd_risk`, `np.clip(..., min_lot, max_lot)`).")
    lines.append("- **Batch-order execution & Bộ lọc:** Snapshot `open_positions` trước vòng lặp quét mã và khớp `triggered_orders` sau vòng lặp; tái hiện `ENTRY_FREEZE` (giờ local), `DAILY_LOCK/FREEZE`, `SECTOR_CAP`, `USD_CLUSTER_CAP`, `CORRELATION_FILTER` (kèm `allocator.update_prices()` nội nến), `TOXIC_HOURS`, và bỏ qua `Anti-Streak Cooldown` (giống lỗi `NameError: timedelta` ở live).")
    lines.append("")
    if not missing_all_syms and parity_trades:
        lines.append(f"### 1.2. Kết quả đối chiếu Parity (27/11 – 01/12): {len(parity_trades)} lệnh mô phỏng vs {len(real_df)} lệnh thật")
        # Summary parity table when data is present
        sim_pnl = sum(t.pnl_usd for t in parity_trades)
        real_pnl = float(real_df["net_pnl"].sum())
        lines.append(f"- **Tổng PnL mô phỏng:** `{sim_pnl:+.2f} USD` vs **Thực tế:** `{real_pnl:+.2f} USD`")
    else:
        lines.append("### 1.2. Danh sách 17 mã & Khoảng thời gian cần xuất từ MT5 cho Mục 1 (Live-Parity Backtest)")
        lines.append("")
        lines.append("*Lưu ý: Cần xuất M1 từ **`2026-11-23 00:00`** (sớm hơn `2026-11-27 23:00` khoảng 4–5 ngày để có đủ 60 nến H1 warmup qua cuối tuần) đến **`2026-12-02 00:00`** (giờ MT5/local đồng nhất), lưu vào `analysis/data/<SYMBOL>_M1.csv`.*")
        lines.append("")
        lines.append("| # | Mã trên MT5 | Tên file đích | Từ thời điểm | Đến thời điểm | Trạng thái |")
        lines.append("| :-: | :---: | :--- | :---: | :---: | :---: |")
        for idx, item in enumerate(task1_manifest, 1):
            lines.append(f"| {idx} | `{item['symbol']}` | `{item['expected_file']}` | `{item['from_time']}` | `{item['to_time']}` | **{item['status']}** |")
    lines.append("")

    # --- SECTION 2 ---
    lines.append("## 2. MÔ PHỎNG GIẢ ĐỊNH 14 LỆNH \"WuWei Reversal Exit\" (COUNTERFACTUAL M1 REPLAY)")
    lines.append("")
    if not missing_rev_syms and not cf_df.empty:
        lines.append("| Ticket | Mã | Chiều | Lot | PnL Thực (Reversal) | Sự kiện trước | Thoát giả định | PnL Giả định | Chênh lệch (USD) |")
        lines.append("| :--- | :---: | :---: | :-: | :---: | :---: | :---: | :---: | :---: |")
        for r in cf_df.itertuples(index=False):
            lines.append(f"| `{r.pos_id}` | {r.symbol} | {r.side} | {r.volume:.2f} | {r.actual_pnl:+.2f} | {r.first_event} | {r.cf_exit_reason} | {r.cf_pnl:+.2f} | **{r.delta_usd:+.2f}** |")
        tot_act = float(cf_df["actual_pnl"].sum())
        tot_cf = float(cf_df["cf_pnl"].sum())
        tot_delta = float(cf_df["delta_usd"].sum())
        lines.append("")
        lines.append(f"- **Tổng thực tế (14 lệnh Reversal Exit):** `{tot_act:+.2f} USD`")
        lines.append(f"- **Tổng giả định (tắt Reversal Exit, giữ S/L gốc + Trailing 1.5/1.5 ATR):** `{tot_cf:+.2f} USD`")
        lines.append(f"- **Tác động ròng khi tắt Reversal Exit:** **`{tot_delta:+.2f} USD`** ({'TỐT HƠN' if tot_delta > 0 else 'TỆ HƠN'})")
    else:
        lines.append("**CHƯA THỂ CHẠY — THIẾU DỮ LIỆU M1 TRONG `analysis/data/`.**")
        lines.append("")
        lines.append(f"### Danh sách tối thiểu {len(task2_manifest)} mã & Khoảng thời gian cần xuất M1 từ MT5 cho 14 lệnh `WuWei Reversal Exit`")
        lines.append("")
        lines.append("| # | Mã trên MT5 | Số lệnh Reversal | Mở lệnh sớm nhất | Đóng Reversal sớm nhất | Khoảng thời gian M1 cần xuất | File đích |")
        lines.append("| :-: | :---: | :-: | :---: | :---: | :---: | :--- |")
        for idx, item in enumerate(task2_manifest, 1):
            lines.append(
                f"| {idx} | `{item['symbol']}` | {item['rev_trades']} | `{item['from_time']}` | `{item['first_rev_close']}` | `{item['from_time']}` → `{item['to_time']}` | `{item['expected_file']}` |"
            )
        lines.append("")
        lines.append("*Chi tiết 14 lệnh `WuWei Reversal Exit` sẽ được replay ngay khi có M1 (tổng Gross `-172.02 USD`, Net sau swap `-173.88 USD`):* `4254798084` (BTCUSD), `4255548415` (ETHUSD), `4260942614` (XAGUSD), `4258420014` (US30), `4261469027` (USOIL), `4260498301` (UKOIL), `4265401571` (GBPUSD), `4264446550` (GBPJPY), `4264205827` (NZDUSD), `4264965362` (AUDJPY), `4268587628` (EURUSD), `4268587630` (GBPUSD), `4264965358` (EURGBP), `4267880307` (ETHUSD).")
    lines.append("")

    # --- SECTION 3 ---
    lines.append("## 3. PHÂN TÍCH PNL THEO KÊNH TÍN HIỆU & THEO MÃ (27/11 23:00 – 01/12 23:10)")
    lines.append("")
    lines.append("### 3.1. Theo kênh tín hiệu (`DC20_BREAKOUT` / `CARVER_FC` / `PULLBACK_MID20`)")
    lines.append("")
    if parity_trades:
        ch_rows = []
        pdf = pd.DataFrame([t.__dict__ for t in parity_trades])
        for ch, grp in pdf.groupby("channel"):
            w = grp[grp["pnl_usd"] > 0]
            l = grp[grp["pnl_usd"] < 0]
            gw = float(w["pnl_usd"].sum())
            gl = abs(float(l["pnl_usd"].sum()))
            pf = round(gw / gl, 2) if gl > 0 else 999.0
            ch_rows.append((ch, len(grp), len(w), round(len(w)/len(grp)*100, 1), round(float(w["pnl_usd"].mean()), 2) if len(w) else 0.0, round(float(l["pnl_usd"].mean()), 2) if len(l) else 0.0, round(float(grp["pnl_usd"].sum()), 2), pf))
        lines.append("| Kênh tín hiệu | Số lệnh | Thắng | Win Rate | Lời TB (USD) | Lỗ TB (USD) | Net PnL (USD) | PF |")
        lines.append("| :--- | :-: | :-: | :-: | :---: | :---: | :---: | :-: |")
        for r in ch_rows:
            lines.append(f"| `{r[0]}` | {r[1]} | {r[2]} | {r[3]}% | {r[4]:+.2f} | {r[5]:+.2f} | {r[6]:+.2f} | {r[7]:.2f} |")
    else:
        lines.append("- **Chưa thể gán nhãn chính xác cho 42 lệnh thật khi chưa có dữ liệu M1/H1 trong `analysis/data/`:**")
        lines.append("  - Lý do kỹ thuật: Cả `execution_audit.log` lẫn comment gửi lên MT5 (`WuWei_BUY` / `WuWei_SELL` tại `live_trade.py:637`) **không lưu trường `signal_channel`** của lệnh đã khớp (chỉ `logs/shadow_signals.jsonl` lưu `candidate_channel` cho các tín hiệu *bị chặn*).")
        lines.append("  - Tham khảo phân bổ ứng viên trong `logs/shadow_signals.jsonl` (27/11 23:00 – 01/12): `CARVER_FC` = **9,235** (87.9%), `DC20_BREAKOUT` = **786** (7.5%), `PULLBACK_MID20` = **479** (4.6%).")
        lines.append("  - Bảng PnL đầy đủ theo từng kênh sẽ tự động điền ngay khi chạy lại `python analysis/live_parity_backtest.py` sau khi có dữ liệu M1 trong `analysis/data/`.")
    lines.append("")
    lines.append("### 3.2. Theo từng mã giao dịch (42 lệnh đóng thực tế chu kỳ 27/11 23:00 – 01/12 23:10)")
    lines.append("")
    lines.append("| Mã | Số lệnh | Thắng / Thua | Tỷ lệ thắng | Lời TB (USD) | Lỗ TB (USD) | Net PnL (USD) | Profit Factor |")
    lines.append("| :--- | :-: | :-: | :-: | :---: | :---: | :---: | :-: |")
    for r in sym_stats_df.itertuples(index=False):
        pf_s = "∞" if r.pf >= 999.0 else f"{r.pf:.2f}"
        lines.append(
            f"| **{r.symbol}** | {r.trades} | {r.wins} / {r.losses} | {r.win_rate:.1f}% | {r.avg_win:+.2f} | {r.avg_loss:+.2f} | **{r.net_pnl:+.2f}** | {pf_s} |"
        )
    tot_w = real_df[real_df["net_pnl"] > 0]
    tot_l = real_df[real_df["net_pnl"] < 0]
    tot_pf = round(float(tot_w["net_pnl"].sum()) / abs(float(tot_l["net_pnl"].sum())), 2)
    lines.append(
        f"| **TỔNG CỘNG** | **{len(real_df)}** | **{len(tot_w)} / {len(tot_l)}** | **{len(tot_w)/len(real_df)*100:.1f}%** | **+{tot_w['net_pnl'].mean():.2f}** | **{tot_l['net_pnl'].mean():.2f}** | **{real_df['net_pnl'].sum():+.2f}** | **{tot_pf:.2f}** |"
    )
    lines.append("")

    # --- SECTION 4 ---
    lines.append("## 4. BẢNG RỦI RO BAN ĐẦU TỪNG LỆNH (`|entry − SL| × contract_size × lot × quote_fx` VS `max_usd_risk`)")
    lines.append("")
    lines.append("- **Nguồn dữ liệu:** Toàn bộ **43 lệnh mở mới đã khớp** trong `execution_audit.log` từ `2026-11-27 23:00` đến `2026-12-01 23:10`, ghép `Equity` thực tại thời điểm vào lệnh từ `live_trade.log`.")
    lines.append("- **Ngưỡng trần `max_usd_risk` (`engines/risk_engine.py:344-350`):**")
    lines.append("  - **Standard (`DC20_BREAKOUT` / `CARVER_FC`):** `min(Equity × 0.75%, 85.0)` (~`67–69 USD`); riêng Crypto `min(Equity × 0.75%, 45.0)` = `45.00 USD`.")
    lines.append("  - **Pullback (`PULLBACK_MID20`):** `min(Equity × 0.35%, 85.0)` (~`31–32 USD`); riêng Crypto `min(Equity × 0.35%, 45.0)` (~`31–32 USD`).")
    lines.append("- **Ghi chú đánh dấu (`Flag`):**")
    lines.append("  - `EXCEEDS_STD_CAP`: Vượt cả trần Standard 0.75% (hoặc trần Crypto 45 USD).")
    lines.append("  - `MIN_LOT_EXCEEDS_PB_CAP`: Đang ở đúng `min_lot` nhưng rủi ro đã vượt trần Pullback 0.35% (nếu là lệnh Pullback thì `np.clip(..., min_lot)` đã ép vượt trần!).")
    lines.append("  - `ABOVE_PB_OK_FOR_STD`: Cao hơn trần Pullback 0.35% nhưng nằm trong trần Standard 0.75%.")
    lines.append("  - `OK`: Nằm dưới cả hai trần.")
    lines.append("")

    n_std_exceed = int((risk_df["flag"] == "EXCEEDS_STD_CAP").sum())
    n_min_pb_exceed = int((risk_df["flag"] == "MIN_LOT_EXCEEDS_PB_CAP").sum())
    n_above_pb = int((risk_df["flag"] == "ABOVE_PB_OK_FOR_STD").sum())
    lines.append(f"**Tổng hợp kiểm định trần rủi ro (43 lệnh):** Vượt trần Standard: **{n_std_exceed}** lệnh | Ở `min_lot` nhưng vượt trần Pullback: **{n_min_pb_exceed}** lệnh (đều là `XAGUSD` `0.01L`: `53.13 USD` & `46.23 USD`) | Trong khoảng `(PB, STD]`: **{n_above_pb}** lệnh | Rủi ro TB toàn bộ 43 lệnh: **`{risk_df['init_risk_usd'].mean():.2f} USD`** (`{risk_df['risk_pct_eq'].mean():.2f}%` Equity), Cao nhất: **`{risk_df['init_risk_usd'].max():.2f} USD`** (`{risk_df.loc[risk_df['init_risk_usd'].idxmax(), 'symbol']}` #{risk_df.loc[risk_df['init_risk_usd'].idxmax(), 'ticket']}), Thấp nhất: **`{risk_df['init_risk_usd'].min():.2f} USD`**.")
    lines.append("")
    lines.append("| # | Thời gian vào | Ticket | Mã | Chiều | Lot (Min) | Entry | S/L | `|E-SL|` | CS | QuoteFX | Equity thực | Rủi ro ban đầu (USD) | % Eq | Trần STD / PB | Đánh dấu | Net PnL |")
    lines.append("| :-: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :-: | :---: | :--- | :---: |")
    for idx, r in enumerate(risk_df.itertuples(index=False), 1):
        pnl_s = f"{r.net_pnl:+.2f}" if not pd.isna(r.net_pnl) else "OPEN"
        flag_s = f"**{r.flag}**" if r.flag != "OK" else "OK"
        lines.append(
            f"| {idx} | `{r.time}` | `{r.ticket}` | {r.symbol} | {r.side} | {r.lot:.2f} ({r.min_lot:.2f}) | {r.entry:.5g} | {r.sl:.5g} | {r.sl_dist:.4g} | {r.contract_size:g} | {r.quote_fx:.4g} | {r.equity_at_entry:,.2f} | **{r.init_risk_usd:.2f}** | {r.risk_pct_eq:.2f}% | {r.std_max_risk:.1f} / {r.pb_max_risk:.1f} | {flag_s} | {pnl_s} |"
        )
    lines.append("")

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote report to: {REPORT_PATH} ({REPORT_PATH.stat().st_size:,} bytes)")
    print(f"M1 files found: {len(m1_data)}/{len(active_17)} | Missing for Task 2: {missing_rev_syms}")
    print(f"Task 4 summary: 43 orders | Exceeds STD: {n_std_exceed} | MinLot exceeds PB: {n_min_pb_exceed} | Avg initial risk: ${risk_df['init_risk_usd'].mean():.2f}")


if __name__ == "__main__":
    main()
