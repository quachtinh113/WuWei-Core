import sys
from datetime import datetime, timedelta
import pandas as pd
import MetaTrader5 as mt5

if not mt5.initialize():
    print("Failed to initialize MT5")
    sys.exit(1)

now = datetime.now()
account = mt5.account_info()
print(f"Time: {now}")
print(f"Account: {account.login} | Balance: {account.balance:.2f} | Equity: {account.equity:.2f} | Margin Free: {account.margin_free:.2f}")

periods = [
    ("Tuần này (Từ T2 23/11/2026)", datetime(2026, 11, 23, 0, 0, 0)),
    ("7 Ngày gần nhất", now - timedelta(days=7)),
    ("Tháng 11/2026 (Từ 01/11/2026)", datetime(2026, 11, 1, 0, 0, 0))
]

for label, start_dt in periods:
    deals = mt5.history_deals_get(start_dt, now)
    if not deals:
        print(f"\n=== {label} ===: Không có deal nào")
        continue
    
    closed = [d for d in deals if d.entry == 1]
    df = pd.DataFrame([{
        "ticket": d.ticket,
        "symbol": d.symbol,
        "volume": d.volume,
        "profit": d.profit,
        "swap": d.swap,
        "commission": d.commission,
        "net": d.profit + d.swap + d.commission,
        "time": datetime.fromtimestamp(d.time),
        "comment": d.comment
    } for d in closed])

    if df.empty:
        print(f"\n=== {label} ===: 0 lệnh đóng")
        continue

    wins = df[df['net'] > 0]
    losses = df[df['net'] < 0]
    evens = df[df['net'] == 0]

    net_pnl = df['net'].sum()
    gross_win = wins['net'].sum() if not wins.empty else 0.0
    gross_loss = abs(losses['net'].sum()) if not losses.empty else 0.0
    pf = gross_win / gross_loss if gross_loss > 0 else (999.0 if gross_win > 0 else 0.0)
    wr = len(wins) / len(df) * 100
    avg_win = wins['net'].mean() if not wins.empty else 0.0
    avg_loss = abs(losses['net'].mean()) if not losses.empty else 0.0
    payoff = avg_win / avg_loss if avg_loss > 0 else 0.0

    print(f"\n{'='*20} {label} {'='*20}")
    print(f"Tổng số lệnh đóng : {len(df)} (Thắng: {len(wins)}, Thua: {len(losses)}, Hòa: {len(evens)})")
    print(f"Tỷ lệ thắng (WR)  : {wr:.2f}%")
    print(f"Net PnL           : {net_pnl:+.2f} USD")
    print(f"Gross Profit      : +{gross_win:.2f} USD")
    print(f"Gross Loss        : -{gross_loss:.2f} USD")
    print(f"Profit Factor (PF): {pf:.2f}")
    print(f"Lãi TB / Thua TB  : +{avg_win:.2f} USD / -{avg_loss:.2f} USD (Payoff: {payoff:.2f})")
    
    # Cumulative PnL & Max Drawdown in this period
    df['cum_pnl'] = df['net'].cumsum()
    df['peak'] = df['cum_pnl'].cummax()
    df['dd'] = df['cum_pnl'] - df['peak']
    max_dd = df['dd'].min()
    print(f"Max Drawdown (deal): {max_dd:.2f} USD")

    # Group by symbol
    print("\n--- Chi tiết theo Cặp Sản phẩm ---")
    sym = df.groupby('symbol').agg(
        trades=('net', 'count'),
        net_pnl=('net', 'sum'),
        wins=('net', lambda s: (s > 0).sum()),
        win_rate=('net', lambda s: ((s > 0).sum() / len(s) * 100).round(1)),
        gross_win=('net', lambda s: s[s > 0].sum()),
        gross_loss=('net', lambda s: abs(s[s < 0].sum()))
    ).reset_index()
    sym['net_pnl'] = sym['net_pnl'].round(2)
    sym['gross_win'] = sym['gross_win'].round(2)
    sym['gross_loss'] = sym['gross_loss'].round(2)
    sym = sym.sort_values(by='net_pnl', ascending=False)
    print(sym.to_string(index=False))

# Current open positions
positions = mt5.positions_get()
print(f"\n{'='*20} VỊ THẾ ĐANG MỞ (OPEN POSITIONS) {'='*20}")
if positions:
    tot_unrealized = sum(p.profit for p in positions)
    print(f"Số vị thế: {len(positions)} | Tổng Floating PnL: {tot_unrealized:+.2f} USD")
    for p in positions:
        print(f"  Ticket: {p.ticket} | {p.symbol} | {'BUY' if p.type==0 else 'SELL'} | Vol: {p.volume} | Open: {p.price_open} | Cur: {p.price_current} | PnL: {p.profit:+.2f}")
else:
    print("Không có vị thế nào đang mở.")
