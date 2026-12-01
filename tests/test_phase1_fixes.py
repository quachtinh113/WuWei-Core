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
