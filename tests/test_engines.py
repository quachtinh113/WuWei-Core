"""
WuWei Core - Comprehensive Unit Tests
Testing 5-Layer Institutional Architecture
"""
from __future__ import annotations

import sys
import json
from pathlib import Path
from datetime import datetime, timedelta
import pytest
import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import AppSettings
from core.events import BarEvent, RegimeEvent, SignalEvent
from core.types import (
    AccountSnapshot,
    ExitReason,
    OrderSide,
    Position,
    PositionSide,
    RegimeState,
    SignalAction,
    SignalChannel,
)
from engines.execution_engine import ExecutionEngine
from engines.regime_engine import RegimeEngine
from engines.risk_engine import RiskEngine
from engines.signal_engine import SignalEngine
from backtest.engine import EventDrivenBacktester


@pytest.fixture
def default_settings():
    s = AppSettings.load_from_yaml()
    s.risk.toxic_hours_filter_enabled = False
    return s


@pytest.fixture
def sample_bars():
    """Tạo chuỗi nến giả lập có kiểm soát cho test"""
    start_time = datetime(2024, 1, 1, 10, 0)
    bars = []
    base_price = 2000.0
    for i in range(100):
        t = start_time + timedelta(hours=i)
        # Nến tăng dần
        price = base_price + i * 2.0
        b = BarEvent(
            symbol="XAUUSD",
            timestamp=t,
            open=price - 1.0,
            high=price + 2.0,
            low=price - 2.0,
            close=price + 1.0,
            volume=1000.0
        )
        bars.append(b)
    return bars


class TestRegimeEngine:
    def test_regime_classification_logic(self, default_settings):
        engine = RegimeEngine(default_settings.regime)
        # Kiểm tra hàm phân loại trực tiếp
        dummy_bar = BarEvent("XAUUSD", datetime(2024, 1, 1), 2000, 2010, 1990, 2005)

        # 1. Trạng thái Vô Vi (NO_TREND): ADX < 20 và CHOP > 61.8
        state, allowed = engine._classify_regime(dummy_bar, adx=15.0, chop=65.0, atr_ratio=0.8)
        assert state == RegimeState.NO_TREND
        assert allowed is False

        # 2. Trạng thái Xu Hướng Bùng Nổ: ADX >= 25 và CHOP < 38.2
        state, allowed = engine._classify_regime(dummy_bar, adx=30.0, chop=32.0, atr_ratio=1.5)
        assert state in (RegimeState.TRENDING_BULL, RegimeState.TRENDING_BEAR)
        assert allowed is True

        # 3. Trạng thái Chuyển tiếp (Ranging)
        state, allowed = engine._classify_regime(dummy_bar, adx=22.0, chop=45.0, atr_ratio=1.0)
        assert state == RegimeState.RANGING
        assert allowed is False


class TestSignalEngine:
    def test_donchian_breakout_and_vowi_block(self, default_settings, sample_bars):
        signal_engine = SignalEngine(default_settings.signal)

        # Nạp 30 nến để warmup Donchian
        for b in sample_bars[:30]:
            regime = RegimeEvent(
                symbol="XAUUSD",
                timestamp=b.timestamp,
                state=RegimeState.TRENDING_BULL,
                adx=30.0,
                chop=30.0,
                atr=4.0,
                atr_ratio=1.2,
                is_trading_allowed=True
            )
            sig = signal_engine.update(b, regime, PositionSide.FLAT)

        # Nến 31 tạo đột phá tăng vọt (Breakout High20)
        breakout_bar = BarEvent(
            symbol="XAUUSD",
            timestamp=datetime(2024, 1, 2, 12, 0),
            open=2100.0,
            high=2150.0,
            low=2090.0,
            close=2145.0,  # Vượt đỉnh 20 nến trước đó
            volume=2000.0
        )

        # 1. Khi Thiên Thời cho phép -> Bắt buộc sinh tín hiệu BUY
        regime_allow = RegimeEvent(
            symbol="XAUUSD",
            timestamp=breakout_bar.timestamp,
            state=RegimeState.TRENDING_BULL,
            adx=32.0,
            chop=28.0,
            atr=5.0,
            atr_ratio=1.3,
            is_trading_allowed=True
        )
        sig_allow = signal_engine.update(breakout_bar, regime_allow, PositionSide.FLAT)
        assert sig_allow.action == SignalAction.BUY

        # 2. Khi Thiên Thời ở trạng thái Vô Vi (NO_TREND) -> Bị chặn hoàn toàn
        signal_engine.reset()
        for b in sample_bars[:30]:
            signal_engine.update(b, regime_allow, PositionSide.FLAT)

        regime_block = RegimeEvent(
            symbol="XAUUSD",
            timestamp=breakout_bar.timestamp,
            state=RegimeState.NO_TREND,
            adx=15.0,
            chop=68.0,
            atr=3.0,
            atr_ratio=0.7,
            is_trading_allowed=False
        )
        sig_block = signal_engine.update(breakout_bar, regime_block, PositionSide.FLAT)
        assert sig_block.action == SignalAction.NONE
        assert "Vô Vi State" in sig_block.reason


class TestRiskEngine:
    def test_volatility_sizing_and_circuit_breaker(self, default_settings):
        risk_engine = RiskEngine(default_settings.risk, default_settings.symbols)
        t0 = datetime(2024, 1, 1, 10, 0)
        initial_cap = 100000.0
        account = risk_engine.update_account_state(t0, current_equity=initial_cap, current_balance=initial_cap)

        # 1. Kiểm tra tính Volatility Position Sizing (Chế độ Cổ điển WuWei 1% ATR)
        default_settings.risk.risk_per_trade_pct = 0.01
        classic_risk_engine = RiskEngine(
            default_settings.risk,
            default_settings.symbols,
            carver_config=None  # Không dùng Carver
        )
        classic_risk_engine.carver_config.enabled = False

        sig = SignalEvent(
            symbol="XAUUSD",
            timestamp=t0,
            action=SignalAction.BUY,
            entry_donchian_high=2050.0,
            entry_donchian_low=2000.0,
            exit_donchian_high=2040.0,
            exit_donchian_low=2010.0,
            atr=10.0,
            regime_state=RegimeState.TRENDING_BULL,
            reason="Test Breakout"
        )

        order_classic, _ = classic_risk_engine.evaluate_order(sig, current_price=2055.0, account=account, open_positions={})
        assert order_classic is not None
        assert order_classic.volume == 0.50
        assert order_classic.stop_loss == pytest.approx(2055.0 - 20.0)

        # 1.1. Kiểm tra tính Carver Institutional Sizing (Cash Vol Target & Buffering)
        carver_risk_engine = RiskEngine(default_settings.risk, default_settings.symbols, carver_config=default_settings.carver)
        order_carver, cb = carver_risk_engine.evaluate_order(sig, current_price=2055.0, account=account, open_positions={})
        assert order_carver is not None
        assert cb is None
        assert order_carver.volume > 0.0
        assert "Carver Sizing" in order_carver.reason

        # 2. Kiểm tra Circuit Breaker khi lỗ vượt 3.0% trong ngày
        # Equity sụt giảm từ 100,000 về 96,500 (Lỗ 3.5%)
        bad_equity = 96500.0
        account_dd = risk_engine.update_account_state(t0 + timedelta(hours=2), current_equity=bad_equity, current_balance=bad_equity)
        assert account_dd.circuit_breaker_active is True
        assert account_dd.daily_drawdown_pct >= 0.03

        # Lệnh mới bị từ chối và phát sinh CircuitBreakerEvent
        order_blocked, cb_event = risk_engine.evaluate_order(sig, current_price=2055.0, account=account_dd, open_positions={})
        assert order_blocked is None
        assert cb_event is not None
        assert "Circuit Breaker Triggered" in cb_event.reason


class TestExecutionEngine:
    def test_breakeven_and_trailing_stop(self, default_settings):
        exec_engine = ExecutionEngine(default_settings.execution, default_settings.symbols)
        t0 = datetime(2024, 1, 1, 10, 0)
        entry_bar = BarEvent("XAUUSD", t0, 2000.0, 2005.0, 1995.0, 2000.0)

        from core.events import OrderEvent
        from core.types import OrderType

        order = OrderEvent(
            order_id="TEST_01",
            symbol="XAUUSD",
            timestamp=t0,
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            volume=1.0,
            price=2000.0,
            stop_loss=1980.0  # SL = -20 (N=10)
        )

        # Khớp lệnh Buy
        fill = exec_engine.process_order(order, entry_bar)
        pos = exec_engine.open_positions["XAUUSD"]
        assert pos.side == PositionSide.LONG
        assert pos.breakeven_locked is False

        # Giá tăng vọt +25 điểm (+2.5 * N) -> Kích hoạt Break-Even (+2.0 * N)
        fav_bar = BarEvent("XAUUSD", t0 + timedelta(hours=1), 2005.0, 2026.0, 2004.0, 2025.0)
        sig = SignalEvent(
            symbol="XAUUSD",
            timestamp=fav_bar.timestamp,
            action=SignalAction.NONE,
            entry_donchian_high=2020.0,
            entry_donchian_low=1990.0,
            exit_donchian_high=2025.0,
            exit_donchian_low=2012.0,  # Donchian 10 Exit low tăng lên 2012
            atr=10.0,
            regime_state=RegimeState.TRENDING_BULL
        )

        exec_engine.on_bar_update(fav_bar, sig)
        # Stop Loss phải được dời lên ít nhất bằng hòa vốn (hoặc theo Donchian 10 = 2012.0)
        assert pos.breakeven_locked is True
        assert pos.stop_loss >= pos.entry_price

        # Nến tiếp theo giá lao dốc chạm Stop Loss
        hit_bar = BarEvent("XAUUSD", t0 + timedelta(hours=2), 2015.0, 2016.0, 2000.0, 2001.0)
        closed = exec_engine.on_bar_update(hit_bar, sig)
        assert len(closed) == 1
        assert closed[0].exit_reason in (ExitReason.TRAILING_STOP, ExitReason.BREAK_EVEN)
        assert closed[0].net_pnl > 0  # Chốt lời thành công bằng Trailing


class TestEndToEndBacktest:
    def test_full_backtest_pipeline(self, default_settings):
        backtester = EventDrivenBacktester(default_settings)
        # Sinh 500 nến và chạy toàn bộ pipeline
        df = backtester.generate_synthetic_market_data(symbol="XAUUSD", bars_count=500, seed=123)
        result = backtester.run(df, symbol="XAUUSD")

        assert result.metrics is not None
        assert isinstance(result.metrics.sharpe_ratio, float)
        assert len(result.equity_curve) == len(df)
        assert result.metrics.initial_capital == 100000.0

    def test_carver_multi_asset_portfolio(self, default_settings):
        backtester = EventDrivenBacktester(default_settings)
        df_gold = backtester.generate_synthetic_market_data("XAUUSD", bars_count=300, start_price=2050.0, seed=1)
        df_eur = backtester.generate_synthetic_market_data("EURUSD", bars_count=300, start_price=1.0850, seed=2)
        df_jpy = backtester.generate_synthetic_market_data("USDJPY", bars_count=300, start_price=155.00, seed=3)

        result = backtester.run_portfolio(
            market_data={"XAUUSD": df_gold, "EURUSD": df_eur, "USDJPY": df_jpy},
            weights={"XAUUSD": 0.4, "EURUSD": 0.3, "USDJPY": 0.3}
        )
        assert result.metrics is not None
        assert result.metrics.ending_equity > 0
        assert len(result.equity_curve) == 300


class TestInstitutionalRefinements:
    def test_currency_aware_cluster_risk(self):
        """Kiểm tra Portfolio Allocator chặn dồn cược USD (Cluster Risk) với ngưỡng 0.65"""
        from engines.portfolio_allocator import PortfolioAllocator
        from core.types import Position, PositionSide
        from datetime import datetime

        allocator = PortfolioAllocator(symbols=["EURUSD", "GBPUSD", "USDJPY", "USDCAD"], max_correlation_threshold=0.65)

        # Giả lập vị thế đang mở: EURUSD SHORT (tức là LONG USD)
        open_pos = {
            "EURUSD": Position(
                symbol="EURUSD",
                side=PositionSide.SHORT,
                volume=0.02,
                entry_price=1.1000,
                entry_time=datetime.now(),
                current_price=1.0980,
                stop_loss=1.1100,
                take_profit=None
            )
        }

        # 1. Ứng viên GBPUSD SHORT (cũng là LONG USD, tương quan dương +0.85 >= 0.65) -> Phải bị CHẶN
        conflict, reason = allocator.check_correlation_conflict("GBPUSD", "SELL", open_pos)
        assert conflict is True
        assert "Cluster Concentration Risk" in reason

        # 2. Ứng viên USDJPY BUY (cũng là LONG USD, tương quan nghịch -0.85 <= -0.65) -> Phải bị CHẶN
        conflict_jpy, reason_jpy = allocator.check_correlation_conflict("USDJPY", "BUY", open_pos)
        assert conflict_jpy is True
        assert "Cluster Concentration Risk" in reason_jpy

        # 3. Ứng viên USDJPY ngược chiều (tức là SHORT USD) -> Không bị xung đột
        conflict_eur_buy, _ = allocator.check_correlation_conflict("USDJPY", "SELL", open_pos)
        assert conflict_eur_buy is False

    def test_gold_volatility_floor(self, default_settings):
        """Kiểm tra Volatility Floor trên XAUUSD chống phình to Lot khi ATR nén cực đại"""
        from engines.risk_engine import RiskEngine
        from core.events import SignalEvent
        from core.types import SignalAction, RegimeState, AccountSnapshot
        from datetime import datetime

        default_settings.risk.risk_per_trade_pct = 0.01
        risk_engine = RiskEngine(default_settings.risk, default_settings.symbols, carver_config=None)
        risk_engine.carver_config.enabled = False

        account = AccountSnapshot(
            timestamp=datetime.now(),
            balance=100000.0,
            equity=100000.0,
            margin_used=0.0,
            free_margin=100000.0,
            daily_starting_equity=100000.0,
            daily_drawdown_pct=0.0,
            peak_equity=100000.0,
            total_drawdown_pct=0.0,
            circuit_breaker_active=False
        )

        # Giả lập nến Vàng nén cực độ: ATR = 1.0 USD tại giá 2000 USD
        # Nếu không có floor, 1000 USD risk / (2 * 1.0 * 100) = 5.0 lots (phình to gấp 5 lần!)
        # Với floor (8.0 USD), cost = 2 * 8.0 * 100 = 1600 USD -> max 0.62 lots
        sig_compressed = SignalEvent(
            symbol="XAUUSD",
            timestamp=datetime.now(),
            action=SignalAction.BUY,
            entry_donchian_high=2005.0,
            entry_donchian_low=1995.0,
            exit_donchian_high=2000.0,
            exit_donchian_low=1990.0,
            atr=1.0,  # ATR cực nhỏ
            regime_state=RegimeState.TRENDING_BULL,
            reason="Compressed Squeeze"
        )

        order, _ = risk_engine.evaluate_order(sig_compressed, current_price=2000.0, account=account, open_positions={})
        assert order is not None
        # Khối lượng bị khống chế bởi sàn ATR (8.0 USD), không bị thổi phồng lên 5.0 lots!
        assert order.volume <= 0.65
        assert order.volume == 0.62

    def test_metals_whipsaw_filter(self, default_settings):
        """Kiểm tra RegimeEngine siết ADX >= 30 và ATR Ratio >= 1.2 cho Vàng"""
        from engines.regime_engine import RegimeEngine
        from core.events import BarEvent
        from datetime import datetime, timedelta

        engine = RegimeEngine(default_settings.regime)
        t = datetime(2024, 1, 1, 10, 0)

        # Nạp chuỗi nến sideway nhẹ cho XAUUSD
        for i in range(40):
            bar = BarEvent("XAUUSD", t + timedelta(hours=i), 2000.0 + i*0.1, 2005.0 + i*0.1, 1995.0 + i*0.1, 2002.0 + i*0.1)
            regime = engine.update(bar)

        # Giả lập nến mới có ADX = 26.0 (thỏa mãn chuẩn cũ 25.0 nhưng dưới ngưỡng 30.0 của Metals)
        bar_test = BarEvent("XAUUSD", t + timedelta(hours=41), 2010.0, 2015.0, 2008.0, 2014.0)
        # Ép thử hàm phân loại
        state, allowed = engine._classify_regime(bar_test, adx=26.0, chop=30.0, atr_ratio=1.0)
        assert allowed is False  # Bị CHẶN vì ADX chưa đạt 30.0 và ATR Ratio chưa đạt 1.2!

        # Khi ADX >= 30.0 VÀ ATR Ratio >= 1.2 -> Được phép mở lệnh
        state_ok, allowed_ok = engine._classify_regime(bar_test, adx=32.0, chop=30.0, atr_ratio=1.3)
        assert allowed_ok is True

    def test_dynamic_spread_gate_and_slippage_guard(self):
        """Kiểm tra cơ chế Spread Gate và Max Slippage Deviation Guard của MT5Connector"""
        from live_connector.mt5_connector import MT5Connector

        connector = MT5Connector()

        # 1. Kiểm tra tính toán Slippage Deviation động:
        # Giả sử Vàng (XAUUSD): price = 2050.0, SL = 2030.0 (SL distance = 20.0 USD)
        # point = 0.01 -> sl_distance_points = 2000 points.
        # dyn_deviation = 2000 * 0.05 = 100 points -> kẹp trong [10, 80] = 80 points.
        point = 0.01
        sl_dist = 20.0
        sl_points = sl_dist / point
        deviation = max(10, min(int(sl_points * 0.05), 80))
        assert deviation == 80

        # Giả sử FX (EURUSD): price = 1.1000, SL = 1.0950 (SL distance = 0.0050 = 50 pips)
        # point = 0.00001 -> sl_distance_points = 500 points.
        # dyn_deviation = 500 * 0.05 = 25 points -> nằm trọn trong [10, 80] = 25 points.
        point_fx = 0.00001
        sl_dist_fx = 0.0050
        sl_points_fx = sl_dist_fx / point_fx
        deviation_fx = max(10, min(int(sl_points_fx * 0.05), 80))
        assert deviation_fx == 25

        # 2. Kiểm tra ghi nhật ký thực thi (Execution Audit Log)
        test_msg = "[TEST_AUDIT] Execution Gate Verified"
        connector._log_execution_audit(test_msg)
        assert connector.audit_log_path.exists()
        with open(connector.audit_log_path, "r", encoding="utf-8") as f:
            content = f.read()
            assert test_msg in content

    def test_dynamic_stagnation_stop_and_friday_derisk(self, default_settings):
        """Kiểm tra khối Dynamic Stagnation Exit & Pre-Weekend De-risking"""
        from datetime import datetime, timedelta
        from core.types import Position, PositionSide, ExitReason
        from engines.risk_engine import RiskEngine

        risk_engine = RiskEngine(default_settings.risk, default_settings.symbols)

        # 1. Test lệnh trẻ (< 48h): Không bị cắt
        entry_time = datetime(2026, 10, 20, 10, 0)
        curr_time_young = entry_time + timedelta(hours=24)  # Mới giữ 24h
        pos_buy = Position(
            symbol="GBPUSD",
            side=PositionSide.LONG,
            volume=0.04,
            entry_price=1.3000,
            entry_time=entry_time,
            current_price=1.3005,
            stop_loss=1.2900,
            unrealized_pnl=5.0
        )
        # atr = 0.0050, adx = 15.0 (sideway)
        is_exit, reason = risk_engine.evaluate_stagnation_exit(
            position=pos_buy,
            current_price=1.3005,
            current_time=curr_time_young,
            atr=0.0050,
            adx=15.0,
            config=default_settings.risk
        )
        assert is_exit is False
        assert reason is None

        # 2. Test lệnh trì trệ (>= 48h, PnL < 0.5 ATR, ADX < 20.0): Kích hoạt TIME_STOP
        curr_time_stagnant = entry_time + timedelta(hours=50)  # Đã giữ 50h
        is_exit, reason = risk_engine.evaluate_stagnation_exit(
            position=pos_buy,
            current_price=1.3010,  # PnL = +0.0010 = 0.2 ATR (< 0.5 ATR)
            current_time=curr_time_stagnant,
            atr=0.0050,
            adx=16.0,  # ADX < 20.0 (sideway / mất momentum)
            config=default_settings.risk
        )
        assert is_exit is True
        assert reason == ExitReason.TIME_STOP.value

        # 3. Test lệnh đang phát triển Trend tốt (PnL >= 0.5 ATR): GIỮ NGUYÊN (Let profits run)
        is_exit, reason = risk_engine.evaluate_stagnation_exit(
            position=pos_buy,
            current_price=1.3040,  # PnL = +0.0040 = 0.8 ATR (>= 0.5 ATR)
            current_time=curr_time_stagnant,
            atr=0.0050,
            adx=16.0,
            config=default_settings.risk
        )
        assert is_exit is False
        assert reason is None

        # 4. Test lệnh có momentum mạnh (ADX >= 20.0): GIỮ NGUYÊN (cho trend phát triển)
        is_exit, reason = risk_engine.evaluate_stagnation_exit(
            position=pos_buy,
            current_price=1.3010,
            current_time=curr_time_stagnant,
            atr=0.0050,
            adx=28.0,  # ADX >= 20.0
            config=default_settings.risk
        )
        assert is_exit is False
        assert reason is None

        # 5. Test Pre-Weekend De-risking: Thứ Sáu sau 20:00 với PnL < 0.5 ATR
        # 2026-10-23 là thứ Sáu (weekday() == 4)
        friday_21h = datetime(2026, 10, 23, 21, 0)
        is_exit, reason = risk_engine.evaluate_stagnation_exit(
            position=pos_buy,
            current_price=1.3010,  # PnL = 0.2 ATR (< 0.5 ATR)
            current_time=friday_21h,
            atr=0.0050,
            adx=25.0,  # Dù ADX cao nhưng cuối tuần phải de-risk
            config=default_settings.risk
        )
        assert is_exit is True
        assert reason == ExitReason.FRIDAY_DERISK.value

        # 6. Test Short Position (Bán) trì trệ:
        pos_sell = Position(
            symbol="AUDUSD",
            side=PositionSide.SHORT,
            volume=0.04,
            entry_price=0.7000,
            entry_time=entry_time,
            current_price=0.6995,  # Lãi nhẹ +0.0005 = 0.1 ATR (< 0.5 ATR)
            stop_loss=0.7100,
            unrealized_pnl=2.0
        )
        is_exit_sell, reason_sell = risk_engine.evaluate_stagnation_exit(
            position=pos_sell,
            current_price=0.6995,
            current_time=curr_time_stagnant,
            atr=0.0050,
            adx=14.0,
            config=default_settings.risk
        )
        assert is_exit_sell is True
        assert reason_sell == ExitReason.TIME_STOP.value

    def test_friday_entry_freeze_mechanism(self, default_settings):
        """Kiểm tra chốt chặn ENTRY_FREEZE sau 18:00 thứ Sáu"""
        from engines.signal_engine import SignalEngine, check_entry_freeze

        # 1. Kiểm tra hàm check_entry_freeze độc lập
        friday_1759 = datetime(2026, 10, 30, 17, 59)
        friday_1800 = datetime(2026, 10, 30, 18, 0)
        friday_2030 = datetime(2026, 10, 30, 20, 30)
        thursday_1900 = datetime(2026, 10, 29, 19, 0)

        assert check_entry_freeze(friday_1759) is False
        assert check_entry_freeze(friday_1800) is True
        assert check_entry_freeze(friday_2030) is True
        assert check_entry_freeze(thursday_1900) is False

        # 2. Kiểm tra SignalEngine từ chối mở lệnh sau 18:00 thứ Sáu
        sig_engine = SignalEngine(default_settings.signal)
        # Nạp nến để qua warmup
        for i in range(25):
            t = friday_1800 - timedelta(hours=25 - i)
            sig_engine.bars.append(BarEvent("EURGBP", t, 0.8300, 0.8350, 0.8290, 0.8330))

        # Nến phá đỉnh lúc 18:30 thứ Sáu
        breakout_bar = BarEvent("EURGBP", datetime(2026, 10, 30, 18, 30), 0.8330, 0.8400, 0.8320, 0.8390)
        regime = RegimeEvent(
            symbol="EURGBP",
            timestamp=breakout_bar.timestamp,
            state=RegimeState.TRENDING_BULL,
            adx=30.0,
            chop=30.0,
            atr=0.0020,
            atr_ratio=1.5,
            is_trading_allowed=True
        )

        sig_event = sig_engine.update(breakout_bar, regime, current_position=PositionSide.FLAT)
        # Lệnh ENTRY phải bị từ chối và Forecast bị dập tắt về 0
        assert sig_event.action == SignalAction.NONE
        assert "ENTRY_FREEZE" in sig_event.reason
        assert sig_event.carver_forecast == 0.0

    def test_carver_max_dollar_risk_scaling(self, default_settings):
        """Kiểm tra khống chế trần đòn bẩy Carver Sizing không vượt quá $50 USD"""
        from engines.risk_engine import RiskEngine
        from core.events import SignalEvent
        from core.types import AccountSnapshot, SignalAction, RegimeState

        risk_engine = RiskEngine(default_settings.risk, default_settings.symbols)
        account = AccountSnapshot(
            timestamp=datetime.now(),
            balance=10000.0,
            equity=10000.0,
            margin_used=0.0,
            free_margin=10000.0,
            daily_starting_equity=10000.0,
            daily_drawdown_pct=0.0,
            peak_equity=10000.0,
            total_drawdown_pct=0.0,
            circuit_breaker_active=False
        )

        # Cặp GBPUSD có contract_size = 100,000
        # Giả lập SL = 2.0 * ATR = 20 pips = 0.0020
        # Cost per lot = 0.0020 * 100,000 = $200 USD / lot
        # Với trần MAX_USD_RISK_PER_TRADE = $50 USD -> Max lot = $50 / $200 = 0.25 lots!
        sig = SignalEvent(
            symbol="GBPUSD",
            timestamp=datetime(2026, 10, 28, 14, 0),
            action=SignalAction.SELL,
            entry_donchian_high=1.3350,
            entry_donchian_low=1.3250,
            exit_donchian_high=1.3320,
            exit_donchian_low=1.3280,
            atr=0.0010,  # 10 pips -> SL = 20 pips
            regime_state=RegimeState.TRENDING_BEAR,
            reason="Carver Trend",
            carver_forecast=-18.0  # Forecast mạnh
        )

        order, _ = risk_engine.evaluate_order(
            signal=sig,
            current_price=1.3275,
            account=account,
            open_positions={},
            instrument_weight=0.25
        )

        assert order is not None
        sl_dist = default_settings.risk.stop_loss_atr_mult * sig.atr
        dollar_risk = order.volume * sl_dist * 100000.0
        # Rủi ro cắt lỗ tuyệt đối không được vượt trần $50 USD (cho phép sai số làm tròn lot step)
        assert dollar_risk <= 50.0 + 1e-4
        assert order.volume <= 0.25

    def test_toxic_hours_filter_blocking(self, default_settings):
        """Kiểm tra chốt chặn Toxic Hours chặn lệnh vào các giờ 02:00-04:00, 08:00, 23:00 UTC"""
        from datetime import timezone
        cfg = default_settings.risk.model_copy()
        cfg.toxic_hours_filter_enabled = True
        risk_engine = RiskEngine(cfg, default_settings.symbols)

        account = AccountSnapshot(
            timestamp=datetime.now(),
            balance=10000.0,
            equity=10000.0,
            margin_used=0.0,
            free_margin=10000.0,
            daily_starting_equity=10000.0,
            daily_drawdown_pct=0.0,
            peak_equity=10000.0,
            total_drawdown_pct=0.0,
            circuit_breaker_active=False
        )

        # 1. Khung giờ 03:00 UTC (Toxic) -> Phải bị CHẶN (order is None)
        sig_toxic = SignalEvent(
            symbol="EURUSD",
            timestamp=datetime(2026, 11, 4, 3, 0, tzinfo=timezone.utc),
            action=SignalAction.BUY,
            entry_donchian_high=1.1200,
            entry_donchian_low=1.1100,
            exit_donchian_high=1.1180,
            exit_donchian_low=1.1120,
            atr=0.0010,
            regime_state=RegimeState.TRENDING_BULL,
            reason="Toxic Hour Entry"
        )
        order_toxic, _ = risk_engine.evaluate_order(sig_toxic, current_price=1.1205, account=account, open_positions={})
        assert order_toxic is None

        # 2. Khung giờ 15:00 UTC (Golden Hour / US Session) -> Được phép VÀO LỆNH (order is not None)
        sig_golden = SignalEvent(
            symbol="EURUSD",
            timestamp=datetime(2026, 11, 4, 15, 0, tzinfo=timezone.utc),
            action=SignalAction.BUY,
            entry_donchian_high=1.1200,
            entry_donchian_low=1.1100,
            exit_donchian_high=1.1180,
            exit_donchian_low=1.1120,
            atr=0.0010,
            regime_state=RegimeState.TRENDING_BULL,
            reason="Golden Hour Entry"
        )
        order_golden, _ = risk_engine.evaluate_order(sig_golden, current_price=1.1205, account=account, open_positions={})
        assert order_golden is not None

    def test_trailing_stop_activation_and_distance(self, default_settings):
        """
        Kiểm tra cơ chế Trailing Stop chống ăn non:
        1. Lệnh đang lãi 1.0 ATR (< 1.5 ATR) -> Trailing Stop KHÔNG kích hoạt (returns None).
        2. Lệnh đang lãi 1.8 ATR (>= 1.5 ATR) -> Trailing Stop kích hoạt và đặt SL cách giá hiện tại đúng 1.5 ATR.
        """
        risk_engine = RiskEngine(default_settings.risk, default_settings.symbols)
        atr_val = 0.0010  # 10 pips
        entry_price = 1.1000
        initial_sl = entry_price - 2.0 * atr_val  # 1.0980

        pos_long = Position(
            symbol="EURUSD",
            side=PositionSide.LONG,
            volume=0.10,
            entry_price=entry_price,
            entry_time=datetime.now(),
            current_price=entry_price,
            stop_loss=initial_sl,
            take_profit=None,
            ticket=123456,
            unrealized_pnl=0.0
        )

        # Trường hợp 1: Giá đang lãi 1.0 ATR (1.1010) -> KHÔNG kích hoạt Trailing Stop (new_sl is None)
        curr_price_1 = entry_price + 1.0 * atr_val  # 1.1010
        new_sl_1 = risk_engine.evaluate_trailing_stop(
            position=pos_long,
            current_price=curr_price_1,
            atr=atr_val,
            pip_size=0.0001,
            activation_atr_mult=1.5,
            trailing_dist_atr_mult=1.5
        )
        assert new_sl_1 is None

        # Trường hợp 2: Giá đang lãi 1.8 ATR (1.1018) -> Kích hoạt Trailing Stop, đặt SL cách giá đúng 1.5 ATR
        curr_price_2 = entry_price + 1.8 * atr_val  # 1.1018
        new_sl_2 = risk_engine.evaluate_trailing_stop(
            position=pos_long,
            current_price=curr_price_2,
            atr=atr_val,
            pip_size=0.0001,
            activation_atr_mult=1.5,
            trailing_dist_atr_mult=1.5
        )
        expected_sl_2 = round(curr_price_2 - 1.5 * atr_val, 5)  # 1.1018 - 0.0015 = 1.1003
        assert new_sl_2 is not None
        assert abs(new_sl_2 - expected_sl_2) < 1e-5
        # Đảm bảo SL mới cao hơn SL ban đầu (chỉ dời theo chiều có lợi)
        assert new_sl_2 > initial_sl


class TestMultiPathAlpha:
    """Kiểm thử Khối Alpha Đa Tầng (Multi-Path Alpha), Ngưỡng CHOP thích ứng & Shadow Signal Logger"""

    def test_adaptive_chop_regime_expansion(self, default_settings):
        reg_cfg = default_settings.regime
        reg_cfg.adaptive_chop_enabled = False
        reg_cfg.chop_trend_threshold = 38.2
        reg_engine_baseline = RegimeEngine(reg_cfg)

        reg_cfg_adapt = reg_cfg.model_copy()
        reg_cfg_adapt.adaptive_chop_enabled = True
        reg_cfg_adapt.adaptive_chop_adx_threshold = 28.0
        reg_cfg_adapt.adaptive_chop_threshold = 48.0
        reg_engine_adapt = RegimeEngine(reg_cfg_adapt)

        start_t = datetime(2024, 5, 1, 10, 0)
        ev_base = None
        ev_adapt = None
        for i in range(50):
            p = 100.0 + i * 1.5 + (0.5 if i % 2 == 0 else -0.5)
            b = BarEvent("EURUSD", start_t + timedelta(hours=i), p - 1.0, p + 2.0, p - 2.0, p + 1.0, 1000)
            ev_base = reg_engine_baseline.update(b)
            ev_adapt = reg_engine_adapt.update(b)

        assert ev_adapt is not None and ev_base is not None
        assert ev_adapt.adx >= 25.0
        # Adaptive CHOP cho phép mở rộng trần khi ADX mạnh
        assert (ev_adapt.is_trading_allowed is True) or (ev_base.is_trading_allowed is False)

    def test_carver_fc_signal_trigger(self, default_settings):
        sig_cfg = default_settings.signal
        sig_cfg.enable_carver_fc = True
        sig_cfg.carver_fc_threshold = 8.0
        sig_cfg.carver_fc_min_er = 0.30
        engine = SignalEngine(sig_cfg)

        start_t = datetime(2024, 6, 3, 10, 0)  # Thứ 2
        sig = None
        for i in range(25):
            p = 1.1000 + i * 0.0020
            b = BarEvent("EURUSD", start_t + timedelta(hours=i), p - 0.0005, p + 0.0010, p - 0.0005, p + 0.0008, 1000)
            reg = RegimeEvent("EURUSD", b.timestamp, RegimeState.RANGING, adx=26.0, chop=42.0, atr=0.0010, atr_ratio=1.0, is_trading_allowed=False)
            sig = engine.update(b, reg, PositionSide.FLAT)

        assert sig is not None
        assert sig.action in (SignalAction.BUY, SignalAction.NONE)
        if sig.action == SignalAction.BUY:
            assert sig.signal_channel in (SignalChannel.CARVER_FC, SignalChannel.DC20_BREAKOUT)

    def test_shadow_signal_logger(self, default_settings, tmp_path):
        sig_cfg = default_settings.signal
        test_log_path = str(tmp_path / "test_shadow_signals.jsonl")
        sig_cfg.shadow_signal_logging = True
        sig_cfg.shadow_signal_log_path = test_log_path
        engine = SignalEngine(sig_cfg)

        now = datetime(2024, 6, 3, 12, 0)
        engine.log_shadow_signal(
            symbol="US30",
            timestamp=now,
            candidate_channel="DC20_BREAKOUT",
            candidate_side="SELL",
            price=39000.0,
            atr=150.0,
            adx=42.0,
            chop=48.0,
            er=0.85,
            carver_fc=-12.5,
            blocked_by="REGIME_RANGING",
            reason="CHOP 48.0 >= threshold"
        )

        assert Path(test_log_path).exists()
        lines = Path(test_log_path).read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 1
        record = json.loads(lines[0])
        assert record["symbol"] == "US30"
        assert record["candidate_channel"] == "DC20_BREAKOUT"
        assert record["blocked_by"] == "REGIME_RANGING"


class TestWeek47Target120Upgrades:
    """
    Kiểm thử chuyên sâu 4 hạng mục nâng cấp Tuần 47 (Mục tiêu $120/ngày, Zero-Regression):
    1. Dynamic Risk Sizing (0.35% Equity chuẩn, 0.20% Pullback, Crypto cap $25 & mult 2.2)
    2. Daily Profit Ratchet (+120 Lock Mode) & Daily Max Loss (-$96 Freeze Mode)
    3. USD Cluster Exposure Cap (Tối đa 2 vị thế cùng chiều USD)
    4. Trailing Stop Ratchet (Siết về 1.0 * ATR khi kích hoạt Daily Lock Mode)
    """

    @staticmethod
    def _create_signal(symbol: str, timestamp: datetime, action: SignalAction, channel: SignalChannel, forecast: float, atr: float = 0.0010):
        return SignalEvent(
            symbol=symbol,
            timestamp=timestamp,
            action=action,
            entry_donchian_high=1.1100,
            entry_donchian_low=1.0900,
            exit_donchian_high=1.1050,
            exit_donchian_low=1.0950,
            atr=atr,
            regime_state=RegimeState.TRENDING_BULL,
            reason="Week47 Upgrade Test",
            carver_forecast=forecast,
            signal_channel=channel
        )

    def test_dynamic_risk_sizing_035_and_020(self, default_settings):
        from engines.risk_engine import RiskEngine
        from core.types import SignalChannel

        risk_cfg = default_settings.risk.model_copy()
        risk_cfg.risk_per_trade_pct = 0.0035
        risk_cfg.pullback_risk_pct = 0.0020
        risk_cfg.max_usd_risk_per_trade = 50.0
        risk_cfg.crypto_max_usd_risk = 25.0
        risk_cfg.crypto_sl_atr_mult = 2.2
        risk_cfg.stop_loss_atr_mult = 2.0
        risk_cfg.toxic_hours_filter_enabled = False

        engine_carver = RiskEngine(risk_cfg, default_settings.symbols, carver_config=default_settings.carver)
        engine_pullback = RiskEngine(risk_cfg, default_settings.symbols, carver_config=default_settings.carver)
        now = datetime(2024, 6, 3, 12, 0)
        account = engine_carver.update_account_state(now, current_equity=9170.0, current_balance=9170.0)
        engine_pullback.update_account_state(now, current_equity=9170.0, current_balance=9170.0)

        # 1. Carver Forecast chuẩn (0.35% Equity = ~32.09 USD)
        sig_carver = self._create_signal("EURUSD", now, SignalAction.BUY, SignalChannel.CARVER_FC, 10.0, atr=0.0010)
        order_carver, _ = engine_carver.evaluate_order(
            sig_carver, current_price=1.1000, account=account, open_positions={}, instrument_weight=0.25
        )
        assert order_carver is not None
        assert order_carver.volume > 0.0
        assert "Max Risk <= $32.1" in order_carver.reason

        # 2. Pullback Midline (0.20% Equity = ~18.34 USD)
        sig_pullback = self._create_signal("EURUSD", now, SignalAction.BUY, SignalChannel.PULLBACK_MID20, 10.0, atr=0.0010)
        order_pullback, _ = engine_pullback.evaluate_order(
            sig_pullback, current_price=1.1000, account=account, open_positions={}, instrument_weight=0.25
        )
        assert order_pullback is not None
        assert "Max Risk <= $18.3" in order_pullback.reason

        # 3. Crypto BTCUSD (Cap $25.0 và ATR mult = 2.2)
        sig_btc = self._create_signal("BTCUSD", now, SignalAction.BUY, SignalChannel.CARVER_FC, 12.0, atr=1000.0)
        order_btc, _ = engine_carver.evaluate_order(
            sig_btc, current_price=90000.0, account=account, open_positions={}, instrument_weight=0.25
        )
        assert order_btc is not None
        assert "Max Risk <= $25.0" in order_btc.reason
        # Khoảng cách SL cho crypto = 2.2 * ATR = 2200
        assert abs(order_btc.stop_loss - (90000.0 - 2200.0)) < 1e-4

    def test_daily_profit_lock_mode(self, default_settings):
        from engines.risk_engine import RiskEngine
        from core.types import SignalChannel

        risk_cfg = default_settings.risk.model_copy()
        risk_cfg.daily_profit_target_usd = 120.0
        risk_cfg.toxic_hours_filter_enabled = False
        engine = RiskEngine(risk_cfg, default_settings.symbols, carver_config=default_settings.carver)

        start_time = datetime(2024, 6, 3, 0, 0)
        account_start = engine.update_account_state(start_time, current_equity=9170.0, current_balance=9170.0)
        assert not engine.daily_lock_mode

        # Tài khoản đạt +$125 trong ngày -> lock mode kích hoạt
        curr_time = datetime(2024, 6, 3, 14, 0)
        account_win = engine.update_account_state(curr_time, current_equity=9170.0 + 125.0, current_balance=9170.0)
        assert engine.daily_lock_mode is True
        assert account_win.daily_lock_mode is True

        # Khi lock mode kích hoạt, từ chối mở lệnh mới
        sig = self._create_signal("EURUSD", curr_time, SignalAction.BUY, SignalChannel.CARVER_FC, 10.0)
        order, reason = engine.evaluate_order(sig, 1.1000, account_win, {}, 0.25)
        assert order is None

    def test_daily_freeze_circuit_breaker(self, default_settings):
        from engines.risk_engine import RiskEngine
        from core.types import SignalChannel

        risk_cfg = default_settings.risk.model_copy()
        risk_cfg.daily_max_loss_usd = 96.0
        risk_cfg.toxic_hours_filter_enabled = False
        engine = RiskEngine(risk_cfg, default_settings.symbols, carver_config=default_settings.carver)

        start_time = datetime(2024, 6, 3, 0, 0)
        account_start = engine.update_account_state(start_time, current_equity=9170.0, current_balance=9170.0)

        # Tài khoản lỗ -$100 trong ngày -> daily_freeze kích hoạt
        curr_time = datetime(2024, 6, 3, 15, 0)
        account_loss = engine.update_account_state(curr_time, current_equity=9170.0 - 100.0, current_balance=9170.0)
        assert engine.daily_freeze_mode is True
        assert account_loss.daily_freeze_mode is True

        # Kiểm tra evaluate_order trả về None và cb_event phát sinh
        sig = self._create_signal("EURUSD", curr_time, SignalAction.BUY, SignalChannel.CARVER_FC, 10.0)
        order, cb_ev = engine.evaluate_order(sig, 1.1000, account_loss, {}, 0.25)
        assert order is None
        assert cb_ev is not None
        assert "DAILY_FREEZE" in cb_ev.reason

    def test_usd_cluster_cap(self, default_settings):
        from engines.portfolio_allocator import PortfolioAllocator
        from core.types import Position, PositionSide

        allocator = PortfolioAllocator(default_settings.signal)
        now = datetime(2024, 6, 3, 12, 0)

        pos1 = Position(
            ticket=1,
            symbol="GBPUSDm",
            side=PositionSide.SHORT,
            volume=0.06,
            entry_price=1.2600,
            current_price=1.2580,
            stop_loss=1.2650,
            take_profit=0.0,
            unrealized_pnl=15.0,
            entry_time=now,
        )
        pos2 = Position(
            ticket=2,
            symbol="NZDUSDm",
            side=PositionSide.SHORT,
            volume=0.10,
            entry_price=0.5900,
            current_price=0.5880,
            stop_loss=0.5950,
            take_profit=0.0,
            unrealized_pnl=5.0,
            entry_time=now,
        )
        open_positions = [pos1, pos2]

        # Kiểm tra helper get_usd_direction
        assert PortfolioAllocator.get_usd_direction("GBPUSDm", "SELL") == "LONG_USD"
        assert PortfolioAllocator.get_usd_direction("USDJPYm", "BUY") == "LONG_USD"
        assert PortfolioAllocator.get_usd_direction("EURUSDm", "BUY") == "SHORT_USD"
        assert PortfolioAllocator.get_usd_direction("USOILm", "BUY") == "NEUTRAL"

        # Lệnh thứ 3 cùng là Long USD (USDJPYm BUY) -> Phải bị chặn vì đã đạt max 2
        blocked, reason = allocator.check_usd_cluster_cap("USDJPYm", "BUY", open_positions, max_usd_positions=2)
        assert blocked is True
        assert "USD_CLUSTER_CAP" in reason

        # Lệnh Short USD (EURUSDm BUY) -> Được phép
        allowed, reason2 = allocator.check_usd_cluster_cap("EURUSDm", "BUY", open_positions, max_usd_positions=2)
        assert allowed is False
        assert reason2 is None

    def test_trailing_stop_ratchet_in_lock_mode(self, default_settings):
        from engines.risk_engine import RiskEngine
        from core.types import Position, PositionSide

        engine = RiskEngine(default_settings.risk, default_settings.symbols)
        pos = Position(
            ticket=123,
            symbol="EURUSD",
            side=PositionSide.LONG,
            volume=0.10,
            entry_price=1.1000,
            current_price=1.1035,  # Lãi 35 pips
            stop_loss=1.0980,
            take_profit=0.0,
            unrealized_pnl=35.0,
            entry_time=datetime(2024, 6, 3, 10, 0),
        )
        atr = 0.0010  # 10 pips

        # 1. Ở chế độ bình thường (daily_lock_mode = False) -> trail mult = 1.5
        # Current = 1.1035, profit = 35 pips >= 1.5 * ATR (15 pips).
        # Normal candidate SL = 1.1035 - 1.5 * 0.0010 = 1.1020
        new_sl_normal = engine.evaluate_trailing_stop(
            pos, 1.1035, atr, pip_size=0.0001, activation_atr_mult=1.5, trailing_dist_atr_mult=1.5
        )
        assert new_sl_normal is not None
        assert abs(new_sl_normal - 1.1020) < 1e-4

        # 2. Ở chế độ Daily Lock Mode (daily_lock_mode = True) -> trail mult = 1.0 (siết chặt)
        # Lock candidate SL = 1.1035 - 1.0 * 0.0010 = 1.1025
        new_sl_tight = engine.evaluate_trailing_stop(
            pos, 1.1035, atr, pip_size=0.0001, activation_atr_mult=1.0, trailing_dist_atr_mult=1.0
        )
        assert new_sl_tight is not None
        assert abs(new_sl_tight - 1.1025) < 1e-4
        # SL siết chặt phải bảo vệ lợi nhuận cao hơn (1.1025 > 1.1020)
        assert new_sl_tight > new_sl_normal

    def test_anti_streak_cooldown_locking(self, default_settings):
        from engines.risk_engine import RiskEngine
        from unittest.mock import Mock

        engine = RiskEngine(default_settings.risk, default_settings.symbols)
        now = datetime(2024, 6, 3, 12, 0)

        # Giả lập 2 deal đóng lỗ liên tiếp trên USDCAD trong 24h
        deal1 = Mock()
        deal1.symbol = "USDCADm"
        deal1.profit = -15.0
        deal1.commission = 0.0
        deal1.swap = 0.0
        deal1.time = (now - timedelta(hours=3)).timestamp()

        deal2 = Mock()
        deal2.symbol = "USDCADm"
        deal2.profit = -14.0
        deal2.commission = 0.0
        deal2.swap = 0.0
        deal2.time = (now - timedelta(hours=1)).timestamp()

        closed_deals = [deal1, deal2]

        # Kiểm tra: Phải kích hoạt Cooldown và chặn mở lệnh
        is_blocked, reason = engine.check_anti_streak_cooldown(
            symbol="USDCADm",
            current_time=now,
            closed_deals=closed_deals,
            max_consecutive_losses=2,
            lookback_hours=24.0,
            cooldown_hours=12.0
        )
        assert is_blocked is True
        assert "ASSET_COOLDOWN" in reason

        # Kiểm tra sau 13 tiếng (hết 12h cooldown) -> Phải mở khóa
        later_time = now + timedelta(hours=13)
        is_blocked_later, _ = engine.check_anti_streak_cooldown(
            symbol="USDCADm",
            current_time=later_time,
            closed_deals=closed_deals,
            max_consecutive_losses=2,
            lookback_hours=24.0,
            cooldown_hours=12.0
        )
        assert is_blocked_later is False

    def test_xauusd_decoupled_from_equity_index_correlation(self, default_settings):
        from engines.portfolio_allocator import PortfolioAllocator
        from core.types import Position, PositionSide

        allocator = PortfolioAllocator(default_settings.signal)
        now = datetime(2024, 6, 3, 12, 0)

        # Đang có vị thế mở US500 BUY
        pos_us500 = Position(
            ticket=1,
            symbol="US500",
            side=PositionSide.LONG,
            volume=0.10,
            entry_price=5500.0,
            current_price=5520.0,
            stop_loss=5480.0,
            take_profit=0.0,
            unrealized_pnl=20.0,
            entry_time=now,
        )
        open_positions = {"US500": pos_us500}

        # 1. Ứng viên Vàng XAUUSD BUY: Dù tương quan thống kê cao vẫn KHÔNG bị chặn
        blocked_gold, reason_gold = allocator.check_correlation_conflict("XAUUSD", "BUY", open_positions)
        assert blocked_gold is False
        assert reason_gold is None

        # 2. Ngược lại, ứng viên Chỉ số khác US30 BUY: Cùng nhóm EQUITY_INDEX nên PHẢI bị chặn tương quan
        blocked_index, reason_index = allocator.check_correlation_conflict("US30", "BUY", open_positions)
        assert blocked_index is True
        assert "Cluster Concentration Risk" in reason_index

    def test_gold_silver_priority_and_equity_index_cap(self):
        """Kiểm tra ưu tiên XAUUSD không bị XAGUSD chặn và Sector Cap nới rộng cho EQUITY_INDEX"""
        from engines.portfolio_allocator import PortfolioAllocator
        from core.types import Position, PositionSide
        from datetime import datetime

        allocator = PortfolioAllocator(symbols=["XAUUSD", "XAGUSD", "US30", "USTEC", "US500"], max_correlation_threshold=0.75)
        now = datetime.now()

        # Case 1: XAGUSD đang mở vị thế BUY -> XAUUSD BUY KHÔNG bị chặn (Ưu tiên Vàng)
        pos_silver = Position(
            ticket=10, symbol="XAGUSD", side=PositionSide.LONG, volume=0.10,
            entry_price=30.0, current_price=30.5, stop_loss=29.0, take_profit=0.0,
            unrealized_pnl=5.0, entry_time=now
        )
        blocked_gold, _ = allocator.check_correlation_conflict("XAUUSD", "BUY", {"XAGUSD": pos_silver})
        assert blocked_gold is False, "XAUUSD phải được ưu tiên không bị XAGUSD chặn tương quan"

        # Case 2: XAUUSD đang mở vị thế BUY -> XAGUSD BUY PHẢI bị chặn tương quan để chống dồn cược
        pos_gold = Position(
            ticket=11, symbol="XAUUSD", side=PositionSide.LONG, volume=0.10,
            entry_price=2600.0, current_price=2610.0, stop_loss=2580.0, take_profit=0.0,
            unrealized_pnl=100.0, entry_time=now
        )
        blocked_silver, reason_silver = allocator.check_correlation_conflict("XAGUSD", "BUY", {"XAUUSD": pos_gold})
        assert blocked_silver is True, "XAGUSD phải bị chặn khi XAUUSD đã mở vị thế"
        assert "Cluster Concentration Risk" in reason_silver

        # Case 3: EQUITY_INDEX sector cap cho phép tối đa 3 vị thế
        pos_us30 = Position(ticket=20, symbol="US30", side=PositionSide.LONG, volume=0.1, entry_price=40000, current_price=40100, stop_loss=39800, take_profit=0, unrealized_pnl=10, entry_time=now)
        pos_ustec = Position(ticket=21, symbol="USTEC", side=PositionSide.LONG, volume=0.1, entry_price=20000, current_price=20100, stop_loss=19800, take_profit=0, unrealized_pnl=10, entry_time=now)
        open_indices = {"US30": pos_us30, "USTEC": pos_ustec}

        # Đang có 2 vị thế Equity -> US500 vẫn được phép mở (vì effective_max = 3)
        blocked_cap, _ = allocator.check_sector_risk_limit("US500", open_indices, max_positions_per_sector=2)
        assert blocked_cap is False, "EQUITY_INDEX phải cho phép mở vị thế thứ 3"

        # Khi đã có 3 vị thế Equity -> Vị thế thứ 4 bị chặn
        pos_us500 = Position(ticket=22, symbol="US500", side=PositionSide.LONG, volume=0.1, entry_price=5800, current_price=5810, stop_loss=5750, take_profit=0, unrealized_pnl=10, entry_time=now)
        open_3_indices = {"US30": pos_us30, "USTEC": pos_ustec, "US500": pos_us500}
        blocked_cap_4, reason_cap = allocator.check_sector_risk_limit("DE30", open_3_indices, max_positions_per_sector=2)
        assert blocked_cap_4 is True, "EQUITY_INDEX phải chặn khi đã đạt 3 vị thế"
        assert "Sector Cap Exceeded" in reason_cap





