#!/usr/bin/env python3
"""
WuWei Core - Counterfactual Alpha Audit & Multi-Path Benchmark
So sánh đối chứng hiệu năng giữa cấu hình Baseline (Conservative) và Cấu hình Cải tiến Multi-Path Alpha
trên dữ liệu nến H1 thực tế từ MetaTrader 5.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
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


class FastEventSimulator:
    """Mô phỏng thực thi lệnh chuẩn định lượng với đầy đủ Broker SL & Trailing Stop"""

    def __init__(self, symbol: str, initial_capital: float = 10000.0, max_usd_risk: float = 50.0):
        self.symbol = symbol
        self.capital = initial_capital
        self.max_usd_risk = max_usd_risk
        self.position: Optional[Position] = None
        self.closed_trades: List[Dict[str, Any]] = []
        self.equity_curve: List[float] = [initial_capital]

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
            # Kiểm tra Hard SL
            hit_sl = False
            exit_price = pos.stop_loss
            pnl = 0.0
            
            if pos.side == PositionSide.LONG:
                if bar.low <= pos.stop_loss:
                    hit_sl = True
                    exit_price = pos.stop_loss
                elif signal.action == SignalAction.CLOSE_BUY:
                    hit_sl = True
                    exit_price = bar.close
            elif pos.side == PositionSide.SHORT:
                if bar.high >= pos.stop_loss:
                    hit_sl = True
                    exit_price = pos.stop_loss
                elif signal.action == SignalAction.CLOSE_SELL:
                    hit_sl = True
                    exit_price = bar.close

            if hit_sl:
                # Tính PnL
                if pos.side == PositionSide.LONG:
                    pnl = (exit_price - pos.entry_price) * pos.volume * contract_size * quote_fx
                else:
                    pnl = (pos.entry_price - exit_price) * pos.volume * contract_size * quote_fx
                
                self.capital += pnl
                self.equity_curve.append(self.capital)
                self.closed_trades.append({
                    "symbol": self.symbol,
                    "side": pos.side.value,
                    "entry_time": pos.entry_time,
                    "exit_time": bar.timestamp,
                    "entry_price": pos.entry_price,
                    "exit_price": exit_price,
                    "volume": pos.volume,
                    "pnl": round(pnl, 2),
                    "channel": getattr(pos, "channel", "DC20_BREAKOUT"),
                    "exit_reason": "HARD_SL" if (exit_price == pos.stop_loss) else "DONCHIAN_EXIT"
                })
                self.position = None
            else:
                # Cập nhật Trailing Stop Chandelier ATR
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
            # Bộ lọc Toxic Hours (02, 03, 08, 23 UTC)
            if bar.timestamp.hour in [2, 3, 8, 23]:
                return

            atr_val = max(regime.atr, 1e-4)
            sl_dist = 2.0 * atr_val
            
            # Tính lot size theo trần rủi ro max_usd_risk ($50)
            risk_per_unit = sl_dist * contract_size * quote_fx
            vol = round(self.max_usd_risk / risk_per_unit, 2) if risk_per_unit > 1e-6 else 0.01
            vol = max(0.01, min(vol, 5.0))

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


def run_benchmark(bars_count: int = 500) -> Dict[str, Any]:
    mt5.initialize()
    symbols = [
        "EURUSDm", "GBPUSDm", "USDJPYm", "AUDUSDm", "USDCADm",
        "EURJPYm", "GBPJPYm", "XAUUSDm", "US30m", "US500m", "BTCUSDm"
    ]

    base_settings = AppSettings.load_from_yaml()
    risk_engine = RiskEngine(base_settings.risk, base_settings.symbols)

    results_baseline = {"trades": [], "equities": {}}
    results_multipath = {"trades": [], "equities": {}}

    for sym in symbols:
        clean_sym = sym.replace("m", "").replace("_", "")
        rates = mt5.copy_rates_from_pos(sym, mt5.TIMEFRAME_H1, 0, bars_count)
        if rates is None or len(rates) < 100:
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

        spec = base_settings.symbols.get(clean_sym)
        c_size = spec.contract_size if spec else 100000.0
        pip_s = spec.pip_size if spec else 0.0001
        quote_fx = 1.0
        if "JPY" in clean_sym:
            quote_fx = 1.0 / bars[-1].close if bars[-1].close > 0 else 0.0065
        elif clean_sym == "EURGBP":
            quote_fx = 1.30

        # === RUN A: BASELINE (Chỉ Donchian 20, CHOP cứng 38.2) ===
        cfg_base_reg = RegimeConfig(adaptive_chop_enabled=False, chop_trend_threshold=38.2)
        cfg_base_sig = SignalConfig(enable_carver_fc=False, enable_pullback_mid20=False)
        reg_eng_base = RegimeEngine(cfg_base_reg)
        sig_eng_base = SignalEngine(cfg_base_sig)
        sim_base = FastEventSimulator(clean_sym, 10000.0, 50.0)

        for b in bars:
            r_ev = reg_eng_base.update(b)
            s_ev = sig_eng_base.update(b, r_ev, sim_base.position.side if sim_base.position else PositionSide.FLAT)
            sim_base.on_bar(b, s_ev, r_ev, risk_engine, quote_fx, c_size, pip_s)

        results_baseline["trades"].extend(sim_base.closed_trades)

        # === RUN B: MULTI-PATH ENHANCED (Donchian 20 + Carver FC + Pullback + Adaptive CHOP) ===
        cfg_multi_reg = RegimeConfig(adaptive_chop_enabled=True, adaptive_chop_threshold=48.0, adaptive_chop_strong_threshold=52.0)
        cfg_multi_sig = SignalConfig(enable_carver_fc=True, carver_fc_threshold=8.0, enable_pullback_mid20=True)
        reg_eng_multi = RegimeEngine(cfg_multi_reg)
        sig_eng_multi = SignalEngine(cfg_multi_sig)
        sim_multi = FastEventSimulator(clean_sym, 10000.0, 50.0)

        for b in bars:
            r_ev = reg_eng_multi.update(b)
            s_ev = sig_eng_multi.update(b, r_ev, sim_multi.position.side if sim_multi.position else PositionSide.FLAT)
            sim_multi.on_bar(b, s_ev, r_ev, risk_engine, quote_fx, c_size, pip_s)

        results_multipath["trades"].extend(sim_multi.closed_trades)

    mt5.shutdown()

    def calc_metrics(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not trades:
            return {"count": 0, "win_rate": 0.0, "net_pnl": 0.0, "profit_factor": 0.0, "max_dd": 0.0}
        df = pd.DataFrame(trades)
        wins = df[df["pnl"] > 0]
        losses = df[df["pnl"] <= 0]
        gross_profit = wins["pnl"].sum() if len(wins) > 0 else 0.0
        gross_loss = abs(losses["pnl"].sum()) if len(losses) > 0 else 0.0
        pf = round(gross_profit / gross_loss, 2) if gross_loss > 0 else 99.0
        wr = round(len(wins) / len(df) * 100, 1)
        net = round(df["pnl"].sum(), 2)

        # Drawdown
        cum = df["pnl"].cumsum()
        peak = cum.cummax()
        dd = peak - cum
        max_dd = round(float(dd.max()), 2) if len(dd) > 0 else 0.0

        # Channel breakdown
        by_chan = {}
        for ch, g in df.groupby("channel"):
            by_chan[ch] = {
                "trades": len(g),
                "net_pnl": round(float(g["pnl"].sum()), 2),
                "win_rate": round(len(g[g["pnl"] > 0]) / len(g) * 100, 1) if len(g) > 0 else 0.0
            }

        return {
            "count": len(df),
            "win_rate": wr,
            "net_pnl": net,
            "profit_factor": pf,
            "max_dd": max_dd,
            "by_channel": by_chan
        }

    return {
        "bars_analyzed_per_asset": bars_count,
        "assets_count": len(symbols),
        "baseline": calc_metrics(results_baseline["trades"]),
        "multi_path": calc_metrics(results_multipath["trades"])
    }


if __name__ == "__main__":
    report = run_benchmark(bars_count=500)
    print("=" * 80)
    print("🏛️ COUNTERFACTUAL ALPHA BENCHMARK: BASELINE VS MULTI-PATH ENHANCED")
    print("=" * 80)
    print(f"Dữ liệu: {report['bars_analyzed_per_asset']} nến H1 trên {report['assets_count']} tài sản MT5")
    print("-" * 80)
    
    b = report["baseline"]
    m = report["multi_path"]
    
    print(f"{'Metric':<25} | {'Baseline (Conservative)':<25} | {'Multi-Path (Enhanced)':<25}")
    print("-" * 80)
    print(f"{'Tổng số lệnh (N)':<25} | {b['count']:<25} | {m['count']:<25}")
    print(f"{'Tỷ lệ Thắng (Win Rate)':<25} | {str(b['win_rate']) + '%' :<25} | {str(m['win_rate']) + '%' :<25}")
    print(f"{'Lợi nhuận ròng (Net PnL)':<25} | {'$' + str(b['net_pnl']):<25} | {'$' + str(m['net_pnl']):<25}")
    print(f"{'Profit Factor (PF)':<25} | {b['profit_factor']:<25} | {m['profit_factor']:<25}")
    print(f"{'Max Drawdown ($)':<25} | {'$' + str(b['max_dd']):<25} | {'$' + str(m['max_dd']):<25}")
    print("-" * 80)
    print("Phân tách hiệu năng theo từng kênh (Multi-Path Breakdown):")
    for ch, d in m.get("by_channel", {}).items():
        print(f"  • Kênh [{ch:<15}]: {d['trades']} lệnh | Win Rate: {d['win_rate']}% | PnL: ${d['net_pnl']}")
    print("=" * 80)

    # Lưu báo cáo vào logs/counterfactual_benchmark.json
    out_file = Path("logs/counterfactual_benchmark.json")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Đã lưu chi tiết vào: {out_file}")

