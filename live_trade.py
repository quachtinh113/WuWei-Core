"""
WuWei Core - MetaTrader 5 Live Multi-Asset Trading Daemon
Institutional Systematic Trend-Following Platform (Robert Carver x WuWei)
Featuring:
- Phase 1: Real-Time Position Lifecycle, Break-Even & Dynamic Trailing Stop Sync
- Phase 2: Carver Correlation Matrix, De-correlation Filter & Sector Risk Caps
- Phase 3: Non-Blocking Telegram Live Alerts & Real-Time JSON/HTML Web Telemetry
- Phase 4: Auto-Recovery Watchdog & 24/7 Resilient Reconnection Architecture
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional
from dotenv import load_dotenv
import MetaTrader5 as mt5
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

# Đảm bảo mã hóa UTF-8 trên Windows Console
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# Nạp thông tin cấu hình từ .env
load_dotenv(CURRENT_DIR / ".env")

from config.settings import get_settings
from core.events import BarEvent, SignalEvent
from core.types import ExitReason, Position, PositionSide, RegimeState, SignalAction, SignalChannel, ensure_utc
from engines.execution_engine import ExecutionEngine
from engines.portfolio_allocator import PortfolioAllocator, SECTOR_MAP
from engines.regime_engine import RegimeEngine
from engines.risk_engine import RiskEngine
from engines.signal_engine import SignalEngine, check_entry_freeze
from live_connector.mt5_connector import MT5Connector
from live_connector.telegram_notifier import TelegramNotifier


ASSET_CLASS_MAP = {
    "XAUUSD": "Precious Metals",
    "XAGUSD": "Precious Metals",
    "EURUSD": "FX Major",
    "GBPUSD": "FX Major",
    "USDJPY": "FX Major",
    "AUDUSD": "FX Major",
    "USDCAD": "FX Major",
    "USDCHF": "FX Major",
    "NZDUSD": "FX Major",
    "EURJPY": "FX Cross",
    "GBPJPY": "FX Cross",
    "EURGBP": "FX Cross",
    "AUDJPY": "FX Cross",
    "US30": "Equity Index",
    "US500": "Equity Index",
    "USTEC": "Equity Index",
    "DE30": "Equity Index",
    "USOIL": "Energy Commodity",
    "UKOIL": "Energy Commodity",
    "BTCUSD": "Cryptocurrency",
    "ETHUSD": "Cryptocurrency",
}


def parse_args():
    parser = argparse.ArgumentParser(
        description="WuWei Core - MT5 Institutional Live Execution Daemon (4-Stage Pipeline)"
    )
    parser.add_argument(
        "--symbols",
        type=str,
        default="ALL",
        help="Danh sách cặp tài sản giao dịch, phân cách bằng dấu phẩy hoặc 'ALL' (Default: ALL)",
    )
    parser.add_argument(
        "--timeframe",
        type=str,
        default="H1",
        choices=["M1", "M5", "M15", "M30", "H1", "H4", "D1"],
        help="Khung thời gian nến (Default: H1)",
    )
    parser.add_argument(
        "--scan-interval",
        type=int,
        default=30,
        help="Thời gian chờ giữa các chu kỳ quét (giây, Default: 30)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Chế độ giám sát tín hiệu thời gian thực (Không gửi lệnh thật vào MT5)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Chỉ quét 1 chu kỳ hiện tại rồi thoát",
    )
    parser.add_argument(
        "--magic",
        type=int,
        default=260999,
        help="MT5 Magic Number của instance bot (Default: 260999)",
    )
    return parser.parse_args()


def export_telemetry_state(
    account_data: dict,
    assets_data: list,
    output_path: Path,
) -> None:
    """Xuất trạng thái hệ thống ra file JSON để phục vụ Web Dashboard"""
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "account": account_data,
            "assets": assets_data,
        }
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def clear_signal_cache(last_signal_events: Dict[str, Any], symbol: str) -> None:
    """Xoá tín hiệu nến đóng đã cache của symbol (sau khi gửi lệnh, đóng vị thế, hoặc hết chu kỳ quét)."""
    last_signal_events.pop(symbol, None)


def consume_closed_bar_entry_signal(
    last_signal_events: Dict[str, Any],
    symbol: str,
) -> Optional[SignalEvent]:
    """
    Lấy và tiêu thụ tín hiệu nến đóng của symbol (chỉ có hiệu lực đúng 1 chu kỳ quét).
    Đảm bảo tín hiệu không bị lặp lại ở các chu kỳ 30s tiếp theo trong cùng giờ H1.
    """
    return last_signal_events.pop(symbol, None)


def register_provisional_position(
    effective_positions: Dict[str, Position],
    symbol: str,
    order_ev: Any,
    current_price: float,
    atr: float,
) -> Position:
    """
    Cập nhật vị thế tạm vào effective_positions ngay khi lệnh được duyệt trong cùng chu kỳ quét,
    để các bộ lọc SECTOR_CAP / USD_CLUSTER / CORRELATION của các mã quét sau nhìn thấy nhau.
    """
    side = PositionSide.LONG if order_ev.side.value == "BUY" else PositionSide.SHORT
    pos = Position(
        symbol=symbol,
        side=side,
        volume=order_ev.volume,
        entry_price=current_price,
        entry_time=order_ev.timestamp,
        current_price=current_price,
        stop_loss=order_ev.stop_loss,
        take_profit=order_ev.take_profit,
        atr_at_entry=atr,
    )
    effective_positions[symbol] = pos
    return pos


def evaluate_live_reversal_exit(
    mode: str,
    current_pos: Position,
    curr_bar_close: float,
    fresh_sig_ev: Optional[SignalEvent],
    exit_donchian_high: float,
    exit_donchian_low: float,
) -> tuple[SignalAction, SignalChannel, str]:
    """
    Đánh giá thoát đảo chiều DC10 theo cấu hình reversal_exit_mode:
      - 'off': không bao giờ thoát bằng DC10
      - 'intrabar': kiểm tra curr_bar.close < exit_low / > exit_high mỗi chu kỳ quét
      - 'closed_bar': chỉ thoát khi nến H1 vừa đóng xác nhận phá vỡ DC10
    """
    norm_mode = (mode or "intrabar").lower()
    if norm_mode == "off":
        return SignalAction.NONE, SignalChannel.NONE, "DC10 reversal exit off"
    if norm_mode == "closed_bar":
        if fresh_sig_ev is not None:
            if current_pos.side == PositionSide.LONG and fresh_sig_ev.action == SignalAction.CLOSE_BUY:
                return SignalAction.CLOSE_BUY, SignalChannel.DC20_BREAKOUT, fresh_sig_ev.reason or "Closed-bar Exit Long DC10"
            if current_pos.side == PositionSide.SHORT and fresh_sig_ev.action == SignalAction.CLOSE_SELL:
                return SignalAction.CLOSE_SELL, SignalChannel.DC20_BREAKOUT, fresh_sig_ev.reason or "Closed-bar Exit Short DC10"
        return SignalAction.NONE, SignalChannel.NONE, "Waiting for closed-bar DC10 confirmation"
    # Default: intrabar (hành vi live hiện tại)
    if current_pos.side == PositionSide.LONG and curr_bar_close < exit_donchian_low:
        return SignalAction.CLOSE_BUY, SignalChannel.DC20_BREAKOUT, f"Exit Long: Close ({curr_bar_close:.2f}) < Exit Low ({exit_donchian_low:.2f})"
    if current_pos.side == PositionSide.SHORT and curr_bar_close > exit_donchian_high:
        return SignalAction.CLOSE_SELL, SignalChannel.DC20_BREAKOUT, f"Exit Short: Close ({curr_bar_close:.2f}) > Exit High ({exit_donchian_high:.2f})"
    return SignalAction.NONE, SignalChannel.NONE, "Price within Donchian 10 exit bands"


def build_order_comment(side: str, signal_channel: Any) -> str:
    """Tạo MT5 order comment (<= 31 ký tự) có gắn rõ signal_channel phục vụ đối soát."""
    ch_val = getattr(signal_channel, "value", str(signal_channel or "NONE"))
    ch_clean = str(ch_val).replace("SignalChannel.", "").strip() or "NONE"
    return f"WuWei_{side.upper()[:4]}_{ch_clean}"[:31]


TIMEFRAME_DURATIONS = {
    "M1": timedelta(minutes=1),
    "M5": timedelta(minutes=5),
    "M15": timedelta(minutes=15),
    "M30": timedelta(minutes=30),
    "H1": timedelta(hours=1),
    "H4": timedelta(hours=4),
    "D1": timedelta(days=1),
}


def extract_unprocessed_closed_bars(
    bars: List[BarEvent],
    last_closed_ts: Optional[datetime],
    now_utc: datetime,
    timeframe_str: str = "H1",
) -> tuple[List[BarEvent], Optional[BarEvent]]:
    """
    Trích xuất TOÀN BỘ các nến đã đóng chưa được nạp vào Engine theo thứ tự thời gian tăng dần,
    chống bỏ sót nến cuối trước khoảng nghỉ thị trường (VD thứ Sáu 21:00 UTC / 04:00 VN trên FX)
    hoặc khi có độ trễ/nhảy nhiều nến qua phiên mở cửa lại:
      - Mọi nến bars[:-1] đều đã đóng.
      - Nến cuối bars[-1] cũng được tính là đã đóng nếu now_utc >= bars[-1].timestamp + bar_duration
        (xảy ra khi thị trường đóng cửa cuối tuần / rollover mà chưa mở nến mới).
      - Lọc liên tục theo timestamp > last_closed_ts để không bao giờ bỏ lỡ bất kỳ nến nào.
    """
    if not bars:
        return [], None

    sorted_bars = sorted(bars, key=lambda b: ensure_utc(b.timestamp))
    curr_bar = sorted_bars[-1]
    bar_dur = TIMEFRAME_DURATIONS.get(timeframe_str.upper(), timedelta(hours=1))
    now_u = ensure_utc(now_utc)

    if now_u >= ensure_utc(curr_bar.timestamp) + bar_dur:
        closed_candidates = sorted_bars
    else:
        closed_candidates = sorted_bars[:-1]

    last_u = ensure_utc(last_closed_ts) if last_closed_ts is not None else None
    unprocessed = [
        b for b in closed_candidates
        if last_u is None or ensure_utc(b.timestamp) > last_u
    ]
    return unprocessed, curr_bar


class SingleInstanceLock:
    """
    Khóa tiến trình đơn theo Magic Number (OS-level non-blocking file lock):
    Ngăn 2 tiến trình live bot dùng chung magic chạy song song gây trùng lệnh.
    Tự động giải phóng bởi hệ điều hành nếu tiến trình bị crash.
    """

    def __init__(self, magic: int, lock_dir: Optional[Path] = None):
        self.magic = int(magic)
        self.lock_dir = lock_dir or CURRENT_DIR
        self.lock_path = self.lock_dir / f"wuwei_magic_{self.magic}.lock"
        self._fp = None

    def acquire(self) -> bool:
        self.lock_dir.mkdir(parents=True, exist_ok=True)
        fp = open(self.lock_path, "a+", encoding="utf-8")
        try:
            fp.seek(0)
            if os.name == "nt":
                import msvcrt
                # Đảm bảo file có tối thiểu 1 byte để khóa vùng byte [0..1)
                if fp.tell() == 0:
                    fp.write(" ")
                    fp.flush()
                fp.seek(0)
                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fp.seek(0)
            fp.truncate()
            fp.write(f"pid={os.getpid()} magic={self.magic} started_utc={datetime.now(timezone.utc).isoformat()}\n")
            fp.flush()
            self._fp = fp
            return True
        except OSError:
            try:
                fp.close()
            except Exception:
                pass
            return False

    def release(self) -> None:
        if self._fp is None:
            return
        try:
            self._fp.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._fp.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fp.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            try:
                self._fp.close()
            except Exception:
                pass
            self._fp = None


def main():
    args = parse_args()
    console = Console()

    settings = get_settings()
    tf = args.timeframe
    dashboard_json_path = CURRENT_DIR / "dashboard" / "telemetry_state.json"

    # Xác định danh sách symbols (Lọc bỏ các cặp Toxic đã cấu hình trong system.excluded_symbols)
    excluded = [s.upper() for s in getattr(settings.system, "excluded_symbols", [])]
    if args.symbols.strip().upper() == "ALL":
        target_symbols = [s for s in settings.symbols.keys() if s.upper() not in excluded]
    else:
        raw_list = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
        target_symbols = [s for s in raw_list if s in settings.symbols and s.upper() not in excluded]
        if not target_symbols:
            target_symbols = [s for s in settings.symbols.keys() if s.upper() not in excluded]

    login_val = os.getenv("MT5_LOGIN") or os.getenv("MT5_ACCOUNT") or "0"
    login = int(login_val)
    password = os.getenv("MT5_PASSWORD", "")
    server = os.getenv("MT5_SERVER", "Exness-MT5Trial6")
    path = os.getenv("MT5_PATH", r"C:\Program Files\MetaTrader 5 EXNESS\terminal64.exe")

    is_live_mode = not args.dry_run and os.getenv("LIVE_TRADING", "true").lower() in ("true", "1", "yes")
    if not is_live_mode:
        dashboard_json_path = CURRENT_DIR / "dashboard" / "telemetry_state_dryrun.json"

    # Single-Instance Lock cho live mode theo Magic Number (ngăn 2 bot live chạy trùng)
    instance_lock: Optional[SingleInstanceLock] = None
    if is_live_mode:
        instance_lock = SingleInstanceLock(magic=args.magic, lock_dir=CURRENT_DIR)
        if not instance_lock.acquire():
            console.print(
                f"[bold red]✖ SINGLE-INSTANCE LOCK BLOCKED:[/] Đã có 1 tiến trình live bot khác dùng magic={args.magic} "
                f"(lockfile: {instance_lock.lock_path}). Thoát để chống mở trùng lệnh!"
            )
            return

    # Khởi tạo Notifier
    notifier = TelegramNotifier()

    banner = (
        f"[bold cyan]WUWEI CORE v{settings.system.version} — INSTITUTIONAL 4-STAGE PIPELINE[/bold cyan]\n"
        "[italic yellow]Triết lý Vô Vi x Định Lượng Robert Carver (pysystemtrade)[/italic yellow]\n\n"
        f"  • [bold white]Process ID (PID):[/] [bold magenta]{os.getpid()}[/] | [bold white]UTC Time:[/] [bold cyan]{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}[/]\n"
        f"  • [bold white]Master Account:[/] [bold green]{login}[/] | [bold white]Server:[/] [bold green]{server}[/]\n"
        f"  • [bold white]Universe:[/] [bold yellow]{len(target_symbols)} Assets[/] ({', '.join(target_symbols[:6])}...)\n"
        f"  • [bold white]Risk Sizing:[/] [bold green]{settings.risk.risk_per_trade_pct * 100:.2f}% Equity[/] | [bold white]Reversal Exit Mode:[/] [bold green]{getattr(settings.signal, 'reversal_exit_mode', 'intrabar')}[/]\n"
        f"  • [bold white]Trailing ATR:[/] [bold green]{getattr(settings.risk, 'trailing_activation_atr_mult', 1.5)}/{getattr(settings.risk, 'trailing_dist_atr_mult', 1.5)} ({getattr(settings.risk, 'trailing_price_source', 'close')})[/] | [bold white]Magic:[/] [bold cyan]{args.magic}[/]\n"
        f"  • [bold white]Anti-Streak Cooldown:[/] [bold green]{getattr(settings.risk, 'anti_streak_cooldown_enabled', True)}[/] (Max {getattr(settings.risk, 'anti_streak_max_losses', 2)} losses/24h -> 12h cooldown)\n"
        f"  • [bold white]Stage 1 (Lifecycle):[/] [bold green]Active (Break-even, Trailing Stop, Reversal Exit)[/]\n"
        f"  • [bold white]Stage 2 (Allocation):[/] [bold green]Active (Correlation Filter, Metals Decoupled, Equity Cap <= 2)[/]\n"
        f"  • [bold white]Stage 3 (Telemetry):[/] [bold green]Active (Telegram Alerts + Real-Time Web UI)[/]\n"
        f"  • [bold white]Stage 4 (Resilience):[/] [bold green]Active (Auto-Recovery Heartbeat & Fail-Safe)[/]\n"
        f"  • [bold white]Execution Mode:[/] [bold {'green' if is_live_mode else 'red'}]{'LIVE BROKER EXECUTION' if is_live_mode else 'DRY-RUN (Simulated)'}[/]"
    )
    console.print(Panel(banner, border_style="cyan", title="Institutional Quantitative Suite"))

    # Khởi tạo MT5 Connector
    connector = MT5Connector(login=login, password=password, server=server, path=path, magic=args.magic)
    if not connector.connect():
        console.print("[bold red]❌ Failed to connect to MetaTrader 5. Retrying in 10s...[/]")
        time.sleep(10)
        if not connector.connect():
            if instance_lock:
                instance_lock.release()
            return

    # Khởi tạo các Engine & Allocator
    fdm = settings.carver.fdm if settings.carver else 1.25
    fcap = settings.carver.forecast_cap if settings.carver else 20.0

    regime_engines: Dict[str, RegimeEngine] = {}
    signal_engines: Dict[str, SignalEngine] = {}
    active_symbols: List[str] = []

    console.print(f"[bold blue]ℹ[/] Resolving and warming up {len(target_symbols)} assets on Exness Broker...")
    for sym in target_symbols:
        broker_sym = connector.resolve_symbol(sym)
        if broker_sym:
            active_symbols.append(sym)
            regime_engines[sym] = RegimeEngine(settings.regime)
            signal_engines[sym] = SignalEngine(settings.signal, fdm=fdm, forecast_cap=fcap)

            # Đồng bộ động thông số sản phẩm từ Exness Broker (Triệt tiêu lệch Contract Size & Min Volume)
            s_info = mt5.symbol_info(broker_sym)
            if s_info and sym in settings.symbols:
                spec = settings.symbols[sym]
                if s_info.trade_contract_size and s_info.trade_contract_size > 0:
                    spec.contract_size = float(s_info.trade_contract_size)
                if s_info.volume_min and s_info.volume_min > 0:
                    spec.min_lot = float(s_info.volume_min)
                if s_info.volume_max and s_info.volume_max > 0:
                    spec.max_lot = float(s_info.volume_max)
                if s_info.volume_step and s_info.volume_step > 0:
                    spec.lot_step = float(s_info.volume_step)
                if s_info.trade_tick_value and s_info.trade_tick_value > 0:
                    spec.tick_value = float(s_info.trade_tick_value)
                if s_info.trade_tick_size and s_info.trade_tick_size > 0:
                    spec.tick_size = float(s_info.trade_tick_size)

    if not active_symbols:
        console.print("[bold red]❌ No active tradeable symbols found on broker.[/]")
        connector.disconnect()
        return

    # Khởi tạo Risk Engine & Execution Engine trước khi Warmup để đồng bộ đầy đủ Carver Volatility
    risk_engine = RiskEngine(settings.risk, settings.symbols, carver_config=settings.carver)
    execution_engine = ExecutionEngine(settings.execution, settings.symbols)

    # Khởi tạo Portfolio Allocator
    allocator = PortfolioAllocator(active_symbols, correlation_lookback=40, max_correlation_threshold=0.75)

    last_closed_bar_times: Dict[str, datetime] = {}
    last_regime_events: Dict[str, Any] = {}
    last_signal_events: Dict[str, Any] = {}      # Tín hiệu nến đóng 1-chu-kỳ (xoá sau khi tiêu thụ/gửi lệnh/đóng vị thế)
    last_indicator_events: Dict[str, Any] = {}   # Trạng thái Donchian/ATR/Forecast gần nhất phục vụ Trailing & Bands

    # Warmup từng Symbol bằng 60 nến quá khứ (chỉ nạp các nến ĐÃ ĐÓNG hoàn chỉnh)
    now_warmup_utc = datetime.now(timezone.utc)
    for sym in active_symbols:
        warmup_bars = connector.fetch_historical_bars(sym, timeframe_str=tf, count=60)
        completed_warmup, _ = extract_unprocessed_closed_bars(warmup_bars, None, now_warmup_utc, timeframe_str=tf)
        if completed_warmup:
            for b in completed_warmup:
                reg_ev = regime_engines[sym].update(b)
                sig_ev = signal_engines[sym].update(b, reg_ev, PositionSide.FLAT)
                if sym in risk_engine.carver_vol_estimators:
                    risk_engine.carver_vol_estimators[sym].update(b.close)
            last_closed_bar_times[sym] = ensure_utc(completed_warmup[-1].timestamp)
            last_regime_events[sym] = reg_ev
            last_indicator_events[sym] = sig_ev
            # Cung cấp dữ liệu giá nến đóng cửa cho Allocator
            for b in completed_warmup[-30:]:
                allocator.update_prices({sym: b.close})

    console.print(f"[bold green]✔[/] Warmup completed for all {len(active_symbols)} assets (Regime, Signal, Carver Vol)!")

    # Theo dõi trạng thái dời Stop Loss theo từng vị thế mở
    peak_profit_prices: Dict[str, float] = {}
    be_locked_symbols: set = set()
    prev_open_symbols: set = set()

    # Vòng lặp giám sát đa tài sản
    try:
        while True:
            # Stage 4: Heartbeat & Auto-reconnect kiểm tra kết nối MT5
            acc_state = connector.get_account_state()
            if not acc_state or acc_state.get("equity", 0) <= 0:
                console.print("[bold red]⚠ Lost MT5 connection. Reconnecting automatically...[/]")
                connector.disconnect()
                connector.connect()
                time.sleep(5)
                continue

            current_equity = acc_state["equity"]
            current_balance = acc_state["balance"]

            # Lấy danh sách vị thế mở và lịch sử deals đóng thời gian thực từ MT5
            open_positions = connector.get_open_positions()
            recent_closed_deals = connector.get_recent_closed_deals(hours=getattr(settings.risk, "anti_streak_lookback_hours", 24.0))

            snapshot = risk_engine.update_account_state(
                timestamp=datetime.now(timezone.utc),
                current_equity=current_equity,
                current_balance=current_balance,
                margin_used=acc_state["margin"],
                recent_closed_deals=recent_closed_deals,
            )

            # Cảnh báo khẩn cấp nếu Circuit Breaker kích hoạt
            if snapshot.circuit_breaker_active:
                notifier.send_circuit_breaker_alert(snapshot.daily_drawdown_pct, settings.risk.max_daily_drawdown_pct)

            # Xoá cache tín hiệu nếu vị thế của symbol vừa đóng (chạm SL / đóng tay giữa 2 chu kỳ)
            curr_open_symbols = {s for s, p in open_positions.items() if p.side != PositionSide.FLAT}
            for closed_sym in (prev_open_symbols - curr_open_symbols):
                clear_signal_cache(last_signal_events, closed_sym)
                peak_profit_prices.pop(closed_sym, None)
            prev_open_symbols = curr_open_symbols

            # Stage 2: Tính toán trọng số danh mục động từ Carver Allocator
            diversified_weights = allocator.compute_diversified_weights(active_symbols, open_positions)
            # Bản sao vị thế động trong chu kỳ quét để SECTOR_CAP / USD_CLUSTER / CORRELATION nhìn thấy lệnh duyệt cùng vòng
            effective_positions: Dict[str, Position] = dict(open_positions)

            dashboard_rows = []
            web_assets_data = []
            triggered_orders = []

            price_snapshot = {}

            # Quét từng tài sản trong danh mục
            cycle_now_utc = datetime.now(timezone.utc)
            for sym in active_symbols:
                # Lấy đủ 20 nến gần nhất để không bao giờ bỏ sót nến đóng qua khoảng nghỉ thị trường / reconnect
                latest_bars = connector.fetch_historical_bars(sym, timeframe_str=tf, count=20)
                if not latest_bars:
                    continue

                new_closed_bars, curr_bar = extract_unprocessed_closed_bars(
                    latest_bars, last_closed_bar_times.get(sym), cycle_now_utc, timeframe_str=tf
                )
                if curr_bar is None:
                    continue

                price_snapshot[sym] = curr_bar.close
                current_pos = open_positions.get(sym)
                pos_side = current_pos.side if current_pos else PositionSide.FLAT

                # 1. Nạp liên tục MỌI nến H1 đã đóng chưa xử lý theo đúng thứ tự thời gian (không bỏ sót qua gap/rollover)
                if new_closed_bars:
                    for closed_bar in new_closed_bars:
                        last_closed_bar_times[sym] = ensure_utc(closed_bar.timestamp)
                        reg_ev = regime_engines[sym].update(closed_bar)
                        sig_ev = signal_engines[sym].update(closed_bar, reg_ev, pos_side)
                        if sym in risk_engine.carver_vol_estimators:
                            risk_engine.carver_vol_estimators[sym].update(closed_bar.close)
                        last_regime_events[sym] = reg_ev
                        last_indicator_events[sym] = sig_ev
                    # Chỉ gắn tín hiệu vào lệnh 1-chu-kỳ từ nến đóng mới nhất (nếu thị trường đang mở)
                    last_signal_events[sym] = sig_ev
                else:
                    reg_ev = last_regime_events.get(sym)
                    sig_ev = last_indicator_events.get(sym)

                if not reg_ev or not sig_ev:
                    continue

                # Tiêu thụ tín hiệu nến đóng (chỉ có hiệu lực đúng 1 chu kỳ quét)
                fresh_sig_ev = consume_closed_bar_entry_signal(last_signal_events, sym)
                regime_ev = reg_ev

                spec = settings.symbols.get(sym)
                pip_size = spec.pip_size if spec else 0.0001
                atr_val = max(sig_ev.atr, 1e-4)

                # 2. Đánh giá tín hiệu Live Tick theo giá thực tế curr_bar.close so với Donchian Bands chuẩn & Multi-Path Signal
                curr_action = SignalAction.NONE
                curr_channel = SignalChannel.NONE
                curr_reason = "Price within Donchian 20 bands"
                if current_pos and current_pos.side != PositionSide.FLAT:
                    rev_mode = getattr(settings.signal, "reversal_exit_mode", "intrabar")
                    curr_action, curr_channel, curr_reason = evaluate_live_reversal_exit(
                        mode=rev_mode,
                        current_pos=current_pos,
                        curr_bar_close=curr_bar.close,
                        fresh_sig_ev=fresh_sig_ev,
                        exit_donchian_high=sig_ev.exit_donchian_high,
                        exit_donchian_low=sig_ev.exit_donchian_low,
                    )
                elif pos_side == PositionSide.FLAT:
                    if check_entry_freeze(curr_bar.timestamp):
                        curr_reason = f"ENTRY_FREEZE: Pre-Weekend Risk Gate Active (Friday {curr_bar.timestamp.strftime('%H:%M')} >= 18:00 Server Time)"
                    elif fresh_sig_ev is not None and fresh_sig_ev.action in (SignalAction.BUY, SignalAction.SELL):
                        # Tiếp nhận tín hiệu từ Khối Alpha Đa Tầng (CARVER_FC, PULLBACK_MID20, hoặc DC20_BREAKOUT nến đóng — chỉ hiệu lực 1 chu kỳ)
                        curr_action = fresh_sig_ev.action
                        curr_channel = getattr(fresh_sig_ev, "signal_channel", SignalChannel.NONE)
                        curr_reason = fresh_sig_ev.reason
                    elif reg_ev.is_trading_allowed:
                        # Kiểm tra bổ sung Live Tick Breakout trên nến đang hình thành
                        if curr_bar.close > sig_ev.entry_donchian_high:
                            curr_action = SignalAction.BUY
                            curr_channel = SignalChannel.DC20_BREAKOUT
                            curr_reason = f"Donchian Bullish Breakout: Live ({curr_bar.close:.2f}) > High20 ({sig_ev.entry_donchian_high:.2f})"
                        elif curr_bar.close < sig_ev.entry_donchian_low:
                            curr_action = SignalAction.SELL
                            curr_channel = SignalChannel.DC20_BREAKOUT
                            curr_reason = f"Donchian Bearish Breakout: Live ({curr_bar.close:.2f}) < Low20 ({sig_ev.entry_donchian_low:.2f})"
                    else:
                        curr_reason = f"Vô Vi State: Trading barred by RegimeEngine ({reg_ev.state.value})"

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
                    signal_channel=curr_channel
                )

                order_status_str = "FLAT"

                # =============================================================
                # STAGE 1: DYNAMIC POSITION LIFECYCLE (BE, TRAILING SL, REVERSAL EXIT)
                # =============================================================
                if current_pos and current_pos.side != PositionSide.FLAT:
                    order_status_str = f"[bold green]{current_pos.side.value} {current_pos.volume:.2f}L[/] (${current_pos.unrealized_pnl:+.2f})"

                    # Cập nhật giá cao/thấp nhất từ lúc mở vị thế
                    if sym not in peak_profit_prices:
                        peak_profit_prices[sym] = curr_bar.close
                    if current_pos.side == PositionSide.LONG:
                        peak_profit_prices[sym] = max(peak_profit_prices[sym], curr_bar.high)
                    else:
                        peak_profit_prices[sym] = min(peak_profit_prices[sym], curr_bar.low)

                    # 1. Tự động đóng lệnh khi SignalEngine phát hiện Đảo Chiều Xu Hướng (Reversal Exit)
                    if (current_pos.side == PositionSide.LONG and signal_ev.action in (SignalAction.CLOSE_BUY, SignalAction.SELL)) or \
                       (current_pos.side == PositionSide.SHORT and signal_ev.action in (SignalAction.CLOSE_SELL, SignalAction.BUY)):
                        console.print(f"[bold red]🛑 SIGNAL REVERSAL DETECTED ON {sym}:[/] Closing position #{current_pos.ticket} immediately!")
                        if is_live_mode and current_pos.ticket:
                            if connector.close_position(current_pos.ticket, comment="WuWei Reversal Exit", reason=signal_ev.reason or "Signal Reversal"):
                                notifier.send_position_closed(sym, current_pos.side.value, curr_bar.close, current_pos.unrealized_pnl, "Signal Reversal", current_pos.ticket)
                        clear_signal_cache(last_signal_events, sym)
                        order_status_str = f"[bold red]CLOSED (Reversal)[/]"

                    # 1b. Dynamic Stagnation Exit & Pre-Weekend De-risking (Dead Capital Guard)
                    elif (stag_eval := risk_engine.evaluate_stagnation_exit(
                        position=current_pos,
                        current_price=curr_bar.close,
                        current_time=datetime.now(timezone.utc),
                        atr=atr_val,
                        adx=regime_ev.adx,
                        config=settings.risk
                    ))[0]:
                        exit_reason = stag_eval[1] or "TIME_STOP"
                        comment = f"WuWei {exit_reason}"
                        console.print(f"[bold yellow]⏳ STAGNATION EXIT TRIGGERED ON {sym}:[/] Reason: {exit_reason} (Ticket #{current_pos.ticket})")
                        if is_live_mode and current_pos.ticket:
                            if connector.close_position(current_pos.ticket, comment=comment, reason=exit_reason):
                                notifier.send_position_closed(sym, current_pos.side.value, curr_bar.close, current_pos.unrealized_pnl, exit_reason, current_pos.ticket)
                        clear_signal_cache(last_signal_events, sym)
                        order_status_str = f"[bold yellow]CLOSED ({exit_reason})[/]"

                    # 2. Cơ chế Trailing Stop Động Chống Ăn Non (Chandelier ATR Trailing — đọc từ config)
                    is_daily_lock = getattr(snapshot, "daily_lock_mode", False)
                    trail_act_mult = (
                        getattr(settings.risk, "trailing_lock_activation_atr_mult", 1.0)
                        if is_daily_lock
                        else getattr(settings.risk, "trailing_activation_atr_mult", 1.5)
                    )
                    trail_dist_mult = (
                        getattr(settings.risk, "trailing_lock_dist_atr_mult", 1.0)
                        if is_daily_lock
                        else getattr(settings.risk, "trailing_dist_atr_mult", 1.5)
                    )
                    trail_src = getattr(settings.risk, "trailing_price_source", "close")

                    new_trail_sl = risk_engine.evaluate_trailing_stop(
                        position=current_pos,
                        current_price=curr_bar.close,
                        atr=atr_val,
                        pip_size=pip_size,
                        activation_atr_mult=trail_act_mult,
                        trailing_dist_atr_mult=trail_dist_mult,
                        peak_price=peak_profit_prices.get(sym),
                        price_source=trail_src,
                    )
                    if new_trail_sl is not None:
                        console.print(f"[bold green]📈 TRAILING STOP ADVANCED ON {sym}:[/] Moving SL {current_pos.stop_loss:.4f} -> {new_trail_sl:.4f}")
                        if is_live_mode and current_pos.ticket:
                            if connector.modify_stop_loss(
                                current_pos.ticket,
                                new_trail_sl,
                                symbol=sym,
                                old_sl=current_pos.stop_loss,
                                reason=f"Trailing Stop ({trail_act_mult}/{trail_dist_mult} ATR, {trail_src})",
                            ):
                                notifier.send_trailing_stop_updated(sym, current_pos.stop_loss, new_trail_sl, "Trailing Stop", current_pos.ticket)

                # =============================================================
                # STAGE 2: CARVER ALLOCATION & CORRELATION RISK FILTER
                # =============================================================
                elif signal_ev.action in (SignalAction.BUY, SignalAction.SELL) and regime_ev.state != RegimeState.NO_TREND:
                    target_side_str = "BUY" if signal_ev.action == SignalAction.BUY else "SELL"
                    cand_channel_str = str(getattr(signal_ev, "signal_channel", "MULTI_PATH"))

                    if check_entry_freeze(curr_bar.timestamp):
                        order_status_str = f"[bold cyan]LOCKED: ENTRY_FREEZE (Friday >= 18:00)[/]"
                    elif getattr(snapshot, "daily_lock_mode", False):
                        order_status_str = f"[bold green]LOCKED: DAILY_PROFIT_TARGET ($120) REACHED[/]"
                    elif getattr(snapshot, "daily_freeze_mode", False):
                        order_status_str = f"[bold red]LOCKED: DAILY_FREEZE (-$96) ACTIVE[/]"
                    else:
                        # 0. Kiểm tra Anti-Streak Cooldown (Khóa tạm thời cặp tiền sau 2 lệnh thua liên tiếp)
                        cd_blocked, cd_reason = risk_engine.check_anti_streak_cooldown(
                            symbol=sym,
                            current_time=curr_bar.timestamp,
                            closed_deals=recent_closed_deals,
                            max_consecutive_losses=getattr(settings.risk, "anti_streak_max_losses", 2),
                            lookback_hours=getattr(settings.risk, "anti_streak_lookback_hours", 24.0),
                            cooldown_hours=getattr(settings.risk, "anti_streak_cooldown_hours", 12.0),
                        )
                        # 1. Kiểm tra hạn mức ngành (Sector Risk Cap)
                        sec_exceeded, sec_reason = allocator.check_sector_risk_limit(sym, effective_positions, max_positions_per_sector=2)
                        # 2. Kiểm tra phơi nhiễm cụm đồng pha USD (USD Cluster Cap <= 2)
                        usd_exceeded, usd_reason = allocator.check_usd_cluster_cap(
                            sym, target_side_str, effective_positions,
                            max_usd_positions=settings.risk.max_usd_positions_same_dir
                        )
                        # 3. Kiểm tra xung đột tương quan cao (De-correlation Filter)
                        corr_conflict, corr_reason = allocator.check_correlation_conflict(sym, target_side_str, effective_positions)

                        if cd_blocked:
                            order_status_str = f"[dim magenta]BLOCKED: {cd_reason}[/]"
                            signal_engines[sym].log_shadow_signal(
                                sym, curr_bar.timestamp, cand_channel_str, target_side_str,
                                curr_bar.close, signal_ev.atr, regime_ev.adx, regime_ev.chop,
                                0.0, signal_ev.carver_forecast, "ASSET_COOLDOWN", cd_reason
                            )
                        elif sec_exceeded:
                            order_status_str = f"[dim red]BLOCKED: {sec_reason}[/]"
                            signal_engines[sym].log_shadow_signal(
                                sym, curr_bar.timestamp, cand_channel_str, target_side_str,
                                curr_bar.close, signal_ev.atr, regime_ev.adx, regime_ev.chop,
                                0.0, signal_ev.carver_forecast, "SECTOR_CAP", sec_reason
                            )
                        elif usd_exceeded:
                            order_status_str = f"[dim yellow]BLOCKED: {usd_reason}[/]"
                            signal_engines[sym].log_shadow_signal(
                                sym, curr_bar.timestamp, cand_channel_str, target_side_str,
                                curr_bar.close, signal_ev.atr, regime_ev.adx, regime_ev.chop,
                                0.0, signal_ev.carver_forecast, "USD_CLUSTER_CAP", usd_reason
                            )
                        elif corr_conflict:
                            order_status_str = f"[dim yellow]BLOCKED: {corr_reason}[/]"
                            signal_engines[sym].log_shadow_signal(
                                sym, curr_bar.timestamp, cand_channel_str, target_side_str,
                                curr_bar.close, signal_ev.atr, regime_ev.adx, regime_ev.chop,
                                0.0, signal_ev.carver_forecast, "CORRELATION_FILTER", corr_reason
                            )
                        else:
                            inst_weight = diversified_weights.get(sym, 1.0 / len(active_symbols))
                            order_ev, risk_reason = risk_engine.evaluate_order(
                                signal=signal_ev,
                                current_price=curr_bar.close,
                                account=snapshot,
                                open_positions=effective_positions,
                                instrument_weight=inst_weight,
                            )
                            if order_ev is not None:
                                triggered_orders.append((sym, order_ev, curr_bar.close, signal_ev.carver_forecast, signal_ev.atr, signal_ev.signal_channel))
                                register_provisional_position(effective_positions, sym, order_ev, curr_bar.close, signal_ev.atr)
                                order_status_str = f"[bold yellow]SIGNAL: {order_ev.side.value} {order_ev.volume:.2f}L[/]"
                            elif risk_reason:
                                order_status_str = f"[dim red]BLOCKED: {risk_reason}[/]"
                                signal_engines[sym].log_shadow_signal(
                                    sym, curr_bar.timestamp, cand_channel_str, target_side_str,
                                    curr_bar.close, signal_ev.atr, regime_ev.adx, regime_ev.chop,
                                    0.0, signal_ev.carver_forecast, "RISK_ENGINE", str(risk_reason)
                                )

                regime_badge = (
                    f"[green]{regime_ev.state.value}[/]"
                    if regime_ev.is_trading_allowed
                    else f"[dim]{regime_ev.state.value}[/]"
                )
                action_badge = (
                    f"[bold green]BUY[/]" if signal_ev.action == SignalAction.BUY
                    else (f"[bold red]SELL[/]" if signal_ev.action == SignalAction.SELL else "[dim]HOLD[/]")
                )

                dashboard_rows.append({
                    "symbol": sym,
                    "class": ASSET_CLASS_MAP.get(sym, "CFD"),
                    "price": curr_bar.close,
                    "regime": regime_badge,
                    "adx": regime_ev.adx,
                    "chop": regime_ev.chop,
                    "forecast": signal_ev.carver_forecast,
                    "action": action_badge,
                    "status": order_status_str,
                })

                # Thu thập dữ liệu cho Web Telemetry JSON
                web_assets_data.append({
                    "symbol": sym,
                    "class": ASSET_CLASS_MAP.get(sym, "CFD"),
                    "price": curr_bar.close,
                    "regime": regime_ev.state.value,
                    "adx": round(regime_ev.adx, 1),
                    "chop": round(regime_ev.chop, 1),
                    "forecast": round(signal_ev.carver_forecast, 1),
                    "action": signal_ev.action.value,
                    "status": order_status_str.replace("[bold green]", "").replace("[/]", "").replace("[bold yellow]", "").replace("[dim red]", "").replace("[dim yellow]", "").replace("[bold red]", ""),
                })

            # Cập nhật giá nến mới vào Allocator để tinh chỉnh ma trận tương quan
            allocator.update_prices(price_snapshot)

            # =============================================================
            # STAGE 3: EXPORT WEB TELEMETRY JSON & RENDER CONSOLE DASHBOARD
            # =============================================================
            acc_data = {
                "login": login,
                "server": server,
                "balance": current_balance,
                "equity": current_equity,
                "free_margin": snapshot.free_margin,
                "daily_drawdown_pct": snapshot.daily_drawdown_pct,
                "circuit_breaker_active": snapshot.circuit_breaker_active,
            }
            export_telemetry_state(acc_data, web_assets_data, dashboard_json_path)

            console.clear()
            header_text = (
                f"[bold white]Account:[/] [cyan]{login}[/] ({server}) | "
                f"[bold white]Balance:[/] [yellow]${current_balance:,.2f}[/] | "
                f"[bold white]Equity:[/] [bold green]${current_equity:,.2f}[/] | "
                f"[bold white]Free Margin:[/] [green]${snapshot.free_margin:,.2f}[/] | "
                f"[bold white]Daily DD:[/] [yellow]{snapshot.daily_drawdown_pct*100:.2f}%[/] | "
                f"[bold white]Circuit Breaker:[/] [{'green]NORMAL' if not snapshot.circuit_breaker_active else 'red]LOCKED'}[/]"
            )
            console.print(Panel(header_text, border_style="cyan", title=f"WuWei Institutional Telemetry [{datetime.now().strftime('%H:%M:%S')} - {tf}]"))

            table = Table(show_header=True, header_style="bold magenta", expand=True)
            table.add_column("Symbol", style="bold cyan", width=9)
            table.add_column("Asset Class", style="dim", width=14)
            table.add_column("Price", justify="right", width=11)
            table.add_column("Thiên Thời (Regime)", justify="center", width=19)
            table.add_column("ADX/CHOP", justify="center", width=12)
            table.add_column("Forecast (F)", justify="right", width=13)
            table.add_column("Action", justify="center", width=9)
            table.add_column("Position / Execution", justify="left", width=25)

            for r in dashboard_rows:
                p_fmt = f"{r['price']:.5f}" if "FX" in r["class"] else f"{r['price']:,.2f}"
                table.add_row(
                    r["symbol"],
                    r["class"],
                    p_fmt,
                    r["regime"],
                    f"{r['adx']:.1f}/{r['chop']:.1f}",
                    f"{r['forecast']:+.1f}",
                    r["action"],
                    r["status"],
                )

            console.print(table)

            # Ghi nhat ky chu ky quet vao file live_trade.log
            try:
                active_pos_count = len([p for p in open_positions.values() if p.side != PositionSide.FLAT])
                log_line = (
                    f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] "
                    f"Scan Cycle OK | Balance: ${current_balance:,.2f} | Equity: ${current_equity:,.2f} | "
                    f"Positions: {active_pos_count} | Triggered: {len(triggered_orders)}\n"
                )
                log_file = CURRENT_DIR / ("live_trade.log" if is_live_mode else "live_trade_dryrun.log")
                with open(log_file, "a", encoding="utf-8") as lf:
                    lf.write(log_line)
            except Exception:
                pass

            # Thực thi các lệnh kích hoạt
            if triggered_orders:
                console.print(f"\n[bold green]⚡ TRIGGERED ORDERS IN THIS CYCLE: {len(triggered_orders)}[/]")
                for sym, order_ev, c_price, forecast_val, atr_val, sig_ch in triggered_orders:
                    order_comment = build_order_comment(order_ev.side.value, sig_ch)
                    console.print(
                        f"  -> [bold yellow]{order_ev.side.value} {order_ev.volume:.2f} lots {sym}[/] @ {c_price:.2f} | "
                        f"SL={order_ev.stop_loss:.2f} | Forecast={forecast_val:+.1f} | ATR={atr_val:.2f} | Comment={order_comment}"
                    )
                    if is_live_mode:
                        ticket = connector.send_market_order(
                            generic_symbol=sym,
                            side=order_ev.side.value,
                            volume=order_ev.volume,
                            stop_loss=order_ev.stop_loss,
                            comment=order_comment,
                            atr=atr_val,
                        )
                        if ticket:
                            console.print(f"     [bold green]✔ Live Order Executed on Exness! Ticket: #{ticket}[/]")
                            notifier.send_order_opened(sym, order_ev.side.value, order_ev.volume, c_price, order_ev.stop_loss, forecast_val, ticket)
                        clear_signal_cache(last_signal_events, sym)
                    else:
                        clear_signal_cache(last_signal_events, sym)
                        console.print(f"     [bold cyan]⚡ [DRY-RUN] Simulated execution (no broker order sent).[/]")

            if args.once:
                break

            time.sleep(args.scan_interval)

    except KeyboardInterrupt:
        console.print("\n[bold yellow]Stopping WuWei Multi-Asset Live Runner gracefully...[/]")
    finally:
        connector.disconnect()
        if instance_lock:
            instance_lock.release()


if __name__ == "__main__":
    main()
