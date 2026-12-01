"""
Read-only local log analysis script for Alpha Audit (2026-12-01).
STRICTLY READ-ONLY: Does NOT import MetaTrader5, does NOT call broker API, does NOT modify bot code.
"""
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

WORKDIR = Path(__file__).resolve().parent.parent

TARGET_TICKETS = [
    "4254798084", "4255548415", "4256089435", "4253789760", "4260942614",
    "4258420014", "4261469027", "4260498301", "4265401571", "4264446550",
    "4264205827", "4264965362", "4268587628", "4268587630", "4264965358",
]

def main():
    audit_path = WORKDIR / "execution_audit.log"
    live_log_path = WORKDIR / "live_trade.log"
    shadow_path = WORKDIR / "logs" / "shadow_signals.jsonl"
    report_path = WORKDIR / "logs" / "weekly_performance_report_2026_W49.md"

    audit_lines = audit_path.read_text(encoding="utf-8", errors="ignore").splitlines() if audit_path.exists() else []
    live_lines = live_log_path.read_text(encoding="utf-8", errors="ignore").splitlines() if live_log_path.exists() else []

    print("=== 1. MATCHING 15 TARGET TICKETS IN execution_audit.log ===")
    ticket_info = {}
    for idx, line in enumerate(audit_lines):
        for tk in TARGET_TICKETS:
            if tk in line:
                prev_line = audit_lines[idx - 1] if idx > 0 else ""
                ticket_info[tk] = (prev_line, line)

    for tk in TARGET_TICKETS:
        if tk in ticket_info:
            sub, fil = ticket_info[tk]
            print(f"\nTicket #{tk}:")
            print(f"  SUBMIT: {sub}")
            print(f"  FILLED: {fil}")
        else:
            print(f"\nTicket #{tk}: NOT FOUND in execution_audit.log")

    # Check if any close events are logged in execution_audit.log or live_trade.log
    print("\n=== 2. CHECKING IF CLOSE EVENTS ARE LOGGED IN LOCAL LOGS ===")
    close_in_audit = [l for l in audit_lines if any(k in l.upper() for k in ["CLOSE", "REVERSAL", "STAGNATION", "TIME_STOP", "DERISK"])]
    print(f"Close/Reversal/Stagnation lines in execution_audit.log: {len(close_in_audit)}")
    for l in close_in_audit[-10:]:
        print(" ", l)

    close_in_live = [l for l in live_lines if any(k in l.upper() for k in ["CLOSE", "REVERSAL", "STAGNATION", "TIME_STOP", "DERISK", "TRAILING"])]
    print(f"Close/Reversal/Stagnation/Trailing lines in live_trade.log: {len(close_in_live)}")
    for l in close_in_live[-10:]:
        print(" ", l)

    # Check entry timestamps distribution (minute of hour) in execution_audit.log since 2026-11-27
    print("\n=== 3. ENTRY MINUTE DISTRIBUTION IN execution_audit.log (2026-11-27..2026-12-01) ===")
    filled_recent = [l for l in audit_lines if l >= "[2026-11-27" and "[ORDER_FILLED]" in l]
    mins = Counter()
    hours = Counter()
    syms = Counter()
    simultaneous = Counter()
    for l in filled_recent:
        m = re.match(r"\[(\d{4}-\d{2}-\d{2}) (\d{2}):(\d{2}):(\d{2})\] \[ORDER_FILLED\] Ticket=#(\d+) \| (BUY|SELL) ([\d.]+)L (\S+) @ ([\d.]+) \| SL=([\d.]+)", l)
        if m:
            d, hh, mm, ss, tk, side, vol, sym, px, sl = m.groups()
            mins[mm] += 1
            hours[hh] += 1
            syms[sym] += 1
            simultaneous[f"{d} {hh}:{mm}"] += 1
    print(f"Total filled orders since 2026-11-27: {len(filled_recent)}")
    print("Top minutes (MM):", mins.most_common(10))
    print("Orders by VN hour (HH):", sorted(hours.items()))
    print("Orders by symbol:", syms.most_common())
    print("Simultaneous bursts (same minute, >=2 orders):")
    for ts, cnt in sorted(simultaneous.items()):
        if cnt >= 2:
            print(f"  {ts}: {cnt} orders")

    # Check shadow_signals.jsonl timestamps & blocked_by since 2026-11-27 23:00
    print("\n=== 4. SHADOW SIGNALS TIMESTAMPS & BLOCKED_BY (2026-11-27 23:00..2026-12-01) ===")
    if shadow_path.exists():
        b_counts = Counter()
        ch_counts = Counter()
        sample_ts = []
        with open(shadow_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                    ts = r.get("timestamp", "")
                    if ts >= "2026-11-27T23:00":
                        b_counts[r.get("blocked_by", "?")] += 1
                        ch_counts[r.get("candidate_channel", "?")] += 1
                        if len(sample_ts) < 5:
                            sample_ts.append((ts, r.get("symbol"), r.get("blocked_by"), r.get("reason", "")[:80]))
                except Exception:
                    pass
        print("Blocked by:", dict(b_counts))
        print("Channels:", dict(ch_counts))
        print("Sample records:")
        for s in sample_ts:
            print(" ", s)

    # Check existing weekly report for the 15 tickets' exit details (already captured earlier)
    if report_path.exists():
        print("\n=== 5. CROSS-CHECK FROM PREVIOUSLY SAVED WEEKLY REPORT ===")
        rep_text = report_path.read_text(encoding="utf-8", errors="ignore")
        print(f"Report length: {len(rep_text)} chars")

if __name__ == "__main__":
    main()
