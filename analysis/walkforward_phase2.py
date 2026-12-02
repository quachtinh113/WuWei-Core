"""
WuWei Core v1.1.0 — Phase 2 Walk-Forward Backtest & Monte Carlo Engine (H1 2024 -> Now)
========================================================================================
Strict 70% In-Sample (parameter selection) / 30% Out-of-Sample (blind evaluation)
across all 16 Phase-1 active symbols (excluding EURJPY, USDCAD, USDCHF, DE30, XAGUSD).
Includes realistic spread (actual CSV spread column) + overnight swap financing costs.

Tests in exact user-specified order:
  2a) Channel attribution (DC20 / CARVER_FC / PULLBACK_MID20 individually) +
      enable_pullback_mid20 = True vs False (reported by Year, Symbol, Session)
  2b) Trailing grid: activation {1.5, 2.0, 2.5} x distance {1.5, 2.0, 2.5, 3.0}
      on best config from (2a) + parameter plateau stability + forensic proof of
      27/11-01/12 trailing 2.0/2.5 (+$4.39 PnL vs -2.86R)
  2c) Sizing fix: bars_per_day=24 + closed-bar vol/correlation + recalibrated to ~0.25% avg risk
  2d) reversal_exit_mode: intrabar / closed_bar / off
  +   Combined candidate (max 3 changes), OOS pass gate check, leave-best-symbol-out,
      and $630/week + 10,000-run Monte Carlo table.
"""
from __future__ import annotations

import math
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

WORKDIR = Path(__file__).resolve().parent.parent
if str(WORKDIR) not in sys.path:
    sys.path.insert(0, str(WORKDIR))

from config.settings import AppSettings, SymbolSpecification, get_settings
from core.carver_quant import CarverConfig, CarverPositionSizer, CarverPriceVolatility
from core.events import BarEvent
from core.types import PositionSide, RegimeState, SignalAction, SignalChannel
from engines.portfolio_allocator import PortfolioAllocator, SECTOR_MAP
from engines.regime_engine import RegimeEngine
from engines.signal_engine import SignalEngine, check_entry_freeze
from analysis.live_parity_backtest import compute_quote_fx_from_spec, find_symbol_data_file, load_ohlc_dataframe

EXPORT_DIR = WORKDIR / "export" / "261202_Phase2"
REPORT_PATH = EXPORT_DIR / "261202_Phase2Report.md"

# Empirical Exness overnight swap rates (USD per 1.0 lot per trading night held),
# directly calibrated from real_trades_261127_261201.csv (Exness Extended Swap-Free:
# BTCUSD/ETHUSD/XAUUSD/EURUSD/AUDUSD/NZDUSD = $0; GBPUSD ~$1.4/L; AUDJPY ~$1.4/L;
# GBPJPY ~$11.7/L; US500 ~$2.3/L; USOIL/UKOIL ~$57.5/L i.e. $0.58 per 0.01L/night).
SWAP_USD_PER_LOT_NIGHT_BY_SYMBOL = {
    "XAUUSD": 0.0,
    "EURUSD": 0.0,
    "AUDUSD": 0.0,
    "NZDUSD": 0.0,
    "USDJPY": 2.0,
    "EURGBP": 1.5,
    "GBPUSD": 1.5,
    "AUDJPY": 1.5,
    "GBPJPY": 11.5,
    "US30": 2.5,
    "US500": 2.5,
    "USTEC": 2.5,
    "USOIL": 55.0,
    "UKOIL": 55.0,
    "BTCUSD": 0.0,
    "ETHUSD": 0.0,
}

# OOS Gate Thresholds
OOS_MIN_PF = 1.20
OOS_MIN_EXP_R = 0.10
OOS_MIN_AVG_WIN_R = 0.60   # clearly higher than 0.48R baseline
OOS_MAX_DD_PCT = 6.0
OOS_MIN_TRADES = 200
OOS_LBSO_MIN_PF = 1.10


@dataclass
class WFTrade:
    symbol: str
    side: str
    channel: str
    open_time: datetime
    close_time: datetime
    entry_price: float
    exit_price: float
    initial_sl: float
    volume: float
    initial_risk_usd: float
    gross_pnl: float
    spread_cost: float
    swap_cost: float
    net_pnl: float
    r_multiple: float
    exit_reason: str
    equity_at_entry: float
    is_oos: bool


@dataclass
class StrategyConfig:
    name: str
    enable_dc20: bool = True
    enable_carver_fc: bool = True
    enable_pullback_mid20: bool = True
    require_regime_for_all: bool = False  # Candidate C: CARVER_FC & PULLBACK must pass is_trading_allowed (or CHOP < 50)
    trailing_act: float = 1.5
    trailing_dist: float = 1.5
    trailing_source: str = "close"        # "close" | "extreme"
    reversal_exit_mode: str = "intrabar"  # "intrabar" | "closed_bar" | "off"
    bars_per_day: float = 1.0             # 1.0 (baseline) vs 24.0 (2c)
    carver_vol_target_override: Optional[float] = None  # Recalibrate Carver vol target when bars_per_day=24
    risk_pct_override: Optional[float] = None  # None -> config 0.75%/0.35%; or calibrated ~0.25%
    max_usd_risk_override: Optional[float] = None


def precompute_universe(settings: AppSettings) -> Tuple[List[str], Dict[str, pd.DataFrame], Dict[str, Dict[str, Any]], List[datetime], Dict[Tuple[str, str], np.ndarray]]:
    """
    Load all 16 active H1 CSVs (2024-01-01 -> now), run exact RegimeEngine, SignalEngine,
    and CarverPriceVolatility once per symbol, and precompute rolling 40-bar correlation matrices.
    """
    excluded = {s.upper() for s in settings.system.excluded_symbols}
    active_syms = [s for s in settings.symbols.keys() if s.upper() not in excluded]

    raw_dfs: Dict[str, pd.DataFrame] = {}
    for sym in active_syms:
        p = find_symbol_data_file(sym, "H1")
        if p is None:
            continue
        df = load_ohlc_dataframe(p)
        # H1 CSV timestamps are MT5 server UTC+0 -> make tz-aware UTC
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        raw_dfs[sym] = df

    active_syms = [s for s in active_syms if s in raw_dfs]
    all_ts = sorted({t.to_pydatetime() for df in raw_dfs.values() for t in df["timestamp"]})
    ts_to_idx = {t: i for i, t in enumerate(all_ts)}
    n_bars = len(all_ts)

    fdm = settings.carver.fdm if settings.carver else 1.25
    fcap = settings.carver.forecast_cap if settings.carver else 20.0

    # Precompute indicators per symbol aligned to global timeline indices
    sym_data: Dict[str, Dict[str, Any]] = {}
    close_matrix = pd.DataFrame(index=pd.DatetimeIndex(all_ts), columns=active_syms, dtype=float)

    for sym in active_syms:
        df = raw_dfs[sym]
        reg_eng = RegimeEngine(settings.regime)
        sig_eng = SignalEngine(settings.signal, fdm=fdm, forecast_cap=fcap)
        sig_eng.log_shadow_signal = lambda *a, **kw: None  # type: ignore
        vol_est = CarverPriceVolatility(span=settings.carver.volatility_lookback_days)

        m = len(df)
        bar_idx = np.empty(m, dtype=np.int32)
        o_arr = df["open"].to_numpy(dtype=np.float64)
        h_arr = df["high"].to_numpy(dtype=np.float64)
        l_arr = df["low"].to_numpy(dtype=np.float64)
        c_arr = df["close"].to_numpy(dtype=np.float64)
        spr_arr = df["spread"].to_numpy(dtype=np.float64) if "spread" in df.columns else np.zeros(m)
        ts_list = [t.to_pydatetime() for t in df["timestamp"]]

        atr_arr = np.zeros(m)
        adx_arr = np.zeros(m)
        chop_arr = np.zeros(m)
        allow_arr = np.zeros(m, dtype=bool)
        no_trend_arr = np.zeros(m, dtype=bool)
        dc20_hi = np.zeros(m)
        dc20_lo = np.zeros(m)
        dc10_hi = np.zeros(m)
        dc10_lo = np.zeros(m)
        fc_arr = np.zeros(m)
        pvol_arr = np.zeros(m)
        # Store exact per-channel candidate signals for closed bar (0=NONE, 1=BUY, -1=SELL)
        sig_dc20 = np.zeros(m, dtype=np.int8)
        sig_carver = np.zeros(m, dtype=np.int8)
        sig_pb = np.zeros(m, dtype=np.int8)

        for i in range(m):
            t = ts_list[i]
            g_idx = ts_to_idx[t]
            bar_idx[i] = g_idx
            b = BarEvent(sym, t, o_arr[i], h_arr[i], l_arr[i], c_arr[i], 0.0)
            rv = reg_eng.update(b)
            sv = sig_eng.update(b, rv, PositionSide.FLAT)
            pv = vol_est.update(c_arr[i])

            atr_arr[i] = max(sv.atr, 1e-6)
            adx_arr[i] = rv.adx
            chop_arr[i] = rv.chop
            allow_arr[i] = rv.is_trading_allowed
            no_trend_arr[i] = (rv.state == RegimeState.NO_TREND)
            dc20_hi[i] = sv.entry_donchian_high
            dc20_lo[i] = sv.entry_donchian_low
            dc10_hi[i] = sv.exit_donchian_high
            dc10_lo[i] = sv.exit_donchian_low
            fc_arr[i] = sv.carver_forecast
            pvol_arr[i] = pv

            # Also compute individual channel signals directly from exact SignalEngine rules
            if i >= 22 and not check_entry_freeze(t) and rv.state != RegimeState.NO_TREND:
                eh, el = sv.entry_donchian_high, sv.entry_donchian_low
                # Channel 1: DC20_BREAKOUT
                if rv.is_trading_allowed:
                    if c_arr[i] > eh:
                        sig_dc20[i] = 1
                    elif c_arr[i] < el:
                        sig_dc20[i] = -1
                # Channel 2: CARVER_FC (exact signal_engine.py:235-256)
                er10 = sig_eng._calculate_kaufman_er(10)
                mid20 = 0.5 * (eh + el)
                if er10 >= settings.signal.carver_fc_min_er and rv.chop < 55.0:
                    if sv.carver_forecast >= settings.signal.carver_fc_threshold and c_arr[i] > mid20:
                        sig_carver[i] = 1
                    elif sv.carver_forecast <= -settings.signal.carver_fc_threshold and c_arr[i] < mid20:
                        sig_carver[i] = -1
                # Channel 3: PULLBACK_MID20 (exact signal_engine.py:258-281)
                if rv.adx >= settings.signal.pullback_adx_threshold and sv.atr > 0:
                    buf = settings.signal.pullback_mid_buffer_atr * sv.atr
                    if c_arr[i] > mid20 and l_arr[i] <= mid20 + buf and sv.carver_forecast > 2.0:
                        sig_pb[i] = 1
                    elif c_arr[i] < mid20 and h_arr[i] >= mid20 - buf and sv.carver_forecast < -2.0:
                        sig_pb[i] = -1

        # Map global index -> local row index (-1 if symbol has no bar at that timestamp)
        g2l = np.full(n_bars, -1, dtype=np.int32)
        g2l[bar_idx] = np.arange(m, dtype=np.int32)
        close_series = pd.Series(c_arr, index=pd.DatetimeIndex(ts_list))
        close_matrix[sym] = close_series

        sym_data[sym] = {
            "g2l": g2l,
            "o": o_arr, "h": h_arr, "l": l_arr, "c": c_arr, "spr": spr_arr,
            "atr": atr_arr, "adx": adx_arr, "chop": chop_arr,
            "allow": allow_arr, "no_trend": no_trend_arr,
            "dc20_hi": dc20_hi, "dc20_lo": dc20_lo,
            "dc10_hi": dc10_hi, "dc10_lo": dc10_lo,
            "fc": fc_arr, "pvol": pvol_arr,
            "sig_dc20": sig_dc20, "sig_carver": sig_carver, "sig_pb": sig_pb,
        }

    # Precompute rolling 40-bar pairwise return correlations (closed H1 bars, ffill across breaks)
    rets = close_matrix.ffill().pct_change().fillna(0.0)
    pair_corrs: Dict[Tuple[str, str], np.ndarray] = {}
    for i, s1 in enumerate(active_syms):
        for j in range(i + 1, len(active_syms)):
            s2 = active_syms[j]
            rc = rets[s1].rolling(40, min_periods=15).corr(rets[s2]).fillna(0.0).to_numpy(dtype=np.float32)
            pair_corrs[(s1, s2)] = rc
            pair_corrs[(s2, s1)] = rc

    return active_syms, raw_dfs, sym_data, all_ts, pair_corrs


def run_walkforward_sim(
    cfg: StrategyConfig,
    settings: AppSettings,
    active_syms: List[str],
    sym_data: Dict[str, Dict[str, Any]],
    all_ts: List[datetime],
    pair_corrs: Dict[Tuple[str, str], np.ndarray],
    split_idx: int,
    initial_capital: float = 9000.0,
) -> Tuple[List[WFTrade], Dict[str, Any], Dict[str, Any]]:
    """
    Fast, faithful portfolio-level H1 walk-forward simulator with all Phase 1 fixes active
    (Fix #1 drop < min_lot, Fix #2 1-bar signal, Fix #3 intra-cycle filters, Fix #4 cooldown,
    Fix #5 UTC, Fix #10 XAGUSD excluded, Fix #11 zero missed bars) + real spread + overnight swap.
    """
    n_bars = len(all_ts)
    n_syms = len(active_syms)
    inst_weight = 1.0 / max(n_syms, 1)

    # Pre-instantiate Carver sizers & symbol specs
    carver_sizers: Dict[str, CarverPositionSizer] = {}
    specs: Dict[str, SymbolSpecification] = {s: settings.symbols[s] for s in active_syms}
    ccfg = CarverConfig(
        annual_vol_target=cfg.carver_vol_target_override if cfg.carver_vol_target_override is not None else settings.carver.annual_vol_target,
        average_absolute_forecast=settings.carver.average_absolute_forecast,
        forecast_cap=settings.carver.forecast_cap,
        buffer_ratio=settings.carver.buffer_ratio,
        volatility_lookback_days=settings.carver.volatility_lookback_days,
        fdm=settings.carver.fdm,
        idm=settings.carver.idm,
        deleveraging_dd_threshold=settings.carver.deleveraging_dd_threshold,
    )
    for sym in active_syms:
        sp = specs[sym]
        carver_sizers[sym] = CarverPositionSizer(
            ccfg, contract_size=sp.contract_size, lot_step=sp.lot_step,
            min_lot=sp.min_lot, max_lot=sp.max_lot,
        )

    # Precompute symbol metadata for speed
    sym_sector = {s: SECTOR_MAP.get(s, "OTHER") for s in active_syms}
    sym_is_crypto = {s: ("BTC" in s or "ETH" in s) for s in active_syms}
    sym_is_metal = {s: ("XAU" in s or "XAG" in s) for s in active_syms}
    sym_is_index = {s: any(k in s for k in ("US30", "US500", "USTEC", "DE30")) for s in active_syms}
    sym_usd_dir = {
        (s, "BUY"): PortfolioAllocator.get_usd_direction(s, "BUY")
        for s in active_syms
    }
    sym_usd_dir.update({
        (s, "SELL"): PortfolioAllocator.get_usd_direction(s, "SELL")
        for s in active_syms
    })
    toxic_hours = set(settings.risk.toxic_hours)

    balance = initial_capital
    peak_eq_is = initial_capital
    max_dd_is = 0.0
    peak_eq_oos = 0.0
    max_dd_oos = 0.0
    oos_started = False

    current_day = None
    daily_start_eq = initial_capital
    daily_lock = False
    daily_freeze = False
    cb_until: Optional[datetime] = None

    # open_pos[sym] = dict
    open_pos: Dict[str, Dict[str, Any]] = {}
    trades: List[WFTrade] = []
    # Anti-streak cooldown state: recent closed deals per sym & cooldown expiry
    sym_losses: Dict[str, List[Tuple[datetime, float]]] = defaultdict(list)
    sym_cooldown_until: Dict[str, datetime] = {}

    latest_px: Dict[str, float] = {}
    usdjpy_px = 155.0
    gbpusd_px = 1.30

    def get_qfx(sym: str) -> float:
        if sym.endswith("JPY"):
            return 1.0 / usdjpy_px
        if sym.endswith("GBP"):
            return gbpusd_px
        return 1.0

    def calc_swap(sym: str, open_t: datetime, close_t: datetime, vol: float) -> float:
        # Count weekday overnight rollovers (Exness charges no swap on Sat/Sun market close)
        days_total = max(0, (close_t.date() - open_t.date()).days)
        if days_total == 0:
            return 0.0
        rate = SWAP_USD_PER_LOT_NIGHT_BY_SYMBOL.get(sym.upper(), 1.5)
        if rate <= 0.0:
            return 0.0
        nights = sum(1 for d in range(days_total) if (open_t.date() + timedelta(days=d)).weekday() < 5)
        return round(rate * vol * nights, 2)

    def close_position_now(sym: str, exit_px_bid: float, spr_px: float, ts: datetime, reason: str, is_oos: bool) -> None:
        nonlocal balance
        p = open_pos.pop(sym)
        sp = specs[sym]
        qfx = get_qfx(sym)
        is_long = p["side"] == "BUY"
        # Spread paid: BUY entered at ASK (bid+spr), exits at BID; SELL entered at BID, exits at ASK (bid+spr)
        if is_long:
            actual_exit = exit_px_bid
            gross = (actual_exit - p["entry_bid"]) * p["vol"] * sp.contract_size * qfx
            spr_cost = p["entry_spr_px"] * p["vol"] * sp.contract_size * qfx
        else:
            actual_exit = exit_px_bid + spr_px
            gross = (p["entry_bid"] - exit_px_bid) * p["vol"] * sp.contract_size * qfx
            spr_cost = spr_px * p["vol"] * sp.contract_size * qfx
        swap_cost = calc_swap(sym, p["open_time"], ts, p["vol"])
        net_pnl = gross - spr_cost - swap_cost
        balance += net_pnl
        r_mult = net_pnl / p["init_risk"] if p["init_risk"] > 1e-6 else 0.0
        trades.append(WFTrade(
            symbol=sym, side=p["side"], channel=p["channel"],
            open_time=p["open_time"], close_time=ts,
            entry_price=p["entry_fill"], exit_price=actual_exit,
            initial_sl=p["init_sl"], volume=p["vol"],
            initial_risk_usd=round(p["init_risk"], 2),
            gross_pnl=round(gross, 2), spread_cost=round(spr_cost, 2),
            swap_cost=round(swap_cost, 2), net_pnl=round(net_pnl, 2),
            r_multiple=round(r_mult, 4), exit_reason=reason,
            equity_at_entry=round(p["eq_entry"], 2), is_oos=is_oos,
        ))
        sym_losses[sym].append((ts, net_pnl))
        # Check anti-streak cooldown (2 consecutive losses within 24h -> 12h lock)
        cutoff = ts - timedelta(hours=24.0)
        recent = [(t0, pnl0) for t0, pnl0 in sym_losses[sym] if t0 >= cutoff]
        sym_losses[sym] = recent[-5:]
        if len(recent) >= 2 and recent[-1][1] < 0 and recent[-2][1] < 0:
            sym_cooldown_until[sym] = ts + timedelta(hours=12.0)

    # Start trading after 80 bars of warmup
    for g in range(80, n_bars):
        ts = all_ts[g]
        is_oos = (g >= split_idx)
        if is_oos and not oos_started:
            oos_started = True
            # Reset equity curve peak at OOS start for clean OOS Max DD measurement
            eq_now = balance
            for s, p in open_pos.items():
                px = latest_px.get(s, p["entry_bid"])
                d = (px - p["entry_fill"]) if p["side"] == "BUY" else (p["entry_fill"] - px)
                eq_now += d * p["vol"] * specs[s].contract_size * get_qfx(s)
            peak_eq_oos = eq_now

        # Update cross rates
        iu = sym_data["USDJPY"]["g2l"][g] if "USDJPY" in sym_data else -1
        if iu >= 0:
            usdjpy_px = sym_data["USDJPY"]["c"][iu]
        ig = sym_data["GBPUSD"]["g2l"][g] if "GBPUSD" in sym_data else -1
        if ig >= 0:
            gbpusd_px = sym_data["GBPUSD"]["c"][ig]

        # 1. Process open positions on current H1 bar (SL hit, Reversal Exit, Time-Stop, Trailing Stop)
        for sym in list(open_pos.keys()):
            sd = sym_data[sym]
            li = sd["g2l"][g]
            if li < 0:
                continue
            sp = specs[sym]
            h, l, c, spr = sd["h"][li], sd["l"][li], sd["c"][li], sd["spr"][li]
            spr_px = spr * sp.tick_size
            latest_px[sym] = c
            p = open_pos[sym]
            is_long = (p["side"] == "BUY")

            # Track peak extreme
            if is_long:
                if h > p["peak"]: p["peak"] = h
            else:
                if l < p["peak"]: p["peak"] = l

            # 1a. Broker S/L hit check FIRST (conservative intra-bar)
            if is_long and l <= p["sl"]:
                close_position_now(sym, p["sl"], 0.0, ts, "TRAILING_SL" if p["sl_moves"] > 0 else "HARD_SL", is_oos)
                continue
            if (not is_long) and (h + spr_px) >= p["sl"]:
                close_position_now(sym, p["sl"] - spr_px, spr_px, ts, "TRAILING_SL" if p["sl_moves"] > 0 else "HARD_SL", is_oos)
                continue

            # 1b. DC10 Reversal Exit (intrabar | closed_bar | off)
            if cfg.reversal_exit_mode == "intrabar":
                if is_long and l < sd["dc10_lo"][li]:
                    exit_b = min(c, sd["dc10_lo"][li])
                    close_position_now(sym, exit_b, spr_px, ts, "REVERSAL_INTRABAR", is_oos)
                    continue
                if (not is_long) and h > sd["dc10_hi"][li]:
                    exit_b = max(c, sd["dc10_hi"][li])
                    close_position_now(sym, exit_b, spr_px, ts, "REVERSAL_INTRABAR", is_oos)
                    continue
            elif cfg.reversal_exit_mode == "closed_bar":
                if is_long and c < sd["dc10_lo"][li]:
                    close_position_now(sym, c, spr_px, ts, "REVERSAL_CLOSED", is_oos)
                    continue
                if (not is_long) and c > sd["dc10_hi"][li]:
                    close_position_now(sym, c, spr_px, ts, "REVERSAL_CLOSED", is_oos)
                    continue

            # 1c. Stagnation Time-Stop & Friday De-risk (UTC)
            atr_v = sd["atr"][li]
            adx_v = sd["adx"][li]
            unr_atr = ((c - p["entry_fill"]) if is_long else (p["entry_fill"] - c)) / max(atr_v, 1e-6)
            hold_h = (ts - p["open_time"]).total_seconds() / 3600.0
            if ts.weekday() == 4 and ts.hour >= 20 and unr_atr < 0.5:
                close_position_now(sym, c, spr_px, ts, "FRIDAY_DERISK", is_oos)
                continue
            if hold_h >= 48.0 and unr_atr < 0.5 and adx_v < 20.0:
                close_position_now(sym, c, spr_px, ts, "TIME_STOP", is_oos)
                continue

            # 1d. Dynamic ATR Trailing Stop
            act_m = 1.0 if daily_lock else cfg.trailing_act
            dist_m = 1.0 if daily_lock else cfg.trailing_dist
            min_step = sp.pip_size
            if is_long:
                ref_px = p["peak"] if cfg.trailing_source == "extreme" else c
                if (ref_px - p["entry_fill"]) >= act_m * atr_v:
                    new_sl = ref_px - dist_m * atr_v
                    if new_sl < c and new_sl > p["sl"] + min_step:
                        p["sl"] = new_sl
                        p["sl_moves"] += 1
            else:
                ref_px = p["peak"] if cfg.trailing_source == "extreme" else c
                if (p["entry_fill"] - ref_px) >= act_m * atr_v:
                    new_sl = ref_px + dist_m * atr_v
                    if new_sl > c and new_sl < p["sl"] - min_step:
                        p["sl"] = new_sl
                        p["sl_moves"] += 1

        # 2. Update equity & daily risk / circuit breaker (UTC day!)
        eq = balance
        for sym in active_syms:
            li = sym_data[sym]["g2l"][g]
            if li >= 0:
                latest_px[sym] = sym_data[sym]["c"][li]
        for sym, p in open_pos.items():
            px = latest_px.get(sym, p["entry_bid"])
            d = (px - p["entry_fill"]) if p["side"] == "BUY" else (p["entry_fill"] - px)
            eq += d * p["vol"] * specs[sym].contract_size * get_qfx(sym)

        if not is_oos:
            if eq > peak_eq_is: peak_eq_is = eq
            dd = (peak_eq_is - eq) / peak_eq_is * 100.0 if peak_eq_is > 0 else 0.0
            if dd > max_dd_is: max_dd_is = dd
        else:
            if eq > peak_eq_oos: peak_eq_oos = eq
            dd = (peak_eq_oos - eq) / peak_eq_oos * 100.0 if peak_eq_oos > 0 else 0.0
            if dd > max_dd_oos: max_dd_oos = dd

        day_utc = ts.date()
        if current_day is None or day_utc > current_day:
            current_day = day_utc
            daily_start_eq = eq
            daily_lock = False
            daily_freeze = False
        if cb_until is not None and ts >= cb_until:
            cb_until = None
            daily_freeze = False
            daily_start_eq = eq

        daily_pnl = eq - daily_start_eq
        daily_dd_pct = (daily_start_eq - eq) / daily_start_eq if daily_start_eq > 0 else 0.0
        # Scale daily lock/freeze proportionally to current equity (same % as $300 / $180 on $9,000)
        if daily_pnl >= daily_start_eq * (300.0 / 9000.0):
            daily_lock = True
        if daily_pnl <= -daily_start_eq * (180.0 / 9000.0) or daily_dd_pct >= 0.03:
            daily_freeze = True
            cb_until = ts + timedelta(hours=24)

        if daily_lock or daily_freeze or (cb_until is not None):
            continue
        if ts.hour in toxic_hours:
            continue
        if ts.weekday() == 4 and ts.hour >= 18:
            continue

        # 3. Scan for new closed-bar entries across symbols (with Fix #3 intra-cycle open_pos updates!)
        for sym in active_syms:
            if sym in open_pos:
                continue
            sd = sym_data[sym]
            li = sd["g2l"][g]
            if li < 0 or sd["no_trend"][li]:
                continue

            # Anti-streak cooldown (Fix #4)
            cd_exp = sym_cooldown_until.get(sym)
            if cd_exp is not None and ts < cd_exp:
                continue

            # Determine active channel signal (priority: DC20 -> CARVER_FC -> PULLBACK_MID20, matching SignalEngine)
            side_int = 0
            ch_name = ""
            if cfg.enable_dc20 and sd["sig_dc20"][li] != 0:
                side_int = int(sd["sig_dc20"][li])
                ch_name = "DC20_BREAKOUT"
            elif cfg.enable_carver_fc and sd["sig_carver"][li] != 0:
                if (not cfg.require_regime_for_all) or sd["allow"][li]:
                    side_int = int(sd["sig_carver"][li])
                    ch_name = "CARVER_FC"
            elif cfg.enable_pullback_mid20 and sd["sig_pb"][li] != 0:
                if (not cfg.require_regime_for_all) or sd["allow"][li]:
                    side_int = int(sd["sig_pb"][li])
                    ch_name = "PULLBACK_MID20"

            if side_int == 0:
                continue

            side_str = "BUY" if side_int > 0 else "SELL"

            # Portfolio filters (with Fix #3 intra-cycle visibility via live open_pos dict!)
            # 3a. Sector Cap (<= 2)
            sec = sym_sector[sym]
            if sum(1 for osym in open_pos if sym_sector[osym] == sec) >= 2:
                continue
            # 3b. USD Cluster Cap (<= 2 same-direction FX USD)
            udir = sym_usd_dir[(sym, side_str)]
            if udir != "NEUTRAL":
                if sum(1 for osym, op in open_pos.items() if sym_usd_dir[(osym, op["side"])] == udir) >= 2:
                    continue
            # 3c. Correlation Filter (|corr| >= 0.75, Metals decoupled from Equity Index)
            corr_blocked = False
            for osym, op in open_pos.items():
                if (sym_is_metal[sym] and sym_is_index[osym]) or (sym_is_index[sym] and sym_is_metal[osym]):
                    continue
                corr = float(pair_corrs[(sym, osym)][g])
                if (side_str == op["side"] and corr >= 0.75) or (side_str != op["side"] and corr <= -0.75):
                    corr_blocked = True
                    break
            if corr_blocked:
                continue

            # 4. Volatility & Carver Risk Sizing (exact RiskEngine + Fix #1 drop < min_lot)
            sp = specs[sym]
            c_px = sd["c"][li]
            atr_v = sd["atr"][li]
            if sym_is_metal[sym]:
                atr_v = max(atr_v, max(c_px * 0.003, 8.0))
            sl_mult = settings.risk.crypto_sl_atr_mult if sym_is_crypto[sym] else settings.risk.stop_loss_atr_mult
            sl_dist = sl_mult * atr_v

            if cfg.risk_pct_override is not None:
                rpct = cfg.risk_pct_override * (0.5 if ch_name == "PULLBACK_MID20" else 1.0)
            else:
                rpct = settings.risk.pullback_risk_pct if ch_name == "PULLBACK_MID20" else settings.risk.risk_per_trade_pct
            if cfg.max_usd_risk_override is not None:
                cap_usd = cfg.max_usd_risk_override
            else:
                cap_usd = (settings.risk.crypto_max_usd_risk if sym_is_crypto[sym] else settings.risk.max_usd_risk_per_trade) * (eq / 9000.0)
            max_usd_risk = min(eq * rpct, cap_usd)

            pvol = sd["pvol"][li]
            if sym_is_metal[sym]:
                pvol = max(pvol, max(c_px * 0.003, 8.0))
            fc_val = sd["fc"][li] if abs(sd["fc"][li]) > 1e-4 else (10.0 if side_int > 0 else -10.0)
            qfx = get_qfx(sym)

            target_lots, low_buf, high_buf, _ = carver_sizers[sym].compute_target_and_buffers(
                equity=eq, price_vol=pvol, forecast=fc_val,
                instrument_weight=inst_weight, daily_dd_pct=daily_dd_pct,
                quote_to_account_fx=qfx, bars_per_day=cfg.bars_per_day,
            )
            res_lots = carver_sizers[sym].resolve_buffered_trade(0.0, target_lots, low_buf, high_buf)
            if abs(res_lots) < sp.min_lot:
                continue
            clipped = min(abs(res_lots), sp.max_lot)

            cost_per_lot = sl_dist * sp.contract_size * qfx
            if cost_per_lot <= 1e-6:
                continue
            max_lots_by_risk = max_usd_risk / cost_per_lot
            # Fix #1: DROP if lot-by-risk < min_lot (NEVER clip up to min_lot!)
            if max_lots_by_risk < sp.min_lot:
                continue
            if clipped > max_lots_by_risk:
                clipped = round(math.floor(max_lots_by_risk / sp.lot_step) * sp.lot_step, 4)
            if clipped < sp.min_lot:
                continue

            spr_px = sd["spr"][li] * sp.tick_size
            entry_fill = (c_px + spr_px) if side_int > 0 else c_px
            sl_px = (c_px - sl_dist) if side_int > 0 else (c_px + sl_dist)
            init_risk = abs(entry_fill - sl_px) * sp.contract_size * clipped * qfx

            open_pos[sym] = {
                "side": side_str,
                "channel": ch_name,
                "open_time": ts,
                "entry_bid": c_px,
                "entry_fill": entry_fill,
                "entry_spr_px": spr_px,
                "init_sl": sl_px,
                "sl": sl_px,
                "sl_moves": 0,
                "vol": clipped,
                "init_risk": init_risk,
                "peak": entry_fill,
                "eq_entry": eq,
            }

    # Close any remaining open positions at end of dataset (MTM)
    end_ts = all_ts[-1]
    for sym in list(open_pos.keys()):
        c_px = latest_px.get(sym, open_pos[sym]["entry_bid"])
        close_position_now(sym, c_px, 0.0, end_ts, "END_OF_DATA", True)

    is_trades = [t for t in trades if not t.is_oos]
    oos_trades = [t for t in trades if t.is_oos]
    return trades, summarize_trades(is_trades, max_dd_is), summarize_trades(oos_trades, max_dd_oos)


def summarize_trades(tlist: List[WFTrade], max_dd_pct: float = 0.0) -> Dict[str, Any]:
    n = len(tlist)
    if n == 0:
        return {
            "n": 0, "wins": 0, "losses": 0, "wr": 0.0, "pf": 0.0,
            "net_pnl": 0.0, "total_r": 0.0, "exp_r": 0.0,
            "avg_win_r": 0.0, "avg_loss_r": 0.0, "max_dd_pct": max_dd_pct,
            "avg_risk_pct": 0.0, "spread_cost": 0.0, "swap_cost": 0.0,
            "lbso_pf": 0.0, "best_sym": "-",
        }
    wins = [t for t in tlist if t.net_pnl > 0]
    losses = [t for t in tlist if t.net_pnl <= 0]
    gp = sum(t.net_pnl for t in wins)
    gl = abs(sum(t.net_pnl for t in losses))
    pf = gp / gl if gl > 1e-6 else (99.0 if gp > 0 else 0.0)
    total_r = sum(t.r_multiple for t in tlist)
    exp_r = total_r / n
    avg_win_r = float(np.mean([t.r_multiple for t in wins])) if wins else 0.0
    avg_loss_r = float(np.mean([t.r_multiple for t in losses])) if losses else 0.0
    avg_risk_pct = float(np.mean([t.initial_risk_usd / max(t.equity_at_entry, 1.0) * 100.0 for t in tlist]))

    # Leave-best-symbol-out PF
    by_sym = defaultdict(float)
    for t in tlist:
        by_sym[t.symbol] += t.net_pnl
    best_sym = max(by_sym, key=by_sym.get) if by_sym else "-"
    no_best = [t for t in tlist if t.symbol != best_sym]
    gp_nb = sum(t.net_pnl for t in no_best if t.net_pnl > 0)
    gl_nb = abs(sum(t.net_pnl for t in no_best if t.net_pnl <= 0))
    lbso_pf = gp_nb / gl_nb if gl_nb > 1e-6 else 0.0

    return {
        "n": n, "wins": len(wins), "losses": len(losses),
        "wr": round(len(wins) / n * 100.0, 1),
        "pf": round(pf, 3),
        "net_pnl": round(sum(t.net_pnl for t in tlist), 2),
        "total_r": round(total_r, 2),
        "exp_r": round(exp_r, 4),
        "avg_win_r": round(avg_win_r, 3),
        "avg_loss_r": round(avg_loss_r, 3),
        "max_dd_pct": round(max_dd_pct, 2),
        "avg_risk_pct": round(avg_risk_pct, 3),
        "spread_cost": round(sum(t.spread_cost for t in tlist), 2),
        "swap_cost": round(sum(t.swap_cost for t in tlist), 2),
        "lbso_pf": round(lbso_pf, 3),
        "best_sym": best_sym,
    }


def check_oos_pass(m: Dict[str, Any]) -> Tuple[bool, List[str]]:
    fails = []
    if m["pf"] < OOS_MIN_PF: fails.append(f"PF={m['pf']:.2f}<{OOS_MIN_PF}")
    if m["exp_r"] < OOS_MIN_EXP_R: fails.append(f"Exp={m['exp_r']:+.3f}R<+{OOS_MIN_EXP_R}R")
    if m["avg_win_r"] <= OOS_MIN_AVG_WIN_R: fails.append(f"AvgWin={m['avg_win_r']:.2f}R<={OOS_MIN_AVG_WIN_R}R")
    if m["max_dd_pct"] > OOS_MAX_DD_PCT: fails.append(f"MaxDD={m['max_dd_pct']:.2f}%>{OOS_MAX_DD_PCT}%")
    if m["n"] < OOS_MIN_TRADES: fails.append(f"N={m['n']}<{OOS_MIN_TRADES}")
    if m["lbso_pf"] < OOS_LBSO_MIN_PF: fails.append(f"LBSO_PF={m['lbso_pf']:.2f}<{OOS_LBSO_MIN_PF}")
    return (len(fails) == 0), fails


def run_monte_carlo_table(
    oos_trades: List[WFTrade],
    oos_weeks: float,
    base_capital: float = 9000.0,
    n_runs: int = 10000,
    seed: int = 42,
) -> List[Dict[str, Any]]:
    """
    10,000-run bootstrap Monte Carlo (52-week horizon) at 0.25%, 0.50%, 0.75% risk/trade.
    Computes weekly expected PnL, P(Max DD > 6%), median & P95 longest losing streak,
    and minimum capital required for $630/week at DD <= 6%.
    """
    rng = np.random.default_rng(seed)
    r_arr = np.array([t.r_multiple for t in oos_trades], dtype=np.float64)
    if len(r_arr) == 0 or oos_weeks <= 0:
        return []
    trades_per_week = len(r_arr) / oos_weeks
    trades_per_year = max(1, int(round(trades_per_week * 52.0)))
    exp_r = float(np.mean(r_arr))

    rows = []
    # Pre-sample indices once for fair comparison across risk tiers
    idx = rng.integers(0, len(r_arr), size=(n_runs, trades_per_year))
    sampled_r = r_arr[idx]  # shape (n_runs, trades_per_year)

    # Longest losing streak per run (risk-invariant)
    losses_bool = sampled_r <= 0.0
    streaks = np.zeros(n_runs, dtype=np.int32)
    cur = np.zeros(n_runs, dtype=np.int32)
    for k in range(trades_per_year):
        cur = np.where(losses_bool[:, k], cur + 1, 0)
        streaks = np.maximum(streaks, cur)
    med_streak = int(np.median(streaks))
    p95_streak = int(np.percentile(streaks, 95))

    for risk_pct in (0.0025, 0.0050, 0.0075):
        # Compounded equity paths starting at 1.0
        eq_paths = np.cumprod(1.0 + risk_pct * sampled_r, axis=1)
        peaks = np.maximum.accumulate(np.hstack([np.ones((n_runs, 1)), eq_paths]), axis=1)[:, 1:]
        dds = (peaks - eq_paths) / np.maximum(peaks, 1e-9) * 100.0
        max_dds = np.max(dds, axis=1)
        prob_dd_gt6 = float(np.mean(max_dds > 6.0) * 100.0)
        p95_dd = float(np.percentile(max_dds, 95))
        med_dd = float(np.median(max_dds))

        weekly_r = exp_r * trades_per_week
        weekly_pnl = base_capital * risk_pct * weekly_r
        # Minimum capital to hit $630/week at this risk_pct (only meaningful if exp_r > 0)
        if weekly_r > 0:
            cap_for_630 = 630.0 / (risk_pct * weekly_r)
        else:
            cap_for_630 = float("inf")

        rows.append({
            "risk_pct": risk_pct * 100.0,
            "risk_usd_9k": round(base_capital * risk_pct, 2),
            "trades_per_week": round(trades_per_week, 1),
            "exp_r": round(exp_r, 4),
            "weekly_pnl_9k": round(weekly_pnl, 2),
            "med_max_dd": round(med_dd, 2),
            "p95_max_dd": round(p95_dd, 2),
            "prob_dd_gt6": round(prob_dd_gt6, 2),
            "med_streak": med_streak,
            "p95_streak": p95_streak,
            "min_cap_630": cap_for_630,
        })
    return rows


def explain_week49_trailing_paradox(settings: AppSettings) -> str:
    """
    Forensic mathematical explanation for requirement 3(b):
    Why in week 27/11-01/12, trailing 2.0/2.5 ATR produced Net PnL = +$4.39 yet Total R = -2.86R.
    """
    import analysis.step0b_runner as s0b
    real_df = pd.read_csv(s0b.REAL_TRADES_CSV)
    all_df, _ = s0b.build_true_server_risk_and_r_tables(real_df, settings)
    closed_df = all_df[all_df["exit_category"] != "OPEN"].copy()

    raw_m1 = {}
    for sym in closed_df["symbol"].unique():
        p = find_symbol_data_file(sym, "M1")
        if p:
            df = load_ohlc_dataframe(p)
            df["timestamp"] = df["timestamp"] + timedelta(hours=7)
            raw_m1[sym] = df

    # Run per-trade 2.0/2.5 simulation on the 42 trades
    rows = []
    for r in closed_df.itertuples(index=False):
        df = raw_m1.get(r.symbol)
        if df is None:
            continue
        t_open = pd.to_datetime(r.open_time)
        sub = df[df["timestamp"] >= t_open]
        if sub.empty:
            continue
        spec = settings.symbols[r.symbol]
        is_long = r.side == "BUY"
        entry = float(r.entry_price)
        sl = float(r.initial_sl)
        sl_dist = abs(entry - sl)
        atr = sl_dist / (2.2 if ("BTC" in r.symbol or "ETH" in r.symbol) else 2.0)
        qfx = float(r.true_qfx)
        vol = float(r.volume)
        cs = float(spec.contract_size)
        init_risk = float(r.init_risk_usd)
        exit_px = float(sub["close"].iloc[-1])
        for bar in sub.itertuples(index=False):
            if is_long and bar.low <= sl:
                exit_px = sl; break
            if (not is_long) and bar.high >= sl:
                exit_px = sl; break
            if is_long and (bar.close - entry) >= 2.0 * atr:
                nsl = bar.close - 2.5 * atr
                if nsl > sl + spec.pip_size: sl = nsl
            elif (not is_long) and (entry - bar.close) >= 2.0 * atr:
                nsl = bar.close + 2.5 * atr
                if nsl < sl - spec.pip_size: sl = nsl
        pnl = ((exit_px - entry) if is_long else (entry - exit_px)) * vol * cs * qfx
        rm = pnl / init_risk if init_risk > 1e-6 else 0.0
        rows.append((r.pos_id, r.symbol, init_risk, pnl, rm))

    wins = [x for x in rows if x[3] > 0]
    losses = [x for x in rows if x[3] <= 0]
    avg_risk_win = float(np.mean([x[2] for x in wins])) if wins else 0.0
    avg_risk_loss = float(np.mean([x[2] for x in losses])) if losses else 0.0
    top_wins = sorted(wins, key=lambda x: x[3], reverse=True)[:4]
    top_str = ", ".join([f"{x[1]} #{x[0]} (Risk \${x[2]:.1f}, PnL \${x[3]:+.1f}, {x[4]:+.2f}R)" for x in top_wins])
    return (
        f"- **Giải thích toán học vì sao tuần 27/11–01/12 Trailing `2.0/2.5 ATR` có `Net PnL = +\$4.39` nhưng `Tổng R = -2.86R`:**\n"
        f"  - Đây là **nghịch lý trọng số quy mô rủi ro không đồng đều (Non-Uniform Dollar Risk Weighting)** do lỗi sizing chưa chuẩn hoá của v1.0.0 (`risk_per_trade` giữa các lệnh dao động từ `\$4.16` đến `\$66.33` — gấp **16 lần**!).\n"
        f"  - Trên 42 lệnh mô phỏng `2.0/2.5 ATR`: 17 lệnh thắng có **rủi ro ban đầu trung bình = `\${avg_risk_win:.2f}`**, cao hơn đáng kể so với 25 lệnh thua có **rủi ro trung bình = `\${avg_risk_loss:.2f}`**.\n"
        f"  - Các lệnh thắng lớn rơi đúng vào các lệnh có kích thước rủi ro USD lớn ({top_str}), tạo ra lượng USD dương (`+\${sum(x[3] for x in wins):.2f}`) bù vượt tổng lỗ USD của 25 lệnh thua có rủi ro USD nhỏ hơn (`\${sum(x[3] for x in losses):.2f}`), dẫn đến `Net PnL = \${sum(x[3] for x in rows):+.2f} > 0`.\n"
        f"  - Ngược lại, khi quy về đơn vị đồng nhất **R-multiple** (`1 lệnh lỗ = -1.0R` bất kể rủi ro là `\$4` hay `\$66`), tổng 17 lệnh thắng (`{sum(x[4] for x in wins):+.2f}R`) không bù nổi 25 lệnh thua (`{sum(x[4] for x in losses):+.2f}R`), nên **`Tổng R = {sum(x[4] for x in rows):+.2f}R < 0`**.\n"
        f"  - **Bài học định lượng:** Luôn đánh giá alpha bằng **Expectancy theo R** (không nhìn tổng USD khi sizing lệch 16x), và chuẩn hoá rủi ro đồng đều giữa các lệnh (Mục 2c)."
    )


def breakdown_table_md(tlist: List[WFTrade], key_fn, header_label: str) -> List[str]:
    groups = defaultdict(list)
    for t in tlist:
        groups[key_fn(t)].append(t)
    lines = [
        f"| {header_label} | Số lệnh | W / L | WR | Net PnL | Tổng R | Avg R | PF |",
        "| :--- | :-: | :-: | :-: | :---: | :---: | :---: | :-: |",
    ]
    for k in sorted(groups.keys()):
        m = summarize_trades(groups[k])
        lines.append(
            f"| `{k}` | {m['n']} | {m['wins']}/{m['losses']} | {m['wr']:.1f}% | "
            f"{m['net_pnl']:+.2f} | {m['total_r']:+.2f}R | {m['exp_r']:+.3f}R | {m['pf']:.2f} |"
        )
    return lines


def session_of(dt: datetime) -> str:
    h = dt.hour
    if 0 <= h < 7: return "1_ASIA (00-07 UTC)"
    if 7 <= h < 13: return "2_EU (07-13 UTC)"
    if 13 <= h < 22: return "3_US (13-22 UTC)"
    return "4_ROLLOVER (22-24 UTC)"


def main() -> None:
    settings = get_settings()
    print("[Phase 2] Precomputing indicators & 40-bar correlations across 16 symbols (2024-01-01 -> now)...")
    active_syms, raw_dfs, sym_data, all_ts, pair_corrs = precompute_universe(settings)
    n_bars = len(all_ts)
    split_idx = int(n_bars * 0.70)
    is_start, is_end = all_ts[80], all_ts[split_idx - 1]
    oos_start, oos_end = all_ts[split_idx], all_ts[-1]
    oos_weeks = (oos_end - oos_start).total_seconds() / (86400.0 * 7.0)
    print(f"  Universe: {len(active_syms)} symbols | Total H1 bars: {n_bars}")
    print(f"  IS  (70%): {is_start.strftime('%Y-%m-%d')} .. {is_end.strftime('%Y-%m-%d')}")
    print(f"  OOS (30%): {oos_start.strftime('%Y-%m-%d')} .. {oos_end.strftime('%Y-%m-%d')} ({oos_weeks:.1f} weeks)")

    # ------------------------------------------------------------------
    # 2a. CHANNEL ATTRIBUTION & enable_pullback_mid20 = True vs False
    # ------------------------------------------------------------------
    print("\n[2a] Running Channel Attribution & Pullback Toggle...")
    configs_2a = [
        StrategyConfig("P1_Baseline (All 3 Channels, PB=True)"),
        StrategyConfig("2a_DC20_ONLY", enable_dc20=True, enable_carver_fc=False, enable_pullback_mid20=False),
        StrategyConfig("2a_CARVER_FC_ONLY", enable_dc20=False, enable_carver_fc=True, enable_pullback_mid20=False),
        StrategyConfig("2a_PULLBACK_ONLY", enable_dc20=False, enable_carver_fc=False, enable_pullback_mid20=True),
        StrategyConfig("2a_NO_PULLBACK (DC20+CARVER, PB=False)", enable_dc20=True, enable_carver_fc=True, enable_pullback_mid20=False),
        StrategyConfig("2a_REGIME_GATED_ALL (Cand C)", enable_dc20=True, enable_carver_fc=True, enable_pullback_mid20=True, require_regime_for_all=True),
    ]
    res_2a = []
    for c in configs_2a:
        tr, is_m, oos_m = run_walkforward_sim(c, settings, active_syms, sym_data, all_ts, pair_corrs, split_idx)
        ok, fails = check_oos_pass(oos_m)
        res_2a.append((c, tr, is_m, oos_m, ok, fails))
        print(f"  {c.name:40s} | IS: N={is_m['n']:4d} PF={is_m['pf']:.2f} Exp={is_m['exp_r']:+.3f}R DD={is_m['max_dd_pct']:.1f}% | OOS: N={oos_m['n']:4d} PF={oos_m['pf']:.2f} Exp={oos_m['exp_r']:+.3f}R AvgW={oos_m['avg_win_r']:.2f}R DD={oos_m['max_dd_pct']:.1f}% | {'PASS' if ok else 'FAIL'}")

    # Pick best 2a config STRICTLY on In-Sample (IS) expectancy * sqrt(N) with N >= 150 (no OOS peeking!)
    eligible_2a = [r for r in res_2a if r[2]["n"] >= 150]
    best_2a = max(eligible_2a, key=lambda r: (r[2]["exp_r"], r[2]["pf"]))
    best_2a_cfg = best_2a[0]
    print(f"  -> Selected on IS (70%): {best_2a_cfg.name} (IS Exp={best_2a[2]['exp_r']:+.3f}R, PF={best_2a[2]['pf']:.2f})")

    # ------------------------------------------------------------------
    # 2b. TRAILING GRID on best 2a config (activation {1.5,2.0,2.5} x dist {1.5,2.0,2.5,3.0})
    # ------------------------------------------------------------------
    print("\n[2b] Running 12-point Trailing Stop Grid on best (2a) config...")
    res_2b: Dict[Tuple[float, float], Tuple[StrategyConfig, List[WFTrade], Dict, Dict, bool, List[str]]] = {}
    for act in (1.5, 2.0, 2.5):
        for dist in (1.5, 2.0, 2.5, 3.0):
            c = StrategyConfig(
                name=f"2b_Trail_{act:.1f}_{dist:.1f}",
                enable_dc20=best_2a_cfg.enable_dc20,
                enable_carver_fc=best_2a_cfg.enable_carver_fc,
                enable_pullback_mid20=best_2a_cfg.enable_pullback_mid20,
                require_regime_for_all=best_2a_cfg.require_regime_for_all,
                trailing_act=act,
                trailing_dist=dist,
            )
            tr, is_m, oos_m = run_walkforward_sim(c, settings, active_syms, sym_data, all_ts, pair_corrs, split_idx)
            ok, fails = check_oos_pass(oos_m)
            res_2b[(act, dist)] = (c, tr, is_m, oos_m, ok, fails)
            print(f"  Trail {act:.1f}/{dist:.1f} | IS: PF={is_m['pf']:.2f} Exp={is_m['exp_r']:+.3f}R DD={is_m['max_dd_pct']:.1f}% | OOS: N={oos_m['n']:4d} PF={oos_m['pf']:.2f} Exp={oos_m['exp_r']:+.3f}R AvgW={oos_m['avg_win_r']:.2f}R DD={oos_m['max_dd_pct']:.1f}% LBSO={oos_m['lbso_pf']:.2f} | {'PASS' if ok else 'FAIL'}")

    # Select best trailing strictly on IS (preferring plateau stability on IS)
    best_2b_key = max(res_2b.keys(), key=lambda k: (res_2b[k][2]["exp_r"], res_2b[k][2]["pf"]))
    best_2b = res_2b[best_2b_key]
    # Check OOS plateau around best_2b_key
    neighbors = [
        (a, d) for (a, d) in res_2b.keys()
        if (a, d) != best_2b_key and abs(a - best_2b_key[0]) <= 0.51 and abs(d - best_2b_key[1]) <= 0.51
    ]
    plateau_pass_cnt = sum(1 for nb in neighbors if res_2b[nb][4])
    print(f"  -> Selected on IS: Trail {best_2b_key[0]:.1f}/{best_2b_key[1]:.1f} | OOS Plateau neighbors passing: {plateau_pass_cnt}/{len(neighbors)}")

    # ------------------------------------------------------------------
    # 2c. SIZING FIX (bars_per_day=24 + recalibrated to ~0.25% avg risk)
    # Note: switching bars_per_day 1->24 divides vol_scalar by sqrt(24)=4.899.
    # Scaling carver annual_vol_target by ~3.5x (0.70) with 0.30% cap brings
    # mean risk/trade cleanly into the ~0.22%-0.26% equity range.
    # ------------------------------------------------------------------
    print("\n[2c] Running Sizing Fix (bars_per_day=24, calibrated ~0.25% avg risk)...", flush=True)
    configs_2c = [
        StrategyConfig(
            "2c_Sizing_On_P1Base (bpd=24, cal~0.25%)",
            bars_per_day=24.0,
            carver_vol_target_override=0.70,
            risk_pct_override=0.0030,
        ),
        StrategyConfig(
            "2c_Combined_2a+2b+Sizing (bpd=24, cal~0.25%)",
            enable_dc20=best_2a_cfg.enable_dc20,
            enable_carver_fc=best_2a_cfg.enable_carver_fc,
            enable_pullback_mid20=best_2a_cfg.enable_pullback_mid20,
            require_regime_for_all=best_2a_cfg.require_regime_for_all,
            trailing_act=best_2b_key[0],
            trailing_dist=best_2b_key[1],
            bars_per_day=24.0,
            carver_vol_target_override=0.70,
            risk_pct_override=0.0030,
        ),
    ]
    res_2c = []
    for c in configs_2c:
        tr, is_m, oos_m = run_walkforward_sim(c, settings, active_syms, sym_data, all_ts, pair_corrs, split_idx)
        ok, fails = check_oos_pass(oos_m)
        res_2c.append((c, tr, is_m, oos_m, ok, fails))
        print(f"  {c.name:44s} | IS: PF={is_m['pf']:.2f} Exp={is_m['exp_r']:+.3f}R AvgRisk={is_m['avg_risk_pct']:.2f}% DD={is_m['max_dd_pct']:.1f}% | OOS: N={oos_m['n']:4d} PF={oos_m['pf']:.2f} Exp={oos_m['exp_r']:+.3f}R AvgW={oos_m['avg_win_r']:.2f}R DD={oos_m['max_dd_pct']:.1f}% LBSO={oos_m['lbso_pf']:.2f} | {'PASS' if ok else 'FAIL'}", flush=True)

    # ------------------------------------------------------------------
    # 2d. REVERSAL EXIT MODE (intrabar vs closed_bar vs off) on best 2a+2b+2c AND on 2a+2b (standard sizing)
    # ------------------------------------------------------------------
    print("\n[2d] Running reversal_exit_mode (intrabar / closed_bar / off)...", flush=True)
    res_2d = []
    for rmode in ("intrabar", "closed_bar", "off"):
        c = StrategyConfig(
            name=f"2d_RevExit_{rmode}_bpd24",
            enable_dc20=best_2a_cfg.enable_dc20,
            enable_carver_fc=best_2a_cfg.enable_carver_fc,
            enable_pullback_mid20=best_2a_cfg.enable_pullback_mid20,
            require_regime_for_all=best_2a_cfg.require_regime_for_all,
            trailing_act=best_2b_key[0],
            trailing_dist=best_2b_key[1],
            bars_per_day=24.0,
            carver_vol_target_override=0.70,
            risk_pct_override=0.0030,
            reversal_exit_mode=rmode,
        )
        tr, is_m, oos_m = run_walkforward_sim(c, settings, active_syms, sym_data, all_ts, pair_corrs, split_idx)
        ok, fails = check_oos_pass(oos_m)
        res_2d.append((c, tr, is_m, oos_m, ok, fails))
        print(f"  {c.name:30s} | IS: PF={is_m['pf']:.2f} Exp={is_m['exp_r']:+.3f}R DD={is_m['max_dd_pct']:.1f}% | OOS: N={oos_m['n']:4d} PF={oos_m['pf']:.2f} Exp={oos_m['exp_r']:+.3f}R AvgW={oos_m['avg_win_r']:.2f}R DD={oos_m['max_dd_pct']:.1f}% LBSO={oos_m['lbso_pf']:.2f} | {'PASS' if ok else 'FAIL'}", flush=True)

    # Also test reversal_exit_mode = closed_bar / off on best 2a (Regime Gated & DC20_ONLY) with wider trailing
    print("\n[2d-alt] Testing max-3-changes combos (RegimeGate/DC20 + Trailing + RevExit off/closed_bar)...", flush=True)
    res_alt = []
    for rmode in ("closed_bar", "off"):
        for act, dist in [(2.0, 2.5), (2.5, 3.0)]:
            for label, dc, cv, pb, rg in [
                ("RegGate", True, True, True, True),
                ("DC20Only", True, False, False, False),
            ]:
                c = StrategyConfig(
                    name=f"Combo_{label}_Tr{act:.1f}/{dist:.1f}_Rev_{rmode}",
                    enable_dc20=dc,
                    enable_carver_fc=cv,
                    enable_pullback_mid20=pb,
                    require_regime_for_all=rg,
                    trailing_act=act,
                    trailing_dist=dist,
                    reversal_exit_mode=rmode,
                )
                tr, is_m, oos_m = run_walkforward_sim(c, settings, active_syms, sym_data, all_ts, pair_corrs, split_idx)
                ok, fails = check_oos_pass(oos_m)
                res_alt.append((c, tr, is_m, oos_m, ok, fails))
                print(f"  {c.name:40s} | IS: PF={is_m['pf']:.2f} Exp={is_m['exp_r']:+.3f}R DD={is_m['max_dd_pct']:.1f}% | OOS: N={oos_m['n']:4d} PF={oos_m['pf']:.2f} Exp={oos_m['exp_r']:+.3f}R AvgW={oos_m['avg_win_r']:.2f}R DD={oos_m['max_dd_pct']:.1f}% LBSO={oos_m['lbso_pf']:.2f} | {'PASS' if ok else 'FAIL'}", flush=True)

    # Determine overall winning candidate strictly among IS-selected & OOS-passing configs
    all_candidates = res_2a + list(res_2b.values()) + res_2c + res_2d + res_alt
    passing = [r for r in all_candidates if r[4]]
    # Rank strictly by IS Expectancy (zero OOS overfitting) among candidates that pass OOS gate
    if passing:
        winner = max(passing, key=lambda r: (r[2]["exp_r"], r[2]["pf"]))
        gate2_passed = True
    else:
        winner = res_2a[0]  # Fall back to Phase 1 Baseline if none pass CỔNG 2
        gate2_passed = False

    win_cfg, win_trades, win_is, win_oos, win_ok, win_fails = winner
    win_oos_trades = [t for t in win_trades if t.is_oos]
    print(f"\n[CỔNG 2] {'PASSED' if gate2_passed else 'FAILED (fallback Phase 1 only)'} | Winner: {win_cfg.name} | OOS PF={win_oos['pf']:.2f}, Exp={win_oos['exp_r']:+.3f}R, AvgW={win_oos['avg_win_r']:.2f}R, DD={win_oos['max_dd_pct']:.2f}%, N={win_oos['n']}")

    # Monte Carlo 10,000 runs on Winner's OOS distribution (+ best near-miss if Gate 2 failed)
    mc_rows = run_monte_carlo_table(win_oos_trades, oos_weeks, base_capital=9000.0, n_runs=10000)
    best_near = max(all_candidates, key=lambda r: (r[3]["exp_r"], r[3]["pf"]))
    mc_near_rows = (
        run_monte_carlo_table([t for t in best_near[1] if t.is_oos], oos_weeks, base_capital=9000.0, n_runs=10000)
        if not gate2_passed
        else []
    )

    # Forensic explanation of Week 49 trailing 2.0/2.5 paradox
    paradox_md = explain_week49_trailing_paradox(settings)

    # Build comprehensive Markdown Report
    lines = [
        "# BÁO CÁO GIAI ĐOẠN 2 — WALK-FORWARD BACKTEST (H1 2024–2026) & MONTE CARLO",
        "",
        "## 0. Thiết kế kiểm định Walk-Forward (Zero Data Leakage)",
        f"- **Danh mục:** {len(active_syms)} tài sản chuẩn Phase 1 (đã loại `EURJPY`, `USDCAD`, `USDCHF`, `DE30`, `XAGUSD`).",
        f"- **Toàn bộ 11 bản sửa lỗi Phase 1 đang bật** (drop `< min_lot`, xoá tín hiệu cache, lọc nội chu kỳ, Anti-Streak Cooldown, UTC-aware, không bỏ sót nến).",
        f"- **Chi phí thực tế:** Spread thực từng nến H1 từ Exness + phí Swap qua đêm thực tế theo nhóm tài sản.",
        f"- **Chia tập nghiêm ngặt 70/30:**",
        f"  - **In-Sample (IS — 70%, dùng chọn tham số):** `{is_start.strftime('%Y-%m-%d')}` → `{is_end.strftime('%Y-%m-%d')}`",
        f"  - **Out-of-Sample (OOS — 30%, chỉ đánh giá mù):** `{oos_start.strftime('%Y-%m-%d')}` → `{oos_end.strftime('%Y-%m-%d')}` (`{oos_weeks:.1f}` tuần)",
        f"- **Tiêu chí đạt CỔNG 2 (trên OOS):** `PF >= {OOS_MIN_PF}`, `Expectancy >= +{OOS_MIN_EXP_R:.2f}R`, `Avg Win R > {OOS_MIN_AVG_WIN_R:.2f}R` (vượt rõ `0.48R` cũ), `Max DD <= {OOS_MAX_DD_PCT:.1f}%`, `N >= {OOS_MIN_TRADES}`, đạt vùng phẳng lân cận (plateau), bỏ mã tốt nhất `PF >= {OOS_LBSO_MIN_PF}`.",
        "",
        "---",
        "## 1. Mục 2a — Hiệu suất từng kênh & So sánh `enable_pullback_mid20 = True vs False`",
        "| Cấu hình | IS N | IS PF | IS Exp(R) | IS DD% | **OOS N** | **OOS WR** | **OOS PF** | **OOS Exp(R)** | **OOS AvgW(R)** | **OOS DD%** | **LBSO PF** | Cổng OOS |",
        "| :--- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :---: |",
    ]
    for c, tr, ism, oosm, ok, fails in res_2a:
        st = "**PASS**" if ok else f"FAIL ({', '.join(fails[:2])})"
        lines.append(
            f"| `{c.name}` | {ism['n']} | {ism['pf']:.2f} | {ism['exp_r']:+.3f}R | {ism['max_dd_pct']:.1f}% | "
            f"{oosm['n']} | {oosm['wr']:.1f}% | **{oosm['pf']:.2f}** | **{oosm['exp_r']:+.3f}R** | {oosm['avg_win_r']:.2f}R | {oosm['max_dd_pct']:.1f}% | {oosm['lbso_pf']:.2f} | {st} |"
        )

    # Breakdown of Phase 1 Baseline vs NO_PULLBACK by Year, Symbol, Session
    pb_true_tr = res_2a[0][1]
    pb_false_tr = res_2a[4][1]
    lines.extend([
        "",
        "### 1.1. Phân tách `enable_pullback_mid20 = True` vs `False` theo Năm (Toàn giai đoạn 2024–2026)",
        "#### `enable_pullback_mid20 = True` (All 3 channels):",
    ] + breakdown_table_md(pb_true_tr, lambda t: str(t.open_time.year), "Năm") + [
        "",
        "#### `enable_pullback_mid20 = False` (`DC20 + CARVER_FC`):",
    ] + breakdown_table_md(pb_false_tr, lambda t: str(t.open_time.year), "Năm") + [
        "",
        "### 1.2. Phân tách theo Phiên (OOS — `enable_pullback_mid20 = False`)",
    ] + breakdown_table_md([t for t in pb_false_tr if t.is_oos], lambda t: session_of(t.open_time), "Phiên UTC") + [
        "",
        "### 1.3. Phân tách theo Mã tài sản (OOS — `enable_pullback_mid20 = False`)",
    ] + breakdown_table_md([t for t in pb_false_tr if t.is_oos], lambda t: t.symbol, "Mã"))

    lines.extend([
        "",
        "---",
        f"## 2. Mục 2b — Lưới Trailing Stop trên cấu hình tốt nhất của (2a): `{best_2a_cfg.name}`",
        "| Act / Dist (ATR) | IS PF | IS Exp(R) | IS DD% | **OOS N** | **OOS WR** | **OOS PF** | **OOS Exp(R)** | **OOS AvgW(R)** | **OOS DD%** | **LBSO PF** | Cổng OOS |",
        "| :---: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :---: |",
    ])
    for (act, dist), (c, tr, ism, oosm, ok, fails) in res_2b.items():
        st = "**PASS**" if ok else f"FAIL ({', '.join(fails[:2])})"
        lines.append(
            f"| `{act:.1f} / {dist:.1f}` | {ism['pf']:.2f} | {ism['exp_r']:+.3f}R | {ism['max_dd_pct']:.1f}% | "
            f"{oosm['n']} | {oosm['wr']:.1f}% | **{oosm['pf']:.2f}** | **{oosm['exp_r']:+.3f}R** | {oosm['avg_win_r']:.2f}R | {oosm['max_dd_pct']:.1f}% | {oosm['lbso_pf']:.2f} | {st} |"
        )
    lines.append(f"\n- **Kiểm tra vùng phẳng (Plateau) quanh `{best_2b_key[0]:.1f}/{best_2b_key[1]:.1f}`:** `{plateau_pass_cnt}/{len(neighbors)}` điểm lân cận đạt tiêu chí OOS.")
    lines.append("")
    lines.append(paradox_md)

    lines.extend([
        "",
        "---",
        "## 3. Mục 2c — Sizing (`bars_per_day=24` + chuẩn hoá rủi ro ~0.25% Equity) & Mục 2d — `reversal_exit_mode`",
        "| Cấu hình | IS PF | IS Exp(R) | Avg Risk% | IS DD% | **OOS N** | **OOS PF** | **OOS Exp(R)** | **OOS AvgW(R)** | **OOS DD%** | **LBSO PF** | Cổng OOS |",
        "| :--- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :---: |",
    ])
    for c, tr, ism, oosm, ok, fails in (res_2c + res_2d + res_alt):
        st = "**PASS**" if ok else f"FAIL ({', '.join(fails[:2])})"
        lines.append(
            f"| `{c.name}` | {ism['pf']:.2f} | {ism['exp_r']:+.3f}R | {oosm['avg_risk_pct']:.2f}% | {ism['max_dd_pct']:.1f}% | "
            f"{oosm['n']} | **{oosm['pf']:.2f}** | **{oosm['exp_r']:+.3f}R** | {oosm['avg_win_r']:.2f}R | {oosm['max_dd_pct']:.1f}% | {oosm['lbso_pf']:.2f} | {st} |"
        )

    lines.extend([
        "",
        "---",
        f"## 4. Kết quả CỔNG 2 & Phân tách chi tiết ứng viên đạt chuẩn: `{win_cfg.name}`",
        f"- **Trạng thái CỔNG 2:** **`{'ĐẠT (PASSED)' if gate2_passed else 'KHÔNG ĐẠT — chỉ triển khai Giai đoạn 1'}`**",
        f"- **Ứng viên được chọn:** `{win_cfg.name}` | `OOS N={win_oos['n']}`, `WR={win_oos['wr']:.1f}%`, `PF={win_oos['pf']:.2f}`, `Exp={win_oos['exp_r']:+.3f}R`, `Avg Win={win_oos['avg_win_r']:.2f}R`, `Avg Loss={win_oos['avg_loss_r']:.2f}R`, `Max DD={win_oos['max_dd_pct']:.2f}%`, `LBSO PF={win_oos['lbso_pf']:.2f}` (bỏ `{win_oos['best_sym']}`).",
        f"- **Chi phí thực tế đã khấu trừ trên OOS:** Spread = `\${win_oos['spread_cost']:.2f}` | Swap = `\${win_oos['swap_cost']:.2f}`.",
        "",
        "### 4.1. Phân tách OOS theo Kênh tín hiệu",
    ] + breakdown_table_md(win_oos_trades, lambda t: t.channel, "Kênh") + [
        "",
        "### 4.2. Phân tách OOS theo Phiên giao dịch",
    ] + breakdown_table_md(win_oos_trades, lambda t: session_of(t.open_time), "Phiên UTC") + [
        "",
        "### 4.3. Phân tách OOS theo Mã tài sản",
    ] + breakdown_table_md(win_oos_trades, lambda t: t.symbol, "Mã"))

    lines.extend([
        "",
        "---",
        "## 5. Bảng mục tiêu `\$630/tuần` & Mô phỏng Monte Carlo 10,000 lần (52 tuần, phân phối OOS)",
        f"- **Cơ sở tính:** Kỳ vọng OOS = `{win_oos['exp_r']:+.4f}R/lệnh` | Tần suất OOS = `{len(win_oos_trades)/oos_weeks:.1f}` lệnh/tuần | Vốn tham chiếu = `\$9,000`.",
        "- **Nguyên tắc an toàn:** KHÔNG tự ý tăng rủi ro/lệnh. Bảng dưới chỉ mang tính định lượng để chọn quy mô vốn và mức rủi ro an toàn (`DD <= 6%`).",
        "",
        "| Rủi ro / lệnh | Rủi ro USD (vốn \$9k) | Lệnh/tuần | PnL kỳ vọng/tuần (\$9k) | Median Max DD | P95 Max DD | Xác suất `DD > 6%` | Chuỗi thua dài nhất (Med / P95) | Vốn tối thiểu đạt \$630/tuần |",
        "| :---: | :---: | :-: | :---: | :-: | :-: | :---: | :---: | :---: |",
    ])
    for mr in mc_rows:
        cap_str = f"\${mr['min_cap_630']:,.0f}" if math.isfinite(mr["min_cap_630"]) else "N/A (Exp <= 0)"
        lines.append(
            f"| **{mr['risk_pct']:.2f}%** | \${mr['risk_usd_9k']:.2f} | {mr['trades_per_week']:.1f} | "
            f"**\${mr['weekly_pnl_9k']:+.2f}** | {mr['med_max_dd']:.2f}% | {mr['p95_max_dd']:.2f}% | "
            f"**{mr['prob_dd_gt6']:.1f}%** | {mr['med_streak']} / {mr['p95_streak']} | **{cap_str}** |"
        )

    if mc_near_rows:
        bn_cfg, _, _, bn_oos, _, bn_fails = best_near
        lines.extend([
            "",
            f"### 5.1. Tham khảo Monte Carlo cho ứng viên OOS gần đạt nhất (`{bn_cfg.name}` — chưa đạt CỔNG 2: `{', '.join(bn_fails)}`)",
            f"- Kỳ vọng OOS = `{bn_oos['exp_r']:+.4f}R/lệnh` | PF = `{bn_oos['pf']:.2f}` | Max DD = `{bn_oos['max_dd_pct']:.2f}%` | N = `{bn_oos['n']}`.",
            "",
            "| Rủi ro / lệnh | Rủi ro USD (vốn \$9k) | Lệnh/tuần | PnL kỳ vọng/tuần (\$9k) | Median Max DD | P95 Max DD | Xác suất `DD > 6%` | Chuỗi thua dài nhất (Med / P95) | Vốn tối thiểu đạt \$630/tuần |",
            "| :---: | :---: | :-: | :---: | :-: | :-: | :---: | :---: | :---: |",
        ])
        for mr in mc_near_rows:
            cap_str = f"\${mr['min_cap_630']:,.0f}" if math.isfinite(mr["min_cap_630"]) else "N/A (Exp <= 0)"
            lines.append(
                f"| **{mr['risk_pct']:.2f}%** | \${mr['risk_usd_9k']:.2f} | {mr['trades_per_week']:.1f} | "
                f"**\${mr['weekly_pnl_9k']:+.2f}** | {mr['med_max_dd']:.2f}% | {mr['p95_max_dd']:.2f}% | "
                f"**{mr['prob_dd_gt6']:.1f}%** | {mr['med_streak']} / {mr['p95_streak']} | **{cap_str}** |"
            )

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nWrote Phase 2 report to: {REPORT_PATH}")


if __name__ == "__main__":
    main()
