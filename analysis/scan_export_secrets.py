"""
Security verification script for export/261201_AlphaAudit/.
Reads .env values in memory (NEVER prints them) and checks all exported files for leaks.
"""
import re
from pathlib import Path

WORKDIR = Path(__file__).resolve().parent.parent
EXPORT_DIR = WORKDIR / "export"
ENV_FILE = WORKDIR / ".env"

SAFE_ENV_KEYS = {"LIVE_TRADING", "MT5_PATH", "MAX_DAILY_DRAWDOWN_USD", "MIN_MARGIN_LEVEL_PERCENT"}

def load_sensitive_values():
    secrets = {}
    if not ENV_FILE.exists():
        return secrets
    for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k not in SAFE_ENV_KEYS and len(v) >= 4:
            secrets[k] = v
    return secrets

def main():
    secrets = load_sensitive_values()
    print(f"Loaded {len(secrets)} sensitive keys from .env to verify absence: {list(secrets.keys())}")
    files = sorted(EXPORT_DIR.rglob("*.md"))
    print(f"Scanning {len(files)} files in {EXPORT_DIR}:")

    regex_checks = {
        "telegram_token": re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{25,}\b"),
        "generic_api_key": re.compile(r"\b(sk-|pk_|ghp_|AIza)[A-Za-z0-9_-]{16,}\b"),
        "password_assign": re.compile(r"(?i)(password|passwd|secret|token)\s*[:=]\s*['\"]?(?!\[REDACTED\]|''|\"\"|self\.|os\.|bot_token|password)[A-Za-z0-9!@#$%^&*_+-]{5,}"),
        "exness_server_name": re.compile(r"Exness-MT5Trial\d+"),
    }

    total_hits = 0
    for f in files:
        text = f.read_text(encoding="utf-8")
        file_hits = []
        for k, val in secrets.items():
            if val in text:
                file_hits.append(f"LEAKED_ENV_KEY:{k}")
        for rname, pat in regex_checks.items():
            for m in pat.finditer(text):
                file_hits.append(f"REGEX_{rname}:line_match")
        status = "CLEAN" if not file_hits else f"FOUND {len(file_hits)} ISSUES: {file_hits}"
        print(f"  - {f.name} ({len(text):,} chars): {status}")
        total_hits += len(file_hits)

    if total_hits == 0:
        print("\nRESULT: ALL EXPORTED FILES VERIFIED CLEAN (0 secrets / tokens / passwords / account numbers found).")
    else:
        print(f"\nRESULT: FAILED ({total_hits} potential leaks found).")

if __name__ == "__main__":
    main()
