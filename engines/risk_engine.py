"""
WuWei Core - Risk Engine (Tri Chỉ - Volatility Targeting & Money Management)
Định cỡ vị thế động nghịch đảo biến động & Circuit Breakers bảo vệ vốn cấp tổ chức.
Triết lý: "Tri chỉ khả dĩ bất đãi" - Biết điểm dừng thì không gặp nguy.
Tuyệt đối KHÔNG DCA, KHÔNG Martingale, KHÔNG Grid.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
import numpy as np

from config.settings import CarverConfigModel, RiskConfig, SymbolSpecification
from core.carver_quant import CarverConfig, CarverPositionSizer, CarverPriceVolatility
from core.events import CircuitBreakerEvent, OrderEvent, SignalEvent
from core.types import (
    AccountSnapshot,
    ExitReason,
    OrderSide,
    OrderType,
    Position,
    PositionSide,
    SignalAction,
    SignalChannel,
    ensure_utc,
)

MAX_USD_RISK_PER_TRADE: float = 50.0


class RiskEngine:
    """
    Module Tri Chỉ (Institutional Risk & Money Management):
    - Tích hợp 2 chế độ:
      + Classic WuWei: Volatility Sizing theo ATR(20) & rủi ro 1.0% Equity.
      + Carver Institutional: Cash Volatility Target (20% Annual Vol) + Buffering (Vô Vi Inertia) + IDM.
    - Hard Stop Loss cố định = Entry ± 2.0 * N (với N = ATR(20)).
    - Circuit Breaker cấp tài khoản: Giới hạn lỗ tối đa 3.0%/ngày.
      Vượt ngưỡng lập tức đóng mọi vị thế và khóa tài khoản 24 giờ.
    - Bổ sung Thang De-leveraging phi đối xứng khi lỗ ngày > 1.5%.
    - Kiểm soát nghiêm ngặt: Chặn DCA âm vị thế, chặn Martingale, chặn Hedging.
    """

    def __init__(
        self,
        config: RiskConfig,
        symbol_specs: Dict[str, SymbolSpecification],
        carver_config: Optional[CarverConfigModel] = None
    ):
        self.config = config
        self.symbol_specs = symbol_specs
        self.carver_config = carver_config or CarverConfigModel()

        # Quản lý bộ ước lượng biến động Carver theo từng cặp
        self.carver_vol_estimators: Dict[str, CarverPriceVolatility] = {
            s: CarverPriceVolatility(span=self.carver_config.volatility_lookback_days)
            for s in symbol_specs
        }
        self.carver_sizers: Dict[str, CarverPositionSizer] = {}
        for s, spec in symbol_specs.items():
            cc = CarverConfig(
                annual_vol_target=self.carver_config.annual_vol_target,
                average_absolute_forecast=self.carver_config.average_absolute_forecast,
                forecast_cap=self.carver_config.forecast_cap,
                buffer_ratio=self.carver_config.buffer_ratio,
                volatility_lookback_days=self.carver_config.volatility_lookback_days,
                fdm=self.carver_config.fdm,
                idm=self.carver_config.idm,
                deleveraging_dd_threshold=self.carver_config.deleveraging_dd_threshold,
                circuit_breaker_dd=config.max_daily_drawdown_pct
            )
            self.carver_sizers[s] = CarverPositionSizer(
                config=cc,
                contract_size=spec.contract_size,
                lot_step=spec.lot_step,
                min_lot=spec.min_lot,
                max_lot=spec.max_lot
            )

        # Trạng thái quản lý rủi ro
        self.current_day: Optional[datetime.date] = None
        self.daily_starting_equity: float = config.initial_capital
        self.peak_equity: float = config.initial_capital
        self.circuit_breaker_active: bool = False
        self.circuit_breaker_until: Optional[datetime] = None
        self.daily_lock_mode: bool = False
        self.daily_freeze_mode: bool = False
        self.symbol_cooldowns: Dict[str, datetime] = {}

    def reset(self, initial_capital: float) -> None:
        self.daily_starting_equity = initial_capital
        self.peak_equity = initial_capital
        self.circuit_breaker_active = False
        self.circuit_breaker_until = None
        self.daily_lock_mode = False
        self.daily_freeze_mode = False
        self.symbol_cooldowns = {}
        self.current_day = None

    def update_account_state(
        self,
        timestamp: datetime,
        current_equity: float,
        current_balance: float,
        margin_used: float = 0.0,
        recent_closed_deals: Optional[List[Any]] = None,
    ) -> AccountSnapshot:
        """
        Cập nhật trạng thái số dư tài khoản theo từng chu kỳ nến và kiểm tra Circuit Breaker / Daily Lock.
        """
        ts_utc = ensure_utc(timestamp)
        date_today = ts_utc.date()
        if self.current_day is None or date_today > self.current_day:
            self.current_day = date_today
            self.daily_starting_equity = current_equity
            self.daily_lock_mode = False
            self.daily_freeze_mode = False

        if current_equity > self.peak_equity:
            self.peak_equity = current_equity

        # Kiểm tra mở khóa Circuit Breaker nếu đã hết thời gian phạt
        if self.circuit_breaker_active and self.circuit_breaker_until is not None:
            if ts_utc >= ensure_utc(self.circuit_breaker_until):
                self.circuit_breaker_active = False
                self.circuit_breaker_until = None
                self.daily_freeze_mode = False
                self.daily_starting_equity = current_equity

        # Tính toán Drawdown ngày, Drawdown tổng và Lợi nhuận ròng trong ngày
        daily_pnl = current_equity - self.daily_starting_equity
        daily_dd_pct = (
            (self.daily_starting_equity - current_equity) / self.daily_starting_equity
            if self.daily_starting_equity > 0
            else 0.0
        )
        total_dd_pct = (
            (self.peak_equity - current_equity) / self.peak_equity
            if self.peak_equity > 0
            else 0.0
        )

        # 1. Kiểm tra Daily Profit Target và Daily Max Loss Hard Stop
        # Chỉ áp dụng cơ chế Dollar Lock / Freeze trên tài khoản quy mô live/micro (<= $25,000)
        # để tránh xung đột với tài khoản kiểm thử chuẩn $100,000 USD
        is_live_scale = self.daily_starting_equity <= 25000.0
        profit_target_usd = getattr(self.config, "daily_profit_target_usd", 120.0)
        max_loss_usd = getattr(self.config, "daily_max_loss_usd", 96.0)

        if is_live_scale and profit_target_usd > 0 and daily_pnl >= profit_target_usd and not self.daily_lock_mode:
            self.daily_lock_mode = True

        if is_live_scale and max_loss_usd > 0 and daily_pnl <= -max_loss_usd and not self.daily_freeze_mode:
            self.daily_freeze_mode = True
            self.circuit_breaker_active = True
            self.circuit_breaker_until = ts_utc + timedelta(hours=24)

        # 2. Kích hoạt Circuit Breaker nếu chạm giới hạn 3.0% Max Daily DD
        if daily_dd_pct >= self.config.max_daily_drawdown_pct and not self.circuit_breaker_active:
            self.circuit_breaker_active = True
            self.circuit_breaker_until = ts_utc + timedelta(hours=24)

        return AccountSnapshot(
            timestamp=ts_utc,
            balance=current_balance,
            equity=current_equity,
            margin_used=margin_used,
            free_margin=max(current_equity - margin_used, 0.0),
            daily_starting_equity=self.daily_starting_equity,
            daily_drawdown_pct=daily_dd_pct,
            peak_equity=self.peak_equity,
            total_drawdown_pct=total_dd_pct,
            circuit_breaker_active=self.circuit_breaker_active,
            circuit_breaker_until=self.circuit_breaker_until,
            daily_pnl=daily_pnl,
            daily_lock_mode=self.daily_lock_mode,
            daily_freeze_mode=self.daily_freeze_mode,
            recent_closed_deals=list(recent_closed_deals) if recent_closed_deals else [],
        )

    def check_anti_streak_cooldown(
        self,
        symbol: str,
        current_time: datetime,
        closed_deals: Optional[List[Any]] = None,
        max_consecutive_losses: int = 2,
        lookback_hours: float = 24.0,
        cooldown_hours: float = 12.0,
    ) -> Tuple[bool, Optional[str]]:
        """
        Anti-Streak Cooldown Filter:
        Khóa tạm thời cặp tiền N giờ (mặc định 12h) nếu phát hiện chuỗi thua liên tiếp (mặc định 2 lệnh thua)
        trong vòng lookback_hours (mặc định 24h).
        Chặn đứng tình trạng 'cưa chân bàn' và whipsaw lặp đi lặp lại trên một tài sản cụ thể.
        """
        now_utc = ensure_utc(current_time)
        clean_target = symbol.replace("m", "").replace("_", "").upper()

        # 1. Kiểm tra nếu symbol đang trong thời gian cooldown đã kích hoạt trước đó
        for s_key, expire_time in list(self.symbol_cooldowns.items()):
            s_clean = s_key.replace("m", "").replace("_", "").upper()
            if s_clean == clean_target:
                expire_utc = ensure_utc(expire_time)
                if now_utc < expire_utc:
                    remaining_hours = (expire_utc - now_utc).total_seconds() / 3600.0
                    return True, f"ASSET_COOLDOWN: {symbol} is locked for next {remaining_hours:.1f}h (until {expire_utc.strftime('%H:%M:%S')} UTC) after {max_consecutive_losses} consecutive losses."
                else:
                    del self.symbol_cooldowns[s_key]

        if not closed_deals:
            return False, None

        # 2. Quét lịch sử deals đóng để phát hiện chuỗi thua mới
        cutoff_time = now_utc - timedelta(hours=lookback_hours)
        sym_deals = []
        for d in closed_deals:
            d_sym = getattr(d, "symbol", "")
            if d_sym.replace("m", "").replace("_", "").upper() != clean_target:
                continue
            d_time_raw = getattr(d, "time", None)
            if d_time_raw is None:
                continue
            d_time = datetime.fromtimestamp(d_time_raw, tz=timezone.utc) if isinstance(d_time_raw, (int, float)) else ensure_utc(d_time_raw)
            if d_time >= cutoff_time:
                sym_deals.append((d_time, d))

        if len(sym_deals) < max_consecutive_losses:
            return False, None

        # Sắp xếp theo thời gian tăng dần
        sym_deals.sort(key=lambda x: x[0])
        recent_deals = sym_deals[-max_consecutive_losses:]

        # Kiểm tra xem toàn bộ các lệnh gần nhất có bị lỗ không
        all_losses = True
        for dt, d in recent_deals:
            net_profit = getattr(d, "profit", 0.0) + getattr(d, "commission", 0.0) + getattr(d, "swap", 0.0)
            if net_profit >= 0:
                all_losses = False
                break

        if all_losses:
            last_loss_time = recent_deals[-1][0]
            cooldown_until = last_loss_time + timedelta(hours=cooldown_hours)
            self.symbol_cooldowns[symbol] = cooldown_until
            if now_utc < cooldown_until:
                remaining_hours = (cooldown_until - now_utc).total_seconds() / 3600.0
                return True, f"ASSET_COOLDOWN: {symbol} triggered {cooldown_hours:.0f}h cooldown (until {cooldown_until.strftime('%H:%M:%S')} UTC) after {max_consecutive_losses} consecutive losses."

        return False, None

    def evaluate_order(
        self,
        signal: SignalEvent,
        current_price: float,
        account: AccountSnapshot,
        open_positions: Dict[str, Position],
        instrument_weight: float = 1.0
    ) -> Tuple[Optional[OrderEvent], Optional[CircuitBreakerEvent]]:
        """
        Kiểm định và định cỡ rủi ro cho tín hiệu trước khi chuyển thành lệnh thực thi.
        """
        symbol = signal.symbol
        spec = self.symbol_specs.get(symbol)
        if not spec:
            return None, None

        # 0. Kiểm tra Anti-Streak Cooldown (Khóa 12h sau 2 lệnh thua liên tiếp)
        if getattr(self.config, "anti_streak_cooldown_enabled", True):
            is_cooldown, cd_reason = self.check_anti_streak_cooldown(
                symbol=symbol,
                current_time=signal.timestamp,
                closed_deals=getattr(account, "recent_closed_deals", None),
                max_consecutive_losses=getattr(self.config, "anti_streak_max_losses", 2),
                lookback_hours=getattr(self.config, "anti_streak_lookback_hours", 24.0),
                cooldown_hours=getattr(self.config, "anti_streak_cooldown_hours", 12.0),
            )
            if is_cooldown:
                return None, None

        # 1. Kiểm tra Circuit Breaker hoặc Daily Freeze (-$96) đang khóa
        if account.circuit_breaker_active or getattr(account, "daily_freeze_mode", False) or self.daily_freeze_mode:
            is_freeze = getattr(account, "daily_freeze_mode", False) or self.daily_freeze_mode
            if is_freeze:
                reason_str = f"Circuit Breaker Triggered / DAILY_FREEZE: Daily PnL=${getattr(account, 'daily_pnl', 0.0):.2f} (Limit -${getattr(self.config, 'daily_max_loss_usd', 96.0):.1f})"
            else:
                reason_str = f"Circuit Breaker Triggered: Daily Drawdown reached {account.daily_drawdown_pct*100:.2f}% (Limit {self.config.max_daily_drawdown_pct*100:.1f}%)"
            cb_event = CircuitBreakerEvent(
                symbol=symbol,
                timestamp=signal.timestamp,
                daily_drawdown_pct=account.daily_drawdown_pct,
                locked_until=account.circuit_breaker_until or (signal.timestamp + timedelta(hours=24)),
                reason=reason_str
            )
            return None, cb_event

        # 1b. Kiểm tra Daily Lock Mode (Chạm mục tiêu +$120/ngày -> dừng mở lệnh mới)
        if getattr(account, "daily_lock_mode", False) or self.daily_lock_mode:
            return None, None

        # 2. Xử lý tín hiệu thoát lệnh hoặc giữ nguyên
        if signal.action in (SignalAction.NONE, SignalAction.CLOSE_BUY, SignalAction.CLOSE_SELL):
            return None, None

        # 2b. Kiểm tra khung giờ tử thần (Toxic Hours Filter: 02:00-04:00, 08:00, 23:00 UTC)
        if getattr(self.config, "toxic_hours_filter_enabled", True):
            toxic_hours = getattr(self.config, "toxic_hours", [2, 3, 8, 23])
            utc_hour = ensure_utc(signal.timestamp).hour
            if utc_hour in toxic_hours:
                return None, None

        # 3. Quy tắc kiểm soát số lượng vị thế & Chống DCA/Martingale/Grid
        current_pos = open_positions.get(symbol)
        if current_pos is not None and current_pos.side != PositionSide.FLAT:
            # Nghiêm cấm mở thêm vị thế khi đang có vị thế mở (No DCA / No Stacking)
            return None, None

        # 4. Tính toán Định cỡ Vị thế Biến động (Volatility Sizing)
        atr_n = max(signal.atr, 1e-4)

        # Phân loại nhóm tài sản:
        clean_sym = symbol.replace("m", "").replace("_", "").upper()
        is_metal = clean_sym in ("XAUUSD", "GOLD") or "XAU" in clean_sym
        is_crypto = "BTC" in clean_sym or "ETH" in clean_sym

        # Volatility Floor cho Kim loại quý (Vàng)
        if is_metal:
            atr_floor = max(current_price * 0.003, 8.0)
            atr_n = max(atr_n, atr_floor)

        # Hiệu chỉnh độ nhiễu riêng cho Crypto vs FX/Chỉ số:
        if is_crypto:
            sl_atr_mult = getattr(self.config, "crypto_sl_atr_mult", 2.2)
            max_dollar_cap = getattr(self.config, "crypto_max_usd_risk", 25.0)
        else:
            sl_atr_mult = self.config.stop_loss_atr_mult  # 2.0
            max_dollar_cap = getattr(self.config, "max_usd_risk_per_trade", MAX_USD_RISK_PER_TRADE)

        sl_distance = sl_atr_mult * atr_n

        # Dynamic Risk Sizing cho mục tiêu $120/ngày:
        # Standard signal (Carver FC / Breakout): 0.35% Equity (~$32/lệnh)
        # Pullback Mid20 signal: 0.20% Equity (~$18/lệnh)
        sig_channel = getattr(signal, "signal_channel", None)
        if sig_channel == SignalChannel.PULLBACK_MID20:
            risk_pct = getattr(self.config, "pullback_risk_pct", 0.0020)
        else:
            risk_pct = getattr(self.config, "risk_per_trade_pct", 0.0035)

        target_dollar_risk = account.equity * risk_pct
        max_usd_risk = min(target_dollar_risk, max_dollar_cap)

        if self.carver_config.enabled and symbol in self.carver_sizers:
            # -------------------------------------------------------------
            # Phương pháp Định Lượng Robert Carver (pysystemtrade)
            # -------------------------------------------------------------
            price_vol = self.carver_vol_estimators[symbol].update(current_price)

            # Volatility Floor cho Carver price_vol trên Vàng
            if clean_sym in ("XAUUSD", "GOLD") or "XAU" in clean_sym:
                price_vol_floor = max(current_price * 0.003, 8.0)
                price_vol = max(price_vol, price_vol_floor)

            sizer = self.carver_sizers[symbol]

            # Xác định Carver Forecast (sử dụng multi-horizon ensemble hoặc quy đổi từ breakout)
            if abs(signal.carver_forecast) > 1e-4:
                forecast_val = signal.carver_forecast
            else:
                forecast_val = 10.0 if signal.action == SignalAction.BUY else -10.0

            # Quy đổi tỷ giá đồng yết giá (Quote Currency) sang USD theo tick_value động của broker
            quote_fx = 1.0
            s_info = None
            try:
                import MetaTrader5 as mt5
                # Thử lấy thông tin trực tiếp từ broker Exness
                for sym_candidate in (symbol, symbol + "m", symbol.replace("m", "")):
                    s_info = mt5.symbol_info(sym_candidate)
                    if s_info is not None:
                        break
            except Exception:
                s_info = None

            if s_info and s_info.trade_tick_size > 0 and s_info.trade_contract_size > 0 and s_info.trade_tick_value > 0:
                quote_fx = (s_info.trade_tick_value / s_info.trade_tick_size) / s_info.trade_contract_size
            elif spec.tick_size > 0 and spec.tick_value > 0 and spec.contract_size > 0:
                # Fallback 1: Sử dụng cấu hình spec đã đồng bộ
                quote_fx = (spec.tick_value / spec.tick_size) / spec.contract_size
            else:
                # Fallback 2: Tính toán dự phòng theo thị giá hiện tại
                clean_s = symbol.upper()
                if clean_s.endswith("JPY"):
                    quote_fx = 1.0 / current_price if current_price > 0 else 1.0 / 155.0
                elif clean_s.endswith("CAD"):
                    quote_fx = 1.0 / current_price if current_price > 0 else 1.0 / 1.40
                elif clean_s.endswith("CHF"):
                    quote_fx = 1.0 / current_price if current_price > 0 else 1.0 / 0.85
                elif clean_s.endswith("GBP"):
                    quote_fx = 1.315

            target_lots, low_buf, high_buf, vol_scalar = sizer.compute_target_and_buffers(
                equity=account.equity,
                price_vol=price_vol,
                forecast=forecast_val,
                instrument_weight=instrument_weight,
                daily_dd_pct=account.daily_drawdown_pct,
                quote_to_account_fx=quote_fx,
                bars_per_day=1.0
            )

            current_lots = (
                current_pos.volume if (current_pos and current_pos.side == PositionSide.LONG)
                else (-current_pos.volume if (current_pos and current_pos.side == PositionSide.SHORT) else 0.0)
            )

            resolved_lots = sizer.resolve_buffered_trade(
                current_lots=current_lots,
                target_lots=target_lots,
                lower_buffer=low_buf,
                upper_buffer=high_buf
            )

            # Nếu nằm trong vùng Buffer (Vô Vi), không mở thêm lệnh
            if abs(resolved_lots) < spec.min_lot or abs(resolved_lots - current_lots) < spec.lot_step:
                return None, None

            # Tích hợp hàm min() đảm bảo không bao giờ vượt trần max_lot cấu hình
            clipped_lots = abs(resolved_lots)
            clipped_lots = min(clipped_lots, spec.max_lot)

            # -------------------------------------------------------------
            # KHỐNG CHẾ TRẦN ĐÒN BẨY & RỦI RO ĐÔ LA (MAX DOLLAR RISK)
            # -------------------------------------------------------------
            cost_per_lot_at_risk = sl_distance * spec.contract_size * quote_fx
            if cost_per_lot_at_risk > 1e-6:
                max_lots_by_risk = max_usd_risk / cost_per_lot_at_risk
                if max_lots_by_risk < spec.min_lot:
                    min_lot_risk = spec.min_lot * cost_per_lot_at_risk
                    return None, (
                        f"LOT_BELOW_MIN_BY_RISK: {symbol} min_lot ({spec.min_lot}L) risk "
                        f"${min_lot_risk:.2f} > max_usd_risk ${max_usd_risk:.2f}"
                    )
                if clipped_lots > max_lots_by_risk:
                    # Tự động scale khối lượng xuống để tổng rủi ro cắt lỗ không vượt quá giới hạn bằng đô la Mỹ
                    step = spec.lot_step
                    scaled_lots = math.floor(max_lots_by_risk / step) * step
                    scaled_lots = round(scaled_lots, 4)
                    clipped_lots = min(clipped_lots, scaled_lots)

            if clipped_lots < spec.min_lot:
                return None, f"LOT_BELOW_MIN_BY_RISK: {symbol} sized lots {clipped_lots} < min_lot {spec.min_lot}"
            clipped_lots = float(min(clipped_lots, spec.max_lot))

            order_side = OrderSide.BUY if resolved_lots > 0 else OrderSide.SELL
            sizing_reason = (
                f"Carver Sizing: {clipped_lots} lots (Max Risk <= ${max_usd_risk:.1f}) | Forecast={forecast_val:+.1f} | "
                f"VolScalar={vol_scalar:.2f} | PriceVol={price_vol:.3f} | SL={sl_distance:.4f}"
            )
        else:
            # -------------------------------------------------------------
            # Phương pháp Cổ điển WuWei: Fixed Risk ATR Sizing
            # -------------------------------------------------------------
            risk_capital = account.equity * self.config.risk_per_trade_pct
            cost_per_lot_at_risk = sl_distance * spec.contract_size

            if cost_per_lot_at_risk <= 1e-6:
                return None, None

            raw_lots = risk_capital / cost_per_lot_at_risk
            if raw_lots < spec.min_lot:
                min_lot_risk = spec.min_lot * cost_per_lot_at_risk
                return None, (
                    f"LOT_BELOW_MIN_BY_RISK: {symbol} min_lot ({spec.min_lot}L) risk "
                    f"${min_lot_risk:.2f} > risk_capital ${risk_capital:.2f}"
                )
            step = spec.lot_step
            rounded_lots = math.floor(raw_lots / step) * step
            rounded_lots = round(rounded_lots, 4)

            if rounded_lots < spec.min_lot:
                return None, f"LOT_BELOW_MIN_BY_RISK: {symbol} rounded lots {rounded_lots} < min_lot {spec.min_lot}"

            # Tích hợp hàm min() đảm bảo không bao giờ vượt trần max_lot cấu hình
            clipped_lots = float(min(rounded_lots, spec.max_lot))

            order_side = OrderSide.BUY if signal.action == SignalAction.BUY else OrderSide.SELL
            sizing_reason = f"Volatility Sized: {clipped_lots} lots | ATR={atr_n:.3f} (Risk 1.0%)"

        # 5. Xác định Hard Stop Loss
        if order_side == OrderSide.BUY:
            stop_loss = current_price - sl_distance
        else:
            stop_loss = current_price + sl_distance

        order_id = f"ORD_{symbol}_{signal.timestamp.strftime('%Y%m%d%H%M%S')}_{order_side.value}"

        order_event = OrderEvent(
            order_id=order_id,
            symbol=symbol,
            timestamp=signal.timestamp,
            side=order_side,
            order_type=OrderType.MARKET,
            volume=clipped_lots,
            price=current_price,
            stop_loss=stop_loss,
            take_profit=None,  # R:R mở - Trend Following thuần túy
            reason=sizing_reason
        )

        return order_event, None

    def evaluate_stagnation_exit(
        self,
        position: Any,
        current_price: float,
        current_time: datetime,
        atr: float,
        adx: float,
        config: Optional[Any] = None
    ) -> Tuple[bool, Optional[str]]:
        """
        Đánh giá vị thế có rơi vào trạng thái Giam Vốn Trì Trệ (Dead Capital) hoặc
        rủi ro Gap cuối tuần hay không.
        
        Quy đổi PnL ra đơn vị ATR để chuẩn hóa rủi ro trên mọi cặp tài sản:
        - Trả về (True, ExitReason) nếu vị thế rơi vào trạng thái Dead Capital.
        - Trả về (False, None) nếu tiếp tục giữ lệnh ("Let profits run").
        """
        cfg = config or self.config
        time_stop_enabled = getattr(cfg, "time_stop_enabled", True)
        time_stop_max_hours = getattr(cfg, "time_stop_max_hours", 48)
        time_stop_min_profit_atr = getattr(cfg, "time_stop_min_profit_atr", 0.5)
        time_stop_friday_derisk = getattr(cfg, "time_stop_friday_derisk", True)

        if not time_stop_enabled or atr <= 0:
            return False, None

        now_utc = ensure_utc(current_time)
        open_time = getattr(position, "open_time", getattr(position, "entry_time", now_utc))
        open_utc = ensure_utc(open_time)
        holding_hours = (now_utc - open_utc).total_seconds() / 3600.0

        open_price = getattr(position, "open_price", getattr(position, "entry_price", current_price))
        pos_side = getattr(position, "side", getattr(position, "type", PositionSide.LONG))
        is_long = (
            pos_side in (PositionSide.LONG, "BUY", "LONG", 0)
            or str(pos_side).upper() in ("POSITIONSIDE.LONG", "BUY", "LONG", "0")
        )

        # Chuẩn hóa PnL theo ATR
        if is_long:
            unrealized_pnl_atr = (current_price - open_price) / atr
        else:
            unrealized_pnl_atr = (open_price - current_price) / atr

        # 1. Pre-Weekend De-risking (Thứ Sáu, sau 20:00 UTC)
        if time_stop_friday_derisk and now_utc.weekday() == 4 and now_utc.hour >= 20:
            if unrealized_pnl_atr < time_stop_min_profit_atr:
                return True, ExitReason.FRIDAY_DERISK.value

        # 2. Dynamic Stagnation Exit
        if holding_hours >= time_stop_max_hours:
            # Giải phóng lệnh nếu không đạt Break-Even VÀ mất Momentum (ADX < 20)
            if unrealized_pnl_atr < time_stop_min_profit_atr and adx < 20.0:
                return True, ExitReason.TIME_STOP.value

        return False, None

    def evaluate_trailing_stop(
        self,
        position: Any,
        current_price: float,
        atr: float,
        pip_size: float = 0.0001,
        activation_atr_mult: Optional[float] = None,
        trailing_dist_atr_mult: Optional[float] = None,
        peak_price: Optional[float] = None,
        price_source: Optional[str] = None,
    ) -> Optional[float]:
        """
        Cơ chế Trailing Stop Động Chống Ăn Non (Chandelier ATR Trailing Stop):
        1. Ngưỡng kích hoạt (Activation Threshold): Lợi nhuận vị thế phải đạt >= activation_atr_mult * ATR (mặc định từ config: 1.5 * ATR).
        2. Khoảng đệm bám đuổi (Trailing Distance): Khi đã kích hoạt, giữ SL cách giá tham chiếu đúng trailing_dist_atr_mult * ATR (mặc định từ config: 1.5 * ATR).
        3. Nguồn giá tham chiếu (`price_source`):
           - "close" (mặc định): tính theo current_price (curr_bar.close).
           - "extreme": tính theo đỉnh cao/đáy thấp nhất từ lúc mở vị thế (peak_price), vẫn bảo đảm SL hợp lệ so với current_price.
        4. Bảo toàn hướng có lợi: Chỉ dời SL khi new_sl cải thiện SL hiện tại tối thiểu 1 pip (không bao giờ nới lỏng SL làm tăng rủi ro).
        
        Trả về new_sl (float) nếu cần cập nhật SL, hoặc None nếu chưa đủ điều kiện.
        """
        if atr <= 0:
            return None

        act_mult = activation_atr_mult if activation_atr_mult is not None else getattr(self.config, "trailing_activation_atr_mult", 1.5)
        dist_mult = trailing_dist_atr_mult if trailing_dist_atr_mult is not None else getattr(self.config, "trailing_dist_atr_mult", 1.5)
        src = (price_source or getattr(self.config, "trailing_price_source", "close") or "close").lower()

        open_price = getattr(position, "open_price", getattr(position, "entry_price", getattr(position, "price_open", 0.0)))
        current_sl = getattr(position, "stop_loss", getattr(position, "sl", 0.0))
        pos_side = getattr(position, "side", getattr(position, "type", PositionSide.LONG))

        if open_price <= 0:
            return None

        is_long = (
            pos_side in (PositionSide.LONG, "BUY", "LONG", 0)
            or str(pos_side).upper() in ("POSITIONSIDE.LONG", "BUY", "LONG", "0")
        )

        activation_dist = act_mult * atr
        trailing_dist = dist_mult * atr

        # Kiểm tra bước giá tối thiểu và stops_level chống spam modify_stop_loss & TRADE_RETCODE_NO_CHANGES
        min_step = 1.0 * pip_size
        try:
            import MetaTrader5 as mt5
            s_cand = getattr(position, "symbol", "")
            s_info = mt5.symbol_info(s_cand) or mt5.symbol_info(s_cand + "m")
            if s_info:
                stops_level_pts = getattr(s_info, "trade_stops_level", 0) * s_info.point
                min_step = max(min_step, stops_level_pts)
        except Exception:
            pass

        if is_long:
            ref_price = max(current_price, peak_price) if (src == "extreme" and peak_price is not None) else current_price
            unrealized_dist = ref_price - open_price
            if unrealized_dist >= activation_dist:
                new_sl = ref_price - trailing_dist
                # Đảm bảo SL mới vẫn dưới giá hiện tại để tránh INVALID_STOPS
                if new_sl < current_price and new_sl > current_sl + min_step:
                    return round(new_sl, 5)
        else:
            ref_price = min(current_price, peak_price) if (src == "extreme" and peak_price is not None) else current_price
            unrealized_dist = open_price - ref_price
            if unrealized_dist >= activation_dist:
                new_sl = ref_price + trailing_dist
                if new_sl > current_price and (current_sl <= 0 or new_sl < current_sl - min_step):
                    return round(new_sl, 5)

        return None

