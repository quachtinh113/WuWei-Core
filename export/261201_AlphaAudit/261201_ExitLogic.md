# WUWEI CORE — TRÍCH NGUYÊN VĂN CODE THOÁT LỆNH, S/L, TRAILING & KHỐI LƯỢNG (261201)

Tài liệu này trích **nguyên văn** các đoạn mã nguồn liên quan trực tiếp đến: (1) Thoát lệnh, (2) Stop Loss ban đầu, (3) Trailing Stop, và (4) Tính khối lượng (Position Sizing), kèm chính xác đường dẫn file và số dòng. Không chứa thông tin nhạy cảm.

---

## 1. CODE THOÁT LỆNH (EXIT LOGIC)

### 1.1. Live Intra-bar Donchian-10 Reversal Trigger (`live_trade.py`, dòng 329–342)
```python
                # 2. Đánh giá tín hiệu Live Tick theo giá thực tế curr_bar.close so với Donchian Bands chuẩn & Multi-Path Signal
                curr_action = SignalAction.NONE
                curr_channel = SignalChannel.NONE
                curr_reason = "Price within Donchian 20 bands"
                if current_pos and current_pos.side != PositionSide.FLAT:
                    if current_pos.side == PositionSide.LONG and curr_bar.close < sig_ev.exit_donchian_low:
                        curr_action = SignalAction.CLOSE_BUY
                        curr_channel = SignalChannel.DC20_BREAKOUT
                        curr_reason = f"Exit Long: Close ({curr_bar.close:.2f}) < Exit Low ({sig_ev.exit_donchian_low:.2f})"
                    elif current_pos.side == PositionSide.SHORT and curr_bar.close > sig_ev.exit_donchian_high:
                        curr_action = SignalAction.CLOSE_SELL
                        curr_channel = SignalChannel.DC20_BREAKOUT
                        curr_reason = f"Exit Short: Close ({curr_bar.close:.2f}) > Exit High ({sig_ev.exit_donchian_high:.2f})"
```

### 1.2. Thực thi Reversal Exit & Stagnation / Friday De-risk Exit trong Live (`live_trade.py`, dòng 395–420)
```python
                    # 1. Tự động đóng lệnh khi SignalEngine phát hiện Đảo Chiều Xu Hướng (Reversal Exit)
                    if (current_pos.side == PositionSide.LONG and signal_ev.action in (SignalAction.CLOSE_BUY, SignalAction.SELL)) or \
                       (current_pos.side == PositionSide.SHORT and signal_ev.action in (SignalAction.CLOSE_SELL, SignalAction.BUY)):
                        console.print(f"[bold red]🛑 SIGNAL REVERSAL DETECTED ON {sym}:[/] Closing position #{current_pos.ticket} immediately!")
                        if is_live_mode and current_pos.ticket:
                            if connector.close_position(current_pos.ticket, comment="WuWei Reversal Exit"):
                                notifier.send_position_closed(sym, current_pos.side.value, curr_bar.close, current_pos.unrealized_pnl, "Signal Reversal", current_pos.ticket)
                        order_status_str = f"[bold red]CLOSED (Reversal)[/]"

                    # 1b. Dynamic Stagnation Exit & Pre-Weekend De-risking (Dead Capital Guard)
                    elif (stag_eval := risk_engine.evaluate_stagnation_exit(
                        position=current_pos,
                        current_price=curr_bar.close,
                        current_time=datetime.now(),
                        atr=atr_val,
                        adx=regime_ev.adx,
                        config=settings.risk
                    ))[0]:
                        exit_reason = stag_eval[1] or "TIME_STOP"
                        comment = f"WuWei {exit_reason}"
                        console.print(f"[bold yellow]⏳ STAGNATION EXIT TRIGGERED ON {sym}:[/] Reason: {exit_reason} (Ticket #{current_pos.ticket})")
                        if is_live_mode and current_pos.ticket:
                            if connector.close_position(current_pos.ticket, comment=comment):
                                notifier.send_position_closed(sym, current_pos.side.value, curr_bar.close, current_pos.unrealized_pnl, exit_reason, current_pos.ticket)
                        order_status_str = f"[bold yellow]CLOSED ({exit_reason})[/]"
```

### 1.3. SignalEngine Closed-bar Reversal Exit (`engines/signal_engine.py`, dòng 174–184)
```python
        # 1. Kiểm tra tín hiệu thoát lệnh (Exit Signal) trước (Donchian Reversal Exit)
        if getattr(self.config, "enable_reversal_exit", True):
            if current_position == PositionSide.LONG and bar.close < exit_low:
                action = SignalAction.CLOSE_BUY
                channel = SignalChannel.DC20_BREAKOUT
                reason = f"Exit Long: Close ({bar.close:.2f}) < Donchian Lower Exit {self.config.exit_channel_period} ({exit_low:.2f})"
            elif current_position == PositionSide.SHORT and bar.close > exit_high:
                action = SignalAction.CLOSE_SELL
                channel = SignalChannel.DC20_BREAKOUT
                reason = f"Exit Short: Close ({bar.close:.2f}) > Donchian Upper Exit {self.config.exit_channel_period} ({exit_high:.2f})"
```

### 1.4. Stagnation Time-Stop & Friday De-risking (`engines/risk_engine.py`, dòng 501–555)
```python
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

        open_time = getattr(position, "open_time", getattr(position, "entry_time", current_time))
        holding_hours = (current_time - open_time).total_seconds() / 3600.0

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

        # 1. Pre-Weekend De-risking (Thứ Sáu, sau 20:00)
        if time_stop_friday_derisk and current_time.weekday() == 4 and current_time.hour >= 20:
            if unrealized_pnl_atr < time_stop_min_profit_atr:
                return True, ExitReason.FRIDAY_DERISK.value

        # 2. Dynamic Stagnation Exit
        if holding_hours >= time_stop_max_hours:
            # Giải phóng lệnh nếu không đạt Break-Even VÀ mất Momentum (ADX < 20)
            if unrealized_pnl_atr < time_stop_min_profit_atr and adx < 20.0:
                return True, ExitReason.TIME_STOP.value

        return False, None
```

### 1.5. Hàm đóng lệnh lên MT5 (`live_connector/mt5_connector.py`, dòng 404–441)
```python
    def close_position(self, ticket: int, comment: str = "WuWei Close") -> bool:
        """Đóng vị thế theo Ticket ID bằng lệnh ngược chiều"""
        positions = mt5.positions_get(ticket=ticket)
        if not positions or len(positions) == 0:
            print(f"[MT5Connector WARNING] Position #{ticket} not found to close.")
            return False

        pos = positions[0]
        broker_symbol = pos.symbol
        tick = mt5.symbol_info_tick(broker_symbol)
        if not tick:
            print(f"[MT5Connector ERROR] Cannot get tick to close position #{ticket} for {broker_symbol}")
            return False

        is_buy = pos.type == mt5.POSITION_TYPE_BUY
        order_type = mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY
        price = tick.bid if is_buy else tick.ask

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "position": ticket,
            "symbol": broker_symbol,
            "volume": float(pos.volume),
            "type": order_type,
            "price": price,
            "deviation": 25,
            "magic": self.magic,
            "comment": comment[:31],
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        result = mt5.order_send(request)
        if result and result.retcode == mt5.TRADE_RETCODE_DONE:
            print(f"[MT5Connector SUCCESS] Position #{ticket} closed at {result.price} (PnL recorded)")
            return True
        err = result.retcode if result else mt5.last_error()
        print(f"[MT5Connector ERROR] Close position #{ticket} failed: {err}")
        return False
```

### 1.6. Thoát lệnh trong `ExecutionEngine` (CHỈ DÙNG BACKTEST — KHÔNG gọi ở `live_trade.py`) (`engines/execution_engine.py`, dòng 191–222)
```python
        # -------------------------------------------------------------
        # 4. Kiểm tra Tín hiệu Thoát Lệnh từ SignalEngine (Kênh Donchian 10)
        # -------------------------------------------------------------
        if signal is not None:
            if position.side == PositionSide.LONG and signal.action == SignalAction.CLOSE_BUY:
                exit_price = bar.close - slippage_price
                trade = self._close_position(position, exit_price, bar.timestamp, ExitReason.SIGNAL_REVERSAL, spec, slippage_price)
                completed_trades.append(trade)
                return completed_trades
            elif position.side == PositionSide.SHORT and signal.action == SignalAction.CLOSE_SELL:
                exit_price = bar.close + slippage_price
                trade = self._close_position(position, exit_price, bar.timestamp, ExitReason.SIGNAL_REVERSAL, spec, slippage_price)
                completed_trades.append(trade)
                return completed_trades

        # Cập nhật Unrealized PnL cho vị thế còn mở
        self._update_unrealized_pnl(position, bar.close, spec)
        return completed_trades

    def emergency_liquidate_all(self, bar: BarEvent, reason: ExitReason = ExitReason.CIRCUIT_BREAKER) -> List[TradeRecord]:
        """
        Đóng khẩn cấp mọi vị thế đang mở khi chạm ngưỡng Circuit Breaker.
        """
        liquidated_trades: List[TradeRecord] = []
        for symbol, position in list(self.open_positions.items()):
            spec = self.symbol_specs[symbol]
            slippage_price = spec.slippage_pips * spec.pip_size
            exit_price = bar.close - slippage_price if position.side == PositionSide.LONG else bar.close + slippage_price
            trade = self._close_position(position, exit_price, bar.timestamp, reason, spec, slippage_price)
            liquidated_trades.append(trade)
        return liquidated_trades
```

---

## 2. CODE TÍNH STOP LOSS BAN ĐẦU (INITIAL S/L)

### 2.1. Khoảng cách S/L & Hard S/L (`engines/risk_engine.py`, dòng 317–339 và dòng 478–497)
```python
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
```
```python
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
```

### 2.2. Gửi lệnh kèm S/L & Deviation Guard (`live_connector/mt5_connector.py`, dòng 337–358)
```python
        # 2. MAX SLIPPAGE DEVIATION GUARD (Khóa trượt giá động theo khoảng cách SL)
        point = s_info.point if s_info.point > 0 else 0.0001
        sl_distance = abs(price - stop_loss)
        sl_distance_points = sl_distance / point if point > 0 else 50.0
        # Khống chế trượt giá tối đa 5% khoảng cách SL (kẹp trong [10, 80] points)
        dyn_deviation = int(sl_distance_points * 0.05)
        deviation = max(10, min(dyn_deviation, 80))

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": broker_symbol,
            "volume": float(norm_volume),
            "type": order_type,
            "price": price,
            "sl": float(round(stop_loss, s_info.digits)),
            "tp": 0.0,  # Vô Vi: R:R mở
            "deviation": deviation,
            "magic": self.magic,
            "comment": comment[:31],
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
```

---

## 3. CODE TRAILING STOP

### 3.1. Gọi Trailing Stop trong Live (`live_trade.py`, dòng 421–440)
```python
                    # 2. Cơ chế Trailing Stop Động Chống Ăn Non (Chandelier ATR Trailing)
                    # Mặc định kích hoạt khi lợi nhuận đạt tối thiểu >= 1.5 * ATR, giữ khoảng đệm đúng 1.5 * ATR cách giá hiện tại
                    # Khi DAILY_LOCK_MODE kích hoạt (đạt mục tiêu $120/ngày), siết buffer xuống 1.0 * ATR để bảo toàn 75-80% lãi
                    trail_act_mult = 1.0 if getattr(snapshot, "daily_lock_mode", False) else 1.5
                    trail_dist_mult = 1.0 if getattr(snapshot, "daily_lock_mode", False) else 1.5

                    new_trail_sl = risk_engine.evaluate_trailing_stop(
                        position=current_pos,
                        current_price=curr_bar.close,
                        atr=atr_val,
                        pip_size=pip_size,
                        activation_atr_mult=trail_act_mult,
                        trailing_dist_atr_mult=trail_dist_mult
                    )
                    if new_trail_sl is not None:
                        console.print(f"[bold green]📈 TRAILING STOP ADVANCED ON {sym}:[/] Moving SL {current_pos.stop_loss:.4f} -> {new_trail_sl:.4f}")
                        if is_live_mode and current_pos.ticket:
                            if connector.modify_stop_loss(current_pos.ticket, new_trail_sl, symbol=sym):
                                notifier.send_trailing_stop_updated(sym, current_pos.stop_loss, new_trail_sl, "Trailing Stop", current_pos.ticket)
```

### 3.2. Logic tính Trailing Stop (`engines/risk_engine.py`, dòng 556–616)
```python
    def evaluate_trailing_stop(
        self,
        position: Any,
        current_price: float,
        atr: float,
        pip_size: float = 0.0001,
        activation_atr_mult: float = 1.5,
        trailing_dist_atr_mult: float = 1.5,
    ) -> Optional[float]:
        """
        Cơ chế Trailing Stop Động Chống Ăn Non (Chandelier ATR Trailing Stop):
        1. Ngưỡng kích hoạt (Activation Threshold): Lợi nhuận vị thế phải đạt >= activation_atr_mult * ATR (mặc định 1.5 * ATR).
        2. Khoảng đệm bám đuổi (Trailing Distance): Khi đã kích hoạt, giữ SL cách giá hiện tại đúng trailing_dist_atr_mult * ATR (mặc định 1.5 * ATR).
        3. Bảo toàn hướng có lợi: Chỉ dời SL khi new_sl cải thiện SL hiện tại tối thiểu 1 pip (không bao giờ nới lỏng SL làm tăng rủi ro).
        
        Trả về new_sl (float) nếu cần cập nhật SL, hoặc None nếu chưa đủ điều kiện.
        """
        if atr <= 0:
            return None

        open_price = getattr(position, "open_price", getattr(position, "entry_price", getattr(position, "price_open", 0.0)))
        current_sl = getattr(position, "stop_loss", getattr(position, "sl", 0.0))
        pos_side = getattr(position, "side", getattr(position, "type", PositionSide.LONG))

        if open_price <= 0:
            return None

        is_long = (
            pos_side in (PositionSide.LONG, "BUY", "LONG", 0)
            or str(pos_side).upper() in ("POSITIONSIDE.LONG", "BUY", "LONG", "0")
        )

        activation_dist = activation_atr_mult * atr
        trailing_dist = trailing_dist_atr_mult * atr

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
            unrealized_dist = current_price - open_price
            if unrealized_dist >= activation_dist:
                new_sl = current_price - trailing_dist
                if new_sl > current_sl + min_step:
                    return round(new_sl, 5)
        else:
            unrealized_dist = open_price - current_price
            if unrealized_dist >= activation_dist:
                new_sl = current_price + trailing_dist
                if current_sl <= 0 or new_sl < current_sl - min_step:
                    return round(new_sl, 5)

        return None
```

### 3.3. Gửi lệnh sửa S/L lên MT5 (`live_connector/mt5_connector.py`, dòng 382–402)
```python
    def modify_stop_loss(self, ticket: int, new_sl: float, symbol: Optional[str] = None) -> bool:
        """Cập nhật dời Stop Loss (Break-even hoặc Trailing Stop) trên Broker Server"""
        digits = 2
        if symbol:
            broker_sym = self.resolve_symbol(symbol) or symbol
            s_info = mt5.symbol_info(broker_sym)
            if s_info:
                digits = s_info.digits

        request = {
            "action": mt5.TRADE_ACTION_SLTP,
            "position": ticket,
            "sl": float(round(new_sl, digits)),
            "tp": 0.0,
        }
        res = mt5.order_send(request)
        if res and res.retcode == mt5.TRADE_RETCODE_DONE:
            return True
        err = res.retcode if res else mt5.last_error()
        print(f"[MT5Connector WARNING] modify_stop_loss failed for #{ticket}: {err}")
        return False
```

### 3.4. Break-Even & Trailing trong `ExecutionEngine` (CHỈ DÙNG BACKTEST — KHÔNG gọi ở `live_trade.py`) (`engines/execution_engine.py`, dòng 149–190)
```python
        # -------------------------------------------------------------
        # 2. Cơ chế Break-Even: Dời SL về hòa vốn khi giá chạy +2.0 * N
        # -------------------------------------------------------------
        be_trigger_distance = self.config.breakeven_atr_trigger * n_atr
        if not position.breakeven_locked:
            if position.side == PositionSide.LONG:
                if position.highest_price >= position.entry_price + be_trigger_distance:
                    new_sl = position.entry_price + breakeven_buffer
                    if new_sl > position.stop_loss:
                        position.stop_loss = new_sl
                        position.breakeven_locked = True
            elif position.side == PositionSide.SHORT:
                if position.lowest_price <= position.entry_price - be_trigger_distance:
                    new_sl = position.entry_price - breakeven_buffer
                    if new_sl < position.stop_loss:
                        position.stop_loss = new_sl
                        position.breakeven_locked = True

        # -------------------------------------------------------------
        # 3. Cơ chế Trailing Stop: Donchian(10) hoặc Chandelier Exit
        # -------------------------------------------------------------
        if signal is not None:
            if self.config.trailing_mode == "DONCHIAN_10":
                if position.side == PositionSide.LONG:
                    # Nâng dần SL theo đáy 10 nến gần nhất (Không bao giờ hạ SL)
                    if signal.exit_donchian_low > position.stop_loss:
                        position.stop_loss = signal.exit_donchian_low
                elif position.side == PositionSide.SHORT:
                    # Kéo dần SL xuống theo đỉnh 10 nến gần nhất (Không bao giờ nâng SL)
                    if signal.exit_donchian_high < position.stop_loss:
                        position.stop_loss = signal.exit_donchian_high
            elif self.config.trailing_mode == "CHANDELIER":
                chandelier_dist = self.config.chandelier_atr_mult * n_atr
                if position.side == PositionSide.LONG:
                    chandelier_sl = position.highest_price - chandelier_dist
                    if chandelier_sl > position.stop_loss:
                        position.stop_loss = chandelier_sl
                elif position.side == PositionSide.SHORT:
                    chandelier_sl = position.lowest_price + chandelier_dist
                    if chandelier_sl < position.stop_loss:
                        position.stop_loss = chandelier_sl
```

---

## 4. CODE TÍNH KHỐI LƯỢNG (POSITION SIZING)

### 4.1. Sizing trong `RiskEngine.evaluate_order()` (`engines/risk_engine.py`, dòng 340–477)
```python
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
                if clipped_lots > max_lots_by_risk:
                    # Tự động scale khối lượng xuống để tổng rủi ro cắt lỗ không vượt quá giới hạn bằng đô la Mỹ
                    step = spec.lot_step
                    scaled_lots = math.floor(max_lots_by_risk / step) * step
                    scaled_lots = round(scaled_lots, 4)
                    clipped_lots = min(clipped_lots, scaled_lots)

            clipped_lots = float(np.clip(clipped_lots, spec.min_lot, spec.max_lot))
            if clipped_lots < spec.min_lot:
                return None, None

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
            step = spec.lot_step
            rounded_lots = math.floor(raw_lots / step) * step
            rounded_lots = round(rounded_lots, 4)

            # Tích hợp hàm min() đảm bảo không bao giờ vượt trần max_lot cấu hình
            clipped_lots = min(rounded_lots, spec.max_lot)
            clipped_lots = float(np.clip(clipped_lots, spec.min_lot, spec.max_lot))

            if clipped_lots < spec.min_lot:
                return None, None

            order_side = OrderSide.BUY if signal.action == SignalAction.BUY else OrderSide.SELL
            sizing_reason = f"Volatility Sized: {clipped_lots} lots | ATR={atr_n:.3f} (Risk 1.0%)"
```

### 4.2. Carver Position Sizer & Buffering (`core/carver_quant.py`, dòng 195–294)
```python
    def compute_target_and_buffers(
        self,
        equity: float,
        price_vol: float,
        forecast: float,
        instrument_weight: float = 1.0,
        daily_dd_pct: float = 0.0,
        quote_to_account_fx: float = 1.0,
        bars_per_day: float = 1.0
    ) -> Tuple[float, float, float, float]:
        """
        Trả về:
          (target_lots, lower_buffer_lots, upper_buffer_lots, vol_scalar)
        """
        if equity <= 0 or price_vol <= 0:
            return 0.0, 0.0, 0.0, 0.0

        # 1. Asymmetric Drawdown De-leveraging Overlay
        capital_scalar = 1.0
        if daily_dd_pct >= self.config.circuit_breaker_dd:
            capital_scalar = 0.0  # Khóa giao dịch
        elif daily_dd_pct >= self.config.deleveraging_dd_threshold:
            # Hạ tỷ trọng tuyến tính từ 1.0 xuống 0.2 khi DD tiến sát ngưỡng circuit breaker
            dd_range = self.config.circuit_breaker_dd - self.config.deleveraging_dd_threshold
            capital_scalar = max(0.2, 1.0 - 0.8 * ((daily_dd_pct - self.config.deleveraging_dd_threshold) / dd_range))

        effective_equity = equity * capital_scalar

        # 2. Daily Cash Volatility Target
        daily_cash_vol_target = effective_equity * (self.config.annual_vol_target / math.sqrt(252.0))

        # 3. Instrument Value Volatility in Account Currency (Quy đổi H1 -> Daily và Quote -> USD)
        price_vol_daily = price_vol * math.sqrt(bars_per_day) if bars_per_day > 1.0 else price_vol
        instrument_value_vol = price_vol_daily * self.contract_size * quote_to_account_fx

        if instrument_value_vol <= 1e-6:
            return 0.0, 0.0, 0.0, 0.0

        # 4. Volatility Scalar (Số hợp đồng để chịu đúng rủi ro mục tiêu khi forecast = 10.0)
        vol_scalar = daily_cash_vol_target / instrument_value_vol

        # 5. Raw Target Position
        # Target = Vol_Scalar * (Forecast / 10.0) * IDM * Weight
        raw_target = (
            vol_scalar
            * (forecast / self.config.average_absolute_forecast)
            * self.config.idm
            * instrument_weight
        )

        # 6. Buffer Calculation (Vô Vi Inertia)
        # Buffer = 10% của giá trị quy mô chuẩn
        buffer_width = max(
            self.config.buffer_ratio * vol_scalar * self.config.idm * instrument_weight,
            self.min_lot
        )

        lower_buffer = raw_target - buffer_width
        upper_buffer = raw_target + buffer_width

        return raw_target, lower_buffer, upper_buffer, vol_scalar

    def resolve_buffered_trade(
        self,
        current_lots: float,
        target_lots: float,
        lower_buffer: float,
        upper_buffer: float
    ) -> float:
        """
        Triết lý Vô Vi - Carver Buffering:
        - Nếu current_lots nằm giữa [lower_buffer, upper_buffer]:
          KHÔNG LÀM GÌ CẢ (return current_lots). Tiết kiệm hoàn toàn spread & commission!
        - Nếu current_lots < lower_buffer:
          Chỉ mua bù lên mức lower_buffer!
        - Nếu current_lots > upper_buffer:
          Chỉ bán giảm về mức upper_buffer!
        """
        # Nếu target bằng 0 (đóng trạng thái hoàn toàn do NO_TREND hoặc Circuit Breaker)
        if abs(target_lots) < 1e-5:
            return 0.0

        if current_lots < lower_buffer:
            new_position = lower_buffer
        elif current_lots > upper_buffer:
            new_position = upper_buffer
        else:
            # Ở trạng thái Vô Vi (Không giao dịch vi tế)
            return current_lots

        # Làm tròn theo lot_step
        sign = 1.0 if new_position >= 0 else -1.0
        abs_lots = abs(new_position)
        stepped_lots = math.floor(abs_lots / self.lot_step) * self.lot_step
        clipped_lots = float(np.clip(stepped_lots, 0.0, self.max_lot))

        if clipped_lots < self.min_lot:
            return 0.0

        return sign * round(clipped_lots, 4)
```

### 4.3. Chuẩn hóa khối lượng tại Broker & Trọng số danh mục (`live_connector/mt5_connector.py`, dòng 314–332 & `engines/portfolio_allocator.py`, dòng 284–312)
```python
        # 1b. DYNAMIC BROKER VOLUME VALIDATION & NORMALIZATION (Triệt tiêu Retcode 10014)
        vol_min = float(s_info.volume_min) if s_info.volume_min and s_info.volume_min > 0 else 0.01
        vol_max = float(s_info.volume_max) if s_info.volume_max and s_info.volume_max > 0 else 100.0
        vol_step = float(s_info.volume_step) if s_info.volume_step and s_info.volume_step > 0 else 0.01

        if float(volume) < vol_min:
            reject_msg = (
                f"[ORDER_REJECTED] Volume {volume:.4f}L < Minimum Broker Volume {vol_min:.2f}L "
                f"for {broker_symbol} (Trade Dropped to Prevent Retcode 10014)"
            )
            print(f"[MT5Connector WARNING] {reject_msg}")
            self._log_execution_audit(reject_msg)
            return None

        # Chuẩn hóa khối lượng theo bước nhảy lot (volume_step) và trần volume_max
        step_mult = round(float(volume) / vol_step)
        norm_volume = round(step_mult * vol_step, 4)
        norm_volume = min(max(norm_volume, vol_min), vol_max)
```
```python
    def compute_diversified_weights(
        self,
        active_symbols: List[str],
        open_positions: Dict[str, Position],
    ) -> Dict[str, float]:
        """
        Tính trọng số đa dạng hóa Robert Carver cho từng tài sản.
        Tài sản thuộc nhóm ngành có ít vị thế sẽ nhận tỷ trọng cao hơn.
        """
        total = len(active_symbols)
        if total == 0:
            return {}

        base_weight = 1.0 / total
        weights: Dict[str, float] = {}

        sector_counts: Dict[str, int] = {}
        for s in active_symbols:
            sec = SECTOR_MAP.get(s, "OTHER")
            sector_counts[sec] = sector_counts.get(sec, 0) + 1

        for s in active_symbols:
            sec = SECTOR_MAP.get(s, "OTHER")
            cap = SECTOR_MAX_RISK_CAPS.get(sec, 0.20)
            sec_n = max(sector_counts.get(sec, 1), 1)
            # Trọng số được giới hạn không vượt quá cap / số lượng tài sản trong nhóm
            w = min(base_weight, cap / sec_n)
            weights[s] = max(w, 0.01)

        return weights
```
