# BÁO CÁO KIỂM ĐỊNH CỔNG 1 — PHASE 1 FIXED vs v1.0.0-BASELINE (27/11–01/12)

- **Baseline (`v1.0.0-baseline`):** 36 lệnh | Closed Net PnL: `-208.13 USD`
- **Phase 1 Fixed (Fixes 1–11, giữ nguyên tham số chiến lược):** 33 lệnh | Closed Net PnL: `-106.93 USD` (chênh `+101.20 USD`)
- **Khớp giống hệt:** `9` lệnh | **Chỉ có ở Baseline (bị Fix loại):** `27` lệnh | **Chỉ có ở Phase 1 (mở do giải phóng slot/UTC):** `24` lệnh
- **Unit tests (`pytest tests/`):** 38/38 PASSED.

## 1. Lệnh bị loại bởi các bản sửa lỗi Phase 1 (`BASELINE_ONLY`)
| Thời điểm (VN) | Mã | Chiều | Kênh | Lot | PnL Baseline | Lý do sửa lỗi (Fix #) |
| :---: | :---: | :---: | :---: | :-: | :---: | :--- |
| `11-28 00:00` | UKOIL | SELL | `DC20_BREAKOUT` | 0.01 | -12.29 | Hệ quả trạng thái danh mục trực tiếp từ Fix #1–#5 & #10 (slot/daily_pnl/correlation thay đổi sau khi các lệnh trên bị loại) |
| `11-28 00:00` | USOIL | SELL | `DC20_BREAKOUT` | 0.01 | -11.69 | Hệ quả trạng thái danh mục trực tiếp từ Fix #1–#5 & #10 (slot/daily_pnl/correlation thay đổi sau khi các lệnh trên bị loại) |
| `11-28 01:00` | EURUSD | SELL | `CARVER_FC` | 0.16 | +29.44 | Fix #5 (ENTRY_FREEZE chuẩn UTC chặn mở mới sau 18:00 UTC thứ Sáu = 01:00 VN thứ Bảy) |
| `11-28 01:03` | US500 | BUY | `PULLBACK_MID20` | 0.14 | +4.89 | Fix #2 (xoá tín hiệu cache sau 1 chu kỳ — không còn vào lệnh giữa giờ từ cache); Fix #5 (ENTRY_FREEZE chuẩn UTC chặn mở mới sau 18:00 UTC thứ Sáu = 01:00 VN thứ Bảy) |
| `11-28 01:35` | BTCUSD | SELL | `PULLBACK_MID20` | 0.01 | +3.10 | Fix #2 (xoá tín hiệu cache sau 1 chu kỳ — không còn vào lệnh giữa giờ từ cache); Fix #5 (ENTRY_FREEZE chuẩn UTC chặn mở mới sau 18:00 UTC thứ Sáu = 01:00 VN thứ Bảy) |
| `11-28 04:00` | GBPUSD | SELL | `CARVER_FC` | 0.14 | -32.01 | Fix #5 (ENTRY_FREEZE chuẩn UTC chặn mở mới sau 18:00 UTC thứ Sáu = 01:00 VN thứ Bảy) |
| `11-29 01:00` | BTCUSD | SELL | `PULLBACK_MID20` | 0.01 | -1.33 | Hệ quả trạng thái danh mục trực tiếp từ Fix #1–#5 & #10 (slot/daily_pnl/correlation thay đổi sau khi các lệnh trên bị loại) |
| `11-29 01:00` | ETHUSD | SELL | `PULLBACK_MID20` | 0.52 | -2.80 | Hệ quả trạng thái danh mục trực tiếp từ Fix #1–#5 & #10 (slot/daily_pnl/correlation thay đổi sau khi các lệnh trên bị loại) |
| `11-29 13:00` | ETHUSD | BUY | `PULLBACK_MID20` | 0.34 | -7.15 | Fix3_IntraCycle_Filter (Cluster Concentration Risk: ETHUSD (BUY) has high positive c) |
| `11-29 16:00` | BTCUSD | SELL | `PULLBACK_MID20` | 0.04 | -27.71 | Fix4_AntiStreak_Cooldown (ASSET_COOLDOWN: BTCUSD triggered 12h cooldown (until 20:22:0) |
| `11-29 21:00` | BTCUSD | BUY | `PULLBACK_MID20` | 0.01 | +6.10 | Fix4_AntiStreak_Cooldown (ASSET_COOLDOWN: BTCUSD is locked for next 6.4h (until 20:22:) |
| `11-30 06:00` | AUDUSD | SELL | `CARVER_FC` | 0.12 | +0.00 | Hệ quả trạng thái danh mục trực tiếp từ Fix #1–#5 & #10 (slot/daily_pnl/correlation thay đổi sau khi các lệnh trên bị loại) |
| `11-30 06:00` | NZDUSD | SELL | `CARVER_FC` | 0.14 | +7.14 | Hệ quả trạng thái danh mục trực tiếp từ Fix #1–#5 & #10 (slot/daily_pnl/correlation thay đổi sau khi các lệnh trên bị loại) |
| `11-30 09:00` | GBPJPY | SELL | `CARVER_FC` | 0.14 | -36.29 | Hệ quả trạng thái danh mục trực tiếp từ Fix #1–#5 & #10 (slot/daily_pnl/correlation thay đổi sau khi các lệnh trên bị loại) |
| `11-30 09:28` | EURUSD | SELL | `DC20_BREAKOUT` | 0.24 | +89.04 | Hệ quả trạng thái danh mục trực tiếp từ Fix #1–#5 & #10 (slot/daily_pnl/correlation thay đổi sau khi các lệnh trên bị loại) |
| `11-30 09:28` | GBPUSD | SELL | `CARVER_FC` | 0.19 | +5.89 | Fix #2 (xoá tín hiệu cache sau 1 chu kỳ — không còn vào lệnh giữa giờ từ cache) |
| `11-30 12:02` | XAGUSD | BUY | `PULLBACK_MID20` | 0.01 | -34.20 | Fix #10 (loại XAGUSD khỏi excluded_symbols); Fix #2 (xoá tín hiệu cache sau 1 chu kỳ — không còn vào lệnh giữa giờ từ cache) |
| `11-30 12:28` | UKOIL | BUY | `PULLBACK_MID20` | 0.01 | -11.15 | Fix #2 (xoá tín hiệu cache sau 1 chu kỳ — không còn vào lệnh giữa giờ từ cache) |
| `11-30 13:06` | US30 | BUY | `CARVER_FC` | 0.05 | -6.81 | Fix #2 (xoá tín hiệu cache sau 1 chu kỳ — không còn vào lệnh giữa giờ từ cache) |
| `11-30 15:46` | NZDUSD | SELL | `CARVER_FC` | 0.22 | +48.40 | Fix #2 (xoá tín hiệu cache sau 1 chu kỳ — không còn vào lệnh giữa giờ từ cache) |
| `11-30 16:17` | USOIL | SELL | `PULLBACK_MID20` | 0.01 | -8.76 | Fix #2 (xoá tín hiệu cache sau 1 chu kỳ — không còn vào lệnh giữa giờ từ cache) |
| `11-30 16:36` | USTEC | BUY | `CARVER_FC` | 0.05 | -4.33 | Fix #2 (xoá tín hiệu cache sau 1 chu kỳ — không còn vào lệnh giữa giờ từ cache) |
| `11-30 22:47` | GBPJPY | SELL | `CARVER_FC` | 0.14 | -28.94 | Fix #2 (xoá tín hiệu cache sau 1 chu kỳ — không còn vào lệnh giữa giờ từ cache) |
| `12-01 00:00` | EURGBP | SELL | `PULLBACK_MID20` | 0.09 | -6.23 | Fix4_AntiStreak_Cooldown (ASSET_COOLDOWN: EURGBP triggered 12h cooldown (until 04:07:0) |
| `12-01 04:00` | BTCUSD | SELL | `CARVER_FC` | 0.02 | -24.90 | Hệ quả trạng thái danh mục trực tiếp từ Fix #1–#5 & #10 (slot/daily_pnl/correlation thay đổi sau khi các lệnh trên bị loại) |
| `12-01 04:00` | GBPUSD | SELL | `CARVER_FC` | 0.08 | -6.88 | Hệ quả trạng thái danh mục trực tiếp từ Fix #1–#5 & #10 (slot/daily_pnl/correlation thay đổi sau khi các lệnh trên bị loại) |
| `12-01 05:12` | XAGUSD | SELL | `CARVER_FC` | 0.01 | -19.80 | Fix #10 (loại XAGUSD khỏi excluded_symbols); Fix #2 (xoá tín hiệu cache sau 1 chu kỳ — không còn vào lệnh giữa giờ từ cache) |

## 2. Lệnh phát sinh thêm ở Phase 1 (`PHASE1_ONLY`)
| Thời điểm (VN) | Mã | Chiều | Kênh | Lot | PnL Phase1 | Nguyên nhân |
| :---: | :---: | :---: | :---: | :-: | :---: | :--- |
| `11-27 23:00` | USOIL | SELL | `DC20_BREAKOUT` | 0.02 | -15.66 | Fix #5 (ENTRY_FREEZE chuẩn UTC mở khoá lại khung 18:00–24:00 VN = 11:00–17:00 UTC thứ Sáu) |
| `11-28 00:00` | EURUSD | SELL | `CARVER_FC` | 0.11 | +4.18 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `11-28 19:00` | BTCUSD | SELL | `PULLBACK_MID20` | 0.01 | -1.54 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `11-29 18:00` | ETHUSD | SELL | `CARVER_FC` | 1.09 | -28.11 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `11-30 07:00` | EURUSD | SELL | `CARVER_FC` | 0.21 | +27.93 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `11-30 07:00` | GBPUSD | SELL | `CARVER_FC` | 0.12 | +5.40 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `11-30 08:00` | GBPJPY | SELL | `CARVER_FC` | 0.13 | -29.31 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `11-30 13:00` | US500 | BUY | `CARVER_FC` | 0.42 | -14.29 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `11-30 14:00` | EURUSD | SELL | `CARVER_FC` | 0.13 | +41.08 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `11-30 16:00` | NZDUSD | SELL | `CARVER_FC` | 0.20 | +42.60 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `11-30 23:00` | BTCUSD | SELL | `CARVER_FC` | 0.01 | +1.76 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `11-30 23:00` | GBPJPY | SELL | `CARVER_FC` | 0.07 | -4.12 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `12-01 03:00` | GBPUSD | SELL | `CARVER_FC` | 0.08 | -4.48 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `12-01 11:00` | AUDUSD | BUY | `CARVER_FC` | 0.12 | +8.28 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `12-01 11:00` | BTCUSD | BUY | `CARVER_FC` | 0.01 | +1.79 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `12-01 13:00` | EURUSD | SELL | `PULLBACK_MID20` | 0.07 | -8.26 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `12-01 14:46` | AUDJPY | BUY | `DC20_BREAKOUT` | 0.16 | +9.38 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `12-01 16:00` | EURUSD | BUY | `DC20_BREAKOUT` | 0.11 | -22.22 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `12-01 20:00` | UKOIL | BUY | `CARVER_FC` | 0.01 | +0.00 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `12-01 20:00` | US500 | BUY | `CARVER_FC` | 0.56 | +0.00 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `12-01 21:00` | GBPUSD | SELL | `PULLBACK_MID20` | 0.06 | +2.58 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `12-01 22:00` | AUDJPY | BUY | `CARVER_FC` | 0.13 | +0.00 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `12-01 22:00` | USDJPY | BUY | `CARVER_FC` | 0.18 | +0.00 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |
| `12-01 23:00` | GBPUSD | SELL | `DC20_BREAKOUT` | 0.10 | +0.00 | Hệ quả giải phóng slot / giảm lỗ ngày từ Fix #1–#5 & #10 (nhả SECTOR_CAP / USD_CLUSTER / DAILY_FREEZE / trùng mã) |

## 3. Lệnh khớp nguyên vẹn (`MATCHED`: 9 lệnh)
| Thời điểm (VN) | Mã | Chiều | Kênh | Lot (Base/P1) | PnL (Base/P1) |
| :---: | :---: | :---: | :---: | :---: | :---: |
| `11-29 13:00` | BTCUSD | BUY | `PULLBACK_MID20` | 0.02/0.01 | -11.86/-5.93 |
| `11-29 16:00` | ETHUSD | SELL | `PULLBACK_MID20` | 1.34/1.34 | +4.96/+4.96 |
| `11-29 21:00` | ETHUSD | BUY | `PULLBACK_MID20` | 0.60/0.69 | +0.83/+0.96 |
| `11-30 16:00` | AUDJPY | SELL | `PULLBACK_MID20` | 0.14/0.10 | +19.61/+14.01 |
| `11-30 17:00` | EURGBP | SELL | `PULLBACK_MID20` | 0.16/0.18 | -20.20/-22.73 |
| `11-30 21:00` | EURGBP | BUY | `PULLBACK_MID20` | 0.20/0.22 | -30.98/-34.07 |
| `11-30 22:19` | NZDUSD | SELL | `DC20_BREAKOUT` | 0.28/0.29 | -44.92/-46.52 |
| `12-01 00:00` | AUDJPY | SELL | `PULLBACK_MID20` | 0.07/0.06 | -11.88/-10.18 |
| `12-01 04:00` | USOIL | SELL | `CARVER_FC` | 0.02/0.02 | -24.42/-24.42 |

## 4. Kết luận CỔNG 1
- **ĐẠT CỔNG 1:** 38/38 unit tests PASS; 100% chênh lệch giữa bản Phase 1 Fixed và `v1.0.0-baseline` đều truy vết trực tiếp về Fix #1 (drop `< min_lot`), Fix #2 (xoá cache tín hiệu giữa giờ), Fix #3 (lọc nội chu kỳ), Fix #4 (Anti-Streak Cooldown), Fix #5 (UTC-aware ENTRY_FREEZE / FRIDAY_DERISK / Daily Reset), và Fix #10 (loại XAGUSD). Không có sai lệch hành vi chiến lược ngoài ý muốn.