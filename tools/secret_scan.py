#!/usr/bin/env python3
"""Fail if the repository contains likely secrets (tokens, private keys, passwords in code). Used in CI and before every push."""
import re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = {"private key": r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----", "GitHub token": r"\bgh[pousr]_[A-Za-z0-9]{30,}\b", "AWS access key": r"\bAKIA[0-9A-Z]{16}\b", "Slack token": r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b",
            "Render/Netlify-style key": r"\b(rnd|nfp)_[A-Za-z0-9]{20,}\b", "Neon connection string with password": r"postgres(ql)?://[^:\s]+:[^@\s]{6,}@(?!host|h/|localhost|127)", "generic secret assignment": r"(?i)\b(secret|passwd|password|api[_-]?key|token)\b\s*[:=]\s*['\"][A-Za-z0-9/+_\-]{20,}['\"]"}
ALLOW = ("tests/", "tools/secret_scan.py", "docs/")
bad = []
for p in ROOT.rglob("*"):
    rel = str(p.relative_to(ROOT))
    if not p.is_file() or any(x in p.parts for x in (".git", "node_modules", "vendor", "__pycache__", "data")) or rel.startswith(ALLOW) or p.name in ("knaris.env", "knaris-credentials.txt") or p.suffix in (".zip", ".db", ".svg"):
        continue
    try:
        text = p.read_text(errors="ignore")
    except Exception:
        continue
    for name, rx in PATTERNS.items():
        for m in re.finditer(rx, text):
            bad.append(f"{rel}: possible {name}")
print("\n".join(bad) or "secret scan: clean")
sys.exit(1 if bad else 0)
