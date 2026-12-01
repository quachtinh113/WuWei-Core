"""
Read-only arithmetic verification for SL dollar risk on XAGUSD, USOIL, UKOIL and 15-ticket audit.
Reads ONLY local files (execution_audit.log, config/default_config.yaml). No MT5 API calls.
"""
import re
from pathlib import Path
import yaml

WORKDIR = Path(__file__).resolve().parent.parent

cfg = yaml.safe_load((WORKDIR / "config" / "default_config.yaml").read_text(encoding="utf-8"))
specs = cfg["symbols"]

audit_lines = (WORKDIR / "execution_audit.log").read_text(encoding="utf-8", errors="ignore").splitlines()
recent = [l for l in audit_lines if l >= "[2026-11-27 23:00" and "[ORDER_FILLED]" in l]

print("=== INITIAL SL DOLLAR RISK PER FILLED ORDER (2026-11-27 23:00 .. 2026-12-01) ===")
for l in recent:
    m = re.match(
        r"\[([^\]]+)\] \[ORDER_FILLED\] Ticket=#(\d+) \| (BUY|SELL) ([\d.]+)L (\S+) @ ([\d.]+) \| SL=([\d.]+)",
        l,
    )
    if not m:
        continue
    ts, tk, side, vol_s, bsym, px_s, sl_s = m.groups()
    vol, px, sl = float(vol_s), float(px_s), float(sl_s)
    gsym = bsym[:-1] if bsym.endswith("m") else bsym
    spec = specs.get(gsym, {})
    cs = spec.get("contract_size", 1.0)
    tv = spec.get("tick_value", 1.0)
    tsz = spec.get("tick_size", 1.0)
    quote_fx = (tv / tsz) / cs if (tsz > 0 and cs > 0) else 1.0
    sl_dist = abs(px - sl)
    est_risk_usd = sl_dist * cs * quote_fx * vol
    min_lot = spec.get("min_lot", 0.01)
    min_lot_risk_usd = sl_dist * cs * quote_fx * min_lot
    if gsym in ("XAGUSD", "USOIL", "UKOIL", "BTCUSD", "ETHUSD", "GBPJPY", "US500", "US30"):
        print(
            f"{ts} | #{tk} | {gsym:6s} | {side:4s} {vol:5.2f}L (min={min_lot:.2f}) | "
            f"px={px:<10.4f} sl={sl:<10.4f} dist={sl_dist:<8.4f} | "
            f"CS={cs:<6.0f} | EstRisk=${est_risk_usd:6.2f} | MinLotRisk=${min_lot_risk_usd:6.2f}"
        )

# Verify 15-ticket profit sum check
profits_user15_excl_sl_plus_eth = [
    -9.90, -2.07, -5.39, -22.85, -2.87, -8.31, -10.47,
    -13.75, -23.34, -36.00, -9.14, -6.36, -2.30, -7.53, -17.13
]
print(f"\nSum gross profit of 14 Reversal Exit + 1 TIME_STOP (incl ETH #4267880307): {sum(profits_user15_excl_sl_plus_eth):.2f}")
profits_user15_literal = [
    -9.90, -2.07, -28.45, -5.39, -22.85, -2.87, -8.31, -10.47,
    -13.75, -23.34, -36.00, -9.14, -6.36, -2.30, -7.53
]
print(f"Sum gross profit of user's literal 15 tickets (incl BTC #4256089435 [sl]): {sum(profits_user15_literal):.2f}")
