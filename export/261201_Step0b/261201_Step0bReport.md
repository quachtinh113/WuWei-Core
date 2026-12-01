# WUWEI CORE — BÁO CÁO BƯỚC 0b: HIỆU CHUẨN MÚI GIỜ, COUNTERFACTUAL R-MULTIPLE & TRAILING SENSITIVITY (261201)

- **Ngày xuất:** `2026-12-01`
- **Trạng thái dữ liệu M1 tại `analysis/data/`:** **0/17 mã (chờ chạy `python analysis/export_m1.py`)**
- **Quy tắc:** Không sửa code bot, không dừng/khởi động bot, không đặt lệnh. Thông tin nhạy cảm đã che (`[REDACTED]`).

> **CHỜ DỮ LIỆU M1:** File `analysis/export_m1.py` đã được viết (CHỈ dùng `mt5.initialize()`, `mt5.copy_rates_range()`, `mt5.shutdown()`) và **chưa tự chạy** theo đúng yêu cầu. Sau khi bạn chạy `python analysis/export_m1.py` rồi chạy `python analysis/step0b_runner.py`, toàn bộ Mục 2, 3a, 3b (theo kênh) và 3c sẽ tự động hoàn thiện. Dưới đây đã hoàn tất trước **Mục 3b (Bảng R-multiple đầy đủ cho 42 lệnh thực tế & tổng hợp theo lý do đóng)**. 

## 1. HIỆU CHUẨN MÚI GIỜ (MT5 SERVER TIME VS LOG UTC+7)

- *Chưa có dữ liệu M1 trong `analysis/data/`. Script `analysis/step0b_runner.py` sẽ tự động đối chiếu 3 lệnh mẫu (`#4254798084` BTCUSD, `#4253591565` EURUSD, `#4257986767` GBPUSD) ngay khi có file CSV M1.*

## 2. ĐỐI CHIẾU LIVE-PARITY BACKTEST (27/11 – 01/12)

- *Chờ dữ liệu M1 17 mã trong `analysis/data/` để chạy đối chiếu parity.*

## 3a. REPLAY M1 CHO 14 LỆNH "WuWei Reversal Exit" (TRAILING 1.5/1.5 ATR)

- *Chờ dữ liệu M1 trong `analysis/data/` để chạy replay 14 lệnh `WuWei Reversal Exit`.*

## 3b. BẢNG R-MULTIPLE (`PnL / Rủi ro ban đầu`) — THEO LÝ DO ĐÓNG, KÊNH & TỪNG LỆNH

### Tổng hợp R-multiple theo Lý do đóng (42 lệnh thực tế 27/11 – 01/12)

| Lý do đóng | Số lệnh | Thắng / Thua | Win Rate | Tổng PnL (USD) | Tổng R | R trung bình | R tốt nhất / tệ nhất |
| :--- | :-: | :-: | :-: | :---: | :---: | :---: | :---: |
| **Hard S/L (Loss)** | 9 | 0 / 9 | 0.0% | -216.72 | **-9.16R** | -1.018R | -0.93R / -1.18R |
| **Trailing S/L (Win)** | 18 | 18 / 0 | 100.0% | +191.08 | **+7.97R** | +0.443R | +1.96R / +0.03R |
| **WuWei Reversal Exit** | 14 | 0 / 14 | 0.0% | -173.88 | **-7.63R** | -0.545R | -0.18R / -0.93R |
| **WuWei TIME_STOP** | 1 | 0 / 1 | 0.0% | -5.39 | **-0.43R** | -0.428R | -0.43R / -0.43R |
| **TỔNG CỘNG** | **42** | **18 / 24** | **42.9%** | **-204.91** | **-9.26R** | **-0.220R** | **+1.96R / -1.18R** |

### Tổng hợp R-multiple theo Kênh tín hiệu

- *Cần dữ liệu M1 trong `analysis/data/` để tái dựng chính xác `signal_channel` cho từng lệnh đã khớp (vì `execution_audit.log` và comment MT5 không ghi tên kênh).*

### Chi tiết R-multiple từng lệnh (42 lệnh đóng thực tế)

| # | Ticket | Mã | Chiều | Lot | Mở lệnh | Đóng lệnh | Risk ban đầu (USD) | Net PnL (USD) | **R-multiple** | Lý do đóng | Kênh |
| :-: | :--- | :---: | :---: | :-: | :---: | :---: | :---: | :---: | :---: | :--- | :---: |
| 1 | `4253681982` | BTCUSD | SELL | 0.01 | `2026-11-28 01:18:27` | `2026-11-28 14:48:27` | 13.60 | +1.02 | **+0.07R** | Trailing S/L (Win) | `PENDING_M1` |
| 2 | `4254798084` | BTCUSD | SELL | 0.03 | `2026-11-28 19:00:02` | `2026-11-29 12:44:41` | 25.54 | -9.90 | **-0.39R** | WuWei Reversal Exit | `PENDING_M1` |
| 3 | `4255548415` | ETHUSD | SELL | 0.42 | `2026-11-29 07:00:19` | `2026-11-29 12:45:42` | 9.41 | -2.07 | **-0.22R** | WuWei Reversal Exit | `PENDING_M1` |
| 4 | `4255829178` | ETHUSD | BUY | 0.33 | `2026-11-29 13:00:13` | `2026-11-29 15:22:28` | 6.94 | -6.94 | **-1.00R** | Hard S/L (Loss) | `PENDING_M1` |
| 5 | `4255829164` | BTCUSD | BUY | 0.02 | `2026-11-29 13:00:12` | `2026-11-29 15:22:28` | 11.86 | -11.86 | **-1.00R** | Hard S/L (Loss) | `PENDING_M1` |
| 6 | `4256089440` | ETHUSD | SELL | 1.32 | `2026-11-29 16:00:11` | `2026-11-29 18:00:50` | 31.89 | +3.60 | **+0.11R** | Trailing S/L (Win) | `PENDING_M1` |
| 7 | `4256089435` | BTCUSD | SELL | 0.04 | `2026-11-29 16:00:11` | `2026-11-29 20:22:33` | 27.71 | -28.45 | **-1.03R** | Hard S/L (Loss) | `PENDING_M1` |
| 8 | `4256762248` | BTCUSD | BUY | 0.01 | `2026-11-29 21:00:26` | `2026-11-30 03:20:19` | 9.51 | +5.77 | **+0.61R** | Trailing S/L (Win) | `PENDING_M1` |
| 9 | `4256762249` | ETHUSD | BUY | 0.60 | `2026-11-29 21:00:27` | `2026-11-30 04:01:00` | 19.66 | +0.57 | **+0.03R** | Trailing S/L (Win) | `PENDING_M1` |
| 10 | `4253789760` | NZDUSD | SELL | 0.07 | `2026-11-28 02:00:03` | `2026-11-30 05:05:51` | 12.60 | -5.39 | **-0.43R** | WuWei TIME_STOP | `PENDING_M1` |
| 11 | `4248774689` | EURGBP | SELL | 0.22 | `2026-11-27 14:00:16` | `2026-11-30 05:06:44` | 34.85 | +31.39 | **+0.90R** | Trailing S/L (Win) | `PENDING_M1` |
| 12 | `4257986768` | NZDUSD | SELL | 0.09 | `2026-11-30 07:00:09` | `2026-11-30 09:06:44` | 14.76 | +2.61 | **+0.18R** | Trailing S/L (Win) | `PENDING_M1` |
| 13 | `4253591565` | EURUSD | SELL | 0.16 | `2026-11-28 01:00:23` | `2026-11-30 09:27:50` | 33.60 | +29.28 | **+0.87R** | Trailing S/L (Win) | `PENDING_M1` |
| 14 | `4258362349` | GBPJPY | SELL | 0.12 | `2026-11-30 08:00:19` | `2026-11-30 10:00:42` | 31.32 | +3.84 | **+0.12R** | Trailing S/L (Win) | `PENDING_M1` |
| 15 | `4253297589` | USOIL | SELL | 0.01 | `2026-11-28 00:00:14` | `2026-11-30 10:38:05` | 11.69 | -13.79 | **-1.18R** | Hard S/L (Loss) | `PENDING_M1` |
| 16 | `4257986767` | GBPUSD | SELL | 0.29 | `2026-11-30 07:00:09` | `2026-11-30 11:58:40` | 72.21 | +11.02 | **+0.15R** | Trailing S/L (Win) | `PENDING_M1` |
| 17 | `4253607821` | US500 | BUY | 0.14 | `2026-11-28 01:02:24` | `2026-11-30 16:24:07` | 8.67 | +4.31 | **+0.50R** | Trailing S/L (Win) | `PENDING_M1` |
| 18 | `4260942614` | XAGUSD | BUY | 0.01 | `2026-11-30 14:33:54` | `2026-11-30 17:00:20` | 53.13 | -22.85 | **-0.43R** | WuWei Reversal Exit | `PENDING_M1` |
| 19 | `4258420014` | US30 | BUY | 0.05 | `2026-11-30 08:03:49` | `2026-11-30 19:00:09` | 16.05 | -2.87 | **-0.18R** | WuWei Reversal Exit | `PENDING_M1` |
| 20 | `4261693182` | EURGBP | SELL | 0.16 | `2026-11-30 17:00:20` | `2026-11-30 19:02:44` | 20.49 | -20.27 | **-0.99R** | Hard S/L (Loss) | `PENDING_M1` |
| 21 | `4261469027` | USOIL | SELL | 0.01 | `2026-11-30 16:08:40` | `2026-11-30 21:21:05` | 10.67 | -8.31 | **-0.78R** | WuWei Reversal Exit | `PENDING_M1` |
| 22 | `4261425699` | NZDUSD | SELL | 0.16 | `2026-11-30 16:00:10` | `2026-11-30 22:20:08` | 28.32 | +31.36 | **+1.11R** | Trailing S/L (Win) | `PENDING_M1` |
| 23 | `4262688525` | AUDJPY | SELL | 0.09 | `2026-11-30 20:00:20` | `2026-11-30 22:47:20` | 22.73 | +2.71 | **+0.12R** | Trailing S/L (Win) | `PENDING_M1` |
| 24 | `4263204193` | EURGBP | BUY | 0.20 | `2026-11-30 21:00:01` | `2026-11-30 23:07:45` | 31.42 | -31.01 | **-0.99R** | Hard S/L (Loss) | `PENDING_M1` |
| 25 | `4259804008` | EURUSD | SELL | 0.10 | `2026-11-30 11:27:56` | `2026-12-01 01:19:38` | 18.80 | +36.90 | **+1.96R** | Trailing S/L (Win) | `PENDING_M1` |
| 26 | `4260498301` | UKOIL | BUY | 0.01 | `2026-11-30 13:10:41` | `2026-12-01 01:50:25` | 11.26 | -10.47 | **-0.93R** | WuWei Reversal Exit | `PENDING_M1` |
| 27 | `4264561108` | BTCUSD | SELL | 0.01 | `2026-11-30 23:00:24` | `2026-12-01 04:06:07` | 12.84 | +2.10 | **+0.16R** | Trailing S/L (Win) | `PENDING_M1` |
| 28 | `4265401571` | GBPUSD | SELL | 0.11 | `2026-12-01 01:37:22` | `2026-12-01 08:41:01` | 30.91 | -13.90 | **-0.45R** | WuWei Reversal Exit | `PENDING_M1` |
| 29 | `4264446550` | GBPJPY | SELL | 0.14 | `2026-11-30 22:47:21` | `2026-12-01 08:47:02` | 45.04 | -24.98 | **-0.56R** | WuWei Reversal Exit | `PENDING_M1` |
| 30 | `4264205827` | NZDUSD | SELL | 0.25 | `2026-11-30 22:20:16` | `2026-12-01 09:00:34` | 41.00 | -36.00 | **-0.88R** | WuWei Reversal Exit | `PENDING_M1` |
| 31 | `4264965362` | AUDJPY | SELL | 0.05 | `2026-12-01 00:00:05` | `2026-12-01 09:18:37` | 13.96 | -9.21 | **-0.66R** | WuWei Reversal Exit | `PENDING_M1` |
| 32 | `4265861031` | USOIL | SELL | 0.02 | `2026-12-01 04:00:17` | `2026-12-01 10:38:36` | 24.42 | -25.57 | **-1.05R** | Hard S/L (Loss) | `PENDING_M1` |
| 33 | `4268587628` | EURUSD | SELL | 0.06 | `2026-12-01 13:00:09` | `2026-12-01 14:30:55` | 10.44 | -6.36 | **-0.61R** | WuWei Reversal Exit | `PENDING_M1` |
| 34 | `4268587630` | GBPUSD | SELL | 0.02 | `2026-12-01 13:00:09` | `2026-12-01 14:38:27` | 4.16 | -2.30 | **-0.55R** | WuWei Reversal Exit | `PENDING_M1` |
| 35 | `4264965358` | EURGBP | SELL | 0.09 | `2026-12-01 00:00:05` | `2026-12-01 15:23:35` | 13.90 | -7.53 | **-0.54R** | WuWei Reversal Exit | `PENDING_M1` |
| 36 | `4267880292` | BTCUSD | BUY | 0.01 | `2026-12-01 11:00:21` | `2026-12-01 20:36:51` | 12.93 | +1.45 | **+0.11R** | Trailing S/L (Win) | `PENDING_M1` |
| 37 | `4267880280` | AUDUSD | BUY | 0.10 | `2026-12-01 11:00:21` | `2026-12-01 20:37:10` | 20.40 | +7.30 | **+0.36R** | Trailing S/L (Win) | `PENDING_M1` |
| 38 | `4269672438` | GBPJPY | BUY | 0.12 | `2026-12-01 16:00:12` | `2026-12-01 20:40:00` | 34.89 | -32.58 | **-0.93R** | Hard S/L (Loss) | `PENDING_M1` |
| 39 | `4267880290` | AUDJPY | BUY | 0.10 | `2026-12-01 11:00:21` | `2026-12-01 21:27:03` | 23.63 | +11.63 | **+0.49R** | Trailing S/L (Win) | `PENDING_M1` |
| 40 | `4269232484` | USDJPY | BUY | 0.25 | `2026-12-01 14:38:55` | `2026-12-01 22:05:17` | 39.80 | +4.22 | **+0.11R** | Trailing S/L (Win) | `PENDING_M1` |
| 41 | `4269761434` | XAGUSD | BUY | 0.01 | `2026-12-01 16:14:14` | `2026-12-01 22:06:47` | 46.23 | -46.25 | **-1.00R** | Hard S/L (Loss) | `PENDING_M1` |
| 42 | `4267880307` | ETHUSD | BUY | 0.86 | `2026-12-01 11:00:21` | `2026-12-01 22:16:56` | 37.14 | -17.13 | **-0.46R** | WuWei Reversal Exit | `PENDING_M1` |

## 3c. THAM KHẢO: MÔ PHỎNG TRAILING `2.0/2.5 ATR` VÀ `2.5/3.0 ATR` (KHÔNG KẾT LUẬN DO CỠ MẪU NHỎ)

- *Chờ dữ liệu M1 trong `analysis/data/` để chạy mô phỏng tham khảo Trailing `1.5/1.5`, `2.0/2.5` và `2.5/3.0 ATR`.*
