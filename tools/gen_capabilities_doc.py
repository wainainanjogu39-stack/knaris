#!/usr/bin/env python3
"""Write docs/CAPABILITIES.md from the capability catalogue (so the document can never drift from the code)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "services" / "api"))
from app import capmap  # noqa: E402

c = capmap.catalogue()
lines = ["# KNARIS 2.0 - capability status (all 324)", "", c["statement"], "", "| Status | Count | Meaning |", "|---|---|---|"]
lines += [f"| **{k}** | {v} | {c['legend'][k]} |" for k, v in c["summary"].items()]
sec = None
for i in c["items"]:
    if i["section"] != sec:
        sec = i["section"]
        lines += ["", f"## {sec}", "", "| # | Capability | Status | Delivered by | Note |", "|---|---|---|---|---|"]
    lines.append(f"| {i['id']} | {i['title']} | {i['status']} | {'; '.join('`' + w + '`' for w in i['where'])} | {i['note']} |")
(ROOT / "docs" / "CAPABILITIES.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("wrote docs/CAPABILITIES.md:", c["summary"])
