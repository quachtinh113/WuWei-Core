# Changelog — WuWei Core Quantitative Engine

All notable changes to WuWei Core are documented in this file.

## [1.1.0] - 2026-12-02

### Governance & Audit Gate Decisions
- **CỔNG 0 (Chuẩn bị & Live-Parity Audit):** Đã cập nhật tiêu chí CỔNG 0 theo phê duyệt quản trị thành **khớp tín hiệu + sizing ≥ 85% và mọi lệnh lệch có nguyên nhân vật lý được chứng minh** (đạt `85.4%` tín hiệu trực tiếp / `95.1%` loại trừ chuỗi chặn trùng vị thế đơn; end-to-end M1 = `78.0%` do độ phân giải tick 30s vs M1 và lỗi cache/correlation của v1.0.0). Đã xuất đủ 17 mã M1 (`2026-11-23` → `2026-12-01`) và 17 mã H1 (`2024-01-01` → `2026-12-01`), hiệu chuẩn múi giờ thực nghiệm `local = server + 7h` (3/3 khớp chính xác trong biên OHLC M1).
- **CỔNG 1 (Sửa lỗi giữ nguyên hành vi chiến lược):** **ĐẠT (`38/38` unit tests PASS)**. Đối chiếu parity trên tuần `27/11–01/12` xác nhận toàn bộ sai khác so với `v1.0.0-baseline` chỉ phát sinh ở các lệnh bị ảnh hưởng bởi các bản sửa lỗi 1–5 & 10 (giảm lỗ tuần từ `-$208.13` xuống `-$106.93`, tiết kiệm `+$101.20` thuần từ sửa lỗi).
- **CỔNG 2 (Walk-Forward H1 2024–2026, chia 70/30 IS/OOS, có Spread thực + Swap thực):** **0/29 ứng viên chiến lược đạt đủ toàn bộ ngưỡng OOS khắt khe** (`PF >= 1.2`, `Exp >= +0.10R`, `Avg Win > 0.60R`, `Max DD <= 6%`, `N >= 200`, `Plateau`, `LBSO PF >= 1.1`). Ứng viên gần đạt nhất (`2d_RevExit_closed_bar_bpd24`: OOS `PF = 1.10`, `Exp = +0.066R`, `Max DD = 6.21%`, `LBSO PF = 1.02`). Theo đúng kỷ luật CỔNG 2, **v1.1.0 CHỈ triển khai 11 bản sửa lỗi Giai đoạn 1**, giữ nguyên tham số chiến lược mặc định và **KHÔNG tăng rủi ro/lệnh**.

### Fixed (Giai đoạn 1 — 11 Bản Sửa Lỗi Hệ Thống)
1. **Risk Engine Min-Lot Drop (`engines/risk_engine.py`):** Bỏ `np.clip` ép tăng lên `min_lot` ở cả nhánh Carver Sizing và Classic Sizing; nếu khối lượng theo rủi ro `< min_lot` thì hủy lệnh (`LOT_BELOW_MIN_BY_RISK`) thay vì mở lệnh vượt trần rủi ro USD.
2. **Closed-Bar Signal Cache (`live_trade.py`):** Xoá `last_signal_events[sym]` ngay sau khi tiêu thụ, sau khi gửi lệnh, hoặc khi vị thế đóng; tín hiệu từ nến đóng chỉ có hiệu lực đúng 1 chu kỳ quét (tách riêng `last_indicator_events` để duy trì bands/ATR cho Trailing Stop).
3. **Intra-Cycle Provisional Exposure (`live_trade.py`):** Cập nhật `effective_positions` ngay khi mỗi lệnh được duyệt trong cùng chu kỳ quét để `SECTOR_CAP`, `USD_CLUSTER_CAP`, `CORRELATION_FILTER`, và `RiskEngine` nhìn thấy nhau.
4. **Anti-Streak Cooldown Repair (`live_connector/mt5_connector.py`, `core/types.py`, `engines/risk_engine.py`, `live_trade.py`):** Bổ sung `import timedelta` sửa lỗi `NameError` khiến `get_recent_closed_deals()` luôn trả về `[]`; nối `recent_closed_deals` qua `AccountSnapshot` vào luồng Anti-Streak Cooldown (2 lệnh thua/24h → khóa 12h).
5. **UTC-Aware Datetimes (`core/types.py`, `live_connector/mt5_connector.py`, `engines/signal_engine.py`, `engines/risk_engine.py`, `live_trade.py`):** Chuẩn hóa toàn bộ timestamp về UTC-aware (`ensure_utc`); tính `ENTRY_FREEZE`, `FRIDAY_DERISK`, `toxic_hours`, và reset equity ngày theo đúng giờ UTC/server.
6. **Configurable Reversal Exit Mode (`config/settings.py`, `config/default_config.yaml`, `engines/signal_engine.py`, `live_trade.py`):** Thêm `signal.reversal_exit_mode = intrabar | closed_bar | off` (mặc định `"intrabar"` bảo toàn hành vi live hiện tại).
7. **Configurable Trailing Stop (`config/settings.py`, `config/default_config.yaml`, `engines/risk_engine.py`, `live_trade.py`):** Đưa `trailing_activation_atr_mult` (`1.5`), `trailing_dist_atr_mult` (`1.5`), `trailing_lock_activation_atr_mult` (`1.0`), `trailing_lock_dist_atr_mult` (`1.0`), và `trailing_price_source` (`close` | `extreme`, mặc định `"close"`) vào config.
8. **Execution Audit Logging (`live_connector/mt5_connector.py`, `live_trade.py`):** Gắn `signal_channel` vào comment lệnh MT5 (`WuWei_<SIDE>_<CHANNEL>`, ≤ 31 ký tự); ghi `[SL_MODIFIED]` cho mọi lần dời S/L và `[POSITION_CLOSED]` kèm lý do đóng vào `execution_audit.log`.
9. **Single-Instance Lockfile (`live_trade.py`):** Thêm `SingleInstanceLock` khóa cấp hệ điều hành theo `magic` (`wuwei_magic_<magic>.lock`) ngăn 2 tiến trình live bot chạy song song gây mở trùng lệnh (tách log/telemetry riêng cho `--dry-run`).
10. **Exclude XAGUSD (`config/default_config.yaml`, `config/settings.py`):** Thêm `"XAGUSD"` vào `system.excluded_symbols` (danh mục live còn 16 mã).
11. **Zero Missed Closed Bars Across Market Breaks (`live_trade.py`):** Thay thế lấy `count=3` / chỉ đọc `latest_bars[-2]` bằng `count=20` và hàm `extract_unprocessed_closed_bars()` duyệt liên tục mọi nến đóng chưa xử lý theo thứ tự thời gian (kể cả nến cuối trước khoảng nghỉ cuối tuần/rollover như `2026-11-28 04:00` VN = `2026-11-27 21:00` UTC trên FX).

### Rollback Procedure (Khôi phục khẩn cấp về v1.0.0-baseline)
Nếu phát sinh lỗi vận hành sau khi khởi động `v1.1.0`:
```powershell
# 1. Dừng tiến trình bot v1.1.0 (và watchdog nếu đang chạy)
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*live_trade.py*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

# 2. Quay về đúng snapshot baseline trước nâng cấp
git checkout v1.0.0-baseline

# 3. Khởi động lại bản ổn định cũ
.\start_wuwei_watchdog.bat
```

## [1.0.0-baseline] - 2026-12-01
- Baseline production snapshot prior to v1.1.0 audit and bug-fix release (tagged `v1.0.0-baseline` at commit `7460e85`).
