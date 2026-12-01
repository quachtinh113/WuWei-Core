#!/usr/bin/env python3
"""
WuWei Core - 90-Day Counterfactual Backtest: Reversal Exit vs Trailing Stop
So sánh đối chứng 3 biến thể quản lý thoát lệnh trên dữ liệu 90 ngày (2,160 nến H1):
- Biến thể A: Donchian 10 Exit (Baseline hiện tại)
- Biến thể B: Donchian 20 Exit (Đảo chiều xu hướng hoàn toàn 20 nến)
- Biến thể C: Tắt hoàn toàn Reversal Exit (100% Chandelier Trailing Stop & Hard SL 2.0 ATR)
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd

import MetaTrader5 as mt5

from config.settings import AppSettings, RegimeConfig, SignalConfig, RiskConfig
from core.events import BarEvent, RegimeEvent, SignalEvent
from core.types import Position, PositionSide, RegimeState, SignalAction, SignalChannel
from engines.regime_engine import RegimeEngine
from engines.risk_engine import RiskEngine
from engines.signal_engine import SignalEngine


class ReversalExitSimulator:
    """Mô phỏng thực thi lệnh chuẩn định lượng với đầy đủ Trailing Stop, Hard SL, Anti-streak"""

    def __init__(self, symbol: str, initial_capital: float = 9185.0, risk_pct: float = 0.0035):
        self.symbol = symbol
        self.capital = initial_capital
        self.risk_pct = risk_pct
        self.position: Optional[Position] = None
        self.closed_trades: List[Dict[str, Any]] = []
        self.equity_curve: List[float] = [initial_capital]
        # Anti-streak tracking: list of (exit_time, pnl)
        self.recent_losses: List[datetime] = []
        self.cooldown_until: Optional[datetime] = None

    def on_bar(
        self,
        bar: BarEvent,
        signal: SignalEvent,
        regime: RegimeEvent,
        risk_engine: RiskEngine,
        quote_fx: float = 1.0,
        contract_size: float = 100000.0,
        pip_size: float = 0.0001
    ) -> None:
        # 1. Cập nhật vị thế hiện tại nếu có
        if self.position is not None:
            pos = self.position
            hit_exit = False
            exit_price = pos.stop_loss
            exit_reason = "HARD_SL"

            # Kiểm tra Hard SL hoặc Trailing Stop kích hoạt trên râu nến
            if pos.side == PositionSide.LONG:
                if bar.low <= pos.stop_loss:
                    hit_exit = True
                    exit_price = pos.stop_loss
                    exit_reason = "TRAILING_STOP" if (pos.stop_loss > pos.entry_price) else "HARD_SL"
                elif signal.action == SignalAction.CLOSE_BUY:
                    hit_exit = True
                    exit_price = bar.close
                    exit_reason = "REVERSAL_EXIT"
            elif pos.side == PositionSide.SHORT:
                if bar.high >= pos.stop_loss:
                    hit_exit = True
                    exit_price = pos.stop_loss
                    exit_reason = "TRAILING_STOP" if (pos.stop_loss < pos.entry_price) else "HARD_SL"
                elif signal.action == SignalAction.CLOSE_SELL:
                    hit_exit = True
                    exit_price = bar.close
                    exit_reason = "REVERSAL_EXIT"

            if hit_exit:
                # Tính PnL
                if pos.side == PositionSide.LONG:
                    pnl = (exit_price - pos.entry_price) * pos.volume * contract_size * quote_fx
                else:
                    pnl = (pos.entry_price - exit_price) * pos.volume * contract_size * quote_fx

                self.capital += pnl
                self.equity_curve.append(self.capital)

                # Cập nhật anti-streak
                if pnl < 0:
                    self.recent_losses.append(bar.timestamp)
                    # Lọc trong 24h
                    cutoff_24h = bar.timestamp - timedelta(hours=24)
                    self.recent_losses = [t for t in self.recent_losses if t >= cutoff_24h]
                    if len(self.recent_losses) >= 2:
                        self.cooldown_until = bar.timestamp + timedelta(hours=12)
                else:
                    self.recent_losses = []

                self.closed_trades.append({
                    "symbol": self.symbol,
                    "side": pos.side.value,
                    "entry_time": pos.entry_time.isoformat(),
                    "exit_time": bar.timestamp.isoformat(),
                    "entry_price": pos.entry_price,
                    "exit_price": exit_price,
                    "volume": pos.volume,
                    "pnl": round(pnl, 2),
                    "channel": getattr(pos, "channel", "DC20_BREAKOUT"),
                    "exit_reason": exit_reason
                })
                self.position = None
            else:
                # Cập nhật Trailing Stop Chandelier ATR (1.5 * ATR sau khi lãi >= 1.5 * ATR)
                new_sl = risk_engine.evaluate_trailing_stop(
                    position=pos,
                    current_price=bar.close,
                    atr=max(regime.atr, 1e-4),
                    pip_size=pip_size,
                    activation_atr_mult=1.5,
                    trailing_dist_atr_mult=1.5
                )
                if new_sl is not None:
                    pos.stop_loss = new_sl

        # 2. Mở vị thế mới nếu FLAT và có tín hiệu
        if self.position is None and signal.action in (SignalAction.BUY, SignalAction.SELL):
            # Toxic Hours (02, 03, 08, 23 UTC)
            if bar.timestamp.hour in [2, 3, 8, 23]:
                return

            # Anti-Streak Cooldown check
            if self.cooldown_until and bar.timestamp < self.cooldown_until:
                return

            atr_val = max(regime.atr, 1e-4)
            sl_dist = 2.0 * atr_val
            
            # Risk size: 0.35% Equity
            risk_usd = self.capital * self.risk_pct
            risk_per_unit = sl_dist * contract_size * quote_fx
            vol = round(risk_usd / risk_per_unit, 2) if risk_per_unit > 1e-6 else 0.01
            vol = max(0.01, min(vol, 10.0))

            side = PositionSide.LONG if signal.action == SignalAction.BUY else PositionSide.SHORT
            sl_price = (bar.close - sl_dist) if side == PositionSide.LONG else (bar.close + sl_dist)

            self.position = Position(
                symbol=self.symbol,
                side=side,
                volume=vol,
                entry_price=bar.close,
                entry_time=bar.timestamp,
                current_price=bar.close,
                stop_loss=sl_price,
                take_profit=None,
                ticket=100000 + len(self.closed_trades),
                unrealized_pnl=0.0
            )
            setattr(self.position, "channel", getattr(signal, "signal_channel", SignalChannel.DC20_BREAKOUT).value)


def calculate_metrics(trades: List[Dict[str, Any]], initial_capital: float = 9185.0) -> Dict[str, Any]:
    if not trades:
        return {
            "count": 0, "win_rate": 0.0, "net_pnl": 0.0, "profit_factor": 0.0,
            "max_dd_usd": 0.0, "max_dd_pct": 0.0, "sharpe": 0.0,
            "exit_reasons": {}, "avg_win": 0.0, "avg_loss": 0.0
        }
    df = pd.DataFrame(trades)
    wins = df[df["pnl"] > 0]
    losses = df[df["pnl"] <= 0]
    gross_profit = float(wins["pnl"].sum()) if len(wins) > 0 else 0.0
    gross_loss = abs(float(losses["pnl"].sum())) if len(losses) > 0 else 0.0
    pf = round(gross_profit / gross_loss, 2) if gross_loss > 0 else 99.0
    wr = round(len(wins) / len(df) * 100, 1)
    net = round(float(df["pnl"].sum()), 2)
    avg_win = round(float(wins["pnl"].mean()), 2) if len(wins) > 0 else 0.0
    avg_loss = round(float(losses["pnl"].mean()), 2) if len(losses) > 0 else 0.0

    # Drawdown
    equity_series = [initial_capital]
    curr_cap = initial_capital
    for pnl in df["pnl"]:
        curr_cap += pnl
        equity_series.append(curr_cap)
    eq = pd.Series(equity_series)
    cummax = eq.cummax()
    dd_usd = cummax - eq
    dd_pct = (dd_usd / cummax) * 100.0
    max_dd_usd = round(float(dd_usd.max()), 2)
    max_dd_pct = round(float(dd_pct.max()), 2)

    # Sharpe Ratio (per-trade return annualized)
    returns = df["pnl"] / initial_capital
    if len(returns) > 1 and returns.std() > 0:
        # Assuming ~500 trades per year
        sharpe = round(float((returns.mean() / returns.std()) * np.sqrt(len(returns))), 2)
    else:
        sharpe = 0.0

    # Exit reason breakdown
    exit_reasons = {}
    for reason, g in df.groupby("exit_reason"):
        exit_reasons[reason] = {
            "count": len(g),
            "pnl": round(float(g["pnl"].sum()), 2),
            "avg_pnl": round(float(g["pnl"].mean()), 2),
            "win_rate": round(len(g[g["pnl"] > 0]) / len(g) * 100, 1) if len(g) > 0 else 0.0
        }

    return {
        "count": len(df),
        "win_rate": wr,
        "net_pnl": net,
        "profit_factor": pf,
        "max_dd_usd": max_dd_usd,
        "max_dd_pct": max_dd_pct,
        "sharpe": sharpe,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "exit_reasons": exit_reasons
    }


def run_90d_counterfactual_audit(bars_count: int = 2160) -> Dict[str, Any]:
    if not mt5.initialize():
        raise RuntimeError("Failed to initialize MetaTrader 5")

    # 8 đại diện cốt lõi theo yêu cầu kiểm toán
    core_symbols = [
        "EURUSDm", "GBPUSDm", "XAUUSDm", "USDJPYm",
        "USDCHFm", "USDCADm", "US30m", "DE30m"
    ]

    base_settings = AppSettings.load_from_yaml()
    risk_engine = RiskEngine(base_settings.risk, base_settings.symbols)

    data_by_symbol = {}
    print(f"Fetching {bars_count} H1 bars for {len(core_symbols)} symbols from MT5...")
    for sym in core_symbols:
        clean_sym = sym.replace("m", "").replace("_", "")
        rates = mt5.copy_rates_from_pos(sym, mt5.TIMEFRAME_H1, 0, bars_count)
        if rates is None or len(rates) < 200:
            print(f"Warning: insufficient data for {sym} ({len(rates) if rates is not None else 0} bars)")
            continue
        bars = [
            BarEvent(
                symbol=clean_sym,
                timestamp=datetime.fromtimestamp(r["time"], tz=timezone.utc),
                open=float(r["open"]),
                high=float(r["high"]),
                low=float(r["low"]),
                close=float(r["close"]),
                volume=float(r["tick_volume"]),
            )
            for r in rates
        ]
        data_by_symbol[clean_sym] = bars
        print(f"Loaded {len(bars)} bars for {clean_sym} ({bars[0].timestamp.strftime('%Y-%m-%d')} to {bars[-1].timestamp.strftime('%Y-%m-%d')})")

    mt5.shutdown()

    # Khởi tạo 3 biến thể
    variants = {
        "Variant_A_DC10_Exit": {
            "name": "Biến thể A: Donchian 10 Exit (Baseline hiện tại)",
            "signal_config": SignalConfig(entry_channel_period=20, exit_channel_period=10, enable_reversal_exit=True),
            "trades": []
        },
        "Variant_B_DC20_Exit": {
            "name": "Biến thể B: Donchian 20 Exit (Đảo chiều 20 nến)",
            "signal_config": SignalConfig(entry_channel_period=20, exit_channel_period=20, enable_reversal_exit=True),
            "trades": []
        },
        "Variant_C_No_Reversal_Exit": {
            "name": "Biến thể C: Tắt hoàn toàn Reversal Exit (Chandelier Trail + Hard SL)",
            "signal_config": SignalConfig(entry_channel_period=20, exit_channel_period=10, enable_reversal_exit=False),
            "trades": []
        }
    }

    regime_cfg = RegimeConfig(adaptive_chop_enabled=False)

    for v_key, v_info in variants.items():
        sig_cfg = v_info["signal_config"]
        print(f"\nRunning simulation for {v_info['name']}...")

        for clean_sym, bars in data_by_symbol.items():
            spec = base_settings.symbols.get(clean_sym)
            c_size = spec.contract_size if spec else 100000.0
            pip_s = spec.pip_size if spec else 0.0001
            quote_fx = 1.0
            if "JPY" in clean_sym:
                quote_fx = 1.0 / bars[-1].close if bars[-1].close > 0 else 0.0065
            elif clean_sym == "EURGBP":
                quote_fx = 1.30
            elif clean_sym in ("US30", "US500", "USTEC"):
                quote_fx = 1.0
            elif clean_sym == "DE30":
                quote_fx = 1.08  # EURUSD conversion

            reg_engine = RegimeEngine(regime_cfg)
            sig_engine = SignalEngine(sig_cfg)
            sim = ReversalExitSimulator(clean_sym, initial_capital=9185.0, risk_pct=0.0035)

            for b in bars:
                r_ev = reg_engine.update(b)
                curr_pos_side = sim.position.side if sim.position else PositionSide.FLAT
                s_ev = sig_engine.update(b, r_ev, curr_pos_side)
                sim.on_bar(b, s_ev, r_ev, risk_engine, quote_fx, c_size, pip_s)

            v_info["trades"].extend(sim.closed_trades)

    # Đánh giá và tổng hợp kết quả
    summary = {}
    for v_key, v_info in variants.items():
        metrics = calculate_metrics(v_info["trades"], initial_capital=9185.0)
        summary[v_key] = {
            "name": v_info["name"],
            "metrics": metrics
        }

    return {
        "bars_analyzed": bars_count,
        "assets_tested": list(data_by_symbol.keys()),
        "summary": summary
    }


if __name__ == "__main__":
    report = run_90d_counterfactual_audit(bars_count=2160)
    
    out_file = Path("logs/counterfactual_reversal_exit_90d.json")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    
    print("\n" + "=" * 90)
    print("📊 BÁO CÁO KIỂM THỬ ĐỐI CHỨNG 90 NGÀY (2,160 NẾN H1 - 8 TÀI SẢN CỐT LÕI)")
    print("=" * 90)
    
    s = report["summary"]
    a = s["Variant_A_DC10_Exit"]["metrics"]
    b = s["Variant_B_DC20_Exit"]["metrics"]
    c = s["Variant_C_No_Reversal_Exit"]["metrics"]
    
    headers = ["Chỉ số Định Lượng", "Biến thể A (DC10 Exit)", "Biến thể B (DC20 Exit)", "Biến thể C (Tắt Reversal Exit)"]
    print(f"{headers[0]:<30} | {headers[1]:<22} | {headers[2]:<22} | {headers[3]:<22}")
    print("-" * 105)
    print(f"{'Tổng số lệnh (N)':<30} | {a['count']:<22} | {b['count']:<22} | {c['count']:<22}")
    print(f"{'Tỷ lệ Thắng (Win Rate)':<30} | {str(a['win_rate']) + '%' :<22} | {str(b['win_rate']) + '%' :<22} | {str(c['win_rate']) + '%' :<22}")
    print(f"{'Lợi nhuận ròng (Net PnL)':<30} | {'$' + str(a['net_pnl']):<22} | {'$' + str(b['net_pnl']):<22} | {'$' + str(c['net_pnl']):<22}")
    print(f"{'Profit Factor (PF)':<30} | {a['profit_factor']:<22} | {b['profit_factor']:<22} | {c['profit_factor']:<22}")
    print(f"{'Max Drawdown ($)':<30} | {'$' + str(a['max_dd_usd']):<22} | {'$' + str(b['max_dd_usd']):<22} | {'$' + str(c['max_dd_usd']):<22}")
    print(f"{'Max Drawdown (%)':<30} | {str(a['max_dd_pct']) + '%' :<22} | {str(b['max_dd_pct']) + '%' :<22} | {str(c['max_dd_pct']) + '%' :<22}")
    print(f"{'Sharpe Ratio':<30} | {a['sharpe']:<22} | {b['sharpe']:<22} | {c['sharpe']:<22}")
    print(f"{'Lãi trung bình (Avg Win)':<30} | {'$' + str(a['avg_win']):<22} | {'$' + str(b['avg_win']):<22} | {'$' + str(c['avg_win']):<22}")
    print(f"{'Lỗ trung bình (Avg Loss)':<30} | {'$' + str(a['avg_loss']):<22} | {'$' + str(b['avg_loss']):<22} | {'$' + str(c['avg_loss']):<22}")
    print("-" * 105)
    
    print("\nChi tiết cơ chế thoát lệnh (Exit Reasons):")
    for v_key in ["Variant_A_DC10_Exit", "Variant_B_DC20_Exit", "Variant_C_No_Reversal_Exit"]:
        v_name = s[v_key]["name"]
        print(f"\n  [{v_name}]:")
        for r_name, r_data in s[v_key]["metrics"]["exit_reasons"].items():
            print(f"    • {r_name:<15}: {r_data['count']} lệnh | Win Rate: {r_data['win_rate']}% | PnL: ${r_data['pnl']} | Avg PnL: ${r_data['avg_pnl']}")
    print("=" * 90)
