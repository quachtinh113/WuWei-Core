"""
WuWei Core - Portfolio Allocator & Correlation Clustering Engine
Based on Robert Carver (pysystemtrade) & Risk Parity / Cluster Allocation
"""
from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple
import numpy as np
import pandas as pd

from core.types import Position, PositionSide


SECTOR_MAP: Dict[str, str] = {
    "XAUUSD": "METALS",
    "XAGUSD": "METALS",
    "EURUSD": "FX_MAJOR",
    "GBPUSD": "FX_MAJOR",
    "USDJPY": "FX_MAJOR",
    "AUDUSD": "FX_MAJOR",
    "USDCAD": "FX_MAJOR",
    "USDCHF": "FX_MAJOR",
    "NZDUSD": "FX_MAJOR",
    "EURJPY": "FX_CROSS",
    "GBPJPY": "FX_CROSS",
    "EURGBP": "FX_CROSS",
    "AUDJPY": "FX_CROSS",
    "US30": "EQUITY_INDEX",
    "US500": "EQUITY_INDEX",
    "USTEC": "EQUITY_INDEX",
    "DE30": "EQUITY_INDEX",
    "USOIL": "ENERGIES",
    "UKOIL": "ENERGIES",
    "BTCUSD": "CRYPTO",
    "ETHUSD": "CRYPTO",
}

# Hạn mức rủi ro tối đa cho từng nhóm ngành (% trên tổng danh mục)
SECTOR_MAX_RISK_CAPS: Dict[str, float] = {
    "METALS": 0.25,
    "FX_MAJOR": 0.30,
    "FX_CROSS": 0.20,
    "EQUITY_INDEX": 0.25,
    "ENERGIES": 0.20,
    "CRYPTO": 0.15,
}


class PortfolioAllocator:
    """
    Quản lý phân bổ danh mục định lượng đa tài sản:
    1. Tính toán ma trận tương quan trượt (Rolling Correlation Matrix).
    2. Chống dồn cược (De-correlation filter): Ngăn chặn mở 2 vị thế cùng chiều trên các cặp có tương quan >= 0.75.
    3. Kiểm soát hạn mức theo nhóm ngành (Sector Risk Cap): Đảm bảo không vượt quá hạn mức rủi ro nhóm.
    4. Tính toán trọng số danh mục động (Risk-Weighted Instrument Allocation).
    """

    def __init__(
        self,
        symbols: List[str],
        correlation_lookback: int = 40,
        max_correlation_threshold: float = 0.65,
    ):
        self.symbols = symbols
        self.lookback = correlation_lookback
        self.max_corr = max_correlation_threshold
        self.corr_matrix: pd.DataFrame = pd.DataFrame()
        self.price_history: Dict[str, List[float]] = {s: [] for s in symbols}

    def update_prices(self, price_snapshot: Dict[str, float]) -> None:
        """Cập nhật chuỗi giá đóng cửa gần nhất để tính toán tỷ suất sinh lời"""
        for sym, price in price_snapshot.items():
            if sym not in self.price_history:
                self.price_history[sym] = []
            self.price_history[sym].append(price)
            if len(self.price_history[sym]) > self.lookback * 2:
                self.price_history[sym].pop(0)

        # Tính toán ma trận tương quan nếu có đủ dữ liệu
        valid_series = {}
        for sym, prices in self.price_history.items():
            if len(prices) >= 15:
                s = pd.Series(prices)
                returns = s.pct_change().dropna()
                if len(returns) > 5 and returns.std() > 1e-6:
                    valid_series[sym] = returns

        if len(valid_series) >= 2:
            df_returns = pd.DataFrame(valid_series)
            self.corr_matrix = df_returns.corr()

    def get_correlation(self, sym_a: str, sym_b: str) -> float:
        """
        Lấy hệ số tương quan giữa 2 cặp tài sản.
        Nếu ma trận trượt chưa đủ nến (Cold-Start), sử dụng ma trận tương quan cấu trúc tiền tệ:
        - Các cặp có USD ở vế sau (EURUSD, GBPUSD, AUDUSD, NZDUSD): +0.85
        - Các cặp có USD ở vế trước (USDCAD, USDJPY, USDCHF): +0.80
        - Một cặp USD vế trước & một cặp USD vế sau: -0.85 (Tương quan nghịch đảo mạnh)
        """
        if (
            not self.corr_matrix.empty
            and sym_a in self.corr_matrix.columns
            and sym_b in self.corr_matrix.columns
        ):
            val = self.corr_matrix.loc[sym_a, sym_b]
            if not np.isnan(val):
                return float(val)

        sec_a = SECTOR_MAP.get(sym_a, "OTHER")
        sec_b = SECTOR_MAP.get(sym_b, "OTHER")

        # 1. Xử lý chuyên sâu cấu trúc tương quan Forex (USD Exposure)
        is_fx_a = "FX" in sec_a
        is_fx_b = "FX" in sec_b

        if is_fx_a and is_fx_b:
            clean_a = sym_a.replace("m", "").replace("_", "").upper()
            clean_b = sym_b.replace("m", "").replace("_", "").upper()

            a_quote_usd = clean_a.endswith("USD")  # EURUSD, GBPUSD, AUDUSD, NZDUSD
            a_base_usd = clean_a.startswith("USD")  # USDCAD, USDJPY, USDCHF

            b_quote_usd = clean_b.endswith("USD")
            b_base_usd = clean_b.startswith("USD")

            if a_quote_usd and b_quote_usd:
                return 0.85
            if a_base_usd and b_base_usd:
                return 0.80
            if (a_quote_usd and b_base_usd) or (a_base_usd and b_quote_usd):
                return -0.85

            # Cặp chéo cùng rổ định giá (ví dụ EURJPY và GBPJPY)
            if clean_a[-3:] == clean_b[-3:]:
                return 0.75
            return 0.60

        # 2. Xử lý các nhóm ngành khác
        if sec_a == sec_b:
            if sec_a == "ENERGIES":
                return 0.90
            if sec_a == "EQUITY_INDEX":
                return 0.85
            if sec_a == "METALS":
                return 0.80
            if sec_a == "CRYPTO":
                return 0.80
            return 0.60

        return 0.15

    def check_correlation_conflict(
        self,
        candidate_symbol: str,
        candidate_side: str,  # "BUY" hoặc "SELL"
        open_positions: Dict[str, Position],
    ) -> Tuple[bool, Optional[str]]:
        """
        Kiểm tra xem có bị xung đột tương quan quá mức với vị thế đang mở không:
        Nếu một cặp có tương quan >= max_corr đang mở cùng chiều -> Từ chối để chống dồn rủi ro.
        Nếu có tương quan <= -max_corr đang mở ngược chiều -> Cùng bản chất dồn cược, từ chối.
        """
        pos_items = open_positions.items() if isinstance(open_positions, dict) else [(p.symbol, p) for p in open_positions]
        for sym, pos in pos_items:
            if sym == candidate_symbol or pos.side == PositionSide.FLAT:
                continue

            clean_cand = candidate_symbol.replace("m", "").replace("_", "").upper()
            clean_sym = sym.replace("m", "").replace("_", "").upper()
            sec_cand = SECTOR_MAP.get(candidate_symbol, SECTOR_MAP.get(clean_cand, "OTHER"))
            sec_open = SECTOR_MAP.get(sym, SECTOR_MAP.get(clean_sym, "OTHER"))

            # Ngoại lệ định lượng: Tách riêng Kim loại quý (XAUUSD, XAGUSD) khỏi nhóm Chỉ số (EQUITY_INDEX)
            # Tránh tương quan thống kê ngắn hạn (spurious correlation) chặn đứng tín hiệu phòng hộ vĩ mô của Vàng
            is_metal = (sec_cand == "METALS" or sec_open == "METALS" or
                        clean_cand in ("XAUUSD", "GOLD", "XAGUSD") or clean_sym in ("XAUUSD", "GOLD", "XAGUSD"))
            is_index = (sec_cand == "EQUITY_INDEX" or sec_open == "EQUITY_INDEX" or
                        any(k in clean_cand or k in clean_sym for k in ("US30", "US500", "USTEC", "DE30")))
            if is_metal and is_index:
                continue

            # Ngoại lệ định lượng ưu tiên: XAUUSD (Vàng) là tài sản xu hướng hàng đầu - Không để XAGUSD (Bạc) phong tỏa Vàng
            if clean_cand in ("XAUUSD", "GOLD") and clean_sym in ("XAGUSD", "SILVER"):
                continue

            pos_side_str = "BUY" if pos.side == PositionSide.LONG else "SELL"
            corr = self.get_correlation(candidate_symbol, sym)

            # Cùng chiều và tương quan thuận cao (>= max_corr)
            if candidate_side == pos_side_str and corr >= self.max_corr:
                return True, (
                    f"Cluster Concentration Risk: {candidate_symbol} ({candidate_side}) has high positive correlation "
                    f"({corr:+.2f} >= {self.max_corr:.2f}) with open position {sym} ({pos_side_str})"
                )

            # Ngược chiều nhưng tương quan nghịch cao (<= -max_corr) -> Thực chất là cùng chiều phơi nhiễm vĩ mô
            if candidate_side != pos_side_str and corr <= -self.max_corr:
                return True, (
                    f"Cluster Concentration Risk: {candidate_symbol} ({candidate_side}) has high inverse correlation "
                    f"({corr:+.2f} <= -{self.max_corr:.2f}) with open position {sym} ({pos_side_str})"
                )

        return False, None

    @staticmethod
    def get_usd_direction(symbol: str, side: str) -> str:
        """
        Xác định hướng phơi nhiễm ròng USD của vị thế FX:
        - Cặp có USD làm đồng yết giá (Base): USDJPY, USDCAD, USDCHF
            + BUY: LONG_USD | SELL: SHORT_USD
        - Cặp có USD làm đồng định giá (Quote): EURUSD, GBPUSD, AUDUSD, NZDUSD
            + BUY: SHORT_USD | SELL: LONG_USD
        - Cặp chéo hoặc phi FX: NEUTRAL
        """
        clean = symbol.replace("m", "").replace("_", "").upper()
        norm_side = side.upper()
        if clean.startswith("USD"):
            return "LONG_USD" if norm_side in ("BUY", "LONG") else "SHORT_USD"
        elif clean.endswith("USD"):
            # Lưu ý chỉ áp dụng cho nhóm FX, không tính Crypto/Vàng vào rổ FX USD
            if any(clean.startswith(fx_p) for fx_p in ("EUR", "GBP", "AUD", "NZD", "CAD", "CHF")):
                return "SHORT_USD" if norm_side in ("BUY", "LONG") else "LONG_USD"
        return "NEUTRAL"

    def check_usd_cluster_cap(
        self,
        candidate_symbol: str,
        candidate_side: str,
        open_positions: Dict[str, Position],
        max_usd_positions: int = 2
    ) -> Tuple[bool, Optional[str]]:
        """
        Kiểm soát phơi nhiễm đồng pha USD (USD Cluster Exposure Cap):
        Không cho phép mở quá max_usd_positions (mặc định 2) vị thế FX cùng chiều USD.
        """
        target_dir = self.get_usd_direction(candidate_symbol, candidate_side)
        if target_dir == "NEUTRAL":
            return False, None

        same_dir_count = 0
        matching_symbols = []
        pos_items = open_positions.items() if isinstance(open_positions, dict) else [(p.symbol, p) for p in open_positions]
        for sym, pos in pos_items:
            if sym == candidate_symbol or pos.side == PositionSide.FLAT:
                continue
            pos_side_str = "BUY" if pos.side == PositionSide.LONG else "SELL"
            pos_dir = self.get_usd_direction(sym, pos_side_str)
            if pos_dir == target_dir:
                same_dir_count += 1
                matching_symbols.append(f"{sym} ({pos_side_str})")

        if same_dir_count >= max_usd_positions:
            return True, (
                f"USD_CLUSTER_CAP: Already {same_dir_count} active FX positions with {target_dir} "
                f"[{', '.join(matching_symbols)}] (Max allowed: {max_usd_positions}). "
                f"Candidate: {candidate_symbol} ({candidate_side})"
            )

        return False, None

    def check_sector_risk_limit(
        self,
        candidate_symbol: str,
        open_positions: Dict[str, Position],
        max_positions_per_sector: int = 2,
    ) -> Tuple[bool, Optional[str]]:
        """Kiểm soát số lượng vị thế tối đa cho phép trong cùng 1 nhóm ngành"""
        target_sector = SECTOR_MAP.get(candidate_symbol, "OTHER")
        current_sector_count = sum(
            1 for s, p in open_positions.items()
            if p.side != PositionSide.FLAT and SECTOR_MAP.get(s) == target_sector
        )

        # Cho phép EQUITY_INDEX tối đa 3 vị thế để khai phóng đồng pha US30, USTEC, US50
        effective_max = 3 if target_sector == "EQUITY_INDEX" else max_positions_per_sector
        if current_sector_count >= effective_max:
            return True, (
                f"Sector Cap Exceeded: {target_sector} already has {current_sector_count} "
                f"active positions (Max: {effective_max})"
            )

        return False, None

    def compute_diversified_weights(
        self,
        active_symbols: List[str],
        open_positions: Dict[str, Position],
    ) -> Dict[str, float]:
        """
        Tính trọng số đa dạng hóa Robert Carver cho từng tài sản.
        Tài sản thuộc nhóm ngành có ít vị thế sẽ nhận tỷ trọng cao hơn.
        """
        total = len(active_symbols)
        if total == 0:
            return {}

        base_weight = 1.0 / total
        weights: Dict[str, float] = {}

        sector_counts: Dict[str, int] = {}
        for s in active_symbols:
            sec = SECTOR_MAP.get(s, "OTHER")
            sector_counts[sec] = sector_counts.get(sec, 0) + 1

        for s in active_symbols:
            sec = SECTOR_MAP.get(s, "OTHER")
            cap = SECTOR_MAX_RISK_CAPS.get(sec, 0.20)
            sec_n = max(sector_counts.get(sec, 1), 1)
            # Trọng số được giới hạn không vượt quá cap / số lượng tài sản trong nhóm
            w = min(base_weight, cap / sec_n)
            weights[s] = max(w, 0.01)

        # Chuẩn hóa về tổng = 1.0
        sum_w = sum(weights.values())
        if sum_w > 0:
            weights = {k: v / sum_w for k, v in weights.items()}

        return weights
