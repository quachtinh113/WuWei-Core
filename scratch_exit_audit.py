import MetaTrader5 as mt5
from datetime import datetime
import pandas as pd

mt5.initialize()
deals = mt5.history_deals_get(datetime(2026, 11, 1), datetime(2026, 11, 28))
closed = [d for d in deals if d.entry == 1]

records = []
for d in closed:
    comm = d.comment.lower()
    if '[sl' in comm or 'sl' in comm:
        etype = 'SL / Trailing Stop'
    elif 'reversal' in comm:
        etype = 'Reversal Exit (DC10)'
    elif 'time' in comm or 'stagnation' in comm:
        etype = 'Time / Stagnation Stop'
    elif 'tp' in comm:
        etype = 'TP'
    else:
        etype = 'Manual / Other'
    
    net = d.profit + d.commission + d.swap
    records.append({'net': net, 'type': etype, 'comment': d.comment, 'symbol': d.symbol})

df = pd.DataFrame(records)
print('=== Exit Type Breakdown in November ===')
for t, grp in df.groupby('type'):
    wins = grp[grp['net'] > 0]
    losses = grp[grp['net'] < 0]
    avg_w = wins['net'].mean() if len(wins) > 0 else 0.0
    avg_l = losses['net'].mean() if len(losses) > 0 else 0.0
    print(f"[{t:22s}] Total: {len(grp):2d} | Net: {grp['net'].sum():+8.2f} USD | Win: {len(wins):2d} | Loss: {len(losses):2d} | WR: {len(wins)/len(grp)*100:5.1f}% | AvgWin: +{avg_w:6.2f} | AvgLoss: {avg_l:6.2f}")
