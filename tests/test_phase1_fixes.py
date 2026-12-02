"""
WuWei Core v1.1.0 — Phase 1 Bug-Fix Unit Tests
Dedicated regression tests covering all 11 Phase 1 fixes.
"""
from __future__ import annotations

from datetime import datetime, timezone
import sys
import pytest

from config.settings import CarverConfigModel, RiskConfig, SymbolSpecification, get_settings
from core.events import SignalEvent
from core.types import RegimeState, SignalAction, SignalChannel
from engines.risk_engine import RiskEngine


def _make_signal(
    symbol: str,
    action: SignalAction = SignalAction.BUY,
    atr: float = 0.5,
    channel: SignalChannel = SignalChannel.PULLBACK_MID20,
    forecast: float = 12.0,
    ts: datetime | None = None,
) -> SignalEvent:
    return SignalEvent(
        symbol=symbol,
        timestamp=ts or datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
        action=action,
        entry_donchian_high=45.0,
        entry_donchian_low=40.0,
        exit_donchian_high=44.5,
        exit_donchian_low=41.0,
        atr=atr,
        regime_state=RegimeState.TRENDING_BULL,
        reason="unit test signal",
        carver_forecast=forecast,
        signal_channel=channel,
    )


# ==============================================================================
# FIX 1: Drop trade when lot-by-risk < min_lot (Carver & Classic branches)
# ==============================================================================

def test_fix1_carver_drops_trade_when_min_lot_exceeds_max_usd_risk(monkeypatch):
    """XAGUSD pullback: 0.01L SL risk ($50) > pullback cap (~$31.5) -> must drop, NOT force 0.01L."""
    monkeypatch.setitem(sys.modules, "MetaTrader5", None)
    spec = SymbolSpecification(
        contract_size=5000.0,
        point_size=0.001,
        pip_size=0.01,
        tick_size=0.001,
        tick_value=5.0,
        min_lot=0.01,
        max_lot=5.0,
        lot_step=0.01,
    )
    risk_cfg = RiskConfig(
        risk_per_trade_pct=0.0075,
        pullback_risk_pct=0.0035,
        max_usd_risk_per_trade=85.0,
        stop_loss_atr_mult=2.0,
    )
    carver_cfg = CarverConfigModel(enabled=True, annual_vol_target=0.20, forecast_cap=20.0, fdm=1.25)
    eng = RiskEngine(risk_cfg, {"XAGUSD": spec}, carver_config=carver_cfg)
    eng.reset(9000.0)
    # Seed price vol
    for p in [43.0, 43.2, 43.5, 43.1, 43.8, 44.0]:
        eng.carver_vol_estimators["XAGUSD"].update(p)

    snap = eng.update_account_state(datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc), 9000.0, 9000.0)
    # atr=0.5 -> sl_dist=1.0 -> 0.01L * 5000 * 1.0 = $50 > $31.50 (0.35% of $9000)
    sig = _make_signal("XAGUSD", atr=0.50, channel=SignalChannel.PULLBACK_MID20, forecast=15.0)
    order, reason = eng.evaluate_order(sig, current_price=44.0, account=snap, open_positions={})
    assert order is None
    assert reason is not None and "LOT_BELOW_MIN_BY_RISK" in reason


def test_fix1_classic_drops_trade_when_raw_lot_below_min_lot(monkeypatch):
    """Classic fixed-risk sizing: if raw_lots < min_lot -> must return None, NOT clip up to min_lot."""
    monkeypatch.setitem(sys.modules, "MetaTrader5", None)
    spec = SymbolSpecification(
        contract_size=5000.0,
        point_size=0.001,
        pip_size=0.01,
        tick_size=0.001,
        tick_value=5.0,
        min_lot=0.01,
        max_lot=5.0,
        lot_step=0.01,
    )
    risk_cfg = RiskConfig(risk_per_trade_pct=0.003, stop_loss_atr_mult=2.0)
    carver_cfg = CarverConfigModel(enabled=False)
    eng = RiskEngine(risk_cfg, {"XAGUSD": spec}, carver_config=carver_cfg)
    eng.reset(9000.0)
    snap = eng.update_account_state(datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc), 9000.0, 9000.0)
    # risk_capital = $27, cost_per_lot = 1.0 * 5000 = $5000 -> raw_lots = 0.0054 < 0.01
    sig = _make_signal("XAGUSD", atr=0.50, channel=SignalChannel.DC20_BREAKOUT)
    order, reason = eng.evaluate_order(sig, current_price=44.0, account=snap, open_positions={})
    assert order is None
    assert reason is not None and "LOT_BELOW_MIN_BY_RISK" in reason


# ==============================================================================
# FIX 2: Closed-bar signal cache expires after 1 scan cycle / order / close
# ==============================================================================

def test_fix2_closed_bar_signal_valid_only_for_one_cycle():
    from live_trade import clear_signal_cache, consume_closed_bar_entry_signal

    sig = _make_signal("USDJPY", action=SignalAction.BUY, channel=SignalChannel.CARVER_FC)
    cache = {"USDJPY": sig}

    # First scan cycle consumes the closed-bar signal
    first = consume_closed_bar_entry_signal(cache, "USDJPY")
    assert first is sig
    assert "USDJPY" not in cache

    # Subsequent intra-hour scan cycle must NOT reuse the stale cached signal
    second = consume_closed_bar_entry_signal(cache, "USDJPY")
    assert second is None

    # Explicit clearing after order send / position close removes any pending signal
    cache["USDJPY"] = sig
    clear_signal_cache(cache, "USDJPY")
    assert "USDJPY" not in cache


# ==============================================================================
# FIX 3: Intra-cycle provisional position tracking for portfolio filters
# ==============================================================================

def test_fix3_provisional_positions_enforced_within_same_scan_cycle():
    from core.events import OrderEvent
    from core.types import OrderSide, OrderType
    from engines.portfolio_allocator import PortfolioAllocator
    from live_trade import register_provisional_position

    allocator = PortfolioAllocator(["EURUSD", "GBPUSD", "NZDUSD", "BTCUSD", "ETHUSD"], correlation_lookback=20)
    # Feed perfectly correlated BTC/ETH prices
    for i in range(25):
        allocator.update_prices({"BTCUSD": 60000.0 + i * 100.0, "ETHUSD": 1600.0 + i * 3.0})

    effective = {}
    ts = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)

    # 1. Same-cycle BTCUSD BUY + ETHUSD BUY -> CORRELATION_FILTER must block ETHUSD
    btc_ord = OrderEvent("o1", "BTCUSD", ts, OrderSide.BUY, OrderType.MARKET, 0.01, 62000.0, 61000.0, None)
    register_provisional_position(effective, "BTCUSD", btc_ord, 62000.0, 500.0)
    corr_hit, _ = allocator.check_correlation_conflict("ETHUSD", "BUY", effective)
    assert corr_hit is True

    # 2. Same-cycle EURUSD SELL + GBPUSD SELL -> 3rd LONG_USD (NZDUSD SELL) must hit SECTOR_CAP & USD_CLUSTER_CAP
    for sym, px in [("EURUSD", 1.10), ("GBPUSD", 1.30)]:
        ord_ev = OrderEvent(f"o_{sym}", sym, ts, OrderSide.SELL, OrderType.MARKET, 0.1, px, px + 0.01, None)
        register_provisional_position(effective, sym, ord_ev, px, 0.005)

    sec_hit, _ = allocator.check_sector_risk_limit("NZDUSD", effective, max_positions_per_sector=2)
    usd_hit, _ = allocator.check_usd_cluster_cap("NZDUSD", "SELL", effective, max_usd_positions=2)
    assert sec_hit is True
    assert usd_hit is True


# ==============================================================================
# FIX 4: mt5_connector timedelta import & Anti-Streak Cooldown wiring
# ==============================================================================

def test_fix4_mt5_get_recent_closed_deals_and_anti_streak_cooldown(monkeypatch):
    from types import SimpleNamespace
    from datetime import timedelta
    from live_connector import mt5_connector

    now = datetime(2026, 12, 1, 14, 0, 0)
    fake_deals = [
        SimpleNamespace(symbol="EURGBPm", entry=0, time=(now - timedelta(hours=5)).timestamp(), profit=0.0, commission=0.0, swap=0.0),
        SimpleNamespace(symbol="EURGBPm", entry=1, time=(now - timedelta(hours=4)).timestamp(), profit=-20.0, commission=0.0, swap=0.0),
        SimpleNamespace(symbol="EURGBPm", entry=1, time=(now - timedelta(hours=2)).timestamp(), profit=-15.0, commission=0.0, swap=0.0),
    ]

    monkeypatch.setattr(mt5_connector.mt5, "history_deals_get", lambda f, t: fake_deals)
    conn = mt5_connector.MT5Connector(login=0, password="", server="")
    conn.is_connected = True

    closed = conn.get_recent_closed_deals(hours=24.0)
    assert len(closed) == 2  # Only entry == 1 deals returned (no NameError on timedelta)

    # Wire into RiskEngine via AccountSnapshot.recent_closed_deals -> must activate 12h cooldown
    spec = SymbolSpecification(
        contract_size=100000.0, point_size=1e-5, pip_size=0.0001, tick_size=1e-5, tick_value=1.32,
        min_lot=0.01, max_lot=50.0, lot_step=0.01,
    )
    eng = RiskEngine(RiskConfig(), {"EURGBP": spec}, carver_config=CarverConfigModel(enabled=False))
    eng.reset(9000.0)
    snap = eng.update_account_state(now, 9000.0, 9000.0, recent_closed_deals=closed)
    assert len(snap.recent_closed_deals) == 2

    sig = _make_signal("EURGBP", atr=0.001, channel=SignalChannel.DC20_BREAKOUT, ts=now)
    order, _ = eng.evaluate_order(sig, current_price=0.84, account=snap, open_positions={})
    assert order is None
    assert "EURGBP" in eng.symbol_cooldowns


# ==============================================================================
# FIX 5: UTC-aware datetimes across ENTRY_FREEZE, FRIDAY_DERISK, daily reset
# ==============================================================================

def test_fix5_utc_timezone_entry_freeze_friday_derisk_and_daily_reset():
    from datetime import timedelta
    from core.types import Position, PositionSide, ensure_utc
    from engines.signal_engine import check_entry_freeze

    tz_vn = timezone(timedelta(hours=7))

    # Friday 19:00 VN = Friday 12:00 UTC -> MUST NOT trigger ENTRY_FREEZE or FRIDAY_DERISK
    fri_19_vn = datetime(2026, 11, 27, 19, 0, tzinfo=tz_vn)
    assert check_entry_freeze(fri_19_vn) is False

    # Saturday 01:00 VN = Friday 18:00 UTC -> MUST trigger ENTRY_FREEZE
    sat_01_vn = datetime(2026, 11, 28, 1, 0, tzinfo=tz_vn)
    assert check_entry_freeze(sat_01_vn) is True

    # FRIDAY_DERISK: Friday 21:00 VN (14:00 UTC) -> False; Saturday 03:00 VN (Friday 20:00 UTC) -> True
    eng = RiskEngine(RiskConfig(), {}, carver_config=CarverConfigModel(enabled=False))
    eng.reset(9000.0)
    pos = Position(
        symbol="EURUSD", side=PositionSide.LONG, volume=0.1,
        entry_price=1.1000, entry_time=datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc),
        current_price=1.1002, stop_loss=1.0980, atr_at_entry=0.0010,
    )
    hit_vn_21, _ = eng.evaluate_stagnation_exit(pos, 1.1002, datetime(2026, 11, 27, 21, 0, tzinfo=tz_vn), 0.0010, 25.0)
    hit_utc_20, reason_utc_20 = eng.evaluate_stagnation_exit(pos, 1.1002, datetime(2026, 11, 28, 3, 0, tzinfo=tz_vn), 0.0010, 25.0)
    assert hit_vn_21 is False
    assert hit_utc_20 is True and reason_utc_20 == "FRIDAY_DERISK"

    # Daily equity reset must happen at 00:00 UTC (07:00 VN), NOT 00:00 VN (17:00 UTC)
    snap1 = eng.update_account_state(datetime(2026, 12, 1, 23, 30, tzinfo=tz_vn), 9000.0, 9000.0)  # 16:30 UTC Dec 1
    snap2 = eng.update_account_state(datetime(2026, 12, 2, 1, 0, tzinfo=tz_vn), 8950.0, 8950.0)   # 18:00 UTC Dec 1 (same UTC day!)
    assert snap2.daily_starting_equity == 9000.0
    assert snap2.timestamp.tzinfo == timezone.utc
    snap3 = eng.update_account_state(datetime(2026, 12, 2, 7, 5, tzinfo=tz_vn), 8950.0, 8950.0)   # 00:05 UTC Dec 2 (new UTC day!)
    assert snap3.daily_starting_equity == 8950.0


# ==============================================================================
# FIX 6: reversal_exit_mode = intrabar | closed_bar | off (default = intrabar)
# ==============================================================================

def test_fix6_reversal_exit_modes_and_default():
    from core.types import Position, PositionSide
    from live_trade import evaluate_live_reversal_exit

    settings = get_settings()
    assert settings.signal.reversal_exit_mode == "intrabar"

    pos = Position(
        symbol="EURUSD", side=PositionSide.LONG, volume=0.1,
        entry_price=1.1000, entry_time=datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
        current_price=1.0940, stop_loss=1.0900, atr_at_entry=0.0020,
    )
    closed_exit_sig = _make_signal("EURUSD", action=SignalAction.CLOSE_BUY)

    # 1. intrabar fires even when fresh_sig_ev is None
    act_i, _, _ = evaluate_live_reversal_exit("intrabar", pos, 1.0940, None, 1.1050, 1.0950)
    assert act_i == SignalAction.CLOSE_BUY

    # 2. closed_bar does NOT fire mid-bar (fresh_sig_ev is None), fires on closed bar signal
    act_c_mid, _, _ = evaluate_live_reversal_exit("closed_bar", pos, 1.0940, None, 1.1050, 1.0950)
    act_c_close, _, _ = evaluate_live_reversal_exit("closed_bar", pos, 1.0940, closed_exit_sig, 1.1050, 1.0950)
    assert act_c_mid == SignalAction.NONE
    assert act_c_close == SignalAction.CLOSE_BUY

    # 3. off never fires even with closed-bar exit signal
    act_off, _, _ = evaluate_live_reversal_exit("off", pos, 1.0940, closed_exit_sig, 1.1050, 1.0950)
    assert act_off == SignalAction.NONE


# ==============================================================================
# FIX 7: Trailing stop config params + close vs extreme price source
# ==============================================================================

def test_fix7_trailing_stop_config_defaults_and_price_sources(monkeypatch):
    from core.types import Position, PositionSide

    monkeypatch.setitem(sys.modules, "MetaTrader5", None)
    settings = get_settings()
    assert settings.risk.trailing_activation_atr_mult == 1.5
    assert settings.risk.trailing_dist_atr_mult == 1.5
    assert settings.risk.trailing_lock_activation_atr_mult == 1.0
    assert settings.risk.trailing_lock_dist_atr_mult == 1.0
    assert settings.risk.trailing_price_source == "close"

    eng = RiskEngine(settings.risk, {}, carver_config=CarverConfigModel(enabled=False))
    pos = Position(
        symbol="EURUSD", side=PositionSide.LONG, volume=0.1,
        entry_price=1.1000, entry_time=datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
        current_price=1.1010, stop_loss=1.0980, atr_at_entry=0.0010,
    )
    # Current close (+1.0 ATR) < 1.5 ATR activation, while peak (+2.0 ATR) >= 1.5 ATR:
    sl_close = eng.evaluate_trailing_stop(pos, current_price=1.1010, atr=0.0010, pip_size=0.0001, peak_price=1.1020, price_source="close")
    sl_extreme = eng.evaluate_trailing_stop(pos, current_price=1.1010, atr=0.0010, pip_size=0.0001, peak_price=1.1020, price_source="extreme")
    assert sl_close is None
    assert sl_extreme == pytest.approx(1.1005, abs=1e-5)


# ==============================================================================
# FIX 8: Order comment includes signal_channel + audit log on SL modify & close
# ==============================================================================

def test_fix8_order_comment_and_audit_logging(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from live_connector import mt5_connector
    from live_trade import build_order_comment

    # 1. Comment formatting with signal_channel (<= 31 chars)
    c1 = build_order_comment("BUY", SignalChannel.CARVER_FC)
    c2 = build_order_comment("SELL", SignalChannel.PULLBACK_MID20)
    c3 = build_order_comment("BUY", SignalChannel.DC20_BREAKOUT)
    assert "CARVER_FC" in c1 and len(c1) <= 31
    assert "PULLBACK_MID20" in c2 and len(c2) <= 31
    assert "DC20_BREAKOUT" in c3 and len(c3) <= 31

    # 2. Audit log records modify_stop_loss and close_position with reason
    conn = mt5_connector.MT5Connector(login=0, password="", server="")
    conn.audit_log_path = tmp_path / "test_audit.log"
    conn.symbol_map["EURUSD"] = "EURUSDm"

    monkeypatch.setattr(mt5_connector.mt5, "symbol_info", lambda s: SimpleNamespace(digits=5, point=1e-5))
    monkeypatch.setattr(mt5_connector.mt5, "symbol_info_tick", lambda s: SimpleNamespace(bid=1.1050, ask=1.1052))
    monkeypatch.setattr(mt5_connector.mt5, "positions_get", lambda ticket=None: [SimpleNamespace(symbol="EURUSDm", type=mt5_connector.mt5.POSITION_TYPE_BUY, volume=0.10)])
    monkeypatch.setattr(mt5_connector.mt5, "order_send", lambda req: SimpleNamespace(retcode=mt5_connector.mt5.TRADE_RETCODE_DONE, price=1.1050, order=999))

    assert conn.modify_stop_loss(12345, 1.10123, symbol="EURUSD", old_sl=1.09900, reason="Trailing Stop 1.5/1.5") is True
    assert conn.close_position(12345, comment="WuWei TIME_STOP", reason="TIME_STOP") is True

    log_text = conn.audit_log_path.read_text(encoding="utf-8")
    assert "[SL_MODIFIED] Ticket=#12345" in log_text
    assert "OldSL=1.09900 -> NewSL=1.10123" in log_text
    assert "[POSITION_CLOSED] Ticket=#12345" in log_text
    assert "Reason=TIME_STOP" in log_text


# ==============================================================================
# FIX 9: Single-instance lockfile prevents 2 bot processes with same magic
# ==============================================================================

def test_fix9_single_instance_lock_blocks_duplicate_magic(tmp_path):
    from live_trade import SingleInstanceLock

    lock1 = SingleInstanceLock(magic=260999, lock_dir=tmp_path)
    lock2 = SingleInstanceLock(magic=260999, lock_dir=tmp_path)
    lock_other = SingleInstanceLock(magic=261000, lock_dir=tmp_path)

    assert lock1.acquire() is True
    # Second instance with same magic must be blocked
    assert lock2.acquire() is False
    # Different magic acquires independently
    assert lock_other.acquire() is True

    lock1.release()
    lock_other.release()

    # After release, second instance can now acquire
    assert lock2.acquire() is True
    lock2.release()


# ==============================================================================
# FIX 10: Exclude XAGUSD in system.excluded_symbols
# ==============================================================================

def test_fix10_xagusd_excluded_from_active_universe():
    settings = get_settings()
    excluded_upper = [s.upper() for s in settings.system.excluded_symbols]
    assert "XAGUSD" in excluded_upper
    active = [s for s in settings.symbols.keys() if s.upper() not in excluded_upper]
    assert "XAGUSD" not in active
    assert "XAUUSD" in active


# ==============================================================================
# FIX 11: Never skip final closed H1 bar before market breaks (2026-11-28 04:00 VN)
# ==============================================================================

def test_fix11_no_missed_closed_bar_across_weekend_and_rollover_gaps():
    from core.events import BarEvent
    from live_trade import extract_unprocessed_closed_bars

    def _bar(ts_utc: datetime, close: float) -> BarEvent:
        return BarEvent(symbol="GBPUSD", timestamp=ts_utc, open=close, high=close + 0.001, low=close - 0.001, close=close, volume=100.0)

    # Exact 2026-11-28 04:00 VN = 2026-11-27 21:00 UTC (final FX H1 bar before weekend close)
    b_19 = _bar(datetime(2026, 11, 27, 19, 0, tzinfo=timezone.utc), 1.3110)
    b_20 = _bar(datetime(2026, 11, 27, 20, 0, tzinfo=timezone.utc), 1.3105)
    b_21 = _bar(datetime(2026, 11, 27, 21, 0, tzinfo=timezone.utc), 1.3100)  # 2026-11-28 04:00 VN!
    b_mon_22 = _bar(datetime(2026, 11, 29, 22, 0, tzinfo=timezone.utc), 1.3095)  # Mon 05:00 VN
    b_mon_23 = _bar(datetime(2026, 11, 29, 23, 0, tzinfo=timezone.utc), 1.3092)  # Mon 06:00 VN (forming)

    last_closed = b_20.timestamp

    # Scenario A: Friday 22:01 UTC (market closed, MT5 still returns [19:00, 20:00, 21:00])
    # Old latest_bars[-2] only checked 20:00 and skipped 21:00! New logic MUST capture 21:00 immediately.
    new_bars_a, curr_a = extract_unprocessed_closed_bars(
        [b_19, b_20, b_21], last_closed, now_utc=datetime(2026, 11, 27, 22, 1, tzinfo=timezone.utc), timeframe_str="H1"
    )
    assert [b.timestamp for b in new_bars_a] == [b_21.timestamp]
    assert curr_a is b_21

    # Scenario B: Even if bot was offline over weekend and Monday poll returns [20:00, 21:00, 22:00, 23:00 (forming)],
    # old latest_bars[-2] only fed 22:00 and permanently dropped 21:00! New logic MUST feed [21:00, 22:00] in order.
    new_bars_b, curr_b = extract_unprocessed_closed_bars(
        [b_20, b_21, b_mon_22, b_mon_23], last_closed, now_utc=datetime(2026, 11, 29, 23, 5, tzinfo=timezone.utc), timeframe_str="H1"
    )
    assert [b.timestamp for b in new_bars_b] == [b_21.timestamp, b_mon_22.timestamp]
    assert curr_b is b_mon_23

    # Scenario C: Normal mid-hour poll (23:10 UTC) with no newly closed bar -> empty list (no duplicate updates)
    new_bars_c, _ = extract_unprocessed_closed_bars(
        [b_20, b_21, b_mon_22, b_mon_23], b_mon_22.timestamp, now_utc=datetime(2026, 11, 29, 23, 10, tzinfo=timezone.utc), timeframe_str="H1"
    )
    assert new_bars_c == []
