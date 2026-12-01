# WUWEI CORE — BÁO CÁO STEP 0: LIVE-PARITY, COUNTERFACTUAL & INITIAL RISK AUDIT (261201)

- **Ngày xuất:** `2026-12-01`
- **Chế độ:** Chỉ đọc & phân tích offline (`analysis/live_parity_backtest.py`). Không sửa code bot, không can thiệp tiến trình bot, không đặt lệnh.
- **Tài khoản / Server / Token:** `[REDACTED]`
- **Trạng thái dữ liệu M1 tại `analysis/data/`:** Tìm thấy **0/17** mã active (thiếu **12/12** mã cho 14 lệnh Reversal Exit).

> **TRẠNG THÁI DỪNG THEO YÊU CẦU MỤC 2:** Thư mục `analysis/data/` hiện **chưa có dữ liệu M1**. Theo đúng quy tắc (`nếu chưa có, liệt kê mã + khoảng thời gian cần xuất từ MT5 rồi DỪNG`), hệ thống đã hoàn thiện sẵn engine `analysis/live_parity_backtest.py`, hoàn tất toàn bộ phần tính được từ log cục bộ (Mục 3 theo mã & Mục 4 bảng rủi ro ban đầu 43 lệnh), và **DỪNG** tại Mục 1b, Mục 2 và Mục 3 theo kênh tín hiệu để chờ xuất dữ liệu M1 từ MT5.

## 1. BACKTEST BÁM SÁT LIVE (`analysis/live_parity_backtest.py`)

### 1.1. Kiến trúc tái hiện logic `live_trade.py` đã xây dựng
- **Warmup & Closed-bar H1:** Resample M1 → H1, nạp 60 nến H1 đã đóng trước `2026-11-27 23:00` vào `RegimeEngine`, `SignalEngine`, `CarverPriceVolatility` và 30 nến cuối vào `PortfolioAllocator`.
- **Tín hiệu cache cả giờ:** Giữ nguyên `last_signal_events[sym]` trong suốt 60 phút giữa các mốc `xx:00` (`live_trade.py:316-318, 345-349`).
- **Thoát DC10 trên nến chưa đóng:** Kiểm tra `curr_bar.close < exit_donchian_low` (LONG) / `> exit_donchian_high` (SHORT) trên từng phút M1 bất chấp `enable_reversal_exit: false` (`live_trade.py:333-341, 395-402`).
- **Trailing Stop 1.5/1.5 ATR hardcode:** Gọi `RiskEngine.evaluate_trailing_stop()` với `activation=1.5, dist=1.5` (hoặc `1.0/1.0` trong `daily_lock_mode`) (`live_trade.py:424-434`).
- **Sizing Carver + Trần USD + Clip `min_lot`:** Dùng `OfflineParityRiskEngine` kế thừa trực tiếp `RiskEngine.evaluate_order()` (`bars_per_day=1.0`, `carver_vol_estimators.update()` nội nến, trần `max_usd_risk`, `np.clip(..., min_lot, max_lot)`).
- **Batch-order execution & Bộ lọc:** Snapshot `open_positions` trước vòng lặp quét mã và khớp `triggered_orders` sau vòng lặp; tái hiện `ENTRY_FREEZE` (giờ local), `DAILY_LOCK/FREEZE`, `SECTOR_CAP`, `USD_CLUSTER_CAP`, `CORRELATION_FILTER` (kèm `allocator.update_prices()` nội nến), `TOXIC_HOURS`, và bỏ qua `Anti-Streak Cooldown` (giống lỗi `NameError: timedelta` ở live).

### 1.2. Danh sách 17 mã & Khoảng thời gian cần xuất từ MT5 cho Mục 1 (Live-Parity Backtest)

*Lưu ý: Cần xuất M1 từ **`2026-11-23 00:00`** (sớm hơn `2026-11-27 23:00` khoảng 4–5 ngày để có đủ 60 nến H1 warmup qua cuối tuần) đến **`2026-12-02 00:00`** (giờ MT5/local đồng nhất), lưu vào `analysis/data/<SYMBOL>_M1.csv`.*

| # | Mã trên MT5 | Tên file đích | Từ thời điểm | Đến thời điểm | Trạng thái |
| :-: | :---: | :--- | :---: | :---: | :---: |
| 1 | `XAUUSDm` | `analysis/data/XAUUSD_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 2 | `XAGUSDm` | `analysis/data/XAGUSD_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 3 | `EURUSDm` | `analysis/data/EURUSD_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 4 | `GBPUSDm` | `analysis/data/GBPUSD_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 5 | `USDJPYm` | `analysis/data/USDJPY_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 6 | `AUDUSDm` | `analysis/data/AUDUSD_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 7 | `NZDUSDm` | `analysis/data/NZDUSD_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 8 | `GBPJPYm` | `analysis/data/GBPJPY_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 9 | `EURGBPm` | `analysis/data/EURGBP_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 10 | `AUDJPYm` | `analysis/data/AUDJPY_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 11 | `US30m` | `analysis/data/US30_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 12 | `US500m` | `analysis/data/US500_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 13 | `USTECm` | `analysis/data/USTEC_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 14 | `USOILm` | `analysis/data/USOIL_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 15 | `UKOILm` | `analysis/data/UKOIL_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 16 | `BTCUSDm` | `analysis/data/BTCUSD_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |
| 17 | `ETHUSDm` | `analysis/data/ETHUSD_M1.csv` | `2026-11-23 00:00` | `2026-12-02 00:00` | **MISSING** |

## 2. MÔ PHỎNG GIẢ ĐỊNH 14 LỆNH "WuWei Reversal Exit" (COUNTERFACTUAL M1 REPLAY)

**CHƯA THỂ CHẠY — THIẾU DỮ LIỆU M1 TRONG `analysis/data/`.**

### Danh sách tối thiểu 12 mã & Khoảng thời gian cần xuất M1 từ MT5 cho 14 lệnh `WuWei Reversal Exit`

| # | Mã trên MT5 | Số lệnh Reversal | Mở lệnh sớm nhất | Đóng Reversal sớm nhất | Khoảng thời gian M1 cần xuất | File đích |
| :-: | :---: | :-: | :---: | :---: | :---: | :--- |
| 1 | `AUDJPYm` | 1 | `2026-12-01 00:00` | `2026-12-01 09:18` | `2026-12-01 00:00` → `2026-12-02 00:00` | `analysis/data/AUDJPY_M1.csv` |
| 2 | `BTCUSDm` | 1 | `2026-11-28 19:00` | `2026-11-29 12:44` | `2026-11-28 19:00` → `2026-12-02 00:00` | `analysis/data/BTCUSD_M1.csv` |
| 3 | `ETHUSDm` | 2 | `2026-11-29 07:00` | `2026-11-29 12:45` | `2026-11-29 07:00` → `2026-12-02 00:00` | `analysis/data/ETHUSD_M1.csv` |
| 4 | `EURGBPm` | 1 | `2026-12-01 00:00` | `2026-12-01 15:23` | `2026-12-01 00:00` → `2026-12-02 00:00` | `analysis/data/EURGBP_M1.csv` |
| 5 | `EURUSDm` | 1 | `2026-12-01 13:00` | `2026-12-01 14:30` | `2026-12-01 13:00` → `2026-12-02 00:00` | `analysis/data/EURUSD_M1.csv` |
| 6 | `GBPJPYm` | 1 | `2026-11-30 22:47` | `2026-12-01 08:47` | `2026-11-30 22:47` → `2026-12-02 00:00` | `analysis/data/GBPJPY_M1.csv` |
| 7 | `GBPUSDm` | 2 | `2026-12-01 01:37` | `2026-12-01 08:41` | `2026-12-01 01:37` → `2026-12-02 00:00` | `analysis/data/GBPUSD_M1.csv` |
| 8 | `NZDUSDm` | 1 | `2026-11-30 22:20` | `2026-12-01 09:00` | `2026-11-30 22:20` → `2026-12-02 00:00` | `analysis/data/NZDUSD_M1.csv` |
| 9 | `UKOILm` | 1 | `2026-11-30 13:10` | `2026-12-01 01:50` | `2026-11-30 13:10` → `2026-12-02 00:00` | `analysis/data/UKOIL_M1.csv` |
| 10 | `US30m` | 1 | `2026-11-30 08:03` | `2026-11-30 19:00` | `2026-11-30 08:03` → `2026-12-02 00:00` | `analysis/data/US30_M1.csv` |
| 11 | `USOILm` | 1 | `2026-11-30 16:08` | `2026-11-30 21:21` | `2026-11-30 16:08` → `2026-12-02 00:00` | `analysis/data/USOIL_M1.csv` |
| 12 | `XAGUSDm` | 1 | `2026-11-30 14:33` | `2026-11-30 17:00` | `2026-11-30 14:33` → `2026-12-02 00:00` | `analysis/data/XAGUSD_M1.csv` |

*Chi tiết 14 lệnh `WuWei Reversal Exit` sẽ được replay ngay khi có M1 (tổng Gross `-172.02 USD`, Net sau swap `-173.88 USD`):* `4254798084` (BTCUSD), `4255548415` (ETHUSD), `4260942614` (XAGUSD), `4258420014` (US30), `4261469027` (USOIL), `4260498301` (UKOIL), `4265401571` (GBPUSD), `4264446550` (GBPJPY), `4264205827` (NZDUSD), `4264965362` (AUDJPY), `4268587628` (EURUSD), `4268587630` (GBPUSD), `4264965358` (EURGBP), `4267880307` (ETHUSD).

## 3. PHÂN TÍCH PNL THEO KÊNH TÍN HIỆU & THEO MÃ (27/11 23:00 – 01/12 23:10)

### 3.1. Theo kênh tín hiệu (`DC20_BREAKOUT` / `CARVER_FC` / `PULLBACK_MID20`)

- **Chưa thể gán nhãn chính xác cho 42 lệnh thật khi chưa có dữ liệu M1/H1 trong `analysis/data/`:**
  - Lý do kỹ thuật: Cả `execution_audit.log` lẫn comment gửi lên MT5 (`WuWei_BUY` / `WuWei_SELL` tại `live_trade.py:637`) **không lưu trường `signal_channel`** của lệnh đã khớp (chỉ `logs/shadow_signals.jsonl` lưu `candidate_channel` cho các tín hiệu *bị chặn*).
  - Tham khảo phân bổ ứng viên trong `logs/shadow_signals.jsonl` (27/11 23:00 – 01/12): `CARVER_FC` = **9,235** (87.9%), `DC20_BREAKOUT` = **786** (7.5%), `PULLBACK_MID20` = **479** (4.6%).
  - Bảng PnL đầy đủ theo từng kênh sẽ tự động điền ngay khi chạy lại `python analysis/live_parity_backtest.py` sau khi có dữ liệu M1 trong `analysis/data/`.

### 3.2. Theo từng mã giao dịch (42 lệnh đóng thực tế chu kỳ 27/11 23:00 – 01/12 23:10)

| Mã | Số lệnh | Thắng / Thua | Tỷ lệ thắng | Lời TB (USD) | Lỗ TB (USD) | Net PnL (USD) | Profit Factor |
| :--- | :-: | :-: | :-: | :---: | :---: | :---: | :-: |
| **EURUSD** | 3 | 2 / 1 | 66.7% | +33.09 | -6.36 | **+59.82** | 10.41 |
| **AUDUSD** | 1 | 1 / 0 | 100.0% | +7.30 | +0.00 | **+7.30** | ∞ |
| **AUDJPY** | 3 | 2 / 1 | 66.7% | +7.17 | -9.21 | **+5.13** | 1.56 |
| **US500** | 1 | 1 / 0 | 100.0% | +4.31 | +0.00 | **+4.31** | ∞ |
| **USDJPY** | 1 | 1 / 0 | 100.0% | +4.22 | +0.00 | **+4.22** | ∞ |
| **US30** | 1 | 0 / 1 | 0.0% | +0.00 | -2.87 | **-2.87** | 0.00 |
| **GBPUSD** | 3 | 1 / 2 | 33.3% | +11.02 | -8.10 | **-5.18** | 0.68 |
| **NZDUSD** | 4 | 2 / 2 | 50.0% | +16.98 | -20.70 | **-7.42** | 0.82 |
| **UKOIL** | 1 | 0 / 1 | 0.0% | +0.00 | -10.47 | **-10.47** | 0.00 |
| **ETHUSD** | 5 | 2 / 3 | 40.0% | +2.08 | -8.71 | **-21.97** | 0.16 |
| **EURGBP** | 4 | 1 / 3 | 25.0% | +31.39 | -19.60 | **-27.42** | 0.53 |
| **BTCUSD** | 7 | 4 / 3 | 57.1% | +2.58 | -16.74 | **-39.87** | 0.21 |
| **USOIL** | 3 | 0 / 3 | 0.0% | +0.00 | -15.89 | **-47.67** | 0.00 |
| **GBPJPY** | 3 | 1 / 2 | 33.3% | +3.84 | -28.78 | **-53.72** | 0.07 |
| **XAGUSD** | 2 | 0 / 2 | 0.0% | +0.00 | -34.55 | **-69.10** | 0.00 |
| **TỔNG CỘNG** | **42** | **18 / 24** | **42.9%** | **+10.62** | **-16.50** | **-204.91** | **0.48** |

## 4. BẢNG RỦI RO BAN ĐẦU TỪNG LỆNH (`|entry − SL| × contract_size × lot × quote_fx` VS `max_usd_risk`)

- **Nguồn dữ liệu:** Toàn bộ **43 lệnh mở mới đã khớp** trong `execution_audit.log` từ `2026-11-27 23:00` đến `2026-12-01 23:10`, ghép `Equity` thực tại thời điểm vào lệnh từ `live_trade.log`.
- **Ngưỡng trần `max_usd_risk` (`engines/risk_engine.py:344-350`):**
  - **Standard (`DC20_BREAKOUT` / `CARVER_FC`):** `min(Equity × 0.75%, 85.0)` (~`67–69 USD`); riêng Crypto `min(Equity × 0.75%, 45.0)` = `45.00 USD`.
  - **Pullback (`PULLBACK_MID20`):** `min(Equity × 0.35%, 85.0)` (~`31–32 USD`); riêng Crypto `min(Equity × 0.35%, 45.0)` (~`31–32 USD`).
- **Ghi chú đánh dấu (`Flag`):**
  - `EXCEEDS_STD_CAP`: Vượt cả trần Standard 0.75% (hoặc trần Crypto 45 USD).
  - `MIN_LOT_EXCEEDS_PB_CAP`: Đang ở đúng `min_lot` nhưng rủi ro đã vượt trần Pullback 0.35% (nếu là lệnh Pullback thì `np.clip(..., min_lot)` đã ép vượt trần!).
  - `ABOVE_PB_OK_FOR_STD`: Cao hơn trần Pullback 0.35% nhưng nằm trong trần Standard 0.75%.
  - `OK`: Nằm dưới cả hai trần.

**Tổng hợp kiểm định trần rủi ro (43 lệnh):** Vượt trần Standard: **0** lệnh | Ở `min_lot` nhưng vượt trần Pullback: **2** lệnh (đều là `XAGUSD` `0.01L`: `53.13 USD` & `46.23 USD`) | Trong khoảng `(PB, STD]`: **7** lệnh | Rủi ro TB toàn bộ 43 lệnh: **`23.03 USD`** (`0.25%` Equity), Cao nhất: **`66.41 USD`** (`GBPUSD` #4257986767), Thấp nhất: **`4.16 USD`**.

| # | Thời gian vào | Ticket | Mã | Chiều | Lot (Min) | Entry | S/L | `|E-SL|` | CS | QuoteFX | Equity thực | Rủi ro ban đầu (USD) | % Eq | Trần STD / PB | Đánh dấu | Net PnL |
| :-: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :-: | :---: | :--- | :---: |
| 1 | `2026-11-28 00:00:14` | `4253297589` | USOIL | SELL | 0.01 (0.01) | 82.408 | 83.577 | 1.169 | 1000 | 1 | 9,134.84 | **11.69** | 0.13% | 68.5 / 32.0 | OK | -13.79 |
| 2 | `2026-11-28 01:00:23` | `4253591565` | EURUSD | SELL | 0.16 (0.01) | 1.0936 | 1.0957 | 0.0021 | 100000 | 1 | 9,131.20 | **33.60** | 0.37% | 68.5 / 32.0 | **ABOVE_PB_OK_FOR_STD** | +29.28 |
| 3 | `2026-11-28 01:02:24` | `4253607821` | US500 | BUY | 0.14 (0.14) | 7299.1 | 7237.1 | 61.94 | 1 | 1 | 9,129.16 | **8.67** | 0.10% | 68.5 / 31.9 | OK | +4.31 |
| 4 | `2026-11-28 01:18:27` | `4253681982` | BTCUSD | SELL | 0.01 (0.01) | 59869 | 61229 | 1360 | 1 | 1 | 9,126.20 | **13.60** | 0.15% | 45.0 / 31.9 | OK | +1.02 |
| 5 | `2026-11-28 02:00:03` | `4253789760` | NZDUSD | SELL | 0.07 (0.01) | 0.5462 | 0.548 | 0.0018 | 100000 | 1 | 9,133.44 | **12.60** | 0.14% | 68.5 / 32.0 | OK | -5.39 |
| 6 | `2026-11-28 19:00:02` | `4254798084` | BTCUSD | SELL | 0.03 (0.01) | 59173 | 60024 | 851.2 | 1 | 1 | 9,128.10 | **25.54** | 0.28% | 45.0 / 31.9 | OK | -9.90 |
| 7 | `2026-11-29 07:00:19` | `4255548415` | ETHUSD | SELL | 0.42 (0.10) | 1645.1 | 1667.5 | 22.4 | 1 | 1 | 9,124.04 | **9.41** | 0.10% | 45.0 / 31.9 | OK | -2.07 |
| 8 | `2026-11-29 13:00:12` | `4255829164` | BTCUSD | BUY | 0.02 (0.01) | 59529 | 58936 | 593 | 1 | 1 | 9,116.13 | **11.86** | 0.13% | 45.0 / 31.9 | OK | -11.86 |
| 9 | `2026-11-29 13:00:13` | `4255829178` | ETHUSD | BUY | 0.33 (0.10) | 1651.2 | 1630.2 | 21.02 | 1 | 1 | 9,116.13 | **6.94** | 0.08% | 45.0 / 31.9 | OK | -6.94 |
| 10 | `2026-11-29 16:00:11` | `4256089435` | BTCUSD | SELL | 0.04 (0.01) | 58643 | 59335 | 692.7 | 1 | 1 | 9,097.33 | **27.71** | 0.30% | 45.0 / 31.8 | OK | -28.45 |
| 11 | `2026-11-29 16:00:11` | `4256089440` | ETHUSD | SELL | 1.32 (0.10) | 1622.9 | 1647.1 | 24.16 | 1 | 1 | 9,097.33 | **31.89** | 0.35% | 45.0 / 31.8 | OK | +3.60 |
| 12 | `2026-11-29 21:00:26` | `4256762248` | BTCUSD | BUY | 0.01 (0.01) | 59616 | 58665 | 951.5 | 1 | 1 | 9,072.48 | **9.51** | 0.10% | 45.0 / 31.8 | OK | +5.77 |
| 13 | `2026-11-29 21:00:27` | `4256762249` | ETHUSD | BUY | 0.60 (0.10) | 1652.3 | 1619.6 | 32.77 | 1 | 1 | 9,072.48 | **19.66** | 0.22% | 45.0 / 31.8 | OK | +0.57 |
| 14 | `2026-11-30 07:00:09` | `4257986767` | GBPUSD | SELL | 0.29 (0.01) | 1.3095 | 1.3118 | 0.00229 | 100000 | 1 | 9,075.43 | **66.41** | 0.73% | 68.1 / 31.8 | **ABOVE_PB_OK_FOR_STD** | +11.02 |
| 15 | `2026-11-30 07:00:09` | `4257986768` | NZDUSD | SELL | 0.09 (0.01) | 0.54607 | 0.54768 | 0.00161 | 100000 | 1 | 9,075.43 | **14.49** | 0.16% | 68.1 / 31.8 | OK | +2.61 |
| 16 | `2026-11-30 08:00:19` | `4258362349` | GBPJPY | SELL | 0.12 (0.01) | 208.74 | 209.13 | 0.3896 | 100000 | 0.0067 | 9,107.39 | **31.32** | 0.34% | 68.3 / 31.9 | OK | +3.84 |
| 17 | `2026-11-30 08:03:49` | `4258420014` | US30 | BUY | 0.05 (0.05) | 50938 | 50617 | 321 | 1 | 1 | 9,148.37 | **16.05** | 0.17% | 68.6 / 32.0 | OK | -2.87 |
| 18 | `2026-11-30 11:27:55` | `4259804008` | EURUSD | SELL | 0.10 (0.01) | 1.0919 | 1.0938 | 0.00195 | 100000 | 1 | 9,129.84 | **19.50** | 0.21% | 68.5 / 31.9 | OK | +36.90 |
| 19 | `2026-11-30 13:10:41` | `4260498301` | UKOIL | BUY | 0.01 (0.01) | 91.474 | 90.348 | 1.126 | 1000 | 1 | 9,115.84 | **11.26** | 0.12% | 68.4 / 31.9 | OK | -10.47 |
| 20 | `2026-11-30 14:33:54` | `4260942614` | XAGUSD | BUY | 0.01 (0.01) | 44.226 | 43.163 | 1.063 | 5000 | 1 | 9,115.55 | **53.13** | 0.58% | 68.4 / 31.9 | **MIN_LOT_EXCEEDS_PB_CAP** | -22.85 |
| 21 | `2026-11-30 16:00:09` | `4261425699` | NZDUSD | SELL | 0.16 (0.01) | 0.54437 | 0.546 | 0.00163 | 100000 | 1 | 9,093.52 | **26.08** | 0.29% | 68.2 / 31.8 | OK | +31.36 |
| 22 | `2026-11-30 16:08:40` | `4261469027` | USOIL | SELL | 0.01 (0.01) | 83.326 | 84.393 | 1.067 | 1000 | 1 | 9,085.37 | **10.67** | 0.12% | 68.1 / 31.8 | OK | -8.31 |
| 23 | `2026-11-30 17:00:19` | `4261693182` | EURGBP | SELL | 0.16 (0.01) | 0.83424 | 0.83521 | 0.00097 | 100000 | 1.32 | 9,103.50 | **20.49** | 0.23% | 68.3 / 31.9 | OK | -20.27 |
| 24 | `2026-11-30 20:00:19` | `4262688525` | AUDJPY | SELL | 0.09 (0.01) | 105.52 | 105.86 | 0.3367 | 100000 | 0.0067 | 9,097.73 | **20.30** | 0.22% | 68.2 / 31.8 | OK | +2.71 |
| 25 | `2026-11-30 21:00:00` | `4263204193` | EURGBP | BUY | 0.20 (0.01) | 0.83573 | 0.83454 | 0.00119 | 100000 | 1.32 | 9,116.28 | **31.42** | 0.34% | 68.4 / 31.9 | OK | -31.01 |
| 26 | `2026-11-30 22:20:16` | `4264205827` | NZDUSD | SELL | 0.25 (0.01) | 0.54234 | 0.54398 | 0.00164 | 100000 | 1 | 9,109.62 | **41.00** | 0.45% | 68.3 / 31.9 | **ABOVE_PB_OK_FOR_STD** | -36.00 |
| 27 | `2026-11-30 22:47:21` | `4264446550` | GBPJPY | SELL | 0.14 (0.01) | 207.98 | 208.46 | 0.4802 | 100000 | 0.0067 | 9,097.50 | **45.04** | 0.49% | 68.2 / 31.8 | **ABOVE_PB_OK_FOR_STD** | -24.98 |
| 28 | `2026-11-30 23:00:24` | `4264561108` | BTCUSD | SELL | 0.01 (0.01) | 58860 | 60144 | 1284 | 1 | 1 | 9,068.71 | **12.84** | 0.14% | 45.0 / 31.7 | OK | +2.10 |
| 29 | `2026-12-01 00:00:05` | `4264965358` | EURGBP | SELL | 0.09 (0.01) | 0.83444 | 0.83561 | 0.00117 | 100000 | 1.32 | 9,106.17 | **13.90** | 0.15% | 68.3 / 31.9 | OK | -7.53 |
| 30 | `2026-12-01 00:00:05` | `4264965362` | AUDJPY | SELL | 0.05 (0.01) | 105.48 | 105.9 | 0.4169 | 100000 | 0.0067 | 9,106.17 | **13.96** | 0.15% | 68.3 / 31.9 | OK | -9.21 |
| 31 | `2026-12-01 01:37:22` | `4265401571` | GBPUSD | SELL | 0.11 (0.01) | 1.3035 | 1.3063 | 0.00281 | 100000 | 1 | 9,065.84 | **30.91** | 0.34% | 68.0 / 31.7 | OK | -13.90 |
| 32 | `2026-12-01 04:00:17` | `4265861031` | USOIL | SELL | 0.02 (0.01) | 82.164 | 83.385 | 1.221 | 1000 | 1 | 9,056.84 | **24.42** | 0.27% | 67.9 / 31.7 | OK | -25.57 |
| 33 | `2026-12-01 11:00:21` | `4267880280` | AUDUSD | BUY | 0.10 (0.01) | 0.66386 | 0.66182 | 0.00204 | 100000 | 1 | 8,973.85 | **20.40** | 0.23% | 67.3 / 31.4 | OK | +7.30 |
| 34 | `2026-12-01 11:00:21` | `4267880290` | AUDJPY | BUY | 0.10 (0.01) | 106 | 105.65 | 0.3527 | 100000 | 0.0067 | 8,973.85 | **23.63** | 0.26% | 67.3 / 31.4 | OK | +11.63 |
| 35 | `2026-12-01 11:00:21` | `4267880292` | BTCUSD | BUY | 0.01 (0.01) | 60482 | 59189 | 1293 | 1 | 1 | 8,973.85 | **12.93** | 0.14% | 45.0 / 31.4 | OK | +1.45 |
| 36 | `2026-12-01 11:00:21` | `4267880307` | ETHUSD | BUY | 0.86 (0.10) | 1705.2 | 1662.1 | 43.18 | 1 | 1 | 8,973.85 | **37.14** | 0.41% | 45.0 / 31.4 | **ABOVE_PB_OK_FOR_STD** | -17.13 |
| 37 | `2026-12-01 13:00:09` | `4268587628` | EURUSD | SELL | 0.06 (0.01) | 1.0887 | 1.0904 | 0.00174 | 100000 | 1 | 8,961.40 | **10.44** | 0.12% | 67.2 / 31.4 | OK | -6.36 |
| 38 | `2026-12-01 13:00:09` | `4268587630` | GBPUSD | SELL | 0.02 (0.01) | 1.3049 | 1.3069 | 0.00208 | 100000 | 1 | 8,961.40 | **4.16** | 0.05% | 67.2 / 31.4 | OK | -2.30 |
| 39 | `2026-12-01 14:38:55` | `4269232484` | USDJPY | BUY | 0.25 (0.01) | 159.83 | 159.59 | 0.2376 | 100000 | 0.0067 | 8,964.90 | **39.80** | 0.44% | 67.2 / 31.4 | **ABOVE_PB_OK_FOR_STD** | +4.22 |
| 40 | `2026-12-01 16:00:12` | `4269672438` | GBPJPY | BUY | 0.12 (0.01) | 208.9 | 208.46 | 0.434 | 100000 | 0.0067 | 8,984.37 | **34.89** | 0.39% | 67.4 / 31.4 | **ABOVE_PB_OK_FOR_STD** | -32.58 |
| 41 | `2026-12-01 16:14:14` | `4269761434` | XAGUSD | BUY | 0.01 (0.01) | 44.263 | 43.338 | 0.9246 | 5000 | 1 | 8,970.02 | **46.23** | 0.52% | 67.3 / 31.4 | **MIN_LOT_EXCEEDS_PB_CAP** | -46.25 |
| 42 | `2026-12-01 20:00:25` | `4271081772` | US500 | BUY | 0.52 (0.14) | 7394.8 | 7353.3 | 41.45 | 1 | 1 | 9,009.95 | **21.55** | 0.24% | 67.6 / 31.5 | OK | OPEN |
| 43 | `2026-12-01 20:00:25` | `4271081775` | UKOIL | BUY | 0.01 (0.01) | 91.963 | 90.623 | 1.34 | 1000 | 1 | 9,009.95 | **13.40** | 0.15% | 67.6 / 31.5 | OK | OPEN |
