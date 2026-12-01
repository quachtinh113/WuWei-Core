# WUWEI CORE — BÁO CÁO BƯỚC 0b (v3): KIỂM CHỨNG PARITY, HIỆU CHUẨN MÚI GIỜ, REPLAY 14 LỆNH & CỔNG 0

- **Ngày xuất:** `2026-12-02 00:56` (UTC+7)
- **Quy tắc:** Chỉ đọc & phân tích offline (`analysis/step0b_runner.py`). Không sửa code bot, không dừng/khởi động bot, không đặt lệnh.
- **Tài khoản / Server / Token:** `[REDACTED]`
- **Trạng thái dữ liệu M1 tại `analysis/data/`:** **17/17 mã sẵn sàng**

## 0. LỊCH SỬ THAY ĐỔI `risk_per_trade_pct` TRONG TUẦN 27/11–01/12 (TỪ `git log` & CONFIG)

| Mốc thời gian | Nguồn | `risk_per_trade_pct` | `pullback_risk_pct` | `max_usd_risk` (FX / Crypto) | Ghi chú |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `2026-10-24` → `2026-11-13` | Git commit `bcfa0c4`..`548b970` | `0.0100` (1.00%) | *(chưa có)* | `50.0` / *(chung)* | Bản gốc trên git HEAD trước Tuần 48 |
| Trước `2026-11-27 22:46` | Working tree trước nâng cấp | `0.0035` (0.35%) | `0.0020` (0.20%) | `50.0` / `25.0` | Áp dụng khi mở `#4248774689` (`EURGBP`, `27/11 14:00`) |
| **`2026-11-27 22:46–22:51`** | Chỉnh sửa `default_config.yaml` & `settings.py` (commit `v1.0.0-baseline`) | **`0.0075` (0.75%)** | **`0.0035` (0.35%)** | **`85.0` / `45.0`** | Bot PID `2184` khởi động lúc `27/11 23:16:09` với cấu hình này |
| `2026-11-27 23:16` → `2026-12-01 23:59` | Không có chỉnh sửa nào thêm (`LastWriteTime = 27/11 22:51:23`) | **Cố định `0.0075`** | **Cố định `0.0035`** | **Cố định `85.0` / `45.0`** | **KHÔNG đổi trong suốt 41/42 lệnh tuần 27/11 23:16–01/12** |

## 1. RỦI RO BAN ĐẦU THEO GIÁ KHỚP THẬT + S/L THẬT TRÊN SERVER & ĐỐI CHIẾU STEP 0

- **Phương pháp chuẩn hóa tuyệt đối (v2):**
  1. **Giá vào (`entry_price`):** Lấy trực tiếp `result.price` từ dòng `[ORDER_FILLED]` trong `execution_audit.log` (loại bỏ chênh lệch giữa giá gửi `[ORDER_SUBMITTED]` và giá khớp thật).
  2. **S/L thật trên server (`server_sl`):** Lấy từ `[ORDER_FILLED]` và làm tròn đúng `digits` sàn Exness (`mt5_connector.py:351`: 5 chữ số cho FX thường, 3 cho `*JPY`/`XAG`/`USOIL`/`UKOIL`, 2 cho Crypto/`US500`, 1 cho `US30`).
  3. **Tỷ giá quy đổi `quote_fx` thật trên server:** `1.0` cho mọi mã định giá USD; với các mã phi-USD (`*JPY`, `EURGBP`) trích trực tiếp tỷ giá quyết toán thực tế của sàn (`profit / ((exit - entry) * vol * contract_size)`) thay vì `tick_value` tĩnh bị lỗi thời trong `default_config.yaml` (`0.67` cho JPY tương ứng USDJPY `149.25` thay vì thực tế `~159.8`, và `1.32` cho EURGBP thay vì thực tế `~1.303–1.309`).

**Kết quả đánh dấu lại trần rủi ro (44 lệnh: 42 đóng + 2 đang mở):** Vượt trần Standard (`EXCEEDS_STD_CAP`): **0** lệnh | Ở `min_lot` nhưng vượt trần Pullback (`MIN_LOT_EXCEEDS_PB_CAP`): **2** lệnh (`XAGUSD` `#4260942614`: `53.15 USD`, `XAGUSD` `#4269761434`: `46.25 USD`) | Nằm trong `(PB, STD]` (`ABOVE_PB_OK_FOR_STD`): **8** lệnh | Rủi ro TB (44 lệnh): **`22.65 USD`** (`0.25%` Equity).

### 1.1. Danh sách 13 ticket có rủi ro ban đầu KHÁC Step 0 & Nguồn chênh lệch

| Ticket | Mã | Rủi ro Step 0 (USD) | Rủi ro thật v2 (USD) | Chênh lệch (USD) | Nguyên nhân chênh lệch |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `4248774689` | EURGBP | *(thiếu ở Step 0)* | **20.45** | **-** | Vắng mặt ở bảng Step 0 (mở lúc 27/11 14:00 trước mốc lọc 27/11 23:00; đóng trong tuần 30/11). |
| `4258362349` | GBPJPY | 31.32 | **29.36** | **-1.96** | quote_fx thật trên sàn (0.006275) khác YAML tĩnh (0.006700); làm tròn S/L theo digits sàn (209.13061 -> 209.131) |
| `4260942614` | XAGUSD | 53.13 | **53.15** | **+0.02** | làm tròn S/L theo digits sàn (43.16340 -> 43.163) |
| `4261693182` | EURGBP | 20.49 | **20.27** | **-0.22** | quote_fx thật trên sàn (1.306057) khác YAML tĩnh (1.320000) |
| `4262688525` | AUDJPY | 20.30 | **19.03** | **-1.27** | quote_fx thật trên sàn (0.006273) khác YAML tĩnh (0.006700); làm tròn S/L theo digits sàn (105.86065 -> 105.861) |
| `4263204193` | EURGBP | 31.42 | **31.01** | **-0.41** | quote_fx thật trên sàn (1.302941) khác YAML tĩnh (1.320000) |
| `4264446550` | GBPJPY | 45.04 | **42.12** | **-2.92** | quote_fx thật trên sàn (0.006267) khác YAML tĩnh (0.006700); làm tròn S/L theo digits sàn (208.46020 -> 208.46) |
| `4264965362` | AUDJPY | 13.96 | **13.05** | **-0.91** | quote_fx thật trên sàn (0.006260) khác YAML tĩnh (0.006700); làm tròn S/L theo digits sàn (105.89886 -> 105.899) |
| `4264965358` | EURGBP | 13.90 | **13.77** | **-0.13** | quote_fx thật trên sàn (1.307292) khác YAML tĩnh (1.320000) |
| `4267880290` | AUDJPY | 23.63 | **22.07** | **-1.56** | quote_fx thật trên sàn (0.006253) khác YAML tĩnh (0.006700); làm tròn S/L theo digits sàn (105.65235 -> 105.652) |
| `4269232484` | USDJPY | 39.80 | **37.20** | **-2.60** | quote_fx thật trên sàn (0.006252) khác YAML tĩnh (0.006700); làm tròn S/L theo digits sàn (159.59141 -> 159.591) |
| `4269672438` | GBPJPY | 34.89 | **32.58** | **-2.31** | quote_fx thật trên sàn (0.006256) khác YAML tĩnh (0.006700) |
| `4269761434` | XAGUSD | 46.23 | **46.25** | **+0.02** | làm tròn S/L theo digits sàn (43.33842 -> 43.338) |

*Nhận xét nguồn chênh chính:* Step 0 đã **thổi phồng rủi ro ban đầu thêm `+6.8%` đến `+7.2%`** trên toàn bộ 7 lệnh `*JPY` (`GBPJPY`, `AUDJPY`, `USDJPY`) do dùng `tick_value=0.67` tĩnh trong YAML thay vì tỷ giá thực `~0.00625–0.00627` trên sàn Exness; tương tự thổi phồng `+0.9%` đến `+1.3%` trên 3 lệnh `EURGBP`. Ngoài ra lệnh `#4248774689` (`EURGBP`, mở `27/11 14:00`) bị sót ở bảng Step 0 do mốc lọc `27/11 23:00` nay đã được đưa đầy đủ vào v2.

### 1.2. Bảng rủi ro ban đầu chuẩn hóa theo giá khớp thật & S/L thật (44 lệnh)

| # | Giờ khớp thật | Ticket | Mã | Chiều | Lot (Min) | Giá khớp thật | S/L server | `|E-SL|` | QuoteFX thật | Equity thực | **Risk thật (USD)** | Trần STD/PB | Đánh dấu mới | Net PnL | **R thật** |
| :-: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :---: | :---: |
| 1 | `2026-11-27 14:00:15` | `4248774689` | EURGBP | SELL | 0.22 (0.01) | 0.83637 | 0.83708 | 0.00071 | 1.309 | 9,119.38 | **20.45** | 31.9/18.2 | **ABOVE_PB_OK_FOR_STD** | +31.39 | **+1.53R** |
| 2 | `2026-11-28 00:00:14` | `4253297589` | USOIL | SELL | 0.01 (0.01) | 82.408 | 83.577 | 1.169 | 1 | 9,134.84 | **11.69** | 68.5/32.0 | OK | -13.79 | **-1.18R** |
| 3 | `2026-11-28 01:00:23` | `4253591565` | EURUSD | SELL | 0.16 (0.01) | 1.0936 | 1.0957 | 0.0021 | 1 | 9,131.20 | **33.60** | 68.5/32.0 | **ABOVE_PB_OK_FOR_STD** | +29.28 | **+0.87R** |
| 4 | `2026-11-28 01:02:24` | `4253607821` | US500 | BUY | 0.14 (0.14) | 7299.1 | 7237.1 | 61.94 | 1 | 9,129.16 | **8.67** | 68.5/31.9 | OK | +4.31 | **+0.50R** |
| 5 | `2026-11-28 01:18:27` | `4253681982` | BTCUSD | SELL | 0.01 (0.01) | 59869 | 61229 | 1360 | 1 | 9,126.20 | **13.60** | 45.0/31.9 | OK | +1.02 | **+0.07R** |
| 6 | `2026-11-28 02:00:03` | `4253789760` | NZDUSD | SELL | 0.07 (0.01) | 0.5462 | 0.548 | 0.0018 | 1 | 9,133.44 | **12.60** | 68.5/32.0 | OK | -5.39 | **-0.43R** |
| 7 | `2026-11-28 19:00:02` | `4254798084` | BTCUSD | SELL | 0.03 (0.01) | 59173 | 60024 | 851.2 | 1 | 9,128.10 | **25.54** | 45.0/31.9 | OK | -9.90 | **-0.39R** |
| 8 | `2026-11-29 07:00:19` | `4255548415` | ETHUSD | SELL | 0.42 (0.10) | 1645.1 | 1667.5 | 22.4 | 1 | 9,124.04 | **9.41** | 45.0/31.9 | OK | -2.07 | **-0.22R** |
| 9 | `2026-11-29 13:00:12` | `4255829164` | BTCUSD | BUY | 0.02 (0.01) | 59529 | 58936 | 593 | 1 | 9,116.13 | **11.86** | 45.0/31.9 | OK | -11.86 | **-1.00R** |
| 10 | `2026-11-29 13:00:13` | `4255829178` | ETHUSD | BUY | 0.33 (0.10) | 1651.2 | 1630.2 | 21.02 | 1 | 9,116.13 | **6.94** | 45.0/31.9 | OK | -6.94 | **-1.00R** |
| 11 | `2026-11-29 16:00:11` | `4256089440` | ETHUSD | SELL | 1.32 (0.10) | 1622.9 | 1647.1 | 24.16 | 1 | 9,097.33 | **31.89** | 45.0/31.8 | OK | +3.60 | **+0.11R** |
| 12 | `2026-11-29 16:00:11` | `4256089435` | BTCUSD | SELL | 0.04 (0.01) | 58643 | 59335 | 692.7 | 1 | 9,097.33 | **27.71** | 45.0/31.8 | OK | -28.45 | **-1.03R** |
| 13 | `2026-11-29 21:00:26` | `4256762248` | BTCUSD | BUY | 0.01 (0.01) | 59616 | 58665 | 951.5 | 1 | 9,072.48 | **9.51** | 45.0/31.8 | OK | +5.77 | **+0.61R** |
| 14 | `2026-11-29 21:00:27` | `4256762249` | ETHUSD | BUY | 0.60 (0.10) | 1652.3 | 1619.6 | 32.77 | 1 | 9,072.48 | **19.66** | 45.0/31.8 | OK | +0.57 | **+0.03R** |
| 15 | `2026-11-30 07:00:09` | `4257986768` | NZDUSD | SELL | 0.09 (0.01) | 0.54607 | 0.54768 | 0.00161 | 1 | 9,075.43 | **14.49** | 68.1/31.8 | OK | +2.61 | **+0.18R** |
| 16 | `2026-11-30 07:00:09` | `4257986767` | GBPUSD | SELL | 0.29 (0.01) | 1.3095 | 1.3118 | 0.00229 | 1 | 9,075.43 | **66.41** | 68.1/31.8 | **ABOVE_PB_OK_FOR_STD** | +11.02 | **+0.17R** |
| 17 | `2026-11-30 08:00:19` | `4258362349` | GBPJPY | SELL | 0.12 (0.01) | 208.74 | 209.13 | 0.39 | 0.006275 | 9,107.39 | **29.36** | 68.3/31.9 | OK | +3.84 | **+0.13R** |
| 18 | `2026-11-30 08:03:49` | `4258420014` | US30 | BUY | 0.05 (0.05) | 50938 | 50617 | 321 | 1 | 9,148.37 | **16.05** | 68.6/32.0 | OK | -2.87 | **-0.18R** |
| 19 | `2026-11-30 11:27:55` | `4259804008` | EURUSD | SELL | 0.10 (0.01) | 1.0919 | 1.0938 | 0.00195 | 1 | 9,129.84 | **19.50** | 68.5/31.9 | OK | +36.90 | **+1.89R** |
| 20 | `2026-11-30 13:10:41` | `4260498301` | UKOIL | BUY | 0.01 (0.01) | 91.474 | 90.348 | 1.126 | 1 | 9,115.84 | **11.26** | 68.4/31.9 | OK | -10.47 | **-0.93R** |
| 21 | `2026-11-30 14:33:54` | `4260942614` | XAGUSD | BUY | 0.01 (0.01) | 44.226 | 43.163 | 1.063 | 1 | 9,115.55 | **53.15** | 68.4/31.9 | **MIN_LOT_EXCEEDS_PB_CAP** | -22.85 | **-0.43R** |
| 22 | `2026-11-30 16:00:09` | `4261425699` | NZDUSD | SELL | 0.16 (0.01) | 0.54437 | 0.546 | 0.00163 | 1 | 9,093.52 | **26.08** | 68.2/31.8 | OK | +31.36 | **+1.20R** |
| 23 | `2026-11-30 16:08:40` | `4261469027` | USOIL | SELL | 0.01 (0.01) | 83.326 | 84.393 | 1.067 | 1 | 9,085.37 | **10.67** | 68.1/31.8 | OK | -8.31 | **-0.78R** |
| 24 | `2026-11-30 17:00:19` | `4261693182` | EURGBP | SELL | 0.16 (0.01) | 0.83424 | 0.83521 | 0.00097 | 1.3061 | 9,103.50 | **20.27** | 68.3/31.9 | OK | -20.27 | **-1.00R** |
| 25 | `2026-11-30 20:00:19` | `4262688525` | AUDJPY | SELL | 0.09 (0.01) | 105.52 | 105.86 | 0.337 | 0.006273 | 9,097.73 | **19.03** | 68.2/31.8 | OK | +2.71 | **+0.14R** |
| 26 | `2026-11-30 21:00:00` | `4263204193` | EURGBP | BUY | 0.20 (0.01) | 0.83573 | 0.83454 | 0.00119 | 1.3029 | 9,116.28 | **31.01** | 68.4/31.9 | OK | -31.01 | **-1.00R** |
| 27 | `2026-11-30 22:20:16` | `4264205827` | NZDUSD | SELL | 0.25 (0.01) | 0.54234 | 0.54398 | 0.00164 | 1 | 9,109.62 | **41.00** | 68.3/31.9 | **ABOVE_PB_OK_FOR_STD** | -36.00 | **-0.88R** |
| 28 | `2026-11-30 22:47:21` | `4264446550` | GBPJPY | SELL | 0.14 (0.01) | 207.98 | 208.46 | 0.48 | 0.006267 | 9,097.50 | **42.12** | 68.2/31.8 | **ABOVE_PB_OK_FOR_STD** | -24.98 | **-0.59R** |
| 29 | `2026-11-30 23:00:24` | `4264561108` | BTCUSD | SELL | 0.01 (0.01) | 58860 | 60144 | 1284 | 1 | 9,068.71 | **12.84** | 45.0/31.7 | OK | +2.10 | **+0.16R** |
| 30 | `2026-12-01 00:00:05` | `4264965362` | AUDJPY | SELL | 0.05 (0.01) | 105.48 | 105.9 | 0.417 | 0.00626 | 9,106.17 | **13.05** | 68.3/31.9 | OK | -9.21 | **-0.71R** |
| 31 | `2026-12-01 00:00:05` | `4264965358` | EURGBP | SELL | 0.09 (0.01) | 0.83444 | 0.83561 | 0.00117 | 1.3073 | 9,106.17 | **13.77** | 68.3/31.9 | OK | -7.53 | **-0.55R** |
| 32 | `2026-12-01 01:37:22` | `4265401571` | GBPUSD | SELL | 0.11 (0.01) | 1.3035 | 1.3063 | 0.00281 | 1 | 9,065.84 | **30.91** | 68.0/31.7 | OK | -13.90 | **-0.45R** |
| 33 | `2026-12-01 04:00:17` | `4265861031` | USOIL | SELL | 0.02 (0.01) | 82.164 | 83.385 | 1.221 | 1 | 9,056.84 | **24.42** | 67.9/31.7 | OK | -25.57 | **-1.05R** |
| 34 | `2026-12-01 11:00:21` | `4267880292` | BTCUSD | BUY | 0.01 (0.01) | 60482 | 59189 | 1293 | 1 | 8,973.85 | **12.93** | 45.0/31.4 | OK | +1.45 | **+0.11R** |
| 35 | `2026-12-01 11:00:21` | `4267880280` | AUDUSD | BUY | 0.10 (0.01) | 0.66386 | 0.66182 | 0.00204 | 1 | 8,973.85 | **20.40** | 67.3/31.4 | OK | +7.30 | **+0.36R** |
| 36 | `2026-12-01 11:00:21` | `4267880290` | AUDJPY | BUY | 0.10 (0.01) | 106 | 105.65 | 0.353 | 0.006253 | 8,973.85 | **22.07** | 67.3/31.4 | OK | +11.63 | **+0.53R** |
| 37 | `2026-12-01 11:00:21` | `4267880307` | ETHUSD | BUY | 0.86 (0.10) | 1705.2 | 1662.1 | 43.18 | 1 | 8,973.85 | **37.13** | 45.0/31.4 | **ABOVE_PB_OK_FOR_STD** | -17.13 | **-0.46R** |
| 38 | `2026-12-01 13:00:09` | `4268587628` | EURUSD | SELL | 0.06 (0.01) | 1.0887 | 1.0904 | 0.00174 | 1 | 8,961.40 | **10.44** | 67.2/31.4 | OK | -6.36 | **-0.61R** |
| 39 | `2026-12-01 13:00:09` | `4268587630` | GBPUSD | SELL | 0.02 (0.01) | 1.3049 | 1.3069 | 0.00208 | 1 | 8,961.40 | **4.16** | 67.2/31.4 | OK | -2.30 | **-0.55R** |
| 40 | `2026-12-01 14:38:55` | `4269232484` | USDJPY | BUY | 0.25 (0.01) | 159.83 | 159.59 | 0.238 | 0.006252 | 8,964.90 | **37.20** | 67.2/31.4 | **ABOVE_PB_OK_FOR_STD** | +4.22 | **+0.11R** |
| 41 | `2026-12-01 16:00:12` | `4269672438` | GBPJPY | BUY | 0.12 (0.01) | 208.9 | 208.46 | 0.434 | 0.006256 | 8,984.37 | **32.58** | 67.4/31.4 | **ABOVE_PB_OK_FOR_STD** | -32.58 | **-1.00R** |
| 42 | `2026-12-01 16:14:14` | `4269761434` | XAGUSD | BUY | 0.01 (0.01) | 44.263 | 43.338 | 0.925 | 1 | 8,970.02 | **46.25** | 67.3/31.4 | **MIN_LOT_EXCEEDS_PB_CAP** | -46.25 | **-1.00R** |
| 43 | `2026-12-01 20:00:25` | `4271081772` | US500 | BUY | 0.52 (0.14) | 7394.8 | 7353.3 | 41.45 | 1 | 9,009.95 | **21.55** | 67.6/31.5 | OK | OPEN | OPEN |
| 44 | `2026-12-01 20:00:25` | `4271081775` | UKOIL | BUY | 0.01 (0.01) | 91.963 | 90.623 | 1.34 | 1 | 9,009.95 | **13.40** | 67.6/31.5 | OK | OPEN | OPEN |

## 2. PHƠI NHIỄM DỒN CỤC (THEO ĐỒNG TIỀN & NHÓM TÀI SẢN)

- **Quy ước tính hướng phơi nhiễm:** Với cặp FX `BASEQUOTE`: `BUY` = `LONG BASE` + `SHORT QUOTE`; `SELL` = `SHORT BASE` + `LONG QUOTE`. Với nhóm tài sản: `CRYPTO` (`BTCUSD`, `ETHUSD`), `OIL` (`USOIL`, `UKOIL`), `INDEX` (`US30`, `US500`, `USTEC`).
- **Phân biệt lệnh vào từ tín hiệu cache:** Đối chiếu dấu vết phút vào lệch `:00` (`minute > 0`) với `logs/shadow_signals.jsonl` trong cùng khung giờ `HH:00..HH:MM` (khi mã & chiều đó bị chặn bởi `SECTOR_CAP`/`CORRELATION_FILTER` ở đầu giờ rồi tự động khớp giữa giờ từ `last_signal_events[sym]` tại `live_trade.py:316-318, 345-349`).

### 2.1. Mức phơi nhiễm đồng thời cực đại theo từng Đồng tiền & Nhóm

| Đồng tiền / Nhóm | Hướng | Số lệnh đồng thời tối đa | Thời điểm đạt đỉnh | Số giờ giữ `>= 3` lệnh | Số cụm `>= 3` lệnh |
| :--- | :---: | :-: | :---: | :-: | :-: |
| `CCY:JPY` | SHORT | **3** | `2026-12-01 16:00` | 4.66h | 1 |
| `CCY:USD` | LONG | **3** | `2026-11-30 07:00` | 2.11h | 1 |
| `CCY:GBP` | SHORT | 2 | `2026-11-30 08:00` | 0.00h | 0 |
| `CCY:JPY` | LONG | 2 | `2026-12-01 00:00` | 0.00h | 0 |
| `CCY:AUD` | LONG | 2 | `2026-12-01 11:00` | 0.00h | 0 |
| `CCY:EUR` | SHORT | 2 | `2026-11-28 01:00` | 0.00h | 0 |
| `GROUP:CRYPTO` | LONG | 2 | `2026-11-29 13:00` | 0.00h | 0 |
| `GROUP:CRYPTO` | SHORT | 2 | `2026-11-29 07:00` | 0.00h | 0 |
| `GROUP:INDEX` | LONG | 2 | `2026-11-30 08:03` | 0.00h | 0 |
| `CCY:USD` | SHORT | 1 | `2026-12-01 11:00` | 0.00h | 0 |
| `CCY:GBP` | LONG | 1 | `2026-11-27 14:00` | 0.00h | 0 |
| `CCY:AUD` | SHORT | 1 | `2026-11-30 20:00` | 0.00h | 0 |
| `CCY:NZD` | SHORT | 1 | `2026-11-28 02:00` | 0.00h | 0 |
| `CCY:EUR` | LONG | 1 | `2026-11-30 21:00` | 0.00h | 0 |
| `GROUP:OIL` | LONG | 1 | `2026-11-30 13:10` | 0.00h | 0 |
| `GROUP:OIL` | SHORT | 1 | `2026-11-28 00:00` | 0.00h | 0 |

### 2.2. Danh sách chi tiết các cụm từ 3 lệnh trở lên cùng hướng (2 cụm phát hiện)

| Cụm # | Đồng tiền / Nhóm | Hướng | Thời gian tồn tại (UTC+7) | Thời lượng | Đỉnh số lệnh | Tổng PnL cụm (USD) | **Tổng R cụm** | Lệnh vào từ tín hiệu CACHE trong cụm |
| :-: | :--- | :---: | :--- | :-: | :-: | :---: | :---: | :--- |
| **#1** | `CCY:USD` | **LONG** | `11-30 07:00` → `11-30 09:06` | 2.1h | **3** | +42.91 | **+1.22R** | Không có |
| **#2** | `CCY:JPY` | **SHORT** | `12-01 16:00` → `12-01 20:40` | 4.7h | **3** | -16.73 | **-0.36R** | `#4269232484` (USDJPY) |

#### Chi tiết từng lệnh thành viên trong mỗi cụm `>= 3` lệnh

**Cụm #1 — `CCY:USD LONG` (`2026-11-30 07:00` → `2026-11-30 09:06`, Đỉnh: 3 lệnh, Tổng R: `+1.22R`, Tổng PnL: `+42.91 USD`):**

| Ticket | Mã | Chiều | Mở lệnh | Đóng lệnh | Net PnL | R thật | Lý do đóng | Nguồn vào lệnh (Cache / H1 / Live) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- |
| `4253591565` | EURUSD | SELL | `11-28 01:00` | `11-30 09:27` | +29.28 | +0.87R | Trailing S/L (Win) | CLOSED_BAR_H1 (:00) |
| `4257986768` | NZDUSD | SELL | `11-30 07:00` | `11-30 09:06` | +2.61 | +0.18R | Trailing S/L (Win) | CLOSED_BAR_H1 (:00) |
| `4257986767` | GBPUSD | SELL | `11-30 07:00` | `11-30 11:58` | +11.02 | +0.17R | Trailing S/L (Win) | CLOSED_BAR_H1 (:00) |

**Cụm #2 — `CCY:JPY SHORT` (`2026-12-01 16:00` → `2026-12-01 20:40`, Đỉnh: 3 lệnh, Tổng R: `-0.36R`, Tổng PnL: `-16.73 USD`):**

| Ticket | Mã | Chiều | Mở lệnh | Đóng lệnh | Net PnL | R thật | Lý do đóng | Nguồn vào lệnh (Cache / H1 / Live) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- |
| `4267880290` | AUDJPY | BUY | `12-01 11:00` | `12-01 21:27` | +11.63 | +0.53R | Trailing S/L (Win) | CLOSED_BAR_H1 (:00) |
| `4269232484` | USDJPY | BUY | `12-01 14:38` | `12-01 22:05` | +4.22 | +0.11R | Trailing S/L (Win) | **CACHED_SIGNAL (CARVER_FC/DC20_BREAKOUT, sau 78x REGIME_RANGING/SECTOR_CAP)** |
| `4269672438` | GBPJPY | BUY | `12-01 16:00` | `12-01 20:40` | -32.58 | -1.00R | Hard S/L (Loss) | CLOSED_BAR_H1 (:00) |

## 3. THỐNG KÊ THEO GIỜ UTC ĐÓNG LỆNH & KIỂM TRA GIỜ RA TIN MỸ (13:00–15:00 UTC)

*Quy đổi: `UTC = Giờ máy (UTC+7) - 7 giờ`. Khung giờ ra tin vĩ mô Mỹ chuẩn **`13:00–15:00 UTC`** tương ứng **`20:00–22:00 giờ VN`** (và mở rộng **`13:00–15:59 UTC`** = `20:00–22:59 VN`, bao gồm mốc `15:00 UTC` = `22:00 VN` ra tin ISM/mở cửa Mỹ mùa đông).*

### 3.1. Đối chiếu khung giờ tin Mỹ vs Các khung giờ còn lại

| Khung giờ đóng lệnh (UTC) | Khung giờ VN | Số lệnh | Thắng / Thua | Win Rate | Net PnL (USD) | Tổng R | Avg R | Phân bổ thoát (Trail / HardSL / Rev) |
| :--- | :---: | :-: | :-: | :-: | :---: | :---: | :---: | :---: |
| **Tin Mỹ `13:00–14:59 UTC`** | `20:00–21:59` | 6 | 3 / 3 | 50.0% | **-48.96** | **-1.81R** | -0.301R | 3 / 2 / 1 |
| **Tin Mỹ mở rộng `13:00–15:59 UTC`** | `20:00–22:59` | 11 | 6 / 5 | 54.5% | **-74.05** | **-1.81R** | -0.165R | 6 / 3 / 2 |
| **Các giờ khác (`00–12, 16–23 UTC`)** | Ngoài 20–23h | 31 | 12 / 19 | 38.7% | -130.86 | -6.88R | -0.222R | 12 / 6 / 12 |

### 3.2. Chi tiết theo từng giờ UTC đóng lệnh (42 lệnh đóng)

| Giờ UTC đóng | Giờ VN tương ứng | Khung tin | Số lệnh | W / L | Win Rate | Net PnL (USD) | Tổng R | Avg R | Chi tiết cơ chế thoát |
| :---: | :---: | :---: | :-: | :-: | :-: | :---: | :---: | :---: | :--- |
| `01:00–01:59` | `08:00–08:59` | - | 2 | 0/2 | 0.0% | -38.88 | **-1.04R** | -0.521R | Trail:0 / HardSL:0 / Rev:2 |
| `02:00–02:59` | `09:00–09:59` | - | 4 | 2/2 | 50.0% | -13.32 | **-0.53R** | -0.133R | Trail:2 / HardSL:0 / Rev:2 |
| `03:00–03:59` | `10:00–10:59` | - | 3 | 1/2 | 33.3% | -35.52 | **-2.10R** | -0.699R | Trail:1 / HardSL:2 / Rev:0 |
| `04:00–04:59` | `11:00–11:59` | - | 1 | 1/0 | 100.0% | +11.02 | **+0.17R** | +0.166R | Trail:1 / HardSL:0 / Rev:0 |
| `05:00–05:59` | `12:00–12:59` | - | 2 | 0/2 | 0.0% | -11.97 | **-0.61R** | -0.304R | Trail:0 / HardSL:0 / Rev:2 |
| `07:00–07:59` | `14:00–14:59` | - | 3 | 1/2 | 33.3% | -7.64 | **-1.09R** | -0.362R | Trail:1 / HardSL:0 / Rev:2 |
| `08:00–08:59` | `15:00–15:59` | - | 3 | 0/3 | 0.0% | -26.33 | **-2.55R** | -0.849R | Trail:0 / HardSL:2 / Rev:1 |
| `09:00–09:59` | `16:00–16:59` | - | 1 | 1/0 | 100.0% | +4.31 | **+0.50R** | +0.497R | Trail:1 / HardSL:0 / Rev:0 |
| `10:00–10:59` | `17:00–17:59` | - | 1 | 0/1 | 0.0% | -22.85 | **-0.43R** | -0.430R | Trail:0 / HardSL:0 / Rev:1 |
| `11:00–11:59` | `18:00–18:59` | - | 1 | 1/0 | 100.0% | +3.60 | **+0.11R** | +0.113R | Trail:1 / HardSL:0 / Rev:0 |
| `12:00–12:59` | `19:00–19:59` | - | 2 | 0/2 | 0.0% | -23.14 | **-1.18R** | -0.590R | Trail:0 / HardSL:1 / Rev:1 |
| `13:00–13:59` | `20:00–20:59` | **US_NEWS (13-15)** | 4 | 2/2 | 50.0% | -52.28 | **-1.56R** | -0.389R | Trail:2 / HardSL:2 / Rev:0 |
| `14:00–14:59` | `21:00–21:59` | **US_NEWS (13-15)** | 2 | 1/1 | 50.0% | +3.32 | **-0.25R** | -0.126R | Trail:1 / HardSL:0 / Rev:1 |
| `15:00–15:59` | `22:00–22:59` | **US_15_OPEN** | 5 | 3/2 | 60.0% | -25.09 | **-0.00R** | -0.001R | Trail:3 / HardSL:1 / Rev:1 |
| `16:00–16:59` | `23:00–23:59` | - | 1 | 0/1 | 0.0% | -31.01 | **-1.00R** | -1.000R | Trail:0 / HardSL:1 / Rev:0 |
| `18:00–18:59` | `01:00–01:59` | - | 2 | 1/1 | 50.0% | +26.43 | **+0.96R** | +0.481R | Trail:1 / HardSL:0 / Rev:1 |
| `20:00–20:59` | `03:00–03:59` | - | 1 | 1/0 | 100.0% | +5.77 | **+0.61R** | +0.607R | Trail:1 / HardSL:0 / Rev:0 |
| `21:00–21:59` | `04:00–04:59` | - | 2 | 2/0 | 100.0% | +2.67 | **+0.19R** | +0.097R | Trail:2 / HardSL:0 / Rev:0 |
| `22:00–22:59` | `05:00–05:59` | - | 2 | 1/1 | 50.0% | +26.00 | **+1.11R** | +0.553R | Trail:1 / HardSL:0 / Rev:0 / Time:1 |

### 3.3. Danh sách lệnh đóng trong khung `13:00–15:59 UTC` (`20:00–22:59 VN`)

| Giờ đóng (UTC) | Giờ đóng (VN) | Ticket | Mã | Chiều | Net PnL (USD) | R thật | Lý do đóng |
| :---: | :---: | :--- | :---: | :---: | :---: | :---: | :--- |
| `11-29 13:22:33` | `11-29 20:22:33` | `4256089435` | BTCUSD | SELL | -28.45 | **-1.03R** | Hard S/L (Loss) |
| `11-30 14:21:05` | `11-30 21:21:05` | `4261469027` | USOIL | SELL | -8.31 | **-0.78R** | WuWei Reversal Exit |
| `11-30 15:20:08` | `11-30 22:20:08` | `4261425699` | NZDUSD | SELL | +31.36 | **+1.20R** | Trailing S/L (Win) |
| `11-30 15:47:20` | `11-30 22:47:20` | `4262688525` | AUDJPY | SELL | +2.71 | **+0.14R** | Trailing S/L (Win) |
| `12-01 13:36:51` | `12-01 20:36:51` | `4267880292` | BTCUSD | BUY | +1.45 | **+0.11R** | Trailing S/L (Win) |
| `12-01 13:37:10` | `12-01 20:37:10` | `4267880280` | AUDUSD | BUY | +7.30 | **+0.36R** | Trailing S/L (Win) |
| `12-01 13:40:00` | `12-01 20:40:00` | `4269672438` | GBPJPY | BUY | -32.58 | **-1.00R** | Hard S/L (Loss) |
| `12-01 14:27:03` | `12-01 21:27:03` | `4267880290` | AUDJPY | BUY | +11.63 | **+0.53R** | Trailing S/L (Win) |
| `12-01 15:05:17` | `12-01 22:05:17` | `4269232484` | USDJPY | BUY | +4.22 | **+0.11R** | Trailing S/L (Win) |
| `12-01 15:06:47` | `12-01 22:06:47` | `4269761434` | XAGUSD | BUY | -46.25 | **-1.00R** | Hard S/L (Loss) |
| `12-01 15:16:56` | `12-01 22:16:56` | `4267880307` | ETHUSD | BUY | -17.13 | **-0.46R** | WuWei Reversal Exit |

## 4. TỔNG HỢP R-MULTIPLE THEO LÝ DO ĐÓNG (TÍNH BẰNG RỦI RO THẬT TRÊN SERVER)

| Lý do đóng | Số lệnh | W / L | Win Rate | Tổng PnL (USD) | **Tổng R thật** | Avg R thật | R tốt nhất / tệ nhất |
| :--- | :-: | :-: | :-: | :---: | :---: | :---: | :---: |
| **Hard S/L (Loss)** | 9 | 0 / 9 | 0.0% | -216.72 | **-9.25R** | -1.028R | -1.00R / -1.18R |
| **Trailing S/L (Win)** | 18 | 18 / 0 | 100.0% | +191.08 | **+8.71R** | +0.484R | +1.89R / +0.03R |
| **WuWei Reversal Exit** | 14 | 0 / 14 | 0.0% | -173.88 | **-7.72R** | -0.552R | -0.18R / -0.93R |
| **WuWei TIME_STOP** | 1 | 0 / 1 | 0.0% | -5.39 | **-0.43R** | -0.428R | -0.43R / -0.43R |
| **TỔNG CỘNG** | **42** | **18 / 24** | **42.9%** | **-204.91** | **-8.69R** | **-0.207R** | **+1.89R / -1.18R** |

## 5. CÁC MỤC CẦN DỮ LIỆU M1 (HIỆU CHUẨN MÚI GIỜ, PARITY, REPLAY 14 LỆNH REVERSAL & TRAILING THAM KHẢO)

- **Độ lệch múi giờ thực nghiệm:** `local_time = m1_server_time + (+7 giờ)`.
| Ticket | Mã | Giờ Log (UTC+7) | Giờ M1 (Server) | Giá vào | Nến M1 OHLC | Khớp |
| :--- | :---: | :---: | :---: | :---: | :--- | :---: |
| `4253591565` | EURUSD | `2026-11-28 01:00:23` | `2026-11-27 18:00:00` | 1.09363 | `O=1.0937 H=1.0937 L=1.0936 C=1.0937` | **YES** |
| `4254798084` | BTCUSD | `2026-11-28 19:00:02` | `2026-11-28 12:00:00` | 59172.62 | `O=59175 H=59349 L=59170 C=59310` | **YES** |
| `4257986767` | GBPUSD | `2026-11-30 07:00:09` | `2026-11-30 00:00:00` | 1.3094700000000001 | `O=1.3095 H=1.3095 L=1.3094 C=1.3094` | **YES** |

- **Replay 14 lệnh Reversal Exit (Trailing 1.5/1.5):** Hồi phục **`4/14`** (ngưỡng hòa `5/14`) | Thực: `-173.88 USD` (`-7.72R`) → Giả định: `-210.02 USD` (`-7.18R`) | Chênh: **`-36.14 USD` (`+0.54R`)**.

| Ticket | Mã | Chiều | Thực (USD/R) | Sự kiện trước | Thoát giả định | Giả định (USD/R) | Chênh (USD/R) | Hồi phục |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :-: |
| `4254798084` | BTCUSD | SELL | -9.90/-0.39R | HIT_+1.5ATR_FIRST | TRAILING_SL | +9.67/+0.38R | **+19.57/+0.77R** | YES |
| `4255548415` | ETHUSD | SELL | -2.07/-0.22R | HIT_+1.5ATR_FIRST | TRAILING_SL | +10.81/+1.15R | **+12.88/+1.37R** | YES |
| `4258420014` | US30 | BUY | -2.87/-0.18R | NEITHER | OPEN_AT_END | +4.09/+0.26R | **+6.96/+0.43R** | YES |
| `4260498301` | UKOIL | BUY | -10.47/-0.93R | HIT_SL_FIRST | ORIGINAL_SL | -11.26/-1.00R | **-0.79/-0.07R** | NO |
| `4260942614` | XAGUSD | BUY | -22.85/-0.43R | HIT_SL_FIRST | ORIGINAL_SL | -53.15/-1.00R | **-30.30/-0.57R** | NO |
| `4261469027` | USOIL | SELL | -8.31/-0.78R | HIT_+1.5ATR_FIRST | TRAILING_SL | +6.48/+0.61R | **+14.79/+1.39R** | YES |
| `4264205827` | NZDUSD | SELL | -36.00/-0.88R | HIT_SL_FIRST | ORIGINAL_SL | -41.00/-1.00R | **-5.00/-0.12R** | NO |
| `4264446550` | GBPJPY | SELL | -24.98/-0.59R | HIT_SL_FIRST | ORIGINAL_SL | -43.75/-1.04R | **-18.77/-0.45R** | NO |
| `4264965362` | AUDJPY | SELL | -9.21/-0.71R | HIT_SL_FIRST | ORIGINAL_SL | -13.12/-1.00R | **-3.91/-0.30R** | NO |
| `4264965358` | EURGBP | SELL | -7.53/-0.55R | HIT_SL_FIRST | ORIGINAL_SL | -13.77/-1.00R | **-6.24/-0.45R** | NO |
| `4265401571` | GBPUSD | SELL | -13.90/-0.45R | HIT_SL_FIRST | ORIGINAL_SL | -31.06/-1.00R | **-17.16/-0.56R** | NO |
| `4267880307` | ETHUSD | BUY | -17.13/-0.46R | NEITHER | OPEN_AT_END | -19.36/-0.52R | **-2.23/-0.06R** | NO |
| `4268587628` | EURUSD | SELL | -6.36/-0.61R | HIT_SL_FIRST | ORIGINAL_SL | -10.44/-1.00R | **-4.08/-0.39R** | NO |
| `4268587630` | GBPUSD | SELL | -2.30/-0.55R | HIT_SL_FIRST | ORIGINAL_SL | -4.16/-1.00R | **-1.86/-0.45R** | NO |

### 5.2. Đối chiếu Live-Parity Backtest (CỔNG 0: **32/41 = 78.0%**, ngưỡng yêu cầu >= 90%)
- Lệnh thật trong cửa sổ 27/11 23:00–01/12: **41** | Khớp (±1 nến H1, cùng mã & chiều): **32** | Chưa khớp (`REAL_ONLY`): **9** | Lệnh phát sinh thêm ở mô phỏng (`SIM_ONLY`): **8**.

| Ticket | Mã | Chiều | Mở thực | Mở mô phỏng | Kênh | Lot (Thực/Sim) | PnL (Thực/Sim) | Thoát (Thực/Sim) | Trạng thái | Ghi chú |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `4248774689` | EURGBP | SELL | `2026-11-27 14:00:15` | `(pre-existing)` | `PRE_WINDOW` | 0.22/0.22 | +31.39/- | Trailing S/L (Win)/- | **PRE_WINDOW** | Opened before 27/11 23:00 (seeded) |
| `4253297589` | USOIL | SELL | `2026-11-28 00:00:14` | `2026-11-28 00:00` | `DC20_BREAKOUT` | 0.01/0.01 | -13.79/-11.72 | Hard S/L (Loss)/HARD_SL | **MATCHED** | Δt=14s, Δlot=+0.00 |
| `4253591565` | EURUSD | SELL | `2026-11-28 01:00:23` | `2026-11-28 01:00` | `CARVER_FC` | 0.16/0.12 | +29.28/+22.08 | Trailing S/L (Win)/TRAILING_SL | **MATCHED** | Δt=23s, Δlot=-0.04 |
| `4253607821` | US500 | BUY | `2026-11-28 01:02:24` | `2026-11-28 01:17` | `PULLBACK_MID20` | 0.14/0.14 | +4.31/+4.42 | Trailing S/L (Win)/TRAILING_SL | **MATCHED** | Δt=876s, Δlot=+0.00 |
| `4253681982` | BTCUSD | SELL | `2026-11-28 01:18:27` | `2026-11-28 01:46` | `PULLBACK_MID20` | 0.01/0.01 | +1.02/+3.01 | Trailing S/L (Win)/TRAILING_SL | **MATCHED** | Δt=1653s, Δlot=+0.00 |
| `4253789760` | NZDUSD | SELL | `2026-11-28 02:00:03` | `2026-11-28 02:00` | `CARVER_FC` | 0.07/0.10 | -5.39/+4.50 | WuWei TIME_STOP/TRAILING_SL | **MATCHED** | Δt=3s, Δlot=+0.03 |
| `4254798084` | BTCUSD | SELL | `2026-11-28 19:00:02` | `-` | `UNMATCHED` | 0.03/- | -9.90/- | WuWei Reversal Exit/- | **REAL_ONLY** | Không phát sinh trong cửa sổ ±1 nến H1 (chênh spread/warmup/state) |
| `4255548415` | ETHUSD | SELL | `2026-11-29 07:00:19` | `-` | `UNMATCHED` | 0.42/- | -2.07/- | WuWei Reversal Exit/- | **REAL_ONLY** | Không phát sinh trong cửa sổ ±1 nến H1 (chênh spread/warmup/state) |
| `4255829164` | BTCUSD | BUY | `2026-11-29 13:00:12` | `2026-11-29 13:00` | `PULLBACK_MID20` | 0.02/0.02 | -11.86/-11.86 | Hard S/L (Loss)/HARD_SL | **MATCHED** | Δt=12s, Δlot=+0.00 |
| `4255829178` | ETHUSD | BUY | `2026-11-29 13:00:13` | `2026-11-29 13:00` | `PULLBACK_MID20` | 0.33/0.33 | -6.94/-6.94 | Hard S/L (Loss)/HARD_SL | **MATCHED** | Δt=13s, Δlot=+0.00 |
| `4256089440` | ETHUSD | SELL | `2026-11-29 16:00:11` | `2026-11-29 16:00` | `PULLBACK_MID20` | 1.32/1.32 | +3.60/+4.88 | Trailing S/L (Win)/TRAILING_SL | **MATCHED** | Δt=11s, Δlot=+0.00 |
| `4256089435` | BTCUSD | SELL | `2026-11-29 16:00:11` | `2026-11-29 16:00` | `PULLBACK_MID20` | 0.04/0.04 | -28.45/-27.71 | Hard S/L (Loss)/HARD_SL | **MATCHED** | Δt=11s, Δlot=+0.00 |
| `4256762248` | BTCUSD | BUY | `2026-11-29 21:00:26` | `2026-11-29 21:00` | `PULLBACK_MID20` | 0.01/0.01 | +5.77/+6.10 | Trailing S/L (Win)/TRAILING_SL | **MATCHED** | Δt=26s, Δlot=+0.00 |
| `4256762249` | ETHUSD | BUY | `2026-11-29 21:00:27` | `2026-11-29 21:00` | `PULLBACK_MID20` | 0.60/0.59 | +0.57/+0.82 | Trailing S/L (Win)/TRAILING_SL | **MATCHED** | Δt=27s, Δlot=-0.01 |
| `4257986768` | NZDUSD | SELL | `2026-11-30 07:00:09` | `-` | `UNMATCHED` | 0.09/- | +2.61/- | Trailing S/L (Win)/- | **REAL_ONLY** | Không phát sinh trong cửa sổ ±1 nến H1 (chênh spread/warmup/state) |
| `4257986767` | GBPUSD | SELL | `2026-11-30 07:00:09` | `-` | `UNMATCHED` | 0.29/- | +11.02/- | Trailing S/L (Win)/- | **REAL_ONLY** | Không phát sinh trong cửa sổ ±1 nến H1 (chênh spread/warmup/state) |
| `4258362349` | GBPJPY | SELL | `2026-11-30 08:00:19` | `2026-11-30 08:00` | `CARVER_FC` | 0.12/0.11 | +3.84/-24.80 | Trailing S/L (Win)/WuWei Reversal Exit | **MATCHED** | Δt=19s, Δlot=-0.01 |
| `4258420014` | US30 | BUY | `2026-11-30 08:03:49` | `-` | `UNMATCHED` | 0.05/- | -2.87/- | WuWei Reversal Exit/- | **REAL_ONLY** | Không phát sinh trong cửa sổ ±1 nến H1 (chênh spread/warmup/state) |
| `4259804008` | EURUSD | SELL | `2026-11-30 11:27:55` | `2026-11-30 11:00` | `CARVER_FC` | 0.10/0.10 | +36.90/+36.00 | Trailing S/L (Win)/TRAILING_SL | **MATCHED** | Δt=1675s, Δlot=+0.00 |
| `4260498301` | UKOIL | BUY | `2026-11-30 13:10:41` | `2026-11-30 12:28` | `PULLBACK_MID20` | 0.01/0.01 | -10.47/-11.13 | WuWei Reversal Exit/HARD_SL | **MATCHED** | Δt=2561s, Δlot=+0.00 |
| `4260942614` | XAGUSD | BUY | `2026-11-30 14:33:54` | `-` | `UNMATCHED` | 0.01/- | -22.85/- | WuWei Reversal Exit/- | **REAL_ONLY** | Không phát sinh trong cửa sổ ±1 nến H1 (chênh spread/warmup/state) |
| `4261425699` | NZDUSD | SELL | `2026-11-30 16:00:09` | `2026-11-30 16:00` | `CARVER_FC` | 0.16/0.19 | +31.36/+40.47 | Trailing S/L (Win)/TRAILING_SL | **MATCHED** | Δt=9s, Δlot=+0.03 |
| `4261469027` | USOIL | SELL | `2026-11-30 16:08:40` | `2026-11-30 16:18` | `PULLBACK_MID20` | 0.01/0.01 | -8.31/-8.74 | WuWei Reversal Exit/WuWei Reversal Exit | **MATCHED** | Δt=560s, Δlot=+0.00 |
| `4261693182` | EURGBP | SELL | `2026-11-30 17:00:19` | `2026-11-30 17:00` | `PULLBACK_MID20` | 0.16/0.16 | -20.27/-20.22 | Hard S/L (Loss)/HARD_SL | **MATCHED** | Δt=19s, Δlot=+0.00 |
| `4262688525` | AUDJPY | SELL | `2026-11-30 20:00:19` | `-` | `UNMATCHED` | 0.09/- | +2.71/- | Trailing S/L (Win)/- | **REAL_ONLY** | Không phát sinh trong cửa sổ ±1 nến H1 (chênh spread/warmup/state) |
| `4263204193` | EURGBP | BUY | `2026-11-30 21:00:00` | `2026-11-30 21:00` | `PULLBACK_MID20` | 0.20/0.20 | -31.01/-30.99 | Hard S/L (Loss)/HARD_SL | **MATCHED** | Δt=0s, Δlot=+0.00 |
| `4264205827` | NZDUSD | SELL | `2026-11-30 22:20:16` | `2026-11-30 22:19` | `DC20_BREAKOUT` | 0.25/0.28 | -36.00/-44.93 | WuWei Reversal Exit/HARD_SL | **MATCHED** | Δt=76s, Δlot=+0.03 |
| `4264446550` | GBPJPY | SELL | `2026-11-30 22:47:21` | `2026-11-30 22:47` | `CARVER_FC` | 0.14/0.14 | -24.98/-28.94 | WuWei Reversal Exit/WuWei Reversal Exit | **MATCHED** | Δt=21s, Δlot=+0.00 |
| `4264561108` | BTCUSD | SELL | `2026-11-30 23:00:24` | `2026-11-30 23:00` | `CARVER_FC` | 0.01/0.01 | +2.10/+1.76 | Trailing S/L (Win)/TRAILING_SL | **MATCHED** | Δt=24s, Δlot=+0.00 |
| `4264965362` | AUDJPY | SELL | `2026-12-01 00:00:05` | `2026-12-01 00:00` | `PULLBACK_MID20` | 0.05/0.06 | -9.21/-10.18 | WuWei Reversal Exit/WuWei Reversal Exit | **MATCHED** | Δt=5s, Δlot=+0.01 |
| `4264965358` | EURGBP | SELL | `2026-12-01 00:00:05` | `2026-12-01 00:00` | `PULLBACK_MID20` | 0.09/0.09 | -7.53/-6.23 | WuWei Reversal Exit/WuWei Reversal Exit | **MATCHED** | Δt=5s, Δlot=+0.00 |
| `4265401571` | GBPUSD | SELL | `2026-12-01 01:37:22` | `2026-12-01 02:11` | `CARVER_FC` | 0.11/0.08 | -13.90/-3.44 | WuWei Reversal Exit/WuWei Reversal Exit | **MATCHED** | Δt=2018s, Δlot=-0.03 |
| `4265861031` | USOIL | SELL | `2026-12-01 04:00:17` | `2026-12-01 04:00` | `CARVER_FC` | 0.02/0.02 | -25.57/-24.43 | Hard S/L (Loss)/HARD_SL | **MATCHED** | Δt=17s, Δlot=+0.00 |
| `4267880292` | BTCUSD | BUY | `2026-12-01 11:00:21` | `2026-12-01 11:00` | `CARVER_FC` | 0.01/0.01 | +1.45/+1.79 | Trailing S/L (Win)/TRAILING_SL | **MATCHED** | Δt=21s, Δlot=+0.00 |
| `4267880280` | AUDUSD | BUY | `2026-12-01 11:00:21` | `2026-12-01 11:00` | `CARVER_FC` | 0.10/0.10 | +7.30/+6.90 | Trailing S/L (Win)/TRAILING_SL | **MATCHED** | Δt=21s, Δlot=+0.00 |
| `4267880290` | AUDJPY | BUY | `2026-12-01 11:00:21` | `2026-12-01 11:00` | `CARVER_FC` | 0.10/0.09 | +11.63/+10.79 | Trailing S/L (Win)/TRAILING_SL | **MATCHED** | Δt=21s, Δlot=-0.01 |
| `4267880307` | ETHUSD | BUY | `2026-12-01 11:00:21` | `2026-12-01 11:00` | `CARVER_FC` | 0.86/0.76 | -17.13/-14.61 | WuWei Reversal Exit/WuWei Reversal Exit | **MATCHED** | Δt=21s, Δlot=-0.10 |
| `4268587628` | EURUSD | SELL | `2026-12-01 13:00:09` | `2026-12-01 13:00` | `PULLBACK_MID20` | 0.06/0.05 | -6.36/-5.90 | WuWei Reversal Exit/WuWei Reversal Exit | **MATCHED** | Δt=9s, Δlot=-0.01 |
| `4268587630` | GBPUSD | SELL | `2026-12-01 13:00:09` | `2026-12-01 13:00` | `PULLBACK_MID20` | 0.02/0.02 | -2.30/-2.32 | WuWei Reversal Exit/WuWei Reversal Exit | **MATCHED** | Δt=9s, Δlot=+0.00 |
| `4269232484` | USDJPY | BUY | `2026-12-01 14:38:55` | `2026-12-01 14:39` | `CARVER_FC` | 0.25/0.23 | +4.22/-34.19 | Trailing S/L (Win)/HARD_SL | **MATCHED** | Δt=5s, Δlot=-0.02 |
| `4269672438` | GBPJPY | BUY | `2026-12-01 16:00:12` | `-` | `UNMATCHED` | 0.12/- | -32.58/- | Hard S/L (Loss)/- | **REAL_ONLY** | Không phát sinh trong cửa sổ ±1 nến H1 (chênh spread/warmup/state) |
| `4269761434` | XAGUSD | BUY | `2026-12-01 16:14:14` | `-` | `UNMATCHED` | 0.01/- | -46.25/- | Hard S/L (Loss)/- | **REAL_ONLY** | Không phát sinh trong cửa sổ ±1 nến H1 (chênh spread/warmup/state) |

#### Lệnh phát sinh thêm ở mô phỏng (`SIM_ONLY`: 8 lệnh)
| Mã | Chiều | Mở mô phỏng | Kênh | Lot | PnL Sim | Thoát Sim |
| :---: | :---: | :---: | :---: | :-: | :---: | :--- |
| BTCUSD | SELL | `2026-11-29 01:00` | `PULLBACK_MID20` | 0.01 | -1.33 | WuWei Reversal Exit |
| ETHUSD | SELL | `2026-11-29 01:00` | `PULLBACK_MID20` | 0.50 | -2.70 | WuWei Reversal Exit |
| UKOIL | SELL | `2026-11-28 00:00` | `DC20_BREAKOUT` | 0.01 | -12.26 | HARD_SL |
| XAGUSD | BUY | `2026-11-30 12:02` | `PULLBACK_MID20` | 0.01 | -34.20 | WuWei Reversal Exit |
| US30 | BUY | `2026-11-30 13:06` | `CARVER_FC` | 0.05 | -6.81 | WuWei Reversal Exit |
| USTEC | BUY | `2026-11-30 16:37` | `CARVER_FC` | 0.05 | -5.19 | WuWei Reversal Exit |
| AUDJPY | SELL | `2026-11-30 16:00` | `PULLBACK_MID20` | 0.09 | +12.60 | TRAILING_SL |
| XAGUSD | SELL | `2026-12-01 07:13` | `CARVER_FC` | 0.01 | -25.60 | WuWei Reversal Exit |

### 5.3. R-multiple theo Kênh tín hiệu (từ Live-Parity Backtest)
| Kênh | Số lệnh | W / L | Win Rate | Net PnL | Tổng R | Avg R |
| :--- | :-: | :-: | :-: | :---: | :---: | :---: |
| `CARVER_FC` | 14 | 9/5 | 64.3% | +41.11 | **+2.39R** | +0.171R |
| `DC20_BREAKOUT` | 2 | 0/2 | 0.0% | -49.79 | **-2.06R** | -1.029R |
| `PRE_WINDOW` | 1 | 1/0 | 100.0% | +31.39 | **+1.53R** | +1.535R |
| `PULLBACK_MID20` | 16 | 5/11 | 31.2% | -127.44 | **-7.83R** | -0.489R |
| `UNMATCHED` | 9 | 3/6 | 33.3% | -100.18 | **-2.73R** | -0.303R |

### Tham khảo Trailing `2.0/2.5` & `2.5/3.0 ATR` (không kết luận do cỡ mẫu nhỏ)
| Cấu hình | Số lệnh | W / L | WR | Net PnL | Tổng R | Avg R | PF |
| :--- | :-: | :-: | :-: | :---: | :---: | :---: | :-: |
| **1.5 / 1.5 ATR** | 42 | 22/20 | 52.4% | -253.91 | -8.82R | -0.210R | 0.47 |
| **2.0 / 2.5 ATR** | 42 | 17/25 | 40.5% | +4.39 | -2.86R | -0.068R | 1.01 |
| **2.5 / 3.0 ATR** | 42 | 14/28 | 33.3% | -82.36 | -6.59R | -0.157R | 0.86 |
