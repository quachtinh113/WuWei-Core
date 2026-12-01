import sys
from datetime import datetime
import pandas as pd
import MetaTrader5 as mt5

if not mt5.initialize():
    print("Failed to initialize MT5")
    sys.exit(1)

from_date = datetime(2026, 11, 23, 0, 0, 0)
to_date = datetime(2026, 11, 27, 23, 59, 59)

deals = mt5.history_deals_get(from_date, to_date)
closed_deals = [d for d in deals if d.entry == 1]

records = []
for d in closed_deals:
    comm_low = d.comment.lower()
    if "[sl" in comm_low:
        exit_type = "TRAILING_OR_SL"
    elif "reversal" in comm_low:
        exit_type = "REVERSAL"
    elif "time" in comm_low or "stagnation" in comm_low or "derisk" in comm_low:
        exit_type = "TIME_STOP"
    else:
        exit_type = "OTHER"

    records.append({
        "ticket": d.ticket,
        "order": d.order,
        "symbol": d.symbol,
        "volume": d.volume,
        "price": d.price,
        "profit": d.profit,
        "swap": d.swap,
        "commission": d.commission,
        "net": d.profit + d.commission + d.swap,
        "time": datetime.fromtimestamp(d.time),
        "comment": d.comment,
        "exit_type": exit_type
    })

df = pd.DataFrame(records)

print(f"=== TỔNG QUAN HIỆU SUẤT GIAO DỊCH TUẦN 47 (23/11 - 27/11/2026) ===")
print(f"Tổng số lệnh đã đóng: {len(df)}")
print(f"Tổng Lợi nhuận Ròng đã chốt (Realized Net PnL): ${df['net'].sum():.2f} USD")
wins = df[df['net'] > 0]
losses = df[df['net'] < 0]
breakevens = df[df['net'] == 0]

print(f"Lệnh thắng: {len(wins)} ({len(wins)/len(df)*100:.1f}%)")
print(f"Lệnh thua: {len(losses)} ({len(losses)/len(df)*100:.1f}%)")
print(f"Lệnh hòa: {len(breakevens)}")

gross_win = wins['net'].sum() if len(wins) > 0 else 0.0
gross_loss = abs(losses['net'].sum()) if len(losses) > 0 else 0.0
avg_win = wins['net'].mean() if len(wins) > 0 else 0.0
avg_loss = losses['net'].mean() if len(losses) > 0 else 0.0
payoff = avg_win / abs(avg_loss) if avg_loss != 0 else 0.0
profit_factor = gross_win / gross_loss if gross_loss > 0 else 0.0

print(f"Tổng tiền thắng (Gross Profit): +${gross_win:.2f} USD")
print(f"Tổng tiền thua (Gross Loss): -${gross_loss:.2f} USD")
print(f"Lãi trung bình / lệnh thắng (Avg Win): +${avg_win:.2f} USD")
print(f"Lỗ trung bình / lệnh thua (Avg Loss): -${abs(avg_loss):.2f} USD")
print(f"Tỷ lệ Lời/Lỗ (Payoff Ratio): {payoff:.2f}")
print(f"Hệ số Lợi Nhuận (Profit Factor): {profit_factor:.2f}")

print("\n=== PHÂN TÍCH THEO CƠ CHẾ THOÁT LỆNH (EXIT MECHANISM) ===")
for etype, group in df.groupby('exit_type'):
    g_wins = group[group['net'] > 0]
    g_losses = group[group['net'] < 0]
    w_sum = g_wins['net'].sum() if len(g_wins) > 0 else 0.0
    l_sum = g_losses['net'].sum() if len(g_losses) > 0 else 0.0
    w_mean = g_wins['net'].mean() if len(g_wins) > 0 else 0.0
    l_mean = g_losses['net'].mean() if len(g_losses) > 0 else 0.0
    print(f"[{etype}] Lệnh: {len(group)} | Net: ${group['net'].sum():.2f} USD | WinRate: {len(g_wins)/len(group)*100:.1f}% | AvgWin: +${w_mean:.2f} | AvgLoss: -${abs(l_mean):.2f}")

print("\n=== PHÂN TÍCH THEO CẶP TIỀN / SẢN PHẨM ===")
sym_summary = df.groupby('symbol').agg(
    trades=('net', 'count'),
    net_pnl=('net', 'sum'),
    gross_win=('net', lambda s: s[s > 0].sum()),
    gross_loss=('net', lambda s: abs(s[s < 0].sum())),
    wins=('net', lambda s: (s > 0).sum()),
    losses=('net', lambda s: (s < 0).sum()),
).reset_index()
sym_summary['win_rate'] = (sym_summary['wins'] / sym_summary['trades'] * 100).round(1)
sym_summary['net_pnl'] = sym_summary['net_pnl'].round(2)
sym_summary['profit_factor'] = (sym_summary['gross_win'] / sym_summary['gross_loss'].replace(0, 1e-6)).round(2)
sym_summary = sym_summary.sort_values(by='net_pnl', ascending=False)
print(sym_summary[['symbol', 'trades', 'win_rate', 'net_pnl', 'gross_win', 'gross_loss', 'profit_factor']].to_string(index=False))

# Đọc vị thế đang mở
positions = mt5.positions_get()
print(f"\n=== VỊ THẾ ĐANG MỞ HIỆN TẠI ({len(positions) if positions else 0} LỆNH) ===")
open_pnl = 0.0
if positions:
    for p in positions:
        open_pnl += p.profit
        print(f"Symbol: {p.symbol:8s} | Side: {'BUY' if p.type==0 else 'SELL':4s} | Vol: {p.volume:.2f}L | Open: {p.price_open:.5f} | Current: {p.price_current:.5f} | SL: {p.sl:.5f} | Profit: ${p.profit:+.2f} USD | Comment: {p.comment}")
print(f"Tổng Lãi Thả Nổi (Floating PnL): ${open_pnl:+.2f} USD")

acc = mt5.account_info()
print(f"\n=== KẾT TOÁN TỔNG THỂ TÀI KHOẢN ===")
print(f"Balance: ${acc.balance:.2f} USD")
print(f"Equity: ${acc.equity:.2f} USD")
print(f"Tổng PnL thực tế Tuần này (Realized + Floating): ${df['net'].sum() + open_pnl:+.2f} USD")

mt5.shutdown()
