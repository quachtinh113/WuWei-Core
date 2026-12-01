# WUWEI CORE — BÁO CÁO MỔ XẺ KHỐI ALPHA & AUDIT KỸ THUẬT (261201)

- **Ngày thực hiện:** `2026-12-01`
- **Phạm vi kiểm toán:** Mã nguồn live bot `WuWei Core` (chế độ **CHỈ ĐỌC**, không sửa code, không gọi API sàn, không can thiệp tiến trình) và log cục bộ chu kỳ `2026-11-27 23:00` – `2026-12-01 23:00`.
- **Tài khoản / Thông tin kết nối:** `[REDACTED]` (đã che toàn bộ số tài khoản, mật khẩu, token, API key).
- **Kịch bản bối cảnh đối chiếu:** Chu kỳ 27/11–01/12 ghi nhận hiệu suất âm (~-200.18 USD trên 41 lệnh, Win Rate 41.5%, Avg Win 11.22 < Avg Loss 16.29, Profit Factor 0.49) với 4 phát hiện (A), (B), (C), (D).

---

## 1. BẢN ĐỒ HỆ THỐNG (DATA – STRATEGY – EXECUTION)

### 1.1. Kiến trúc 3 tầng & File/Hàm cốt lõi

| Tầng | File | Class / Hàm chính | Vai trò thực tế trong chế độ Live |
| :--- | :--- | :--- | :--- |
| **Data** | `config/default_config.yaml` (`L1-L334`) | File cấu hình YAML | Cung cấp thông số `symbols`, `regime`, `signal`, `risk`, `execution`, `carver`, `excluded_symbols`. |
| **Data** | `config/settings.py` (`L14-L191`) | `AppSettings.load_from_yaml()`, `get_settings()` | Nạp YAML và điền giá trị mặc định Pydantic cho các trường không khai báo trong YAML. |
| **Data** | `live_connector/mt5_connector.py` (`L119-L206`, `L443-L468`) | `resolve_symbol()`, `fetch_historical_bars()`, `get_account_state()`, `get_open_positions()`, `get_recent_closed_deals()` | Lấy nến OHLCV, số dư, vị thế mở và lịch sử deal từ MT5 Terminal. |
| **Data** | `live_trade.py` (`L201-L215`, `L234-L249`) | Đồng bộ `symbol_info` động & Warmup 60 nến | Ghi đè `contract_size`, `min_lot`, `max_lot`, `lot_step`, `tick_value`, `tick_size` từ broker; nạp 59 nến đã đóng đầu tiên để warmup. |
| **Data** | `core/types.py` (`L13-L159`), `core/events.py` (`L14-L224`) | `BarEvent`, `RegimeEvent`, `SignalEvent`, `OrderEvent`, `Position`, `AccountSnapshot` | Cấu trúc dữ liệu sự kiện truyền giữa các tầng. |
| **Strategy** | `engines/regime_engine.py` (`L18-L229`) | `RegimeEngine.update()`, `_calculate_chop()`, `_classify_regime()` | Tính ADX(14), CHOP(14), ATR(14), ATR Ratio(50) và phân loại `NO_TREND` / `RANGING` / `TRENDING_BULL` / `TRENDING_BEAR`. |
| **Strategy** | `core/carver_quant.py` (`L35-L175`) | `CarverPriceVolatility.update()`, `MultiHorizonForecastCombiner.update()`, `_donchian_forecast()`, `_ewmac_forecast()` | Tính EWMA price volatility (span 35) và điểm dự báo Carver liên tục `[-20, +20]` (Donchian 10/20/40 + EWMAC 8/32 × FDM 1.25). |
| **Strategy** | `engines/signal_engine.py` (`L23-L303`) | `check_entry_freeze()`, `SignalEngine.update()`, `_calculate_kaufman_er()`, `log_shadow_signal()` | Tạo tín hiệu 3 kênh alpha (`DC20_BREAKOUT`, `CARVER_FC`, `PULLBACK_MID20`), tính Kaufman ER(10) và ghi `logs/shadow_signals.jsonl`. |
| **Strategy** | `engines/portfolio_allocator.py` (`L49-L312`) | `update_prices()`, `get_correlation()`, `check_correlation_conflict()`, `check_usd_cluster_cap()`, `check_sector_risk_limit()`, `compute_diversified_weights()` | Kiểm soát hạn mức ngành, đồng pha USD, ma trận tương quan trượt và trọng số danh mục. |
| **Strategy / Risk** | `engines/risk_engine.py` (`L31-L617`), `core/carver_quant.py` (`L177-L294`) | `update_account_state()`, `check_anti_streak_cooldown()`, `evaluate_order()`, `evaluate_stagnation_exit()`, `evaluate_trailing_stop()`, `CarverPositionSizer` | Quản lý Circuit Breaker / Daily Lock / Freeze, định cỡ vị thế (Carver + Max USD Risk Cap), tính S/L ban đầu, Stagnation/Friday Exit và Trailing Stop. |
| **Execution** | `live_trade.py` (`L131-L658`) | `main()` (vòng lặp chính Stage 1–4) | Điều phối quét định kỳ 30s, tự kiểm tra Live Exit DC10 (`L333-L341`), gọi đóng lệnh (`L395-L419`), dời S/L (`L424-L439`), gom `triggered_orders` và gửi lệnh (`L624-L645`). |
| **Execution** | `live_connector/mt5_connector.py` (`L217-L441`) | `check_spread_gate()`, `send_market_order()`, `modify_stop_loss()`, `close_position()`, `_log_execution_audit()` | Lọc giãn spread, khóa slippage động, chuẩn hóa lot, gửi lệnh/dời SL/đóng lệnh trên MT5, ghi `execution_audit.log`. |
| **Execution (Không dùng Live)** | `engines/execution_engine.py` (`L25-L276`) | `ExecutionEngine` (`process_order`, `on_bar_update`, `emergency_liquidate_all`) | Được khởi tạo tại `live_trade.py:224` nhưng **không hề được gọi** trong vòng lặp live (chỉ phục vụ backtest). |
| **Telemetry** | `live_trade.py` (`L112-L128`, `L563-L621`), `live_connector/telegram_notifier.py` (`L16-L163`) | `export_telemetry_state()`, `TelegramNotifier` | Ghi `dashboard/telemetry_state.json`, ghi tóm tắt chu kỳ vào `live_trade.log`, gửi cảnh báo Telegram bất đồng bộ. |

### 1.2. Timeframe vận hành & Cơ chế kích hoạt (Giải thích phát hiện D: vì sao luôn vào lệnh lúc `xx:00`)

- **Timeframe:** Mặc định là **`H1`** (`live_trade.py:87-91`, `--timeframe`, default `"H1"`).
- **Tần suất quét vòng lặp:** **`30 giây / chu kỳ`** (`live_trade.py:93-98`, `--scan-interval`, default `30`; ngủ tại `live_trade.py:649`).
- **Vì sao ~75% lệnh vào đúng giờ tròn `xx:00` (43/57 lệnh trong `execution_audit.log` chu kỳ 27/11–01/12 vào tại phút `:00`, cụ thể `xx:00:01` – `xx:00:27`):**
  1. Mỗi chu kỳ 30 giây, bot tải 3 nến H1 gần nhất (`live_trade.py:297`): `last_completed = latest_bars[-2]` (nến H1 vừa đóng) và `curr_bar = latest_bars[-1]` (nến H1 đang chạy).
  2. Khối chiến lược cốt lõi (`regime_engines[sym].update(last_completed)` và `signal_engines[sym].update(last_completed, reg_ev, pos_side)`) **CHỈ chạy 1 lần mỗi giờ** khi phát hiện nến H1 mới đã đóng: `if sym not in last_closed_bar_times or last_completed.timestamp > last_closed_bar_times[sym]:` (`live_trade.py:308-315`). Thời điểm phát hiện rơi vào chu kỳ quét đầu tiên sau mốc tròn giờ `xx:00:00` (trong khoảng 0–30 giây đầu của giờ).
  3. Hai kênh tín hiệu tạo nhiều lệnh nhất — **`CARVER_FC`** (`signal_engine.py:235-251`, chiếm >87% ứng viên trong `shadow_signals.jsonl`) và **`PULLBACK_MID20`** (`signal_engine.py:260-281`) — chỉ được tính bên trong `SignalEngine.update()` trên nến đã đóng, nên lập tức kích hoạt ở chu kỳ `xx:00:xx`.
- **Vì sao vẫn có ~25% lệnh (14/57) vào lệch khỏi phút `:00` (như `08:03`, `13:10`, `14:33`, `16:08`, `22:20`, `22:47`, `01:37`):**
  1. **Tái sử dụng tín hiệu cached trong suốt cả giờ (`live_trade.py:316-318`, `345-349`):** Trong nhánh `else` (từ `xx:00:30` đến `xx:59:30`), `sig_ev = last_signal_events.get(sym)` giữ nguyên `sig_ev.action` (`BUY`/`SELL`) từ mốc `xx:00`. Nếu lúc `xx:00` tín hiệu bị chặn bởi `SECTOR_CAP`, `CORRELATION_FILTER`, `Spread Gate`, hoặc do chính cặp đó đang có lệnh mở, thì **ngay giây phút lệnh chặn đóng giữa giờ**, tín hiệu cũ từ `xx:00` tự động xả lệnh lập tức! Bằng chứng thực tế trong `execution_audit.log`:
     - `2026-11-30 22:20:08`: `NZDUSDm` SELL cũ chốt lời trailing → **8 giây sau** (`22:20:16`) mở lại `NZDUSDm` SELL `#4264205827` từ tín hiệu cached của mốc `22:00`.
     - `2026-11-30 22:47:20`: `AUDJPYm` SELL chốt lời trailing (giải phóng slot `FX_CROSS`) → **1 giây sau** (`22:47:21`) mở `GBPJPYm` SELL `#4264446550` từ tín hiệu cached của mốc `22:00`.
  2. **Live Tick Breakout giữa giờ (`live_trade.py:350-359`):** Khi `reg_ev.is_trading_allowed == True`, nếu giá live `curr_bar.close` vượt `entry_donchian_high` hoặc thủng `entry_donchian_low` ở bất kỳ chu kỳ 30s nào, bot phát tín hiệu `DC20_BREAKOUT` ngay trong giờ.

---

## 2. LOGIC VÀO LỆNH, BỘ LỌC & DANH MỤC MÃ GIAO DỊCH

### 2.1. Ba kênh tín hiệu (Multi-Path Alpha — `engines/signal_engine.py:186-285` & `live_trade.py:342-361`)

Điều kiện tiên quyết chung: Vị thế hiện tại trên mã phải là `FLAT` (`signal_engine.py:186`, `live_trade.py:342`), không bị `ENTRY_FREEZE` (`signal_engine.py:190`, `live_trade.py:343`), và `regime.state != RegimeState.NO_TREND` (`signal_engine.py:200`, `live_trade.py:444`). Ba kênh được đánh giá tuần tự ưu tiên từ 1 → 3 (kênh sau chỉ chạy khi kênh trước trả `NONE`):

1. **Kênh 1 — `DC20_BREAKOUT` (`signal_engine.py:210-224` & live tick tại `live_trade.py:350-359`):**
   - Điều kiện bắt buộc: `regime.is_trading_allowed == True` (tức `TRENDING_BULL` hoặc `TRENDING_BEAR`: `ADX(14) >= 25.0` — riêng Metals `>= 30.0` & `ATR Ratio >= 1.2` — và `CHOP(14) < 38.2`, `regime_engine.py:203-227`).
   - **BUY:** `close > max(High[t-20 : t-1])` (`entry_channel_period = 20`).
   - **SELL:** `close < min(Low[t-20 : t-1])`.
2. **Kênh 2 — `CARVER_FC` (`signal_engine.py:235-251`):**
   - Bật: `enable_carver_fc = True` (`settings.py:61`). **KHÔNG yêu cầu `regime.is_trading_allowed`** (vẫn chạy trong trạng thái `RANGING`, chỉ cần `!= NO_TREND`).
   - Tổ hợp điểm Carver (`core/carver_quant.py:87-132`): `0.25*DC(10) + 0.35*DC(20) + 0.25*DC(40) + 0.15*EWMAC(8,32)`, nhân `fdm = 1.25`, kẹp `[-20, +20]`.
   - **BUY:** `raw_carver_fc >= 8.0` AND `ER(10) >= 0.30` AND `bar.close > donchian_mid` AND `regime.chop < 55.0`.
   - **SELL:** `raw_carver_fc <= -8.0` AND `ER(10) >= 0.30` AND `bar.close < donchian_mid` AND `regime.chop < 55.0`.
3. **Kênh 3 — `PULLBACK_MID20` (`signal_engine.py:260-281`):**
   - Bật: `enable_pullback_mid20 = True` (`settings.py:64`). **KHÔNG yêu cầu `regime.is_trading_allowed`** và **KHÔNG kiểm tra `CHOP` hay `ER`**.
   - Điều kiện xu hướng: `is_bull_trend = (regime == TRENDING_BULL) or (ADX >= 25.0 and raw_carver_fc > 3.0)`; tương tự cho bear (`raw_carver_fc < -3.0`).
   - Buffer: `pb_buffer = 0.3 * ATR(14)` (`pullback_mid_buffer_atr = 0.3`).
   - **BUY:** `is_bull_trend` AND `prev_bar.low <= donchian_mid + pb_buffer` AND `bar.close > donchian_mid` AND `bar.close > bar.open` (nến xanh).
   - **SELL:** `is_bear_trend` AND `prev_bar.high >= donchian_mid - pb_buffer` AND `bar.close < donchian_mid` AND `bar.close < bar.open` (nến đỏ).

### 2.2. Chuỗi 11 bộ lọc chặn lệnh trước khi khớp

| Thứ tự | Bộ lọc | Điều kiện chặn / Tham số hiện tại | Vị trí code |
| :-: | :--- | :--- | :--- |
| 1 | **Entry Freeze** | `timestamp.weekday() == 4 and timestamp.hour >= 18` | `signal_engine.py:23-32`, `live_trade.py:343, 448` |
| 2 | **Regime NO_TREND** | `ADX(14) < 20.0` AND `CHOP(14) > 61.8` | `regime_engine.py:194-195`, `live_trade.py:444` |
| 3 | **Daily Lock Mode** | `daily_pnl >= +300.0 USD` (chỉ áp dụng khi `daily_starting_equity <= 25,000`) | `risk_engine.py:144-149, 293`, `live_trade.py:450` |
| 4 | **Daily Freeze / Circuit Breaker** | `daily_pnl <= -180.0 USD` HOẶC `daily_dd_pct >= 3.0%` (khóa 24h) | `risk_engine.py:151-159, 277`, `live_trade.py:452` |
| 5 | **Anti-Streak Cooldown** | Khóa `12h` sau `2` lệnh thua liên tiếp trong `24h` *(thực tế đang chết do lỗi import `timedelta` — xem Mục 5)* | `live_trade.py:456-463`, `risk_engine.py:178-245`, `mt5_connector.py:194-205` |
| 6 | **Sector Risk Cap** | Tối đa `2` vị thế/ngành (`EQUITY_INDEX` được hardcode nới lên `3`) | `live_trade.py:465`, `portfolio_allocator.py:261-282` |
| 7 | **USD Cluster Cap** | Tối đa `2` vị thế FX thuần cùng chiều `LONG_USD` hoặc `SHORT_USD` | `live_trade.py:467-470`, `portfolio_allocator.py:225-259` |
| 8 | **Correlation Filter** | Chặn nếu `corr >= +0.75` (cùng chiều) hoặc `<= -0.75` (ngược chiều). Ngoại lệ: Metals vs Equity Index; `XAUUSD` ứng viên không bị `XAGUSD` đang mở chặn | `live_trade.py:227, 472`, `portfolio_allocator.py:152-203` |
| 9 | **Toxic Hours Filter** | Chặn mở mới tại giờ UTC `[2, 3, 8, 23]` (tương ứng `09:00, 10:00, 15:00, 06:00` giờ VN) | `risk_engine.py:301-309`, `settings.py:103-104` |
| 10 | **No Stacking + Carver Buffer** | Chặn nếu mã đang có vị thế; chặn nếu `abs(resolved_lots) < min_lot` hoặc nằm trong buffer 10% | `risk_engine.py:312-315, 424-425` |
| 11 | **Dynamic Spread Gate & Min Vol** | Chặn nếu `spread > max(min(2.5*median, 0.20*ATR), 1.5*baseline_median)` hoặc `volume < vol_min` | `mt5_connector.py:217-284, 301-326` |

### 2.3. Danh mục mã giao dịch & Cách chọn mã (`live_trade.py:139-147, 193-196`; `config/default_config.yaml:13-262`)

- **Cơ chế chọn mã:** Khi chạy mặc định `--symbols ALL`, bot lấy toàn bộ khóa trong `symbols:` của `default_config.yaml` (21 mã), trừ đi `system.excluded_symbols` (`live_trade.py:140-142`), sau đó kiểm tra từng mã trên sàn qua `connector.resolve_symbol(sym)` (tự động thử suffix `""`, `"m"`, `".m"`, `"_i"`, `"_x10"`, `"_x100"`, `mt5_connector.py:124-149`).
- **4 mã bị loại (`default_config.yaml:13-17`):** `EURJPY`, `USDCAD`, `USDCHF`, `DE30`.
- **17 mã active hiện tại (theo `SECTOR_MAP`, `portfolio_allocator.py:14-36`):**
  - `METALS` (2): `XAUUSD`, `XAGUSD`
  - `FX_MAJOR` (5): `EURUSD`, `GBPUSD`, `USDJPY`, `AUDUSD`, `NZDUSD`
  - `FX_CROSS` (3): `GBPJPY`, `EURGBP`, `AUDJPY`
  - `EQUITY_INDEX` (3): `US30`, `US500`, `USTEC`
  - `ENERGIES` (2): `USOIL`, `UKOIL`
  - `CRYPTO` (2): `BTCUSD`, `ETHUSD`

---

## 3. LOGIC THOÁT LỆNH — MỔ XẺ PHÁT HIỆN (B)

### 3.1. Toàn bộ các đường đóng lệnh ngoài S/L trong mã nguồn

| # | Đường đóng lệnh | Trạng thái ở Live | Điều kiện kích hoạt | Comment gửi MT5 | File + Dòng code |
| :-: | :--- | :---: | :--- | :--- | :--- |
| **1** | **Live Intra-bar Donchian-10 Reversal Exit** | **ĐANG CHẠY (MỌI 30 GIÂY)** | Khi đang `LONG`: `curr_bar.close < sig_ev.exit_donchian_low` (đáy 10 nến H1 trước). Khi đang `SHORT`: `curr_bar.close > sig_ev.exit_donchian_high` (đỉnh 10 nến H1 trước). **KHÔNG kiểm tra cờ `enable_reversal_exit`!** | `"WuWei Reversal Exit"` | `live_trade.py:333-341` (tạo `CLOSE_BUY`/`CLOSE_SELL`) → `live_trade.py:396-402` → `mt5_connector.py:404-441` |
| **2** | **Closed-bar Donchian-10 Reversal Exit (SignalEngine)** | **ĐÃ TẮT** (`enable_reversal_exit: false`) | Nếu `enable_reversal_exit == True`: nến đóng `bar.close < exit_low` (LONG) hoặc `> exit_high` (SHORT). Tuy nhiên ở live bị đường **#1** tự tính lại và ghi đè hoàn toàn! | *(Bị ghi đè bởi đường #1)* | `engines/signal_engine.py:175-183` |
| **3** | **Pre-Weekend De-risking (`FRIDAY_DERISK`)** | **ĐANG CHẠY** | `time_stop_enabled=True`, `time_stop_friday_derisk=True`, `datetime.now().weekday() == 4` (Thứ 6), `hour >= 20` (giờ local), AND `unrealized_pnl_atr < 0.5`. | `"WuWei FRIDAY_DERISK"` | `live_trade.py:405-419` → `engines/risk_engine.py:544-546` |
| **4** | **Dynamic Stagnation Time-Stop (`TIME_STOP`)** | **ĐANG CHẠY** | `time_stop_enabled=True`, `holding_hours >= 48`, `unrealized_pnl_atr < 0.5`, AND `regime_ev.adx < 20.0`. | `"WuWei TIME_STOP"` | `live_trade.py:405-419` → `engines/risk_engine.py:549-552` |
| **5** | **Circuit Breaker Emergency Liquidation** | **KHÔNG GỌI Ở LIVE** | Hàm `ExecutionEngine.emergency_liquidate_all()` có tồn tại cho backtest, nhưng `live_trade.py:279-280` khi `circuit_breaker_active=True` chỉ gửi cảnh báo Telegram và khóa mở lệnh mới (`L452-453`), **không đóng vị thế đang mở**. | *(Không phát sinh)* | `engines/execution_engine.py:210-221`, `live_trade.py:279-280` |
| **6** | **Daily Profit Target (`DAILY_LOCK_MODE`)** | **KHÔNG ĐÓNG LỆNH** | Khi `daily_pnl >= +300 USD`: chỉ chặn mở mới (`live_trade.py:450`) và siết Trailing Stop từ `1.5*ATR` xuống `1.0*ATR` (`live_trade.py:424-425`). | *(Không đóng trực tiếp)* | `engines/risk_engine.py:148-149`, `live_trade.py:424-425, 450` |
| **7** | **Đóng khi mở lệnh mới / Đóng theo Equity** | **KHÔNG TỒN TẠI** | `risk_engine.py:312-315` cấm mở thêm lệnh khi đã có vị thế (`No Stacking`). Không có cơ chế đóng lệnh theo equity hay đóng để nhường slot. | *(Không tồn tại)* | `engines/risk_engine.py:312-315` |

### 3.2. Giải thích cốt lõi: Vì sao đường đóng lệnh ngoài S/L CHỈ đóng khi đang lỗ mà KHÔNG BAO GIỜ đóng khi có lời?

Sự bất đối xứng 100% (15/15 lệnh tự đóng đều lỗ, 0/15 lệnh có lời; đồng thời 17/17 lệnh thắng đều thoát bằng Trailing S/L) là **hệ quả toán học tất yếu** từ sự tương tác của 3 cơ chế sau:

1. **Bẫy hình học ngay sau khi vào lệnh của Donchian-10 (`live_trade.py:333-341`):**
   - Các kênh vào lệnh `CARVER_FC` (`signal_engine.py:238,245`) và `PULLBACK_MID20` (`signal_engine.py:268,275`) mở lệnh **ngay tại hoặc sát đường giữa `donchian_mid`** (còn `DC20_BREAKOUT` mở tại đỉnh/đáy 20 nến).
   - Ở thời điểm mở lệnh **LONG**, `exit_donchian_low` (đáy 10 nến gần nhất) **luôn nằm thấp hơn `entry_price`**. Ở lệnh **SHORT**, `exit_donchian_high` (đỉnh 10 nến gần nhất) **luôn nằm cao hơn `entry_price`**.
   - Đặc biệt khi vào lệnh tại giữa kênh (`donchian_mid`) hoặc trong biên độ hẹp, khoảng cách từ `entry_price` tới `exit_donchian_low/high` thường **nhỏ hơn khoảng cách Hard S/L (`2.0 * ATR`)**. Do đó, khi giá đi ngược chiều ngay sau khi mở lệnh (hoặc chỉ giật râu nến nội nến trong 30 giây), `curr_bar.close` chạm `exit_donchian_low/high` **TRƯỚC KHI chạm Hard S/L** → bot lập tức cắt lỗ bằng lệnh thị trường `"WuWei Reversal Exit"` với **xác suất lỗ 100%**.
2. **Cuộc đua bị Trailing Stop thắng tuyệt đối khi lệnh có lời (`live_trade.py:424-439` vs `L333-341`):**
   - Khi một lệnh đi đúng hướng và đạt lợi nhuận `>= 1.5 * ATR`, `evaluate_trailing_stop()` (`risk_engine.py:603-615`) lập tức kéo S/L trên sàn Exness lên mức `current_price - 1.5 * ATR` (với LONG) hoặc `current_price + 1.5 * ATR` (với SHORT), sau đó liên tục nâng sát đỉnh/đáy theo từng chu kỳ 30 giây.
   - Trong một nhịp tăng/giảm kéo dài nhiều giờ, mức `Peak ± 1.5 * ATR` **hầu như luôn nằm gần giá hiện tại hơn nhiều** so với cực trị 10 giờ trước (`exit_donchian_low/high`, vốn thường nằm sâu hơn 2.5–5.0 ATR).
   - Kết quả: Khi lệnh đang có lời quay đầu điều chỉnh, **máy chủ sàn MT5 luôn khớp Trailing S/L trước** (ghi nhận lệnh thắng `[sl ...]`, giải thích **Phát hiện A: 17/17 lệnh thắng thoát bằng Trailing S/L**). Giá hầu như không bao giờ vượt qua được chốt chặn `1.5 * ATR` để đi xa tận tới `exit_donchian_low/high` trong trạng thái vẫn còn dương tiền!
   - *(Lưu ý: `live_trade.py:396-402` còn đứng TRƯỚC `evaluate_trailing_stop()` ở `L427`, nhưng Trailing S/L được đặt trực tiếp trên server broker Exness nên khớp theo từng tick mili-giây trước khi vòng lặp 30 giây của bot kịp chạy.)*
3. **Điều kiện chặn dương của `TIME_STOP` và `FRIDAY_DERISK` (`risk_engine.py:545, 551`):**
   - Cả hai rule thời gian đều ràng buộc cứng `if unrealized_pnl_atr < 0.5:` (`time_stop_min_profit_atr = 0.5`). Vì vậy mọi lệnh đã có lãi rõ ràng (`>= 0.5 ATR`) đều được miễn trừ; hai rule này về bản chất chỉ thanh lý lệnh đang lỗ hoặc giậm chân hòa vốn.

### 3.3. Đối chiếu 15 lệnh chỉ định với Log & Rule tương ứng

> **Lưu ý về khả năng truy vết log cục bộ:** `mt5_connector.py:404-441` (`close_position`) và `mt5_connector.py:382-402` (`modify_stop_loss`) **KHÔNG ghi vào `execution_audit.log`**, và `live_trade.log` (`live_trade.py:611-621`) chỉ ghi dòng tóm tắt `Scan Cycle OK`. Toàn bộ thời điểm mở + S/L ban đầu được đối chiếu trực tiếp từ `execution_audit.log`; lý do đóng lệnh chỉ được bot ghi vào trường `comment` của lệnh đóng gửi lên MT5 (`live_trade.py:400, 414, 417`) — đối chiếu qua bản sao lịch sử cục bộ đã lưu trước đó trong phiên làm việc (không gọi API sàn).

| # | Position / Ticket | Mã | Chiều & Lot | Mở lệnh (`execution_audit.log`) | S/L ban đầu | Giá đóng & Thời điểm đóng | PnL (Gross / Net) | MT5 Comment | Rule đóng thực tế & Dòng code |
| :-: | :--- | :---: | :---: | :--- | :---: | :--- | :---: | :--- | :--- |
| 1 | `4254798084` | BTCUSDm | SELL 0.03L | `11-28 19:00:02` @ `59172.62` | `60023.84` | `11-29 12:44:41` @ `59502.79` | -9.90 / -9.90 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:338-341` + `397-401` |
| 2 | `4255548415` | ETHUSDm | SELL 0.42L | `11-29 07:00:19` @ `1645.11` | `1667.51` | `11-29 12:45:42` @ `1650.04` | -2.07 / -2.07 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:338-341` + `397-401` |
| 3 | `4256089435` | BTCUSDm | SELL 0.04L | `11-29 16:00:11` @ `58642.54` | `59335.25` | `11-29 20:22:33` @ `59353.72` | -28.45 / -28.45 | `[sl 59335.25]` | **KHÔNG PHẢI BOT TỰ ĐÓNG — Chạm Hard S/L có trượt giá (+18.47 USD)** (`59353.72 > SL 59335.25`). *(Xem ghi chú dưới bảng)* |
| 4 | `4253789760` | NZDUSDm | SELL 0.07L | `11-28 02:00:03` @ `0.54620` | `0.54800` | `11-30 05:05:51` @ `0.54697` | -5.39 / -5.39 | `WuWei TIME_STOP` | **Đường #4 (Stagnation Time-Stop, giữ 51.1h ≥ 48h):** `live_trade.py:405-419` → `risk_engine.py:549-552` |
| 5 | `4260942614` | XAGUSDm | BUY 0.01L | `11-30 14:33:54` @ `44.226` | `43.1634` | `11-30 17:00:20` @ `43.769` | -22.85 / -22.85 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:334-337` + `396-401` |
| 6 | `4258420014` | US30m | BUY 0.05L | `11-30 08:03:49` @ `50937.70` | `50616.69` | `11-30 19:00:09` @ `50880.40` | -2.87 / -2.87 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:334-337` + `396-401` |
| 7 | `4261469027` | USOILm | SELL 0.01L | `11-30 16:08:40` @ `83.326` | `84.3930` | `11-30 21:21:05` @ `84.157` | -8.31 / -8.31 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:338-341` + `397-401` |
| 8 | `4260498301` | UKOILm | BUY 0.01L | `11-30 13:10:41` @ `91.474` | `90.3477` | `12-01 01:50:25` @ `90.427` | -10.47 / -10.47 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:334-337` + `396-401` |
| 9 | `4265401571` | GBPUSDm | SELL 0.11L | `12-01 01:37:22` @ `1.30346` | `1.30627` | `12-01 08:41:01` @ `1.30471` | -13.75 / -13.90 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:338-341` + `397-401` |
| 10 | `4264446550` | GBPJPYm | SELL 0.14L | `11-30 22:47:21` @ `207.980` | `208.4602` | `12-01 08:47:02` @ `208.246` | -23.34 / -24.98 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:338-341` + `397-401` *(mở từ cached signal 22:00 sau 1s)* |
| 11 | `4264205827` | NZDUSDm | SELL 0.25L | `11-30 22:20:16` @ `0.54234` | `0.54398` | `12-01 09:00:34` @ `0.54378` | -36.00 / -36.00 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:338-341` + `397-401` *(tái vào từ cached signal 22:00 sau 8s)* |
| 12 | `4264965362` | AUDJPYm | SELL 0.05L | `12-01 00:00:05` @ `105.482` | `105.8989` | `12-01 09:18:37` @ `105.774` | -9.14 / -9.21 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:338-341` + `397-401` |
| 13 | `4268587628` | EURUSDm | SELL 0.06L | `12-01 13:00:09` @ `1.08870` | `1.09044` | `12-01 14:30:55` @ `1.08976` | -6.36 / -6.36 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:338-341` + `397-401` |
| 14 | `4268587630` | GBPUSDm | SELL 0.02L | `12-01 13:00:09` @ `1.30485` | `1.30693` | `12-01 14:38:27` @ `1.30600` | -2.30 / -2.30 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:338-341` + `397-401` |
| 15 | `4264965358` | EURGBPm | SELL 0.09L | `12-01 00:00:05` @ `0.83444` | `0.83561` | `12-01 15:23:35` @ `0.83508` | -7.53 / -7.53 | `WuWei Reversal Exit` | **Đường #1 (Live DC10 Reversal):** `live_trade.py:338-341` + `397-401` |

> **Ghi chú đối chiếu số học chính xác:**
> - Trong danh sách 15 ticket trên, **13 lệnh** bị đóng bởi `WuWei Reversal Exit` (`live_trade.py:333-341` + `396-401`), **1 lệnh** (`#4253789760`) bị đóng bởi `WuWei TIME_STOP` (`risk_engine.py:549-552`), và **1 lệnh** (`#4256089435`) thực tế là chạm `[sl 59335.25]` bị trượt giá (`-28.45`).
> - Lệnh tự đóng thứ 15 thực sự trong chuỗi (khớp chính xác tổng Gross Profit **`-177.41 USD`** trong phát hiện B!) là **`#4267880307`** (`ETHUSDm` BUY `0.86L`, mở `2026-12-01 11:00:21` @ `1705.24`, SL `1662.06`, đóng `2026-12-01 22:16:56` @ `1685.32`, PnL `-17.13`, Comment: **`WuWei Reversal Exit`**). Tổng 14 lệnh `WuWei Reversal Exit` + 1 lệnh `WuWei TIME_STOP` = **`-177.41 USD`** (Gross) / **`-179.27 USD`** (Net sau swap `-1.86`).

---

## 4. STOP LOSS, TRAILING STOP & ĐỊNH CỠ KHỐI LƯỢNG — GIẢI THÍCH (A) VÀ (C)

### 4.1. Cách tính S/L ban đầu (`engines/risk_engine.py:317-338, 478-483`)

- **Công thức:** `stop_loss = current_price ∓ (sl_atr_mult * atr_n)` (BUY trừ, SELL cộng).
- **Đơn vị `atr_n` thực tế:** Lấy từ `signal.atr` = `regime.atr` (`signal_engine.py:297`), tức là **Wilder ATR(14)** tính trong `RegimeEngine` (`regime_engine.py:83-93, 116`) — **KHÔNG phải `ATR(20)`** dù `config/default_config.yaml:290` ghi `risk.atr_period: 20`.
- **Điều chỉnh theo từng nhóm mã:**
  - **Crypto (`BTC`, `ETH`):** `sl_atr_mult = crypto_sl_atr_mult = 2.2` (`risk_engine.py:323, 331-332`, `settings.py:78`).
  - **Tất cả các mã còn lại (FX, Metals, Indices, Energies):** `sl_atr_mult = stop_loss_atr_mult = 2.0` (`risk_engine.py:335`, `default_config.yaml:291`).
  - **Volatility Floor (sàn ATR):** CHỈ áp dụng cho **`XAUUSD` / `GOLD`** (`atr_floor = max(current_price * 0.003, 8.0)`, `risk_engine.py:322, 326-328`). **`XAGUSD` KHÔNG có trong điều kiện `is_metal` tại dòng 322** (chỉ kiểm tra `"XAU"` và `"GOLD"`).
- **Làm tròn gửi lên MT5:** `round(stop_loss, s_info.digits)` (`mt5_connector.py:351`); `tp = 0.0` (không đặt Take Profit cố định).

### 4.2. Cơ chế Trailing Stop (Giải thích phát hiện A: 17/17 lệnh thắng thoát bằng trailing S/L)

- **Đường thực thi thực tế ở Live:** `live_trade.py:424-439` → `risk_engine.evaluate_trailing_stop()` (`engines/risk_engine.py:556-616`) → `mt5_connector.modify_stop_loss()` (`mt5_connector.py:382-402`).
- **Lưu ý quan trọng:** Toàn bộ cấu hình `execution:` trong `default_config.yaml:310-314` (`trailing_mode: "DONCHIAN_10"`, `chandelier_atr_mult: 3.0`, `breakeven_atr_trigger: 2.0`, `breakeven_buffer_pips: 1.0`) thuộc về `ExecutionEngine` và **HOÀN TOÀN KHÔNG ĐƯỢC DÙNG Ở LIVE**.
- **Tham số Trailing Stop thực tế đang hardcode tại `live_trade.py:424-425`:**
  - **Ngưỡng kích hoạt (`activation_atr_mult`):** Lợi nhuận thả nổi `unrealized_dist >= 1.5 * ATR(14)` (chế độ thường), hoặc `>= 1.0 * ATR(14)` khi `daily_lock_mode == True`.
  - **Khoảng đệm bám đuổi (`trailing_dist_atr_mult`):** Khi đã kích hoạt, `new_sl = current_price ∓ 1.5 * ATR(14)` (chế độ thường), hoặc `∓ 1.0 * ATR(14)` khi `daily_lock_mode == True`.
  - **Bước kéo tối thiểu (`min_step`):** `max(1.0 * pip_size, s_info.trade_stops_level * s_info.point)` (`risk_engine.py:592-599`). Chỉ dời theo chiều có lợi (`new_sl > current_sl + min_step` cho LONG; `new_sl < current_sl - min_step` cho SHORT).
- **Hệ quả với phát hiện (A):**
  - Vì `activation_atr_mult == trailing_dist_atr_mult == 1.5`, ngay khi giá chạm `+1.5 * ATR`, `new_sl` lập tức nhảy thẳng từ `-2.0 * ATR` lên đúng **`entry_price` (hòa vốn)** và theo sát ngay sau giá ở khoảng cách `1.5 * ATR` (thay vì chờ `+2.0 * ATR` như thiết kế cũ).
  - Do đó, lệnh vừa vượt `+1.5 * ATR` (ví dụ `+1.6 ATR` → `new_sl` khóa `+0.1 ATR`) rồi retest nhẹ một nhịp là bị quét chốt dương ngay ở mức lãi rất nhỏ (`+0.57`, `+1.02`, `+1.45`, `+2.10`, `+2.61`, `+2.71`, `+3.60`, `+3.84`, `+4.22`, `+4.31` USD) — kéo **lời trung bình xuống chỉ còn ~11.22 USD**, dù tỷ lệ thoát bằng trailing S/L trên nhóm thắng là **100% (17/17)**.

### 4.3. Cách tính khối lượng & Giải thích phát hiện (C): Vì sao `XAGUSD`, `USOIL`, `UKOIL` lot nhỏ mà lỗ lớn

- **Không phải Fixed Dollar Risk thuần túy:** Bot đang bật `carver.enabled = true` (`default_config.yaml:318`), nên khối lượng được tính theo quy trình 3 bước tại `engines/risk_engine.py:343-446` và `core/carver_quant.py:195-294`:
  1. **Bước 1 — Carver Volatility Sizing (`carver_quant.py:224-255`):**
     $$\text{DailyCashVolTarget} = \text{Equity}_{\text{eff}} \times \frac{0.20}{\sqrt{252}} \approx \$112/\text{ngày}$$
     $$\text{VolScalar} = \frac{\text{DailyCashVolTarget}}{\sigma_{\text{price}} \times \text{ContractSize} \times \text{QuoteFX}}$$
     $$\text{RawTarget} = \text{VolScalar} \times \frac{\text{Forecast}}{10} \times \text{IDM}(1.35) \times \text{Weight}$$
     *(Sai số lớn: `risk_engine.py:408` truyền hardcode `bars_per_day=1.0` thay vì `24.0` cho nến H1, làm `VolScalar` bị thổi phồng ~$\sqrt{24} \approx 4.9\times$).*
  2. **Bước 2 — Trần rủi ro USD (`risk_engine.py:344-350, 434-442`):**
     - `risk_pct` = `0.75%` Equity (~68 USD) cho `DC20_BREAKOUT`/`CARVER_FC`, hoặc `0.35%` Equity (~31.5 USD) cho `PULLBACK_MID20`.
     - Trần USD: `max_usd_risk = min(equity * risk_pct, max_dollar_cap)` (với `max_dollar_cap = 85.0` cho FX/Metals/Indices/Energies; `45.0` cho Crypto).
     - `max_lots_by_risk = max_usd_risk / (sl_distance * contract_size * quote_fx)`, làm tròn xuống theo `lot_step` (`math.floor`).
  3. **Bước 3 — Lỗi ép sàn `spec.min_lot` (`risk_engine.py:444`):**
     ```python
     clipped_lots = float(np.clip(clipped_lots, spec.min_lot, spec.max_lot))
     ```
     **Nếu `max_lots_by_risk < spec.min_lot` (khiến `scaled_lots = 0.0`), dòng 444 ÉP NGƯỢC `0.0` LÊN `spec.min_lot` thay vì từ chối lệnh!**

- **Giải thích định lượng cho `XAGUSD`, `USOIL`, `UKOIL` (đối chiếu từ `execution_audit.log` & `default_config.yaml`):**
  - **`XAGUSDm` (`contract_size = 5,000 oz/lot`, `min_lot = 0.01`, `default_config.yaml:34, 39`):**
    - Giá trị 1 lot tối thiểu (`0.01 L`) = **50 troy oz Bạc** → mỗi `$1.00` biến động giá = **`$50.00`**.
    - Với `SL = 2.0 * ATR(14)` rơi vào `$0.925` – `$1.063`, **rủi ro tối thiểu ngay ở `0.01 L` đã là `$46.23` – `$53.13`!**
    - Thực tế: `#4260942614` (`0.01L`, `dist = 1.0626`, rủi ro S/L ban đầu **`$53.13`**) và `#4269761434` (`0.01L`, `dist = 0.9246`, chạm S/L lỗ **`-$46.25`**). Khi tín hiệu đến từ `PULLBACK_MID20` (`max_usd_risk ≈ $31.50`), `max_lots_by_risk = 0.0059 < 0.01`, nhưng `risk_engine.py:444` vẫn ép vào `0.01 L`, phá vỡ hoàn toàn giới hạn rủi ro!
  - **`USOILm` & `UKOILm` (`contract_size = 1,000 thùng/lot`, `min_lot = 0.01`, `default_config.yaml:218, 229`):**
    - `0.01 L` = **10 thùng dầu** → mỗi `$1.00` biến động giá = **`$10.00`**.
    - Với `SL = 2.0 * ATR(14)` khoảng `$1.07` – `$1.34`, rủi ro trên `0.01 L` là `$10.67` – `$13.40`, và khi Carver/cap cho phép lên `0.02 L` (`#4265861031`, `dist = 1.2211`) thì chạm S/L lỗ **`-$24.42`** (cộng swap `-1.15` = **`-$25.57`**). Cộng dồn 4 lệnh dầu lỗ liên tiếp (`-13.79`, `-8.31`, `-10.47`, `-25.57`) làm bốc hơi **`-$58.14`**.

---

## 5. KIỂM TRA LỖI KỸ THUẬT (TECHNICAL AUDIT)

### 5.1. Look-ahead Bias / Dùng nến chưa đóng & Ô nhiễm trạng thái nội nến
1. **Dùng nến H1 chưa đóng (`curr_bar`) cho thoát lệnh & vào lệnh (`live_trade.py:302, 333-341, 352-359`):**
   - `curr_bar = latest_bars[-1]` là nến H1 đang hình thành. Đường thoát `live_trade.py:334-341` cắt lệnh ngay trên râu nến chưa đóng mỗi 30 giây, và đường vào `live_trade.py:352-359` đánh breakout trên giá live chưa đóng cửa.
2. **Ô nhiễm Ma trận Tương quan bằng tick 30 giây (`live_trade.py:558`, `portfolio_allocator.py:70-90`):**
   - `allocator.update_prices(price_snapshot)` được gọi **mỗi 30 giây** với `curr_bar.close` thay vì mỗi giờ khi nến H1 đóng. Với `maxlen = lookback * 2 = 80` (`portfolio_allocator.py:76`), toàn bộ cửa sổ tương quan chỉ chứa **40 phút nhiễu 30 giây** thay vì 40 giờ nến H1!
3. **Ô nhiễm bộ ước lượng biến động Carver (`engines/risk_engine.py:356`):**
   - `self.carver_vol_estimators[symbol].update(current_price)` bị gọi lặp lại ngay bên trong `evaluate_order()` mỗi lần có tín hiệu (song song với cập nhật nến H1 đóng tại `live_trade.py:313`), bơm sai biệt giá nội nến rất nhỏ vào EWMA variance và làm sai lệch `price_vol`.

### 5.2. Sai múi giờ (Timezone Bugs)
1. **Lỗ hổng `check_entry_freeze()` (`engines/signal_engine.py:23-32`, `mt5_connector.py:181`):**
   - `mt5_connector.py:181` dùng `datetime.fromtimestamp(r["time"])` tạo `datetime` naive theo **giờ máy cục bộ (UTC+7)**.
   - `check_entry_freeze()` kiểm tra `timestamp.weekday() == 4 and timestamp.hour >= 18` như thể là UTC/Server Time.
   - **Bằng chứng thực tế từ `logs/shadow_signals.jsonl`:** Lúc `2026-11-27T23:00:00` (Thứ 6 23:00 VN = 16:00 UTC) bị chặn `ENTRY_FREEZE` sớm 2 tiếng; đúng 1 tiếng sau tại `2026-11-28T00:00:00` (Thứ 7 00:00 VN = **Thứ 6 17:00 UTC**, thị trường vẫn mở!), `weekday()` nhảy sang `5` nên `ENTRY_FREEZE` **tự mở khóa**, để lọt 5 lệnh (`USOIL`, `EURUSD`, `US500`, `BTCUSD`, `NZDUSD`) từ `00:00`–`02:00` sáng 28/11 và chạy Crypto suốt T7–CN (lỗ `-54.60 USD`).
2. **Lệch múi giờ `FRIDAY_DERISK` (`engines/risk_engine.py:544`, `live_trade.py:408`):**
   - Truyền `current_time=datetime.now()` (giờ VN UTC+7) và kiểm tra `weekday() == 4 and hour >= 20`, tức thanh lý lệnh lúc **13:00 UTC Thứ 6** (giữa cao điểm phiên Âu–Mỹ, sớm hơn 7 tiếng so với mục tiêu 20:00 UTC).
3. **Lệch múi giờ reset ngày `daily_starting_equity` (`engines/risk_engine.py:110-115`, `live_trade.py:272`):**
   - Reset `daily_starting_equity` và `daily_lock_mode`/`daily_freeze_mode` lúc `00:00` giờ VN (`17:00` UTC — ngay giữa phiên Mỹ), không khớp mốc rollover sàn `00:00` UTC.
4. *(Đối chiếu `toxic_hours` ở `risk_engine.py:303-308`: gọi `sig_time.astimezone(timezone.utc).hour` nên quy đổi đúng về UTC — khớp dữ liệu 0 lệnh tại các giờ VN 06, 09, 10, 15).*

### 5.3. Lệnh trùng / Vượt hạn mức đồng thời & Tái vào lệnh từ tín hiệu cũ
1. **Vượt `SECTOR_CAP`, `USD_CLUSTER_CAP`, `CORRELATION_FILTER` trong cùng 1 chu kỳ quét (`live_trade.py:283, 296-556, 624-644`):**
   - `open_positions` chỉ được lấy 1 lần ở `L283` trước vòng lặp `for sym in active_symbols:`. Các lệnh đạt điều kiện được dồn vào `triggered_orders` (`L512`) và chỉ gửi sau khi quét xong (`L624`). Do đó, nhiều mã cùng nhóm ngành hoặc tương quan cao (như `BTCUSD` + `ETHUSD`, `EURUSD` + `GBPUSD`, `AUDUSD` + `AUDJPY`) cùng phát tín hiệu ở mốc `xx:00` sẽ **đồng loạt qua lọt bộ lọc** vì chưa thấy nhau trong `open_positions`.
   - Bằng chứng trong `execution_audit.log` & `shadow_signals.jsonl`: 11 đợt mở trùng phút (2–4 lệnh đồng thời, ví dụ `12-01 11:00` mở 4 lệnh gồm cả `BTC+ETH` và `AUDUSD+AUDJPY`; `12-01 13:00` mở cùng lúc `EURUSD+GBPUSD`), và xuất hiện 76 dòng log `FX_MAJOR already has 3 active positions (Max: 2)`.
2. **Tái vào lệnh ngay lập tức từ `sig_ev` cached (`live_trade.py:316-318, 345-349`):**
   - Vì `last_signal_events[sym]` không bị xóa sau khi đã khớp hoặc khi vị thế đóng, bất cứ khi nào một lệnh vừa đóng giữa giờ (hoặc nhả slot sector), bot tái kích hoạt ngay tín hiệu cũ của đầu giờ (chứng minh qua `#4264205827` NZDUSD mở lại sau 8 giây lỗ `-36.00`, và `#4264446550` GBPJPY mở sau 1 giây lỗ `-24.98`).

### 5.4. Lỗi chết âm thầm (Silent Failures) & Xung đột Rule giữa các chiến lược
1. **Anti-Streak Cooldown chết 100% do thiếu `import timedelta` (`live_connector/mt5_connector.py:11, 199-205`):**
   - File `mt5_connector.py` chỉ `from datetime import datetime`, **KHÔNG import `timedelta`**.
   - Hàm `get_recent_closed_deals()` tại dòng 199 gọi `datetime.now() - timedelta(hours=hours)` → ném `NameError` bị `except Exception: return []` nuốt sạch trên **mọi chu kỳ quét**!
   - Đồng thời `AccountSnapshot` (`core/types.py:144-159`) không có trường `recent_closed_deals`, nên lần kiểm tra thứ hai trong `risk_engine.py:268` cũng luôn nhận `None`. Kết quả: **0 lần `ASSET_COOLDOWN` hoạt động trên toàn bộ lịch sử shadow log**.
2. **Xung đột `enable_reversal_exit: false` vs `live_trade.py:333-341`:**
   - Cờ tắt reversal exit trong YAML/settings chỉ ảnh hưởng `SignalEngine.update()`, còn `live_trade.py` tự viết cứng khối thoát DC10 live không đọc cờ này.
3. **Xung đột `CARVER_FC` / `PULLBACK_MID20` vs `RegimeEngine` (Metals Whipsaw Filter):**
   - `RegimeEngine._classify_regime()` (`regime_engine.py:203-206`) thiết kế riêng bộ lọc chống whipsaw phiên Âu–Mỹ cho `XAUUSD`/`XAGUSD` (`ADX >= 30.0` & `ATR Ratio >= 1.2`), trả `RANGING, is_trading_allowed=False` nếu không đạt.
   - Tuy nhiên `CARVER_FC` (`signal_engine.py:235-251`) và `PULLBACK_MID20` (`signal_engine.py:260-281`) chỉ kiểm tra `regime.state != NO_TREND`, tức **vẫn vào lệnh bình thường trong `RANGING`**, vô hiệu hóa hoàn toàn bộ lọc `CHOP < 38.2` và Metals Whipsaw Filter (giải thích vì sao `XAGUSD` vẫn vào lệnh thua giữa phiên Âu–Mỹ).
4. **Xung đột giữa cấu hình `execution:` (`ExecutionEngine`) và logic thực thi Live:**
   - `default_config.yaml:310-314` cấu hình `trailing_mode: "DONCHIAN_10"`, `breakeven_atr_trigger: 2.0`, nhưng `live_trade.py:224` tạo `execution_engine` rồi bỏ không; thay vào đó `live_trade.py:424-434` gọi `risk_engine.evaluate_trailing_stop()` với ngưỡng hardcode `1.5 * ATR`.
5. **Xung đột `risk.atr_period: 20` vs `regime.atr_period: 14`:**
   - S/L và Trailing thực tế dùng `ATR(14)` từ `RegimeEngine`, còn `risk.atr_period: 20` (`default_config.yaml:290`) là tham số chết.

### 5.5. Danh sách các tham số Hardcode đáng chú ý trong code
- `live_trade.py:227`: `correlation_lookback=40, max_correlation_threshold=0.75` (ghi đè mặc định `0.65` của `PortfolioAllocator`).
- `live_trade.py:235`: warmup `count=60` nến.
- `live_trade.py:424-425`: `trail_act_mult = 1.0 / 1.5`, `trail_dist_mult = 1.0 / 1.5`.
- `live_trade.py:451, 453`: Chuỗi hiển thị hardcode `($120)` và `(-$96)` dù config là `300.0` và `180.0`.
- `live_trade.py:465` & `portfolio_allocator.py:275`: `max_positions_per_sector=2`, hardcode riêng `3` cho `EQUITY_INDEX` (trong khi banner `live_trade.py:169` vẫn ghi `Equity Cap <= 2`).
- `risk_engine.py:28, 144, 154, 159`: `MAX_USD_RISK_PER_TRADE = 50.0` (fallback), `is_live_scale <= 25000.0`, phạt Circuit Breaker `24` giờ.
- `risk_engine.py:327, 360`: Gold volatility floor `max(current_price * 0.003, 8.0)`.
- `risk_engine.py:408`: `bars_per_day=1.0` (sai đơn vị cho H1).
- `risk_engine.py:544, 551`: `FRIDAY_DERISK` hour `>= 20`, `TIME_STOP` `adx < 20.0`.
- `signal_engine.py:20, 238, 245, 265-266`: `ENTRY_FREEZE_HOUR = 18`, `chop < 55.0` cho `CARVER_FC`, `raw_carver_fc > 3.0 / < -3.0` cho `PULLBACK_MID20`.
- `regime_engine.py:203, 205`: Metals `target_adx = 30.0`, `atr_ratio < 1.2`.
- `carver_quant.py:87-92, 107-116, 173, 219`: Trọng số `0.25/0.35/0.25/0.15`, chu kỳ `10/20/40` & `EWMAC(8,32)` scalar `5.3`, sàn deleveraging `0.2`.
- `mt5_connector.py:38, 246-278, 342-343, 429`: `magic=260999`, `baseline_median` spread từng nhóm, hệ số `2.5x median` / `0.20x ATR` / `1.5x baseline`, deviation guard `5% SL` kẹp `[10, 80]`, close deviation `25`.

---

## 6. DANH SÁCH NGUYÊN NHÂN NGHI NGỜ (XẾP THEO MỨC ẢNH HƯỞNG TỚI PNL)

| Hạng | Nguyên nhân nghi ngờ | Mức độ ảnh hưởng định lượng (27/11 – 01/12) | Vị trí code gốc |
| :-: | :--- | :--- | :--- |
| **1** | **Lỗi `live_trade.py` bỏ qua cờ `enable_reversal_exit: false` và tự đóng lệnh trên tick nội nến DC10 (`WuWei Reversal Exit`)** | **Cực lớn: -173.88 USD** (14/14 lệnh thua, Win Rate **0.0%**; chiếm ~85% tổng mức lỗ cả chu kỳ và giải thích trực tiếp phát hiện B) | `live_trade.py:333-341`, `live_trade.py:395-402` |
| **2** | **Trailing Stop kích hoạt quá sớm & bám quá sát (`1.5 * ATR` cho cả kích hoạt lẫn khoảng đệm)** | **Rất lớn (cắt cụt vế thắng):** Ép 17/17 lệnh thắng chốt non ở trung bình chỉ **+10.62 – +11.22 USD** (so với Avg Loss S/L **-23.7 USD**), làm Payoff Ratio tụt xuống **0.64–0.69** (giải thích phát hiện A) | `live_trade.py:424-434`, `engines/risk_engine.py:588-615` |
| **3** | **Ép sàn `np.clip(..., spec.min_lot)` + `contract_size` lớn trên `XAGUSD` (5,000) & `USOIL`/`UKOIL` (1,000) + lỗi `bars_per_day=1.0` ở Carver Sizer** | **Lớn: -127.24 USD** riêng trên `XAGUSD` (-69.10), `USOIL` (-47.67), `UKOIL` (-10.47); 0.01 lot `XAGUSD` đã mang rủi ro 46–53 USD vượt trần Pullback (giải thích phát hiện C) | `engines/risk_engine.py:408, 434-444`, `config/default_config.yaml:34, 218, 229` |
| **4** | **Lỗ hổng `sig_ev` cached suốt cả giờ + Batch execution bỏ qua `SECTOR_CAP`/`CORRELATION_FILTER` trong cùng chu kỳ quét** | **Lớn (~-80 đến -110 USD gián tiếp):** Gây tái vào lệnh ngay 1–8 giây sau khi đóng (`NZDUSD -36.00`, `GBPJPY -24.98`) và mở đồng thời các cặp đồng pha (`BTC+ETH`, `EURUSD+GBPUSD`) nhân đôi rủi ro phiên Âu–Mỹ | `live_trade.py:283, 316-318, 345-349, 512, 624-644` |
| **5** | **Kênh `CARVER_FC` & `PULLBACK_MID20` bỏ qua `RegimeEngine.is_trading_allowed` (CHOP < 38.2 & Metals Whipsaw Filter)** | **Trung bình – Lớn:** Cho phép vào lệnh liên tục trong vùng `RANGING` phiên Âu–Mỹ (kể cả trên `XAGUSD` và FX), tạo hàng loạt lệnh mua đỉnh / bán đáy rồi bị DC10 hoặc S/L quét | `engines/signal_engine.py:235-281`, `engines/regime_engine.py:203-217` |
| **6** | **Lỗi lệch múi giờ `ENTRY_FREEZE` (UTC+7 vs UTC) mở khóa sớm lúc 00:00 T7 VN (17:00 T6 UTC) & chạy Crypto cuối tuần** | **Trung bình: -54.60 USD** (7 lệnh đóng cuối tuần 28–29/11) + để lọt 5 lệnh sát giờ đóng cửa tuần (`00:00–02:00` ngày 28/11, trong đó `USOIL -13.79` và `NZDUSD -5.39 TIME_STOP`) | `engines/signal_engine.py:23-32`, `live_connector/mt5_connector.py:181` |
| **7** | **Anti-Streak Cooldown chết 100% do thiếu `import timedelta` trong `mt5_connector.py`** | **Trung bình:** Không thể khóa các mã đang bị cưa chân bàn sau 2 lệnh thua liên tiếp (`EURGBP`, `USOIL`, `GBPJPY`, `BTCUSD`, `ETHUSD`) | `live_connector/mt5_connector.py:11, 199-205`, `engines/risk_engine.py:264-274` |
| **8** | **Ô nhiễm ma trận tương quan 30s (`allocator.update_prices` gọi mỗi 30s) & ô nhiễm `carver_vol_estimators` nội nến** | **Thấp – Trung bình (nhiễu lọc & định cỡ):** Tương quan chỉ phản ánh 40 phút tick thay vì 40 giờ H1; `price_vol` bị kéo thấp giả tạo trong phiên | `live_trade.py:558`, `engines/risk_engine.py:356` |
| **9** | **Đường `TIME_STOP` đóng lệnh trì trệ (`#4253789760`) & thiếu log cục bộ cho sự kiện đóng lệnh / dời S/L** | **Thấp: -5.39 USD** (1 lệnh); gây mù dữ liệu khi kiểm toán từ file log cục bộ | `engines/risk_engine.py:549-552`, `live_connector/mt5_connector.py:382-441` |
