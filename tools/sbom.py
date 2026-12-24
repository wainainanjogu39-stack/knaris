#!/usr/bin/env python3
"""Generate a software bill of materials (CycloneDX-style JSON) for KNARIS: pinned dependencies, vendored front-end libraries and source-file hashes."""
import hashlib, json, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
comps = []
for line in (ROOT / "services/api/requirements.txt").read_text().splitlines():
    m = re.match(r"([A-Za-z0-9_.\[\]-]+)==([\w.]+)", line.strip())
    if m:
        comps.append({"type": "library", "name": m.group(1), "version": m.group(2), "purl": f"pkg:pypi/{m.group(1).split('[')[0]}@{m.group(2)}", "scope": "required"})
pkg = json.loads((ROOT / "services/gateway/package.json").read_text())
for n, v in {**pkg.get("dependencies", {})}.items():
    comps.append({"type": "library", "name": n, "version": v, "purl": f"pkg:npm/{n}@{v}"})
for name, ver in (("react", "18.3.1"), ("react-dom", "18.3.1"), ("leaflet", "1.9.4")):
    f = next(iter((ROOT / "apps/web/vendor").glob(f"{name}*.js")), None) if (ROOT / "apps/web/vendor").exists() else None
    comps.append({"type": "library", "name": name, "version": ver, "purl": f"pkg:npm/{name}@{ver}", "hashes": [{"alg": "SHA-256", "content": sha(f)}] if f else [], "note": "vendored front-end library (cdnjs)"})
src = [{"path": str(p.relative_to(ROOT)), "sha256": sha(p)} for p in sorted(ROOT.rglob("*")) if p.is_file() and p.suffix in (".py", ".js", ".sql", ".sh", ".ps1", ".html", ".css", ".json") and "vendor" not in p.parts and "node_modules" not in p.parts and "__pycache__" not in p.parts]
out = {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1, "metadata": {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "component": {"type": "application", "name": "knaris"}, "runtime": "Python >=3.8 standard library; Node >=18 standard library"},
       "components": comps, "sourceFiles": src}
Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "sbom.json").write_text(json.dumps(out, indent=1))
print(f"SBOM: {len(comps)} components, {len(src)} source files hashed")
