#!/usr/bin/env python3
"""KNARIS load test (standard library only). Drives a RUNNING instance through the gateway with a realistic mix of anonymous public-portal
traffic, signed-in staff reads and a small share of writes, ramping up virtual users, then checks service-level objectives (SLOs).
  python3 tools/loadtest.py --url http://127.0.0.1:18080 --users officer:PW,executive:PW --vus 20 --duration 30 --ramp 5 [--write-ratio 0.05] [--report out.json]
Exit status 1 if an SLO fails (default p95 <= 800 ms, error rate <= 1%), so CI can gate on it. Use a staging copy with synthetic data.
Results describe ONE machine/configuration; they are evidence for sizing, not a guarantee of nationwide capacity."""
import argparse, json, random, statistics, sys, threading, time, urllib.error, urllib.request
from collections import defaultdict

PUBLIC = ["/api/v1/public/stats", "/api/v1/public/licences", "/api/v1/public/map", "/api/v1/public/royalty", "/api/v1/health"]
STAFF = ["/api/v1/operators", "/api/v1/licences", "/api/v1/extraction-batches", "/api/v1/analytics/compliance-scores", "/api/v1/geo/layers", "/api/v1/royalty-assessments"]
lock = threading.Lock()
samples = defaultdict(list)  # name -> [(seconds, ok)]


def hit(base, method, path, tok=None, body=None, name=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json", **({"Authorization": "Bearer " + tok} if tok else {})}
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(urllib.request.Request(base + path, data=data, method=method, headers=h), timeout=30) as r:
            r.read(); ok = r.status < 400
    except urllib.error.HTTPError as e:
        e.read(); ok = e.code < 500 and e.code not in (429,)  # 4xx that the test did not expect still counts as served; 429/5xx count as failures
    except OSError:
        ok = False
    with lock:
        samples[name or f"{method} {path}"].append((time.perf_counter() - t0, ok))


def vu(base, tokens, stop, start_at, write_ratio, site):
    time.sleep(max(0, start_at - time.time()))
    rnd = random.Random()
    while time.time() < stop:
        r = rnd.random()
        if r < 0.5 or not tokens:
            hit(base, "GET", rnd.choice(PUBLIC))
        elif r < 1 - write_ratio:
            hit(base, "GET", rnd.choice(STAFF), rnd.choice(tokens))
        elif site:  # a real staff write (extraction batch). The anonymous complaint form is deliberately spam-limited, so it is not load-tested.
            hit(base, "POST", "/api/v1/extraction-batches", tokens[0], {"site_id": site, "mineral": "titanium", "quantity": 1000, "unit": "kg", "period": "2026-11"}, name="POST /api/v1/extraction-batches")
        time.sleep(rnd.uniform(0.05, 0.25))  # think time


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))] if v else 0


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--url", required=True); a.add_argument("--users", default=""); a.add_argument("--vus", type=int, default=10); a.add_argument("--duration", type=int, default=20)
    a.add_argument("--ramp", type=int, default=5); a.add_argument("--write-ratio", type=float, default=0.05)
    a.add_argument("--slo-p95-ms", type=float, default=800); a.add_argument("--slo-error-pct", type=float, default=1.0); a.add_argument("--report")
    o = a.parse_args(argv)
    base, tokens = o.url.rstrip("/"), []
    for pair in [x for x in o.users.split(",") if x]:
        u, pw = pair.split(":", 1)
        req = urllib.request.Request(base + "/api/v1/auth/login", data=json.dumps({"username": u, "password": pw}).encode(), headers={"Content-Type": "application/json"}, method="POST")
        try:
            tokens.append(json.load(urllib.request.urlopen(req, timeout=30))["token"])
        except (OSError, KeyError) as e:
            print(f"login failed for {u}: {e}", file=sys.stderr)
    if o.users and not tokens:
        print("no requested user could sign in: refusing to report a result that would silently skip staff traffic", file=sys.stderr)
        return 2
    site = None
    if tokens:  # writes need a site reference; the first --users entry should be a role allowed to create extraction batches (e.g. officer)
        try:
            rq = urllib.request.Request(base + "/api/v1/sites", headers={"Authorization": "Bearer " + tokens[0]})
            site = json.load(urllib.request.urlopen(rq, timeout=30))[0]["ref"]
        except (OSError, IndexError, KeyError, ValueError):
            print("no site available for the write mix; running read-only", file=sys.stderr)
    t0 = time.time(); stop = t0 + o.ramp + o.duration
    ts = [threading.Thread(target=vu, args=(base, tokens, stop, t0 + o.ramp * i / max(1, o.vus), o.write_ratio, site), daemon=True) for i in range(o.vus)]
    [t.start() for t in ts]; [t.join() for t in ts]
    wall = time.time() - t0
    allv = [s for v in samples.values() for s in v]
    lat = [s[0] * 1000 for s in allv]; errs = sum(1 for s in allv if not s[1])
    rows = [{"endpoint": k, "requests": len(v), "errors": sum(1 for s in v if not s[1]), "p50_ms": round(pct([x[0] * 1000 for x in v], 50), 1), "p95_ms": round(pct([x[0] * 1000 for x in v], 95), 1), "p99_ms": round(pct([x[0] * 1000 for x in v], 99), 1)} for k, v in sorted(samples.items())]
    summary = {"target": base, "virtual_users": o.vus, "duration_s": round(wall, 1), "requests": len(allv), "throughput_rps": round(len(allv) / wall, 1), "error_pct": round(100 * errs / max(1, len(allv)), 2),
               "p50_ms": round(pct(lat, 50), 1), "p95_ms": round(pct(lat, 95), 1), "p99_ms": round(pct(lat, 99), 1), "mean_ms": round(statistics.mean(lat), 1) if lat else 0}
    slo_ok = summary["p95_ms"] <= o.slo_p95_ms and summary["error_pct"] <= o.slo_error_pct and len(allv) > 0
    out = {"summary": summary, "slo": {"p95_ms_max": o.slo_p95_ms, "error_pct_max": o.slo_error_pct, "passed": slo_ok}, "endpoints": rows,
           "caveat": "Single test run on one configuration with synthetic data; not a nationwide capacity guarantee."}
    if o.report:
        open(o.report, "w").write(json.dumps(out, indent=1))
    print(json.dumps(summary, indent=1))
    for r in rows:
        print(f'{r["endpoint"]:55s} n={r["requests"]:5d} err={r["errors"]:4d} p50={r["p50_ms"]:7.1f} p95={r["p95_ms"]:7.1f} p99={r["p99_ms"]:7.1f}')
    print("SLO", "PASSED" if slo_ok else "FAILED", f'(p95 <= {o.slo_p95_ms} ms, errors <= {o.slo_error_pct}%)')
    return 0 if slo_ok else 1


if __name__ == "__main__":
    sys.exit(main())
