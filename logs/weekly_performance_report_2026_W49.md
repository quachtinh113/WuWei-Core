# BÁO CÁO HIỆU SUẤT GIAO DỊCH & AUDIT LOG TUẦN 49 (2026)

- **Hệ thống:** WuWei Core Quantitative Engine (Carver CTA x Pure Price Action)
- **Tài khoản MT5:** `#272576224` (`Exness-MT5Trial14`)
- **Kỳ báo cáo chính (Tuần này):** Thứ Hai `30/11/2026 00:00` – Thứ Ba `01/12/2026 23:10` (UTC+7)
- **Kỳ đối chiếu mở rộng (Từ sau nâng cấp cấu hình mới):** `27/11/2026 23:00` – `01/12/2026 23:10` (bao gồm phiên Crypto cuối tuần 28–29/11)
- **Thời điểm xuất báo cáo:** `2026-12-01 23:10:11` (UTC+7)
- **Nguồn dữ liệu:** `MT5 History Deals & Positions`, `live_trade.log`, `execution_audit.log`, `logs/shadow_signals.jsonl`, `dashboard/telemetry_state.json`

---

## 1. TÓM TẮT ĐIỀU HÀNH (EXECUTIVE SUMMARY)

| Chỉ số Hiệu suất | Tuần này (30/11 – 01/12) | Từ sau nâng cấp (27/11 23:00 – 01/12) |
| :--- | :---: | :---: |
| **Số dư đầu kỳ (Balance Start)** | 9,037.87 USD | 9,092.47 USD |
| **Số dư hiện tại (Balance End)** | **8,887.59 USD** | **8,887.59 USD** |
| **Tài sản hiện tại (Equity)** | **8,918.01 USD** | **8,918.01 USD** |
| **Lãi/Lỗ đang thả nổi (Floating PnL)** | **+30.42 USD** (2 vị thế) | **+30.42 USD** (2 vị thế) |
| **Lợi nhuận ròng đã chốt (Realized Net PnL)** | **-150.31 USD** (-1.66%) | **-204.91 USD** (-2.25%) |
| **Tổng PnL bao gồm thả nổi (Net + Float)** | **-119.89 USD** (-1.33%) | **-174.49 USD** (-1.92%) |
| **Tổng số lệnh mở mới (IN) / đã đóng (OUT)** | 31 mở / **35 đóng** | 44 mở / **42 đóng** |
| **Số lệnh Thắng / Thua / Hòa** | 16 Thắng / 19 Thua / 0 Hòa | 18 Thắng / 24 Thua / 0 Hòa |
| **Tỷ lệ thắng (Win Rate)** | **45.71%** | **42.86%** |
| **Tổng tiền thắng (Gross Profit)** | +186.46 USD | +191.08 USD |
| **Tổng tiền thua (Gross Loss)** | -336.77 USD | -395.99 USD |
| **Phí qua đêm (Swap) / Hoa hồng (Comm)** | -5.75 USD / 0.00 USD | -5.75 USD / 0.00 USD |
| **Hệ số lợi nhuận (Profit Factor)** | **0.55** | **0.48** |
| **Lãi TB / Lỗ TB (Avg Win / Avg Loss)** | +11.65 USD / -17.72 USD | +10.62 USD / -16.50 USD |
| **Tỷ lệ Lời/Lỗ (Payoff Ratio)** | **0.66** | **0.64** |
| **Kỳ vọng toán học (Expectancy)** | -4.29 USD / lệnh | -4.88 USD / lệnh |
| **Max Drawdown theo chuỗi lệnh đóng** | -219.92 USD | -219.92 USD |
| **Lệnh tốt nhất / Lệnh tệ nhất** | +36.90 USD (`EURUSDm`) / -46.25 USD (`XAGUSDm`) | +36.90 USD / -46.25 USD |
| **Thời gian giữ lệnh trung bình** | 14.3 giờ | 13.0 giờ |
| **Trạng thái bảo vệ vốn hiện tại** | **CIRCUIT BREAKER ACTIVATED** (`DAILY_FREEZE`, Daily DD = 2.07%) | Đang khóa mở lệnh mới trong ngày |

> **Kết luận nhanh:** Bot vận hành ổn định tuyệt đối về hạ tầng (uptime gần 4 ngày liên tục, 11,501 chu kỳ quét, fill rate 100%, 0 crash). Tuy nhiên hiệu suất tài chính trong tuần đang âm **-150.31 USD** chủ yếu do **một lỗi logic còn sót trong `live_trade.py` khiến `WuWei Reversal Exit` vẫn cưỡng chế đóng lệnh lỗ 12 lần (Win Rate 0%, gây lỗ -161.91 USD)** — lớn hơn cả tổng mức lỗ của tuần. Nếu loại bỏ lỗi đóng ngược chiều này, nhóm lệnh thoát bằng `SL / Trailing Stop` đang đạt **Win Rate 72.7% (+16.99 USD)**.

---

## 2. DIỄN BIẾN VỐN & QUÉT HỆ THỐNG THEO NGÀY (TỪ `live_trade.log` & MT5)

| Ngày | Số lệnh đóng | Thắng / Thua | Gross Win (USD) | Gross Loss (USD) | Net PnL (USD) | Swap (USD) | Balance (Đầu -> Cuối) | Equity (Min / Max) | Số chu kỳ quét |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **2026-11-28 (T7)** | 1 | 1 / 0 | +1.02 | 0.00 | **+1.02** | 0.00 | 9,092.47 -> 9,093.49 | 9,115.05 / 9,140.63 | 2,873 |
| **2026-11-29 (CN)** | 6 | 1 / 5 | +3.60 | -59.22 | **-55.62** | 0.00 | 9,093.49 -> 9,037.87 | 9,069.86 / 9,136.87 | 2,873 |
| **2026-11-30 (T2)** | 17 | 10 / 7 | +122.86 | -104.49 | **+18.37** | -2.74 | 9,037.87 -> 9,056.27 | 9,054.46 / **9,209.91** | 2,871 |
| **2026-12-01 (T3)** | 18 | 6 / 12 | +63.60 | -232.28 | **-168.68** | -3.01 | 9,056.27 -> 8,887.59 | 8,892.42 / 9,111.30 | 2,773 |

### Điểm nhấn diễn biến trong tuần:
1. **Phiên Thứ 2 (30/11):** Khởi đầu tích cực, Equity từng vọt lên đỉnh **9,209.91 USD** (+172 USD so với đầu ngày), chốt ngày dương **+18.37 USD** (10W / 7L).
2. **Phiên Thứ 3 (01/12):** Thị trường FX và Kim loại đảo chiều whipsaw mạnh trong phiên Á – Âu (08:40 – 15:23), kích hoạt hàng loạt lệnh `WuWei Reversal Exit` cắt lỗ liên tiếp (8 lệnh thua liên hoàn riêng trong ngày 01/12), cộng thêm 2 lệnh SL nặng trên `XAGUSDm` (-46.25 USD) và `GBPJPYm` (-32.58 USD). Equity giảm từ đỉnh đầu ngày 9,106.17 USD xuống đáy 8,892.42 USD (-213.75 USD, Daily DD > 2.0%), kích hoạt **Circuit Breaker (`DAILY_FREEZE`)** khóa mở lệnh mới vào buổi tối.

---

## 3. PHÂN TÍCH THEO CƠ CHẾ THOÁT LỆNH (EXIT MECHANISM AUDIT)

### A. Tuần này (30/11 – 01/12/2026)

| Cơ chế thoát lệnh | Số lệnh | Thắng | Thua | Win Rate | Net PnL (USD) | Avg Win (USD) | Avg Loss (USD) | Đánh giá |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **SL / Trailing Stop** | 22 | 16 | 6 | **72.7%** | **+16.99** | +11.65 | -28.25 | Win Rate cao, nhưng Trailing chốt sớm khiến Avg Win nhỏ |
| **Reversal Exit (`WuWei Reversal Exit`)** | 12 | 0 | 12 | **0.0%** | **-161.91** | 0.00 | -13.49 | **LỖI NGHIÊM TRỌNG:** 100% lệnh bị đóng bởi cơ chế này đều lỗ |
| **Time / Stagnation Stop** | 1 | 0 | 1 | 0.0% | -5.39 | 0.00 | -5.39 | Cắt lệnh trì trệ `NZDUSDm` sau 51.1h (đúng thiết kế) |

### B. Toàn bộ chu kỳ sau nâng cấp (27/11 23:00 – 01/12/2026)

| Cơ chế thoát lệnh | Số lệnh | Thắng | Thua | Win Rate | Net PnL (USD) | Avg Win (USD) | Avg Loss (USD) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **SL / Trailing Stop** | 27 | 18 | 9 | 66.7% | -25.64 | +10.62 | -24.08 |
| **Reversal Exit (`WuWei Reversal Exit`)** | 14 | 0 | 14 | **0.0%** | **-173.88** | 0.00 | -12.42 |
| **Time / Stagnation Stop** | 1 | 0 | 1 | 0.0% | -5.39 | 0.00 | -5.39 |

---

## 4. HIỆU SUẤT CHI TIẾT THEO TỪNG CẶP TÀI SẢN (TUẦN NÀY: 30/11 – 01/12)

| Sản phẩm | Số lệnh | Thắng | Win Rate | Gross Win (USD) | Gross Loss (USD) | Net PnL (USD) | Giữ lệnh TB | Ghi chú |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **EURUSDm** | 3 | 2 | 66.7% | +66.18 | -6.36 | **+59.82** | 23.9h | Cặp hiệu quả nhất tuần (+29.28 & +36.90) |
| **BTCUSDm** | 3 | 3 | 100.0% | +9.32 | 0.00 | **+9.32** | 7.0h | 100% thắng trong tuần (cuối tuần T7–CN lỗ -49.19) |
| **AUDUSDm** | 1 | 1 | 100.0% | +7.30 | 0.00 | **+7.30** | 9.6h | Trailing Stop chốt dương tốt |
| **AUDJPYm** | 3 | 2 | 66.7% | +14.34 | -9.21 | **+5.13** | 7.5h | Lệnh lỗ duy nhất do Reversal Exit |
| **US500m** | 1 | 1 | 100.0% | +4.31 | 0.00 | **+4.31** | 63.4h | Đang có thêm 1 lệnh BUY mở (+9.31 float) |
| **USDJPYm** | 1 | 1 | 100.0% | +4.22 | 0.00 | **+4.22** | 7.4h | Trailing Stop bảo vệ vốn tốt |
| **US30m** | 1 | 0 | 0.0% | 0.00 | -2.87 | **-2.87** | 10.9h | Bị Reversal Exit cắt lỗ nhẹ |
| **GBPUSDm** | 3 | 1 | 33.3% | +11.02 | -16.20 | **-5.18** | 4.6h | 2 lệnh thua đều do Reversal Exit |
| **NZDUSDm** | 4 | 2 | 50.0% | +33.97 | -41.39 | **-7.42** | 17.6h | Dính Reversal Exit -36.00 USD ngày 01/12 |
| **UKOILm** | 1 | 0 | 0.0% | 0.00 | -10.47 | **-10.47** | 12.7h | Bị Reversal Exit; hiện có 1 lệnh BUY (+21.11 float) |
| **ETHUSDm** | 2 | 1 | 50.0% | +0.57 | -17.13 | **-16.56** | 9.1h | Bị Reversal Exit -17.13 USD lúc 22:16 ngày 01/12 |
| **EURGBPm** | 4 | 1 | 25.0% | +31.39 | -58.81 | **-27.42** | 20.7h | Lệnh cũ từ 27/11 chốt +31.39, 3 lệnh mới thua |
| **USOILm** | 3 | 0 | 0.0% | 0.00 | -47.67 | **-47.67** | 23.5h | 0/3 lệnh thắng (ngược sóng tăng dầu) |
| **GBPJPYm** | 3 | 1 | 33.3% | +3.84 | -57.56 | **-53.72** | 5.6h | Dính 1 Reversal (-24.98) & 1 SL (-32.58) |
| **XAGUSDm** | 2 | 0 | 0.0% | 0.00 | -69.10 | **-69.10** | 4.2h | Cặp lỗ nặng nhất tuần (-22.85 & -46.25) |

*Lưu ý: 4 cặp độc hại đã loại bỏ (`EURJPY`, `USDCAD`, `USDCHF`, `DE30`) không phát sinh bất kỳ lệnh nào (0 lệnh) — xác nhận bộ lọc Universe hoạt động chính xác. `XAUUSDm` không khớp lệnh nào trong tuần do thị trường Vàng đi ngang (`RANGING`), chỉ xuất hiện 7 shadow signals.*

---

## 5. VỊ THẾ ĐANG MỞ HIỆN TẠI (TÍNH ĐẾN 2026-12-01 23:10)

| Ticket | Sản phẩm | Chiều | Khối lượng | Giá mở | Giá hiện tại | Stop Loss | Thời gian mở | Floating PnL | Trạng thái |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `#4271081772` | **US500m** | BUY | 0.52 L | 7394.77 | 7412.67 | 7353.32 | 2026-12-01 20:00:26 | **+9.31 USD** | Đang giữ xu hướng tăng |
| `#4271081775` | **UKOILm** | BUY | 0.01 L | 91.963 | 94.074 | **93.284** | 2026-12-01 20:00:26 | **+21.11 USD** | **Đã dời Trailing SL dương** (khóa lãi tối thiểu ~+13.2 USD) |

**Tổng Floating PnL:** **+30.42 USD**

---

## 6. PHÂN TÍCH LOG VẬN HÀNH & HỆ THỐNG LỌC TÍN HIỆU

### A. `live_trade.log` & Sức khỏe tiến trình (`bot_status.py`)
- **Tiến trình sống:** `live_trade.py` (PID `2184`, RAM `17.3 MB`) chạy liên tục **3 ngày 23 giờ 53 phút** từ `2026-11-27 23:16:09`.
- **Chu kỳ quét:** **11,501 chu kỳ** `Scan Cycle OK` liên tiếp kể từ `27/11 23:00` với **0 dòng lỗi/exception**.
- **MT5 Terminal:** PID `96xx` đang kết nối thông suốt tới `Exness-MT5Trial14`, Heartbeat `FRESH` (cập nhật cách đây < 5s).

### B. `execution_audit.log` (Chất lượng khớp lệnh)
- **Tỷ lệ khớp lệnh (Fill Rate):** **43/43 lệnh gửi đi đều khớp 100%** (`ORDER_SUBMITTED = 43`, `ORDER_FILLED = 43`, `Retcode = 10009`).
- **Bảo vệ giãn Spread (`EXECUTION_DEFERRED`):** Ghi nhận **107 lần hoãn vào lệnh** trên `GBPUSD` vào sáng sớm Thứ 2 (`2026-11-30 05:06–05:59`) khi spread mở tuần vọt lên **258 – 296 pts** (vượt ngưỡng trần `22.5 pts`). Bộ lọc chống trượt giá hoạt động rất chính xác.

### C. `logs/shadow_signals.jsonl` (3,936 tín hiệu bị chặn trong tuần 30/11 – 01/12)

| Bộ lọc chặn (`blocked_by`) | Số lần chặn | Tỷ lệ | Chi tiết phổ biến nhất |
| :--- | :---: | :---: | :--- |
| **`SECTOR_CAP`** | 3,425 | **87.0%** | `FX_MAJOR` đạt trần 2 vị thế (2,968 lần), `FX_CROSS` đạt trần 2 vị thế (381 lần), `FX_MAJOR` có 3 vị thế (76 lần) |
| **`CORRELATION_FILTER`** | 404 | **10.3%** | `UKOIL` vs `USOIL` (corr +0.98..+0.99), `EURUSD` vs `GBPUSD` (+0.78..+0.81), `AUDJPY` vs `GBPJPY` (+0.78..+0.82) |
| **`LOW_ER`** | 55 | 1.4% | Efficiency Ratio thấp dưới ngưỡng lọc nhiễu |
| **`REGIME_RANGING`** | 40 | 1.0% | Thị trường đi ngang thiếu xung lượng |
| **`HIGH_CHOP`** | 11 | 0.3% | Choppiness Index cao |
| **`REGIME_NO_TREND`** | 1 | 0.03% | Trạng thái Vô Vi khóa hoàn toàn |

---

## 7. NHẬT KÝ TOÀN BỘ 35 LỆNH ĐÃ ĐÓNG TRONG TUẦN (30/11 – 01/12/2026)

| # | Thời gian đóng | Cặp tiền | Chiều | Lot | Giá vào | Giá ra | Swap | Net PnL (USD) | Giữ (h) | Cơ chế thoát |
| :-: | :--- | :---: | :---: | :-: | :---: | :---: | :---: | :---: | :-: | :--- |
| 1 | 2026-11-30 03:20 | BTCUSDm | BUY | 0.01 | 59616.43 | 60192.80 | 0.00 | **+5.77** | 6.3 | SL / Trailing Stop |
| 2 | 2026-11-30 04:01 | ETHUSDm | BUY | 0.60 | 1652.34 | 1653.28 | 0.00 | **+0.57** | 7.0 | SL / Trailing Stop |
| 3 | 2026-11-30 05:05 | NZDUSDm | SELL | 0.07 | 0.54620 | 0.54697 | 0.00 | -5.39 | 51.1 | Time / Stagnation |
| 4 | 2026-11-30 05:06 | EURGBPm | SELL | 0.22 | 0.83637 | 0.83528 | 0.00 | **+31.39** | 63.1 | SL / Trailing Stop |
| 5 | 2026-11-30 09:06 | NZDUSDm | SELL | 0.09 | 0.54607 | 0.54578 | 0.00 | **+2.61** | 2.1 | SL / Trailing Stop |
| 6 | 2026-11-30 09:27 | EURUSDm | SELL | 0.16 | 1.09363 | 1.09180 | 0.00 | **+29.28** | 56.5 | SL / Trailing Stop |
| 7 | 2026-11-30 10:00 | GBPJPYm | SELL | 0.12 | 208.741 | 208.690 | 0.00 | **+3.84** | 2.0 | SL / Trailing Stop |
| 8 | 2026-11-30 10:38 | USOILm | SELL | 0.01 | 82.408 | 83.577 | -2.10 | -13.79 | 58.6 | SL / Trailing Stop |
| 9 | 2026-11-30 11:58 | GBPUSDm | SELL | 0.29 | 1.30947 | 1.30909 | 0.00 | **+11.02** | 5.0 | SL / Trailing Stop |
| 10 | 2026-11-30 16:24 | US500m | BUY | 0.14 | 7299.07 | 7334.41 | -0.64 | **+4.31** | 63.4 | SL / Trailing Stop |
| 11 | 2026-11-30 17:00 | XAGUSDm | BUY | 0.01 | 44.226 | 43.769 | 0.00 | -22.85 | 2.4 | Reversal Exit |
| 12 | 2026-11-30 19:00 | US30m | BUY | 0.05 | 50937.70 | 50880.40 | 0.00 | -2.87 | 10.9 | Reversal Exit |
| 13 | 2026-11-30 19:02 | EURGBPm | SELL | 0.16 | 0.83424 | 0.83521 | 0.00 | -20.27 | 2.0 | SL / Trailing Stop |
| 14 | 2026-11-30 21:21 | USOILm | SELL | 0.01 | 83.326 | 84.157 | 0.00 | -8.31 | 5.2 | Reversal Exit |
| 15 | 2026-11-30 22:20 | NZDUSDm | SELL | 0.16 | 0.54437 | 0.54241 | 0.00 | **+31.36** | 6.3 | SL / Trailing Stop |
| 16 | 2026-11-30 22:47 | AUDJPYm | SELL | 0.09 | 105.524 | 105.476 | 0.00 | **+2.71** | 2.8 | SL / Trailing Stop |
| 17 | 2026-11-30 23:07 | EURGBPm | BUY | 0.20 | 0.83573 | 0.83454 | 0.00 | -31.01 | 2.1 | SL / Trailing Stop |
| 18 | 2026-12-01 01:19 | EURUSDm | SELL | 0.10 | 1.09190 | 1.08821 | 0.00 | **+36.90** | 13.9 | SL / Trailing Stop |
| 19 | 2026-12-01 01:50 | UKOILm | BUY | 0.01 | 91.474 | 90.427 | 0.00 | -10.47 | 12.7 | Reversal Exit |
| 20 | 2026-12-01 04:06 | BTCUSDm | SELL | 0.01 | 58860.10 | 58649.79 | 0.00 | **+2.10** | 5.1 | SL / Trailing Stop |
| 21 | 2026-12-01 08:41 | GBPUSDm | SELL | 0.11 | 1.30346 | 1.30471 | -0.15 | -13.90 | 7.1 | Reversal Exit |
| 22 | 2026-12-01 08:47 | GBPJPYm | SELL | 0.14 | 207.980 | 208.246 | -1.64 | -24.98 | 10.0 | Reversal Exit |
| 23 | 2026-12-01 09:00 | NZDUSDm | SELL | 0.25 | 0.54234 | 0.54378 | 0.00 | -36.00 | 10.7 | Reversal Exit |
| 24 | 2026-12-01 09:18 | AUDJPYm | SELL | 0.05 | 105.482 | 105.774 | -0.07 | -9.21 | 9.3 | Reversal Exit |
| 25 | 2026-12-01 10:38 | USOILm | SELL | 0.02 | 82.164 | 83.385 | -1.15 | -25.57 | 6.6 | SL / Trailing Stop |
| 26 | 2026-12-01 14:30 | EURUSDm | SELL | 0.06 | 1.08870 | 1.08976 | 0.00 | -6.36 | 1.5 | Reversal Exit |
| 27 | 2026-12-01 14:38 | GBPUSDm | SELL | 0.02 | 1.30485 | 1.30600 | 0.00 | -2.30 | 1.6 | Reversal Exit |
| 28 | 2026-12-01 15:23 | EURGBPm | SELL | 0.09 | 0.83444 | 0.83508 | 0.00 | -7.53 | 15.4 | Reversal Exit |
| 29 | 2026-12-01 20:36 | BTCUSDm | BUY | 0.01 | 60482.36 | 60626.59 | 0.00 | **+1.45** | 9.6 | SL / Trailing Stop |
| 30 | 2026-12-01 20:37 | AUDUSDm | BUY | 0.10 | 0.66386 | 0.66459 | 0.00 | **+7.30** | 9.6 | SL / Trailing Stop |
| 31 | 2026-12-01 20:40 | GBPJPYm | BUY | 0.12 | 208.898 | 208.464 | 0.00 | -32.58 | 4.7 | SL / Trailing Stop |
| 32 | 2026-12-01 21:27 | AUDJPYm | BUY | 0.10 | 106.005 | 106.191 | 0.00 | **+11.63** | 10.4 | SL / Trailing Stop |
| 33 | 2026-12-01 22:05 | USDJPYm | BUY | 0.25 | 159.829 | 159.856 | 0.00 | **+4.22** | 7.4 | SL / Trailing Stop |
| 34 | 2026-12-01 22:06 | XAGUSDm | BUY | 0.01 | 44.263 | 43.338 | 0.00 | -46.25 | 5.9 | SL / Trailing Stop |
| 35 | 2026-12-01 22:16 | ETHUSDm | BUY | 0.86 | 1705.24 | 1685.32 | 0.00 | -17.13 | 11.3 | Reversal Exit |

---

## 8. CHẨN ĐOÁN LỖI KỸ THUẬT TỪ LOG & HÀNH ĐỘNG KHẮC PHỤC ĐỀ XUẤT

### 1. Lỗi Chí Mạng (P0): `live_trade.py` vẫn kích hoạt `WuWei Reversal Exit` bất chấp `enable_reversal_exit: false`
- **Nguyên nhân gốc (`live_trade.py:395-401`):** Cờ `enable_reversal_exit: false` chỉ tắt tín hiệu `CLOSE_BUY`/`CLOSE_SELL` trong `SignalEngine`, nhưng `live_trade.py` lại kiểm tra cả `SignalAction.SELL` (khi đang LONG) và `SignalAction.BUY` (khi đang SHORT) để đóng vị thế lập tức với comment `"WuWei Reversal Exit"`.
- **Thiệt hại thực tế:** Gây lỗ **-161.91 USD** trong tuần (12/12 lệnh thua, WR = 0.0%) và **-173.88 USD** từ sau nâng cấp (14/14 lệnh thua).
- **Khắc phục:** Bọc toàn bộ block `live_trade.py:396-402` bằng điều kiện `if getattr(settings.signal, "enable_reversal_exit", False):` (hoặc chỉ cho phép đảo chiều khi vị thế đang hòa vốn/có lãi thay vì cắt lỗ sớm giữa sóng).

### 2. Lỗi Múi Giờ (P1): `check_entry_freeze` bị hở sau 00:00 sáng Thứ Bảy giờ VN (tức 17:00 Thứ Sáu UTC)
- **Nguyên nhân gốc (`engines/signal_engine.py:30-32`):** Hàm kiểm tra `timestamp.weekday() == 4 and timestamp.hour >= 18` trên giờ local (UTC+7). Khi đồng hồ qua `00:00` Thứ Bảy VN (`weekday == 5`), thị trường FX/Index vẫn mở thêm ~4 giờ nữa nên bot đã mở nhầm 5 lệnh ngay sát giờ đóng cửa cuối tuần (`2026-11-28 00:00..02:00`), đồng thời cưa chân bàn Crypto suốt cuối tuần (-54.60 USD).
- **Khắc phục:** Chuyển đổi `timestamp` sang **UTC** trước khi kiểm tra `weekday() == 4 and hour >= 18` và bổ sung khóa cuối tuần (`weekday in (5, 6)`) nếu muốn tránh nhiễu thanh khoản Crypto Thứ 7 – Chủ Nhật.

### 3. Lỗi Hiển Thị Telemetry (P2): Hardcode text `-$96` và `$120` trong `live_trade.py:450-453`
- **Hiện trạng:** `telemetry_state.json` hiển thị `LOCKED: DAILY_FREEZE (-$96) ACTIVE` trong khi cấu hình thực tế là `daily_max_loss_usd = 180.0` và `daily_profit_target_usd = 300.0`.
- **Khắc phục:** Đọc động `settings.risk.daily_profit_target_usd` và `settings.risk.daily_max_loss_usd` vào chuỗi log.

### 4. Tối ưu Trailing Stop & Thanh lọc `XAGUSDm` (P1)
- **Trailing Stop:** Nhóm `SL / Trailing Stop` có Win Rate rất cao (**72.7%**) nhưng `Avg Win` chỉ là **+11.65 USD** (bị quét sớm khi giá vừa nhích nhẹ +$1 đến +$7). Nên nới `activation_atr_mult` từ `1.5` lên `2.0` và giữ đệm `trailing_dist_atr_mult = 1.8` để các lệnh thắng đủ không gian chạy lên +$40 – +$100 USD.
- **Loại bỏ `XAGUSDm`:** Bạc tiếp tục lỗ nặng nhất tuần (-69.10 USD, 0/2 win) do biên độ giật mạnh và min lot 0.01 đã tương đương rủi ro ~46 USD/lệnh. Nên đưa `XAGUSD` vào `excluded_symbols` để dành 100% rủi ro nhóm Kim loại cho `XAUUSD`.
