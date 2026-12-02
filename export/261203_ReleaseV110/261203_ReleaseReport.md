# BÁO CÁO PHÁT HÀNH WUWEI CORE v1.1.0 (GIAI ĐOẠN 3)

- **Ngày phát hành:** `2026-12-03` | **Nhánh Git:** `release/v1.1.0` | **Tag:** `v1.1.0` (Rollback tag: `v1.0.0-baseline`)
- **Trạng thái kiểm định:** CỔNG 0 ĐẠT (theo tiêu chí phê duyệt `≥ 85%` tín hiệu + sizing) | CỔNG 1 ĐẠT (`38/38` unit tests PASS) | CỔNG 2: `0/29` ứng viên đạt ngưỡng OOS → **Chỉ triển khai 11 bản sửa lỗi Giai đoạn 1** (không thay đổi tham số chiến lược, không tăng rủi ro).
- **Trạng thái bot live hiện tại:** Tiến trình cũ `v1.0.0-baseline` (PID `2184`) **vẫn đang chạy bình thường**, chưa bị dừng hay thay đổi.

---

## 1. Tóm tắt thay đổi trong `v1.1.0` (11 Bản Sửa Lỗi Giai đoạn 1)

Chi tiết từng commit và hướng dẫn rollback xem tại [CHANGELOG.md](../../CHANGELOG.md):

1. **Fix #1 — Chặn ép `min_lot` vượt trần rủi ro USD (`engines/risk_engine.py`):** Nếu khối lượng theo rủi ro `< min_lot` thì hủy lệnh (`LOT_BELOW_MIN_BY_RISK`) ở cả nhánh Carver và Classic, không `np.clip` ép lên `0.01L`.
2. **Fix #2 — Xoá tín hiệu cache (`live_trade.py`):** Tín hiệu từ nến H1 đóng chỉ có hiệu lực đúng **1 chu kỳ quét**; xoá `last_signal_events[sym]` ngay khi tiêu thụ, sau khi gửi lệnh, hoặc khi vị thế đóng (tách riêng `last_indicator_events` để duy trì ATR/Donchian bands cho Trailing Stop).
3. **Fix #3 — Chống xuyên bộ lọc trong cùng chu kỳ quét (`live_trade.py`):** Cập nhật vị thế tạm `effective_positions` ngay khi mỗi lệnh được duyệt để `SECTOR_CAP`, `USD_CLUSTER_CAP`, `CORRELATION_FILTER`, và `RiskEngine` nhìn thấy nhau tức thời.
4. **Fix #4 — Khôi phục Anti-Streak Cooldown (`live_connector/mt5_connector.py`, `core/types.py`, `engines/risk_engine.py`, `live_trade.py`):** Bổ sung `import timedelta` sửa `NameError` ẩn trong `get_recent_closed_deals()`; nối `recent_closed_deals` qua `AccountSnapshot` để kích hoạt khóa 12 giờ sau 2 lệnh thua liên tiếp trong 24 giờ.
5. **Fix #5 — Chuẩn hóa múi giờ UTC-aware (`core/types.py`, `mt5_connector.py`, `signal_engine.py`, `risk_engine.py`, `live_trade.py`):** Chuẩn hóa toàn bộ datetime về UTC (`ensure_utc`); `ENTRY_FREEZE` (thứ Sáu ≥ 18:00 UTC), `FRIDAY_DERISK` (thứ Sáu ≥ 20:00 UTC), `toxic_hours`, và reset equity ngày đều tính theo UTC/server time.
6. **Fix #6 — Cấu hình `reversal_exit_mode` (`config/settings.py`, `config/default_config.yaml`, `signal_engine.py`, `live_trade.py`):** Thêm `intrabar | closed_bar | off` (mặc định = `"intrabar"` bảo toàn hành vi live hiện tại).
7. **Fix #7 — Đưa Trailing Stop vào cấu hình (`config/settings.py`, `config/default_config.yaml`, `risk_engine.py`, `live_trade.py`):** `trailing_activation_atr_mult=1.5`, `trailing_dist_atr_mult=1.5`, `trailing_lock_activation_atr_mult=1.0`, `trailing_lock_dist_atr_mult=1.0`, `trailing_price_source="close" | "extreme"` (mặc định `"close"`).
8. **Fix #8 — Ghi log kiểm toán thực thi (`mt5_connector.py`, `live_trade.py`):** Gắn `signal_channel` vào MT5 order comment (`WuWei_<SIDE>_<CH>`, ≤ 31 ký tự); ghi `[SL_MODIFIED]` và `[POSITION_CLOSED]` kèm lý do đóng vào `execution_audit.log`.
9. **Fix #9 — Khóa đơn tiến trình theo Magic (`live_trade.py`):** `SingleInstanceLock` khóa cấp hệ điều hành theo `magic=260999` (`wuwei_magic_260999.lock`) ngăn 2 bot live chạy song song gây mở trùng lệnh; tách riêng log/telemetry cho `--dry-run`.
10. **Fix #10 — Loại `XAGUSD` (`config/default_config.yaml`, `config/settings.py`):** Đưa `XAGUSD` vào `system.excluded_symbols` (danh mục live còn **16 tài sản**).
11. **Fix #11 — Chống bỏ sót nến đóng qua khoảng nghỉ (`live_trade.py`):** Tăng cửa sổ quét lên `count=20` và duyệt liên tục mọi nến đã đóng theo thứ tự thời gian (`extract_unprocessed_closed_bars`), khắc phục triệt để lỗi bỏ sót nến H1 cuối trước khoảng nghỉ cuối tuần/rollover (VD `2026-11-28 04:00` VN = `2026-11-27 21:00` UTC).

---

## 2. Tổng hợp Kết quả Kiểm định (CỔNG 1 & Giai đoạn 2 Walk-Forward)

### 2.1. CỔNG 1 — Tác động thuần của 11 bản sửa lỗi trên tuần 27/11–01/12 (M1 Parity)
- `v1.0.0-baseline`: `36` lệnh mô phỏng, Closed Net PnL = `-$208.13`.
- `v1.1.0` (Phase 1 Fixed, giữ nguyên tham số chiến lược): `33` lệnh, Closed Net PnL = `-$106.93` (**tiết kiệm `+$101.20`**, giảm 48.6% mức lỗ chỉ nhờ sửa lỗi).
- Chi tiết từng lệnh khác biệt xem tại [261202_Gate1Report.md](../261202_Gate1/261202_Gate1Report.md).

### 2.2. Giai đoạn 2 — Walk-Forward H1 2024–2026 (70% IS / 30% OOS, Spread + Swap thực)
- **Tập IS (70%):** `2024-01-04` → `2026-01-15` | **Tập OOS (30%):** `2026-01-15` → `2026-12-01` (`45.7` tuần).
- **Kết quả chính** (chi tiết đầy đủ tại [261202_Phase2Report.md](../261202_Phase2/261202_Phase2Report.md)):

| Cấu hình | IS PF | IS Exp(R) | **OOS N** | **OOS PF** | **OOS Exp(R)** | **OOS AvgW(R)** | **OOS DD%** | **LBSO PF** | CỔNG 2 |
| :--- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :---: |
| **`P1_Baseline` (triển khai v1.1.0)** | 0.81 | -0.090R | 1,661 | **0.81** | **-0.080R** | 1.05R | 33.8% | 0.74 | FAIL |
| `2a_NO_PULLBACK (PB=False)` | 0.83 | -0.084R | 1,545 | 0.85 | -0.066R | 1.05R | 30.6% | 0.79 | FAIL |
| `2a_DC20_ONLY` | 0.86 | -0.059R | 512 | 1.00 | -0.012R | 1.02R | 10.6% | 0.96 | FAIL |
| `2a_REGIME_GATED_ALL` (Cand C) | 0.84 | -0.058R | 716 | 1.01 | +0.003R | 1.03R | 9.2% | 0.98 | FAIL |
| `2d_RevExit_closed_bar_bpd24` (gần đạt nhất) | 0.95 | -0.018R | 655 | **1.10** | **+0.066R** | 1.31R | 6.21% | 1.02 | FAIL |
| `2d_RevExit_off_bpd24` | 0.99 | -0.005R | 645 | **1.09** | **+0.065R** | 1.28R | 5.5% | 1.02 | FAIL |

> **Cảnh báo định lượng quan trọng:** Trên 3 năm dữ liệu thực có spread + swap Exness, bộ alpha hiện tại (`P1_Baseline`) có kỳ vọng OOS âm (`-0.080R/lệnh`, `PF = 0.81`), chịu lỗ tập trung ở `EURGBP` (`-63.02R`, `PF = 0.43`) và phiên Mỹ `13–22 UTC` (`-80.41R`, `PF = 0.73`). Các cải tiến Phase 2 (Regime Gate + Trailing `1.5/2.0` + `bpd=24` + `closed_bar/off` DC10) nâng OOS lên `PF = 1.09–1.10` (`+0.065R..+0.066R`) nhưng vẫn **chưa đạt ngưỡng CỔNG 2 (`PF >= 1.20`, `Exp >= +0.10R`, `LBSO PF >= 1.10`)**.

---

## 3. Bảng Mục tiêu `$630/tuần` & Monte Carlo 10,000 lần (52 tuần, vốn tham chiếu `$9,000`)

### 3.1. Bản triển khai hiện tại `v1.1.0` (`P1_Baseline` — OOS Exp = `-0.0804R`, `36.4` lệnh/tuần)

| Rủi ro / lệnh | Rủi ro USD (`$9k`) | PnL kỳ vọng/tuần (`$9k`) | Median Max DD | P95 Max DD | Xác suất `DD > 6%` | Chuỗi thua dài nhất (Med / P95) | Vốn tối thiểu đạt `$630/tuần` |
| :---: | :---: | :---: | :-: | :-: | :---: | :---: | :---: |
| **0.25%** | $22.50 | **-$65.81** | 34.66% | 45.88% | **100.0%** | 14 / 19 | **Không khả thi (Exp <= 0)** |
| **0.50%** | $45.00 | **-$131.61** | 57.89% | 71.10% | **100.0%** | 14 / 19 | **Không khả thi (Exp <= 0)** |
| **0.75%** | $67.50 | **-$197.42** | 73.21% | 84.79% | **100.0%** | 14 / 19 | **Không khả thi (Exp <= 0)** |

### 3.2. Tham khảo ứng viên OOS gần đạt nhất (`2d_RevExit_closed_bar_bpd24` — OOS Exp = `+0.0663R`, `14.3` lệnh/tuần)

| Rủi ro / lệnh | Rủi ro USD (`$9k`) | PnL kỳ vọng/tuần (`$9k`) | Median Max DD | P95 Max DD | Xác suất `DD > 6%` | Chuỗi thua dài nhất (Med / P95) | Vốn tối thiểu đạt `$630/tuần` |
| :---: | :---: | :---: | :-: | :-: | :---: | :---: | :---: |
| **0.25%** | $22.50 | **+$21.39** | 7.39% | 13.85% | **72.5%** | 11 / 17 | **$265,085** |
| **0.50%** | $45.00 | **+$42.78** | 14.37% | 26.08% | **99.8%** | 11 / 17 | **$132,542** |
| **0.75%** | $67.50 | **+$64.17** | 20.96% | 36.84% | **100.0%** | 11 / 17 | **$88,362** |

> **Kết luận toán học về mục tiêu `$630/tuần`:** Với vốn `$9,000` (`+7%/tuần` ≈ `+364%/năm`), mục tiêu `$630/tuần` với `Max DD <= 6%` là **bất khả thi về mặt toán học** đối với cả bản `v1.1.0` hiện tại lẫn ứng viên gần đạt nhất (`+$21–$64/tuần`). Tuyệt đối **KHÔNG tăng `risk_per_trade_pct`**.

---

## 4. Kết quả chạy `--dry-run` song song 60 phút trên dữ liệu thật

- **Thời gian chạy:** `2026-12-02 22:10:50` → `2026-12-02 23:11:02` (đủ **60 phút**, **121 chu kỳ quét** liên tiếp mỗi 30 giây).
- **Độ ổn định:** **`0` lỗi / `0` exception / `0` mất kết nối MT5** trên toàn bộ 4,861 dòng stdout và 121 chu kỳ log (`live_trade_dryrun.log`).
- **Tín hiệu & Sizing:** Nhận diện đúng 16 mã (đã loại `XAGUSD`), đồng bộ trạng thái vị thế live (`8 → 6` vị thế theo thời gian thực khi bot cũ đóng lệnh), và phát sinh `0` lệnh giữa giờ từ cache (trong cùng khung giờ này bản live cũ `v1.0.0` mở lệnh `US30` lúc `22:10:38` và `EURGBP` lúc `23:12:53` do lỗi tín hiệu cache giữa giờ mà `v1.1.0` đã triệt tiêu).
- **Cách ly tuyệt đối:** Dùng `live_trade_dryrun.log` và `telemetry_state_dryrun.json` tách biệt; không can thiệp vào bot live PID `2184`.

---

## 5. Kiểm tra vị thế đang mở & Cơ chế tiếp quản của `v1.1.0`

### 5.1. Hai vị thế lịch sử từ báo cáo trước (`US500 #4271081772`, `UKOIL #4271081775`)
- Cả hai vị thế mở lúc `2026-12-01 20:00:25` (`US500 BUY 0.52L #4271081772` và `UKOIL BUY 0.01L #4271081775`) **đều đã đóng trên MT5 trong ngày `2026-12-02`** (không còn tồn tại trong danh sách vị thế mở hiện tại).

### 5.2. 8 vị thế đang mở thực tế tại thời điểm `2026-12-03 04:53:07` (Balance `$8,815.24` | Equity `$8,785.77`)

| Mã | Chiều & Lot | Ticket (Audit Log) | Trạng thái nổi | Cách `v1.1.0` nhận diện & quản lý sau khi khởi động |
| :---: | :---: | :--- | :---: | :--- |
| `EURUSD` | SHORT `0.14L` | `#4279420613` | `+$9.52` | Nhận diện qua `magic=260999` / `mt5.positions_get()`; áp dụng Trailing `1.5/1.5`, DC10 `intrabar`, Time-Stop/Friday UTC, ghi audit log SL & đóng lệnh. |
| `EURGBP` | SHORT `0.22L` | `#4280550886` | `+$8.30` | Nhận diện đầy đủ; quản lý lifecycle + audit log chuẩn v1.1.0. |
| `AUDJPY` | LONG `0.12L` | `#4279120310` | `-$0.22` | Nhận diện đầy đủ; quản lý lifecycle + audit log chuẩn v1.1.0. |
| `US30` | LONG `0.21L` | `#4280111151` | `-$42.23` | Nhận diện đầy đủ; quản lý lifecycle + audit log chuẩn v1.1.0. |
| `US500` | LONG `1.16L` | `#4279558613` | `-$17.52` | Nhận diện đầy đủ; quản lý lifecycle + audit log chuẩn v1.1.0. |
| `USOIL` | LONG `0.01L` | `#4281458405` | `+$0.36` | Nhận diện đầy đủ; quản lý lifecycle + audit log chuẩn v1.1.0. |
| `BTCUSD` | SHORT `0.02L` | `#4281182778` | `+$5.87` | Nhận diện đầy đủ; quản lý lifecycle + audit log chuẩn v1.1.0. |
| **`XAGUSD`** | **LONG `0.01L`** | **`#4279420605`** | **`+$6.45`** | **CẢNH BÁO:** `XAGUSD` đã bị loại khỏi `active_symbols` (Fix #10). Khi `v1.1.0` chạy, bot sẽ **KHÔNG** mở mới `XAGUSD` và cũng **KHÔNG** dời Trailing SL / Reversal Exit cho `#4279420605`; lệnh này chỉ được bảo vệ bởi **Hard S/L trên sàn (`43.524`)** đến khi đóng. |

- **Cơ chế nhận diện kỹ thuật:** Cả `v1.0.0-baseline` và `v1.1.0` dùng chung **`magic = 260999`**. `MT5Connector.get_open_positions()` đọc `mt5.positions_get()`, ánh xạ tên mã sàn (`*m`) về tên chuẩn, chuẩn hóa `entry_time` sang UTC-aware (Fix #5), và tiếp quản tức thời 7/7 vị thế thuộc danh mục 16 mã hoạt động ngay chu kỳ quét đầu tiên mà không mở lệnh trùng (`max_open_trades_per_symbol = 1`).

---

## 6. Kế hoạch theo dõi Tuần 1 & KPI hằng ngày

1. **Khuyến nghị rủi ro Tuần 1 (Giảm 50% rủi ro):**
   - Do CỔNG 2 chưa đạt kỳ vọng dương bền vững (`P1_Baseline` OOS `-0.080R`), **khuyến nghị mạnh giảm 50% quy mô rủi ro** (hạ `risk_per_trade_pct` từ `0.75%` → `0.35%`–`0.375%`, `max_usd_risk_per_trade` từ `$85` → `$42`) trong tuần đầu vận hành `v1.1.0` (chỉ điều chỉnh khi có xác nhận của người dùng) để giới hạn drawdown trong khi nghiên cứu cải thiện khối alpha (v1.2.0: lọc `EURGBP`, lọc phiên Mỹ `13–22 UTC`, và thử nghiệm sâu hơn nhóm Regime Gate + `bpd=24` + `closed_bar`).
2. **KPI kiểm tra hằng ngày (07:00 VN / 00:00 UTC):**
   - **Kỹ thuật (Bắt buộc = 0 vi phạm):**
     - `0` tiến trình trùng (`wuwei_magic_260999.lock` hoạt động, duy nhất 1 PID `live_trade.py`).
     - `0` lệnh mở ngoài phút `:00` từ tín hiệu cache (kiểm tra `execution_audit.log` comment có `signal_channel`).
     - `0` lệnh vượt trần rủi ro USD do ép `min_lot` (Fix #1).
     - `0` lệnh mở mới trên `XAGUSD` (Fix #10).
     - `100%` lần dời S/L và đóng lệnh có dòng `[SL_MODIFIED]` / `[POSITION_CLOSED]` trong `execution_audit.log`.
     - Anti-Streak Cooldown kích hoạt đúng 12h khi bất kỳ mã nào thua 2 lệnh liên tiếp trong 24h.
   - **Rủi ro & Hiệu suất (Ngưỡng dừng khẩn cấp):**
     - Daily Drawdown `< 2.0%` (`-$180`), Weekly Drawdown `< 3.0%` (`-$270`), Total Drawdown `< 6.0%`.
     - Nếu lỗ tích lũy Tuần 1 vượt **`-3.0%`** hoặc phát sinh bất kỳ lỗi thực thi/nhầm múi giờ nào → dừng bot ngay lập tức và thực thi rollback về `v1.0.0-baseline` (xem `CHANGELOG.md`).
