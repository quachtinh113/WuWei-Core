"""
WuWei Core - Signal Engine (Thuận Dòng - Signal Generator)
Cấu trúc phá vỡ thuần túy Donchian Channel (Zero-Prediction, Zero-Forecast)
Triết lý: "Thủy thiện lợi vạn vật nhi bất tranh" - Nước chảy chỗ trũng, giá phá vỡ hướng nào thì nương theo hướng đó.
"""
from __future__ import annotations

import collections
import json
import os
from datetime import datetime
from typing import Deque, Optional
import numpy as np

from config.settings import SignalConfig
from core.carver_quant import MultiHorizonForecastCombiner
from core.events import BarEvent, RegimeEvent, SignalEvent
from core.types import PositionSide, RegimeState, SignalAction, SignalChannel, ensure_utc

ENTRY_FREEZE_HOUR: int = 18


def check_entry_freeze(timestamp) -> bool:
    """
    Khóa vòng lặp Friday De-risk (ENTRY_FREEZE):
    Tự động kích hoạt sau 18:00 UTC / Server Time mỗi thứ Sáu (weekday == 4).
    Chốt chặn này từ chối toàn bộ tín hiệu mở mới, để risk_engine.py chuyên tâm
    thanh lý các vị thế đang tồn đọng trước 20:45 UTC mà không gây ra vòng lặp đóng/mở.
    """
    if isinstance(timestamp, datetime):
        ts_utc = ensure_utc(timestamp)
        return ts_utc.weekday() == 4 and ts_utc.hour >= ENTRY_FREEZE_HOUR
    if hasattr(timestamp, "weekday") and hasattr(timestamp, "hour"):
        return timestamp.weekday() == 4 and timestamp.hour >= ENTRY_FREEZE_HOUR
    return False


class SignalEngine:
    """
    Module Thuận Dòng (Trend Breakout Signal Generator & Carver Multi-Horizon Forecaster):
    - Kênh Donchian Breakout 20 bars cho Entry:
        Upper_20 = max(High[t-20 : t-1])
        Lower_20 = min(Low[t-20 : t-1])
    - Kênh Donchian 10 bars cho Exit ngược chiều:
        Exit_Upper_10 = max(High[t-10 : t-1])
        Exit_Lower_10 = min(Low[t-10 : t-1])
    - Tích hợp cỗ máy Carver Multi-Horizon (Fast/Med/Slow Donchian + EWMAC) [-20, +20]
    - Zero lookahead bias: Bands chỉ tính từ nến t-1 trở về trước.
    - Chặn mở lệnh nếu Thiên Thời ở trạng thái NO_TREND / Vô Vi hoặc RANGING.
    """

    def __init__(self, config: SignalConfig, fdm: float = 1.25, forecast_cap: float = 20.0):
        self.config = config
        self.entry_period = config.entry_channel_period
        self.exit_period = config.exit_channel_period
        self.buffer_size = max(self.entry_period, self.exit_period) + 5
        self.bars: Deque[BarEvent] = collections.deque(maxlen=self.buffer_size)
        self.carver_combiner = MultiHorizonForecastCombiner(fdm=fdm, forecast_cap=forecast_cap)

    def reset(self) -> None:
        self.bars.clear()
        self.carver_combiner = MultiHorizonForecastCombiner(
            fdm=self.carver_combiner.fdm, forecast_cap=self.carver_combiner.forecast_cap
        )

    def _calculate_kaufman_er(self, period: int = 10) -> float:
        """
        Tính Kaufman Efficiency Ratio (ER):
        ER = Net Price Change / Total Price Path over N periods
        ER in [0.0, 1.0]: 1.0 là xu hướng đơn hướng tuyệt đối, 0.0 là nhiễu ngẫu nhiên.
        """
        if len(self.bars) < period + 1:
            return 0.0
        past = list(self.bars)
        recent = past[-period:]
        prev = past[-period - 1]
        net_change = abs(recent[-1].close - prev.close)
        path = abs(recent[0].close - prev.close)
        for i in range(1, len(recent)):
            path += abs(recent[i].close - recent[i - 1].close)
        return float(net_change / path) if path > 1e-8 else 0.0

    def log_shadow_signal(
        self,
        symbol: str,
        timestamp: datetime,
        candidate_channel: str,
        candidate_side: str,
        price: float,
        atr: float,
        adx: float,
        chop: float,
        er: float,
        carver_fc: float,
        blocked_by: str,
        reason: str
    ) -> None:
        """
        Shadow / Counterfactual Signal Logger:
        Ghi nhận các tín hiệu tiềm năng bị chặn bởi Regime, CHOP, Hours, Freeze, v.v.
        Phục vụ phân tích hiệu suất đối chứng mà không gây rủi ro vốn thực tế.
        """
        if not getattr(self.config, "shadow_signal_logging", True):
            return
        log_path = getattr(self.config, "shadow_signal_log_path", "logs/shadow_signals.jsonl")
        try:
            os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
            record = {
                "timestamp": timestamp.isoformat() if hasattr(timestamp, "isoformat") else str(timestamp),
                "symbol": symbol,
                "candidate_channel": candidate_channel,
                "candidate_side": candidate_side,
                "price": round(float(price), 5),
                "atr": round(float(atr), 5),
                "adx": round(float(adx), 2),
                "chop": round(float(chop), 2),
                "er10": round(float(er), 3),
                "carver_fc": round(float(carver_fc), 2),
                "blocked_by": blocked_by,
                "reason": reason
            }
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def update(
        self,
        bar: BarEvent,
        regime: RegimeEvent,
        current_position: PositionSide = PositionSide.FLAT
    ) -> SignalEvent:
        """
        Nhận nến hiện tại và trạng thái Thiên Thời để phát sinh tín hiệu Thuận Dòng.
        Tích hợp Khối Alpha Đa Tầng (Multi-Path Alpha):
        - Kênh 1 (DC20_BREAKOUT): Phá vỡ đỉnh/đáy 20 nến Donchian (Kênh chuẩn).
        - Kênh 2 (CARVER_FC): Xung lượng dự báo đa chu kỳ Carver (|Forecast| >= 8.0 & ER >= 0.30).
        - Kênh 3 (PULLBACK_MID20): Nhịp hồi kiểm định đường giữa Donchian Midline trong xu hướng rõ nét.
        """
        # Nếu chưa đủ dữ liệu quá khứ để xây dựng Donchian Bands
        if len(self.bars) < self.entry_period:
            self.bars.append(bar)
            return SignalEvent(
                symbol=bar.symbol,
                timestamp=bar.timestamp,
                action=SignalAction.NONE,
                entry_donchian_high=bar.high,
                entry_donchian_low=bar.low,
                exit_donchian_high=bar.high,
                exit_donchian_low=bar.low,
                atr=regime.atr,
                regime_state=regime.state,
                reason="Warmup: Insufficient bars for Donchian channel",
                signal_channel=SignalChannel.NONE
            )

        # Tính Donchian Channels từ N nến trước đó (loại trừ nến hiện tại bar[t])
        past_bars = list(self.bars)
        entry_window = past_bars[-self.entry_period:]
        exit_window = past_bars[-self.exit_period:]

        entry_high = max(b.high for b in entry_window)
        entry_low = min(b.low for b in entry_window)
        exit_high = max(b.high for b in exit_window)
        exit_low = min(b.low for b in exit_window)
        donchian_mid = (entry_high + entry_low) / 2.0

        # Cập nhật Carver Continuous Forecast (Multi-Horizon Ensemble)
        raw_carver_fc, rule_fcs = self.carver_combiner.update(bar.high, bar.low, bar.close)
        is_frozen = check_entry_freeze(bar.timestamp)
        effective_carver_fc = 0.0 if (regime.state == RegimeState.NO_TREND or is_frozen) else raw_carver_fc

        action = SignalAction.NONE
        channel = SignalChannel.NONE
        reason = ""

        # 1. Kiểm tra tín hiệu thoát lệnh (Exit Signal) trước (Donchian Reversal Exit)
        rev_mode = getattr(self.config, "reversal_exit_mode", "intrabar")
        allow_closed_bar_exit = (rev_mode == "closed_bar") or (
            rev_mode != "off" and getattr(self.config, "enable_reversal_exit", True)
        )
        if allow_closed_bar_exit:
            if current_position == PositionSide.LONG and bar.close < exit_low:
                action = SignalAction.CLOSE_BUY
                channel = SignalChannel.DC20_BREAKOUT
                reason = f"Exit Long: Close ({bar.close:.2f}) < Donchian Lower Exit {self.config.exit_channel_period} ({exit_low:.2f})"
            elif current_position == PositionSide.SHORT and bar.close > exit_high:
                action = SignalAction.CLOSE_SELL
                channel = SignalChannel.DC20_BREAKOUT
                reason = f"Exit Short: Close ({bar.close:.2f}) > Donchian Upper Exit {self.config.exit_channel_period} ({exit_high:.2f})"

        # 2. Kiểm tra tín hiệu mở vị thế mới (Entry Signal) nếu chưa có lệnh thoát
        if action == SignalAction.NONE and current_position == PositionSide.FLAT:
            er10 = self._calculate_kaufman_er(10)

            # Chốt chặn rủi ro cuối tuần: ENTRY_FREEZE sau 18:00 Thứ Sáu (Server Time)
            if is_frozen:
                reason = (
                    f"ENTRY_FREEZE: Pre-Weekend Risk Gate Active (Friday {bar.timestamp.strftime('%H:%M')} "
                    f">= {ENTRY_FREEZE_HOUR}:00 Server Time). All new entries locked."
                )
                if bar.close > entry_high:
                    self.log_shadow_signal(bar.symbol, bar.timestamp, "DC20_BREAKOUT", "BUY", bar.close, regime.atr, regime.adx, regime.chop, er10, raw_carver_fc, "ENTRY_FREEZE", reason)
                elif bar.close < entry_low:
                    self.log_shadow_signal(bar.symbol, bar.timestamp, "DC20_BREAKOUT", "SELL", bar.close, regime.atr, regime.adx, regime.chop, er10, raw_carver_fc, "ENTRY_FREEZE", reason)
            # Chốt chặn Vô Vi: Thị trường nén biến động, sideway hỗn loạn (NO_TREND)
            elif regime.state == RegimeState.NO_TREND:
                reason = f"Vô Vi State: Market compressed / noise (NO_TREND, ADX={regime.adx:.1f}, CHOP={regime.chop:.1f})"
                if bar.close > entry_high:
                    self.log_shadow_signal(bar.symbol, bar.timestamp, "DC20_BREAKOUT", "BUY", bar.close, regime.atr, regime.adx, regime.chop, er10, raw_carver_fc, "REGIME_NO_TREND", reason)
                elif bar.close < entry_low:
                    self.log_shadow_signal(bar.symbol, bar.timestamp, "DC20_BREAKOUT", "SELL", bar.close, regime.atr, regime.adx, regime.chop, er10, raw_carver_fc, "REGIME_NO_TREND", reason)
            else:
                # ==============================================================
                # KÊNH 1: Donchian 20 Breakout (Kênh Chuẩn Cơ Sở)
                # ==============================================================
                if regime.is_trading_allowed:
                    if bar.close > entry_high:
                        action = SignalAction.BUY
                        channel = SignalChannel.DC20_BREAKOUT
                        reason = (
                            f"Donchian Bullish Breakout: Close ({bar.close:.2f}) > High20 ({entry_high:.2f}) "
                            f"| Regime: {regime.state.value} (ADX={regime.adx:.1f}, CHOP={regime.chop:.1f})"
                        )
                    elif bar.close < entry_low:
                        action = SignalAction.SELL
                        channel = SignalChannel.DC20_BREAKOUT
                        reason = (
                            f"Donchian Bearish Breakout: Close ({bar.close:.2f}) < Low20 ({entry_low:.2f}) "
                            f"| Regime: {regime.state.value} (ADX={regime.adx:.1f}, CHOP={regime.chop:.1f})"
                        )
                else:
                    # Ghi nhận shadow signal nếu giá phá vỡ dải Donchian nhưng bị chặn bởi bộ lọc CHOP
                    if bar.close > entry_high:
                        self.log_shadow_signal(bar.symbol, bar.timestamp, "DC20_BREAKOUT", "BUY", bar.close, regime.atr, regime.adx, regime.chop, er10, raw_carver_fc, "REGIME_RANGING", f"CHOP {regime.chop:.1f} >= threshold")
                    elif bar.close < entry_low:
                        self.log_shadow_signal(bar.symbol, bar.timestamp, "DC20_BREAKOUT", "SELL", bar.close, regime.atr, regime.adx, regime.chop, er10, raw_carver_fc, "REGIME_RANGING", f"CHOP {regime.chop:.1f} >= threshold")

                # ==============================================================
                # KÊNH 2: Carver Multi-Horizon Forecast Momentum (|Forecast| >= 8.0)
                # ==============================================================
                if action == SignalAction.NONE and getattr(self.config, "enable_carver_fc", True):
                    fc_thresh = getattr(self.config, "carver_fc_threshold", 8.0)
                    min_er = getattr(self.config, "carver_fc_min_er", 0.30)
                    if raw_carver_fc >= fc_thresh and er10 >= min_er and bar.close > donchian_mid and regime.chop < 55.0:
                        action = SignalAction.BUY
                        channel = SignalChannel.CARVER_FC
                        reason = (
                            f"Carver FC Momentum: FC={raw_carver_fc:.1f} >= {fc_thresh} | ER10={er10:.2f} >= {min_er} "
                            f"| Close ({bar.close:.2f}) > Mid ({donchian_mid:.2f}) | ADX={regime.adx:.1f}"
                        )
                    elif raw_carver_fc <= -fc_thresh and er10 >= min_er and bar.close < donchian_mid and regime.chop < 55.0:
                        action = SignalAction.SELL
                        channel = SignalChannel.CARVER_FC
                        reason = (
                            f"Carver FC Momentum: FC={raw_carver_fc:.1f} <= -{fc_thresh} | ER10={er10:.2f} >= {min_er} "
                            f"| Close ({bar.close:.2f}) < Mid ({donchian_mid:.2f}) | ADX={regime.adx:.1f}"
                        )
                    elif abs(raw_carver_fc) >= fc_thresh:
                        blocked_cause = "LOW_ER" if er10 < min_er else "HIGH_CHOP"
                        c_side = "BUY" if raw_carver_fc > 0 else "SELL"
                        self.log_shadow_signal(bar.symbol, bar.timestamp, "CARVER_FC", c_side, bar.close, regime.atr, regime.adx, regime.chop, er10, raw_carver_fc, blocked_cause, f"FC={raw_carver_fc:.1f}, ER={er10:.2f}, CHOP={regime.chop:.1f}")

                # ==============================================================
                # KÊNH 3: Trend Pullback Midline Entry (Hồi Kiểm Định Đường Giữa)
                # ==============================================================
                if action == SignalAction.NONE and getattr(self.config, "enable_pullback_mid20", True) and len(past_bars) >= 2:
                    pb_adx_thresh = getattr(self.config, "pullback_adx_threshold", 25.0)
                    pb_buffer = getattr(self.config, "pullback_mid_buffer_atr", 0.3) * max(regime.atr, 1e-4)
                    prev_bar = past_bars[-1]

                    is_bull_trend = (regime.state == RegimeState.TRENDING_BULL) or (regime.adx >= pb_adx_thresh and raw_carver_fc > 3.0)
                    is_bear_trend = (regime.state == RegimeState.TRENDING_BEAR) or (regime.adx >= pb_adx_thresh and raw_carver_fc < -3.0)

                    if is_bull_trend and (prev_bar.low <= donchian_mid + pb_buffer) and (bar.close > donchian_mid) and (bar.close > bar.open):
                        action = SignalAction.BUY
                        channel = SignalChannel.PULLBACK_MID20
                        reason = (
                            f"Pullback Donchian Midline Bounce: PrevLow ({prev_bar.low:.2f}) near Mid ({donchian_mid:.2f}) "
                            f"| Close ({bar.close:.2f}) Bullish | ADX={regime.adx:.1f}, FC={raw_carver_fc:.1f}"
                        )
                    elif is_bear_trend and (prev_bar.high >= donchian_mid - pb_buffer) and (bar.close < donchian_mid) and (bar.close < bar.open):
                        action = SignalAction.SELL
                        channel = SignalChannel.PULLBACK_MID20
                        reason = (
                            f"Pullback Donchian Midline Rejection: PrevHigh ({prev_bar.high:.2f}) near Mid ({donchian_mid:.2f}) "
                            f"| Close ({bar.close:.2f}) Bearish | ADX={regime.adx:.1f}, FC={raw_carver_fc:.1f}"
                        )

                if action == SignalAction.NONE and not reason:
                    reason = "Price within Donchian 20 bands"

        # Thêm nến hiện tại vào bộ đệm sau khi tính toán tín hiệu (Bảo toàn Zero Lookahead)
        self.bars.append(bar)

        return SignalEvent(
            symbol=bar.symbol,
            timestamp=bar.timestamp,
            action=action,
            entry_donchian_high=entry_high,
            entry_donchian_low=entry_low,
            exit_donchian_high=exit_high,
            exit_donchian_low=exit_low,
            atr=regime.atr,
            regime_state=regime.state,
            reason=reason,
            carver_forecast=effective_carver_fc,
            rule_forecasts=rule_fcs,
            signal_channel=channel
        )
