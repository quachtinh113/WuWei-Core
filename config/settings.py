"""
WuWei Core - Configuration & Schema Validation
Institutional Quantitative Trading Engine
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Literal, Optional
import yaml
from pydantic import BaseModel, Field, field_validator


class SystemConfig(BaseModel):
    name: str = "WuWei Core Quantitative Engine"
    version: str = "1.0.0"
    philosophy: str = "Thuận theo tự nhiên / Vô vi - Pure Price Action Trend Riding"
    log_level: str = "INFO"
    structured_logging: bool = True
    excluded_symbols: List[str] = Field(
        default_factory=lambda: ["EURJPY", "USDCAD", "USDCHF", "DE30", "XAGUSD"],
        description="Danh sách các cặp tiền/chỉ số bị loại bỏ khỏi danh mục giao dịch live do hiệu suất kém"
    )


class SymbolSpecification(BaseModel):
    contract_size: float = Field(..., gt=0.0, description="Kích thước hợp đồng (Contract multiplier)")
    tick_size: float = Field(..., gt=0.0, description="Bước giá nhỏ nhất")
    tick_value: float = Field(..., gt=0.0, description="Giá trị quy đổi 1 tick (USD)")
    point_size: float = Field(..., gt=0.0, description="Đơn vị point tiêu chuẩn")
    pip_size: float = Field(..., gt=0.0, description="Đơn vị pip tiêu chuẩn")
    min_lot: float = Field(0.01, gt=0.0)
    max_lot: float = Field(50.0, gt=0.0)
    lot_step: float = Field(0.01, gt=0.0)
    slippage_pips: float = Field(0.5, ge=0.0)
    commission_per_lot: float = Field(7.0, ge=0.0)


class RegimeConfig(BaseModel):
    adx_period: int = Field(14, ge=5, le=100)
    chop_period: int = Field(14, ge=5, le=100)
    atr_period: int = Field(14, ge=5, le=100)
    atr_sma_period: int = Field(50, ge=10, le=200)
    adx_no_trend_threshold: float = Field(20.0, ge=5.0, le=50.0)
    chop_no_trend_threshold: float = Field(61.8, ge=50.0, le=90.0)
    adx_trend_threshold: float = Field(25.0, ge=10.0, le=60.0)
    chop_trend_threshold: float = Field(38.2, ge=10.0, le=50.0)
    # Ngưỡng CHOP thích ứng (Adaptive Choppiness) bảo toàn No-Regression
    adaptive_chop_enabled: bool = Field(False, description="Kích hoạt ngưỡng CHOP thích ứng khi ADX mạnh")
    adaptive_chop_adx_threshold: float = Field(28.0, ge=20.0, le=50.0, description="Ngưỡng ADX bắt đầu nới lỏng CHOP")
    adaptive_chop_threshold: float = Field(48.0, ge=38.2, le=60.0, description="Trần CHOP thích ứng khi ADX >= adx_threshold")
    adaptive_chop_strong_adx: float = Field(35.0, ge=25.0, le=60.0, description="Ngưỡng ADX rất mạnh")
    adaptive_chop_strong_threshold: float = Field(52.0, ge=40.0, le=65.0, description="Trần CHOP thích ứng khi ADX >= strong_adx")


class SignalConfig(BaseModel):
    entry_channel_period: int = Field(20, ge=5, le=200, description="Donchian Breakout Entry period")
    exit_channel_period: int = Field(10, ge=3, le=100, description="Donchian Exit period")
    enable_reversal_exit: bool = Field(False, description="Kích hoạt cơ chế thoát lệnh khi giá đảo chiều kênh Donchian Exit (Mặc định False để bảo toàn Trailing Stop)")
    reversal_exit_mode: Literal["intrabar", "closed_bar", "off"] = Field(
        "intrabar",
        description="Chế độ thoát đảo chiều DC10 trên live: intrabar (mặc định hiện tại) | closed_bar | off",
    )
    # Multi-path Alpha Engine Toggles & Parameters
    enable_carver_fc: bool = Field(True, description="Kích hoạt kênh tín hiệu Carver Multi-Horizon Forecast")
    carver_fc_threshold: float = Field(8.0, ge=4.0, le=20.0, description="Ngưỡng tuyệt đối Forecast kích hoạt tín hiệu (|FC| >= threshold)")
    carver_fc_min_er: float = Field(0.30, ge=0.0, le=1.0, description="Ngưỡng Kaufman Efficiency Ratio tối thiểu cho Carver FC")
    enable_pullback_mid20: bool = Field(True, description="Kích hoạt kênh tín hiệu Pullback về Donchian Midline")
    pullback_adx_threshold: float = Field(25.0, ge=15.0, le=50.0, description="Ngưỡng ADX xác nhận xu hướng cho kênh Pullback")
    pullback_mid_buffer_atr: float = Field(0.3, ge=0.05, le=1.0, description="Khoảng đệm ATR quanh đường giữa Donchian")
    # Shadow / Counterfactual Signal Logger
    shadow_signal_logging: bool = Field(True, description="Kích hoạt ghi log các tín hiệu tiềm năng bị lọc")
    shadow_signal_log_path: str = Field("logs/shadow_signals.jsonl", description="Đường dẫn file JSONL lưu shadow signals")


class RiskConfig(BaseModel):
    initial_capital: float = Field(100000.0, gt=0.0)
    risk_per_trade_pct: float = Field(0.0075, gt=0.0, le=0.05, description="Rủi ro chuẩn cho Carver FC & Breakout (0.75% Equity)")
    pullback_risk_pct: float = Field(0.0035, gt=0.0, le=0.05, description="Rủi ro cho kênh Pullback Midline (0.35% Equity)")
    max_usd_risk_per_trade: float = Field(85.0, gt=0.0, description="Khống chế rủi ro cắt lỗ tối đa bằng USD cho mỗi lệnh FX/Chỉ số")
    crypto_max_usd_risk: float = Field(45.0, gt=0.0, description="Khống chế rủi ro cắt lỗ tối đa bằng USD cho mỗi lệnh Crypto")
    crypto_sl_atr_mult: float = Field(2.2, gt=1.0, le=5.0, description="Hệ số Stop Loss ATR mở rộng riêng cho nhóm Crypto")
    atr_period: int = Field(20, ge=5, le=100)
    stop_loss_atr_mult: float = Field(2.0, gt=0.5, le=5.0)
    max_daily_drawdown_pct: float = Field(0.03, gt=0.0, le=0.10, description="Circuit breaker threshold")
    max_total_drawdown_pct: float = Field(0.06, gt=0.0, le=0.20)
    max_open_trades_per_symbol: int = Field(1, ge=1, le=5)
    allow_dca: bool = Field(False, description="Strictly prohibited: No DCA on negative trades")
    allow_martingale: bool = Field(False, description="Strictly prohibited: No lot doubling")
    allow_hedge: bool = Field(False, description="Strictly prohibited: No opposite hedging")
    # Mục tiêu Lợi Nhuận Ngày & Ngắt Mạch (Target $300/ngày hướng tới $630/tuần, Max Loss -$180/ngày)
    daily_profit_target_usd: float = Field(300.0, gt=0.0, description="Ngưỡng lợi nhuận ngày kích hoạt DAILY_LOCK_MODE và siết Trailing Stop ($300)")
    daily_max_loss_usd: float = Field(180.0, gt=0.0, description="Ngưỡng lỗ tối đa ngày kích hoạt DAILY_FREEZE ngắt mạch ($180)")
    # Giới hạn Phơi nhiễm Đồng pha USD (USD Cluster Exposure Cap)
    max_usd_positions_same_dir: int = Field(2, ge=1, le=5, description="Giới hạn tối đa vị thế FX thuần cùng chiều USD (Long USD hoặc Short USD)")
    # Anti-Streak Cooldown (Khóa tạm thời cặp tiền sau chuỗi thua lặp lại)
    anti_streak_cooldown_enabled: bool = Field(True, description="Kích hoạt ngắt mạch tạm thời cặp tiền sau chuỗi thua")
    anti_streak_max_losses: int = Field(2, ge=1, le=5, description="Số lệnh thua liên tiếp trong chu kỳ kích hoạt cooldown")
    anti_streak_lookback_hours: float = Field(24.0, ge=1.0, le=72.0, description="Khoảng thời gian nhìn lại kiểm tra chuỗi thua (giờ)")
    anti_streak_cooldown_hours: float = Field(12.0, ge=1.0, le=48.0, description="Thời gian khóa giao dịch tạm thời cho cặp tiền (giờ)")
    # Dynamic Stagnation Stop & Pre-Weekend De-risking
    time_stop_enabled: bool = Field(True, description="Kích hoạt tự động cắt lệnh trì trệ (Dead Capital)")
    time_stop_max_hours: int = Field(48, ge=1, le=240, description="Số giờ tối đa giữ lệnh trì trệ")
    time_stop_min_profit_atr: float = Field(0.5, ge=0.0, le=5.0, description="Ngưỡng lợi nhuận tối thiểu tính theo ATR")
    time_stop_friday_derisk: bool = Field(True, description="Đóng vị thế chưa có lãi lớn trước phiên đóng cửa cuối tuần")
    # Khóa phiên giao dịch Toxic Hours (02:00-04:00, 08:00, 23:00 UTC)
    toxic_hours_filter_enabled: bool = Field(True, description="Chặn mở lệnh mới trong các khung giờ mỏng thanh khoản / Rollover")
    toxic_hours: List[int] = Field(default_factory=lambda: [2, 3, 8, 23], description="Danh sách các giờ UTC bị khóa mở vị thế mới")
    # Dynamic ATR Trailing Stop (chuyển từ hardcode live_trade.py vào config, mặc định = giá trị live hiện tại)
    trailing_activation_atr_mult: float = Field(1.5, gt=0.0, le=10.0, description="Ngưỡng lãi tối thiểu (x ATR) để kích hoạt trailing stop")
    trailing_dist_atr_mult: float = Field(1.5, gt=0.0, le=10.0, description="Khoảng đệm trailing stop (x ATR)")
    trailing_lock_activation_atr_mult: float = Field(1.0, gt=0.0, le=10.0, description="Ngưỡng kích hoạt trailing khi DAILY_LOCK_MODE")
    trailing_lock_dist_atr_mult: float = Field(1.0, gt=0.0, le=10.0, description="Khoảng đệm trailing khi DAILY_LOCK_MODE")
    trailing_price_source: Literal["close", "extreme"] = Field(
        "close",
        description="Nguồn giá tính trailing stop: close (mặc định hiện tại) | extreme (từ đỉnh cao/đáy thấp nhất)",
    )

    @field_validator("allow_dca", "allow_martingale", "allow_hedge")
    @classmethod
    def enforce_institutional_discipline(cls, v: bool) -> bool:
        if v is True:
            raise ValueError("Triết lý WuWei: Nghiêm cấm hoàn toàn DCA, Martingale hoặc Hedging!")
        return v


class ExecutionConfig(BaseModel):
    trailing_mode: Literal["DONCHIAN_10", "CHANDELIER"] = "DONCHIAN_10"
    chandelier_atr_mult: float = Field(3.0, gt=1.0, le=6.0)
    breakeven_atr_trigger: float = Field(2.0, gt=0.5, le=5.0)
    breakeven_buffer_pips: float = Field(1.0, ge=0.0)


class BacktestConfig(BaseModel):
    initial_cash: float = Field(100000.0, gt=0.0)
    default_symbol: str = "XAUUSD"
    generate_synthetic_if_missing: bool = True
    start_date: str = "2024-01-01"
    end_date: str = "2024-12-31"


class CarverConfigModel(BaseModel):
    enabled: bool = Field(True, description="Kích hoạt mô hình định lượng Robert Carver (pysystemtrade)")
    annual_vol_target: float = Field(0.20, ge=0.05, le=0.50, description="Mục tiêu biến động danh mục 20%/năm")
    average_absolute_forecast: float = Field(10.0, ge=5.0, le=20.0)
    forecast_cap: float = Field(20.0, ge=10.0, le=30.0)
    buffer_ratio: float = Field(0.10, ge=0.01, le=0.30, description="Độ rộng Buffer 10% để triệt tiêu giao dịch vi tế")
    volatility_lookback_days: int = Field(35, ge=10, le=100)
    fdm: float = Field(1.25, ge=1.0, le=2.0, description="Forecast Diversification Multiplier")
    idm: float = Field(1.35, ge=1.0, le=2.5, description="Instrument Diversification Multiplier")
    deleveraging_dd_threshold: float = Field(0.015, ge=0.005, le=0.05)


class AppSettings(BaseModel):
    system: SystemConfig = Field(default_factory=SystemConfig)
    symbols: Dict[str, SymbolSpecification] = Field(default_factory=dict)
    regime: RegimeConfig = Field(default_factory=RegimeConfig)
    signal: SignalConfig = Field(default_factory=SignalConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    carver: CarverConfigModel = Field(default_factory=CarverConfigModel)
    backtest: BacktestConfig = Field(default_factory=BacktestConfig)

    @property
    def time_stop_enabled(self) -> bool:
        return self.risk.time_stop_enabled

    @property
    def time_stop_max_hours(self) -> int:
        return self.risk.time_stop_max_hours

    @property
    def time_stop_min_profit_atr(self) -> float:
        return self.risk.time_stop_min_profit_atr

    @property
    def time_stop_friday_derisk(self) -> bool:
        return self.risk.time_stop_friday_derisk

    @classmethod
    def load_from_yaml(cls, config_path: Optional[str | Path] = None) -> AppSettings:
        if config_path is None:
            default_path = Path(__file__).resolve().parent / "default_config.yaml"
            config_path = default_path

        path = Path(config_path)
        if not path.exists():
            raise FileNotFoundError(f"Configuration file not found: {path}")

        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

        return cls.model_validate(data)


# Global singleton instance provider
_settings: Optional[AppSettings] = None


def get_settings(config_path: Optional[str | Path] = None) -> AppSettings:
    global _settings
    if _settings is None or config_path is not None:
        _settings = AppSettings.load_from_yaml(config_path)
    return _settings
