import json
from collections import Counter
from datetime import datetime
import pandas as pd

log_path = "logs/shadow_signals.jsonl"

records = []
with open(log_path, "r", encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except Exception:
            pass

df_shadow = pd.DataFrame(records)
print(f"Tổng số Shadow Signals đã ghi nhận: {len(df_shadow)}")

if not df_shadow.empty:
    df_shadow['dt'] = pd.to_datetime(df_shadow['timestamp'], format='ISO8601', utc=True)
    # Lọc cho tuần này (từ 23/11/2026 UTC)
    df_w47 = df_shadow[df_shadow['dt'] >= '2026-11-23T00:00:00Z']
    print(f"Số Shadow Signals phát sinh trong Tuần 47 (từ 23/11): {len(df_w47)}")

    print("\n--- PHÂN BỔ THEO BỘ LỌC CHẶN (BLOCKED BY) ---")
    print(df_w47['blocked_by'].value_counts())

    print("\n--- PHÂN BỔ THEO KÊNH TÍN HIỆU (CANDIDATE CHANNEL) ---")
    print(df_w47['candidate_channel'].value_counts())

    print("\n--- PHÂN BỔ THEO CẶP TIỀN / SẢN PHẨM ---")
    print(df_w47['symbol'].value_counts().head(10))

    print("\n--- CHI TIẾT CÁC LÝ DO BỊ CHẶN PHỔ BIẾN NHẤT ---")
    for b_by, grp in df_w47.groupby('blocked_by'):
        print(f"\n[Bộ lọc: {b_by}] ({len(grp)} tín hiệu)")
        top_reasons = grp['reason'].value_counts().head(3)
        for r, cnt in top_reasons.items():
            print(f"  - {cnt} lần: {r[:100]}")
