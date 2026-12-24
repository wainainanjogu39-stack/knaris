"""Validation framework for the heuristic exploration models (geo2.probability / evidence score).

What it does: scores a ground-truth dataset (confirmed occurrences = 1, drilled-barren = 0) with the model AS IT STANDS (the real geo2 functions are called),
hiding the evidence that sits within `buffer_km` of each test point so a known deposit can't "predict itself", then reports ROC-AUC with a bootstrap 95%
interval, top-X% precision/recall/lift, the success-rate vs prediction-area curve, Brier score and reliability bins, spatial-block folds and an optional
temporal hold-out. It assigns NOT_VALIDATED / FAILED / PROVISIONAL / VALIDATED against configurable minimums and can never assign VALIDATED to a synthetic dataset.
Results on synthetic data prove the machinery works, NOT that the model finds minerals.
No model parameters are tuned here: the only fitted quantity is the operating threshold of the temporal hold-out, fitted on pre-cutoff points only."""
import csv, hashlib, io, json, math, random, threading
from contextlib import contextmanager
from pathlib import Path
from . import geo2, geom, state
from .db import LOCK
from .state import ApiError, audit, cfg, insert, next_ref, now, uid

D = lambda sql, p=(): state.DB.run(sql, p)
KENYA = (33.5, -5.0, 42.0, 5.6)
MAX_IMPORT_ROWS, MAX_POINTS, MAX_EVALS = 5000, 20000, 4000
SYNTH_NOTE = "SYNTHETIC dataset: these results prove the validation machinery works, not that the model finds minerals. Status cannot exceed PROVISIONAL."


def gate_on():
    return cfg("MODEL_VALIDATION_GATE", "1" if cfg("DEPLOYMENT_PROFILE") == "government" else "0") == "1"


def thresholds():
    f = lambda k, d: float(cfg(k, str(d)))
    return {"min_positives": int(f("MV_MIN_POS", 30)), "min_negatives": int(f("MV_MIN_NEG", 30)), "min_spatial_blocks": int(f("MV_MIN_BLOCKS", 2)), "min_auc_ci_lower": f("MV_MIN_AUC_LOWER", 0.6),
            "failed_if_auc_below": f("MV_FAILED_AUC", 0.6), "brier_must_beat_base_rate": True, "spatial_folds_auc_above": 0.5}


def model_version():
    h = hashlib.sha256(Path(geo2.__file__).read_bytes()).hexdigest()[:12]
    return f"geo2.probability heuristic, source sha256:{h}"


# ---------- datasets ----------
def _num(v, name):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} is not a number")
    if not math.isfinite(x):
        raise ValueError(f"{name} is not finite")
    return x


def _point(lon, lat, label, weight=1, source_ref="", date_known=""):
    lon, lat = _num(lon, "lon"), _num(lat, "lat")
    if not (KENYA[0] <= lon <= KENYA[2] and KENYA[1] <= lat <= KENYA[3]):
        raise ValueError("outside Kenya bounding box (the models only cover Kenya)")
    lab = {"1": 1, "true": 1, "yes": 1, "positive": 1, "occurrence": 1, "deposit": 1, "0": 0, "false": 0, "no": 0, "negative": 0, "barren": 0}.get(str(label).strip().lower())
    if lab is None:
        raise ValueError("label must be 1/0 (positive/negative)")
    w = _num(weight if weight not in ("", None) else 1, "weight")
    if w <= 0:
        raise ValueError("weight must be positive")
    dk = str(date_known or "").strip()[:10]
    if dk:
        from datetime import date
        try:
            date.fromisoformat(dk)
        except ValueError:
            raise ValueError("date_known must be YYYY-MM-DD")
    return dict(lon=lon, lat=lat, label=lab, weight=w, source_ref=str(source_ref or "")[:80], date_known=dk or None)


def _ds(ref):
    r = D("SELECT * FROM validation_datasets WHERE ref = ?", (ref,))
    if not r:
        raise ApiError(404, "validation dataset not found")
    return r[0]


def _refresh(ds):
    pts = D("SELECT lon, lat, label, weight, source_ref, date_known FROM validation_points WHERE dataset_id = ?", (ds["id"],))
    canon = sorted(f"{p['lon']:.6f},{p['lat']:.6f},{p['label']},{p['weight']:.4f},{p['source_ref'] or ''},{p['date_known'] or ''}" for p in pts)
    h = hashlib.sha256("\n".join(canon).encode()).hexdigest()
    D("UPDATE validation_datasets SET content_sha256 = ?, n_pos = ?, n_neg = ? WHERE id = ?", (h, sum(p["label"] == 1 for p in pts), sum(p["label"] == 0 for p in pts), ds["id"]))


def create_dataset(user, b):
    name = str(b.get("name", "")).strip()[:120]
    if not name:
        raise ApiError(400, "name is required")
    if not isinstance(b.get("synthetic"), bool):
        raise ApiError(400, "state whether the dataset is synthetic: \"synthetic\": true or false (synthetic datasets can never validate a model)")
    if not b["synthetic"] and not str(b.get("source", "")).strip():
        raise ApiError(400, "a real dataset needs a source (agency, survey, publication) so the result can be checked")
    row = dict(id=uid(), ref=next_ref("validation_datasets", "KN-VDS"), name=name, mineral=str(b.get("mineral", "")).lower()[:40] or None, source=str(b.get("source", ""))[:300], description=str(b.get("description", ""))[:1000],
               synthetic=1 if b["synthetic"] else 0, n_pos=0, n_neg=0, created_by=user["u"], created_at=now())
    insert("validation_datasets", row)
    audit(user["u"], "VALIDATION_DATASET_CREATED", "validation-datasets", row["ref"], {"synthetic": b["synthetic"], "source": row["source"]})
    if b.get("points"):
        add_points(user, row["ref"], b["points"])
    _refresh(row)
    return dataset(row["ref"])


def add_points(user, ref, pts, skipped=0):
    ds = _ds(ref)
    if not isinstance(pts, list) or len(pts) > MAX_IMPORT_ROWS:
        raise ApiError(413, f"send a list of at most {MAX_IMPORT_ROWS} points per call")
    if D("SELECT COUNT(*) AS c FROM validation_points WHERE dataset_id = ?", (ds["id"],))[0]["c"] + len(pts) > MAX_POINTS:
        raise ApiError(413, f"a dataset is limited to {MAX_POINTS} points")
    ok, errs, dup = 0, [], 0
    have = {(round(p["lon"], 6), round(p["lat"], 6), p["label"]) for p in D("SELECT lon, lat, label FROM validation_points WHERE dataset_id = ?", (ds["id"],))}
    for i, p in enumerate(pts, 1):
        try:
            q = _point(p.get("lon"), p.get("lat"), p.get("label"), p.get("weight"), p.get("source_ref"), p.get("date_known")) if isinstance(p, dict) else (_ for _ in ()).throw(ValueError("not an object"))
        except ValueError as e:
            errs.append({"row": i, "error": str(e)})
            continue
        k = (round(q["lon"], 6), round(q["lat"], 6), q["label"])
        if k in have:
            dup += 1
            continue
        have.add(k)
        insert("validation_points", dict(id=uid(), dataset_id=ds["id"], **q))
        ok += 1
    _refresh(ds)
    audit(user["u"], "VALIDATION_POINTS_ADDED", "validation-datasets", ref, {"added": ok, "rejected": len(errs), "duplicates": dup})
    return {"dataset": ref, "added": ok, "duplicates_ignored": dup, "skipped_by_filter": skipped, "rejected": errs[:50], "rejected_count": len(errs)}


def import_csv(user, ref, b):
    text, mapper = str(b.get("csv", "")), str(b.get("mapper", "generic"))
    if mapper not in ("generic", "usgs_mrds"):
        raise ApiError(400, "mapper must be generic or usgs_mrds")
    if len(text) > 3_000_000:
        raise ApiError(413, "csv too large")
    rd = csv.DictReader(io.StringIO(text))
    if not rd.fieldnames:
        raise ApiError(400, "csv has no header row")
    low = {(f or "").strip().lower(): f for f in rd.fieldnames}
    g = lambda row, *names: next((row[low[n]] for n in names if n in low and row.get(low[n]) not in (None, "")), None)
    mineral = str(b.get("mineral", "")).strip().lower()
    pts, skipped = [], 0
    for i, row in enumerate(rd, 1):
        if i > MAX_IMPORT_ROWS:
            raise ApiError(413, f"at most {MAX_IMPORT_ROWS} rows per import")
        if mapper == "usgs_mrds":  # USGS Mineral Resources Data System export: every record is a documented occurrence (label 1)
            commods = " ".join(str(g(row, c) or "") for c in ("commod1", "commod2", "commod3")).lower()
            if mineral and mineral not in commods:
                skipped += 1
                continue
            pts.append({"lon": g(row, "longitude"), "lat": g(row, "latitude"), "label": 1, "source_ref": "MRDS:" + str(g(row, "dep_id") or g(row, "site_name") or i)})
        else:
            pts.append({"lon": g(row, "lon", "longitude", "x"), "lat": g(row, "lat", "latitude", "y"), "label": g(row, "label", "class"), "weight": g(row, "weight"),
                        "source_ref": g(row, "source_ref", "ref", "id"), "date_known": g(row, "date_known", "date")})
    return add_points(user, ref, pts, skipped)


def import_geojson(user, ref, b):
    gj = b.get("geojson")
    if isinstance(gj, str):
        try:
            gj = json.loads(gj)
        except ValueError:
            raise ApiError(400, "geojson is not valid JSON")
    if not isinstance(gj, dict) or gj.get("type") != "FeatureCollection" or not isinstance(gj.get("features"), list):
        raise ApiError(400, "geojson must be a FeatureCollection of Point features")
    pts = []
    for f in gj["features"][:MAX_IMPORT_ROWS + 1]:
        g, pr = (f or {}).get("geometry") or {}, (f or {}).get("properties") or {}
        c = g.get("coordinates") if g.get("type") == "Point" else None
        pts.append({"lon": c[0] if c and len(c) >= 2 else None, "lat": c[1] if c and len(c) >= 2 else None, "label": pr.get("label"), "weight": pr.get("weight"), "source_ref": pr.get("source_ref"), "date_known": pr.get("date_known")})
    return add_points(user, ref, pts)


def list_datasets():
    return [dict(d, synthetic=bool(d["synthetic"])) for d in D("SELECT * FROM validation_datasets ORDER BY created_at DESC")]


def dataset(ref):
    d = _ds(ref)
    pts = D("SELECT lon, lat, label, weight, source_ref, date_known FROM validation_points WHERE dataset_id = ? LIMIT 200", (d["id"],))
    return dict(d, synthetic=bool(d["synthetic"]), sample_points=pts, note=SYNTH_NOTE if d["synthetic"] else None)


# ---------- scoring with the real model, leave-area-out ----------
@contextmanager
def _masked(lat, lon, km):
    """Temporarily hide evidence records within km of (lat, lon) from the real model (this thread only)."""
    owner, orig = threading.get_ident(), geo2.D

    def d(sql, p=()):
        rows = orig(sql, p)
        if threading.get_ident() != owner or km <= 0:
            return rows
        return [r for r in rows if not (r.get("lat") is not None and r.get("lon") is not None and geom.haversine(lat, lon, r["lat"], r["lon"]) < km)]
    with LOCK:
        geo2.D = d
        try:
            yield
        finally:
            geo2.D = orig


def score_point(lat, lon, mineral, buffer_km):
    with _masked(lat, lon, buffer_km):
        r = geo2.probability(lat, lon, mineral or None)
    return r["evidence_score"], r["probability"]


# ---------- metrics (pure python) ----------
def auc(scores, labels):
    n1 = sum(labels)
    n0 = len(labels) - n1
    if n1 == 0 or n0 == 0:
        return None
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks, i = [0.0] * len(scores), 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return (sum(r for r, l in zip(ranks, labels) if l) - n1 * (n1 + 1) / 2) / (n1 * n0)


def bootstrap_auc(pos, neg, B, rng):
    vals = []
    for _ in range(B):
        p = [pos[rng.randrange(len(pos))] for _ in pos]
        n = [neg[rng.randrange(len(neg))] for _ in neg]
        vals.append(auc(p + n, [1] * len(p) + [0] * len(n)))
    vals.sort()
    return vals[int(0.025 * (B - 1))], vals[int(round(0.975 * (B - 1)))]


def top_fraction(scores, labels, fracs=(0.05, 0.1, 0.2)):
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    npos, base, out = sum(labels), sum(labels) / len(labels), []
    for f in fracs:
        k = max(1, int(round(f * len(order))))
        tp = sum(labels[i] for i in order[:k])
        prec = tp / k
        out.append({"top_fraction": f, "k": k, "precision": round(prec, 3), "recall": round(tp / npos, 3) if npos else None, "lift": round(prec / base, 2) if base else None})
    return out


def success_curve(pos_scores, bg_scores):
    """Prediction-rate curve: share of known occurrences captured (y) against share of the study area ranked highest (x). Area under it: 0.5 = random."""
    if not pos_scores or not bg_scores:
        return None
    ts = sorted(set(pos_scores) | set(bg_scores), reverse=True)
    pts = [(0.0, 0.0)]
    for t in ts:
        pts.append((sum(s >= t for s in bg_scores) / len(bg_scores), sum(s >= t for s in pos_scores) / len(pos_scores)))
    pts = sorted(set(pts))
    area = sum((x1 - x0) * (y0 + y1) / 2 for (x0, y0), (x1, y1) in zip(pts, pts[1:])) if pts[-1][0] >= 1 else None
    def at(a):
        c = [p for p in pts if p[0] <= a]
        return {"area_target": a, "area_used": round(c[-1][0], 3), "occurrences_captured": round(c[-1][1], 3)}
    return {"auc_area": round(area, 3) if area is not None else None, "capture_at_area": [at(a) for a in (0.05, 0.1, 0.2, 0.3)], "background_cells": len(bg_scores), "note": "background cells are scored with the same leave-area-out masking"}


def brier(probs, labels):
    n = len(labels)
    b = sum((p - l) ** 2 for p, l in zip(probs, labels)) / n
    pb = sum(labels) / n
    bins = []
    for k in range(10):
        idx = [i for i, p in enumerate(probs) if (p >= k / 10 and (p < (k + 1) / 10 or (k == 9 and p <= 1.0)))]
        if idx:
            bins.append({"bin": f"{k / 10:.1f}-{(k + 1) / 10:.1f}", "n": len(idx), "mean_predicted": round(sum(probs[i] for i in idx) / len(idx), 3), "observed_rate": round(sum(labels[i] for i in idx) / len(idx), 3)})
    return {"brier": round(b, 4), "brier_base_rate": round(pb * (1 - pb), 4), "beats_base_rate": b < pb * (1 - pb), "reliability": bins,
            "caveat": "dataset prevalence is set by how negatives were chosen; it is not the real-world discovery rate, so calibration is indicative only"}


def spatial_folds(pts, scores, k, block_deg):
    blocks = sorted({(math.floor(p["lat"] / block_deg), math.floor(p["lon"] / block_deg)) for p in pts})
    fold_of = {b: i % k for i, b in enumerate(blocks)}
    folds = {}
    for p, s in zip(pts, scores):
        folds.setdefault(fold_of[(math.floor(p["lat"] / block_deg), math.floor(p["lon"] / block_deg))], []).append((s, p["label"]))
    out = []
    for f, rows in sorted(folds.items()):
        n1 = sum(l for _, l in rows)
        a = auc([s for s, _ in rows], [l for _, l in rows]) if n1 >= 3 and len(rows) - n1 >= 3 else None
        out.append({"fold": f, "n_pos": n1, "n_neg": len(rows) - n1, "auc": round(a, 3) if a is not None else None})
    ev = [x["auc"] for x in out if x["auc"] is not None]
    return {"block_deg": block_deg, "blocks_total": len(blocks), "folds": out, "folds_evaluated": len(ev), "mean_auc": round(sum(ev) / len(ev), 3) if ev else None, "min_auc": min(ev) if ev else None}


def temporal_holdout(pts, scores, cutoff):
    dev = [(s, p["label"]) for p, s in zip(pts, scores) if not p["date_known"] or p["date_known"] <= cutoff]
    hold = [(s, p["label"]) for p, s in zip(pts, scores) if p["date_known"] and p["date_known"] > cutoff]
    res = {"cutoff": cutoff, "n_development": len(dev), "n_holdout": len(hold), "tuning": "none; only the operating threshold below is fitted, on development points"}
    dp, dn = [s for s, l in dev if l], [s for s, l in dev if not l]
    if not dp or not dn or not hold:
        res["note"] = "need both classes before the cutoff and at least one point after it"
        return res
    best = max(sorted(set(s for s, _ in dev)), key=lambda t: sum(s >= t for s in dp) / len(dp) - sum(s >= t for s in dn) / len(dn))
    hp, hn = [s for s, l in hold if l], [s for s, l in hold if not l]
    tp, fp = sum(s >= best for s in hp), sum(s >= best for s in hn)
    res.update(threshold_from_development=best, holdout_positives=len(hp), holdout_negatives=len(hn), recall=round(tp / len(hp), 3) if hp else None,
               precision=round(tp / (tp + fp), 3) if tp + fp else None, specificity=round(1 - fp / len(hn), 3) if hn else None,
               auc=round(auc([s for s, _ in hold], [l for _, l in hold]), 3) if hp and hn else None)
    return res


def decide(metrics, synthetic, n_pos, n_neg):
    t = thresholds()
    sp = metrics["spatial"]
    checks = {"enough_positives": n_pos >= t["min_positives"], "enough_negatives": n_neg >= t["min_negatives"], "enough_spatial_blocks": sp["blocks_total"] >= t["min_spatial_blocks"]}
    lo = metrics["auc"]["ci95"][0] if metrics.get("auc") else None
    checks["auc_ci_lower_above_minimum"] = lo is not None and lo > t["min_auc_ci_lower"]
    checks["brier_beats_base_rate"] = bool(metrics["calibration"]["beats_base_rate"])
    checks["spatial_folds_all_above_0.5"] = sp["folds_evaluated"] >= 2 and (sp["min_auc"] or 0) > t["spatial_folds_auc_above"]
    why = [k for k, v in checks.items() if not v]
    if not all(checks[k] for k in ("enough_positives", "enough_negatives", "enough_spatial_blocks")):
        st = "NOT_VALIDATED"
    elif metrics["auc"]["auc"] < t["failed_if_auc_below"]:
        st = "FAILED"
    elif not why:
        st = "PROVISIONAL" if synthetic else "VALIDATED"
    else:
        st = "PROVISIONAL"
    reasons = ([f"unmet: {', '.join(why)}"] if why else []) + ([SYNTH_NOTE] if synthetic else [])
    return st, checks, reasons


def run(user, b):
    ds = _ds(str(b.get("dataset_ref", "")))
    pts = D("SELECT lon, lat, label, weight, source_ref, date_known FROM validation_points WHERE dataset_id = ? ORDER BY lon, lat, label", (ds["id"],))
    if not pts:
        raise ApiError(400, "dataset has no points")
    def p(name, d, lo, hi):
        try:
            v = float(b.get(name, d))
        except (TypeError, ValueError):
            raise ApiError(400, f"{name} must be a number")
        if not lo <= v <= hi:
            raise ApiError(400, f"{name} must be between {lo} and {hi}")
        return v
    P = dict(buffer_km=p("buffer_km", 25, 0, 200), folds=int(p("folds", 5, 2, 10)), block_deg=p("block_deg", 0.5, 0.05, 5), bootstrap=int(p("bootstrap", 500, 50, 2000)),
             n_background=int(p("n_background", 300, 0, 1500)), seed=int(p("seed", 42, 0, 2**31)), mineral=str(b.get("mineral") or ds["mineral"] or "").lower() or None, cutoff_date=str(b.get("cutoff_date", ""))[:10] or None)
    if len(pts) + P["n_background"] > MAX_EVALS:
        raise ApiError(413, f"at most {MAX_EVALS} model evaluations per run (points + background cells)")
    rng = random.Random(P["seed"])
    sc = [score_point(q["lat"], q["lon"], P["mineral"], P["buffer_km"]) for q in pts]
    scores, probs, labels = [s for s, _ in sc], [x for _, x in sc], [q["label"] for q in pts]
    n1, n0 = sum(labels), len(labels) - sum(labels)
    if not n1 or not n0:
        raise ApiError(400, "validation needs both positive and negative points")
    pos, neg = [s for s, l in zip(scores, labels) if l], [s for s, l in zip(scores, labels) if not l]
    a = auc(scores, labels)
    lo, hi = bootstrap_auc(pos, neg, P["bootstrap"], rng)
    bg = []
    if P["n_background"]:
        la0, la1, lo0, lo1 = min(q["lat"] for q in pts) - 0.1, max(q["lat"] for q in pts) + 0.1, min(q["lon"] for q in pts) - 0.1, max(q["lon"] for q in pts) + 0.1
        for _ in range(P["n_background"]):
            bg.append(score_point(rng.uniform(la0, la1), rng.uniform(lo0, lo1), P["mineral"], P["buffer_km"])[0])
    m = {"n_positives": n1, "n_negatives": n0, "auc": {"auc": round(a, 3), "ci95": [round(lo, 3), round(hi, 3)], "bootstrap_resamples": P["bootstrap"]},
         "top_fraction": top_fraction(scores, labels), "success_rate_vs_area": success_curve(pos, bg), "calibration": brier(probs, labels), "spatial": spatial_folds(pts, scores, P["folds"], P["block_deg"]),
         "temporal_holdout": temporal_holdout(pts, scores, P["cutoff_date"]) if P["cutoff_date"] else None}
    if P["buffer_km"] < 5:
        m["warning"] = "buffer_km < 5: evidence from the point's own deposit may leak into its score; use >= 15 km for real validation"
    synthetic = bool(ds["synthetic"])
    st, checks, reasons = decide(m, synthetic, n1, n0)
    row = dict(id=uid(), ref=next_ref("validation_runs", "KN-VRN"), dataset_id=ds["id"], dataset_ref=ds["ref"], dataset_sha256=ds["content_sha256"], synthetic=1 if synthetic else 0, model="geo2.probability",
               model_version=model_version(), model_ref=None, params=json.dumps(P), metrics=json.dumps(m), thresholds=json.dumps(thresholds()), checks=json.dumps({"checks": checks, "reasons": reasons}),
               suggested_status=st, created_by=user["u"], created_at=now())
    insert("validation_runs", row)
    audit(user["u"], "MODEL_VALIDATION_RUN", "validation-runs", row["ref"], {"dataset": ds["ref"], "dataset_sha256": ds["content_sha256"], "auc": m["auc"]["auc"], "status": st, "synthetic": synthetic})
    return get_run(row["ref"])


def _runview(r):
    r = dict(r)
    for k in ("params", "metrics", "thresholds", "checks"):
        r[k] = json.loads(r[k]) if r.get(k) else None
    r["synthetic"] = bool(r["synthetic"])
    r["note"] = SYNTH_NOTE if r["synthetic"] else None
    return r


def get_run(ref):
    r = D("SELECT * FROM validation_runs WHERE ref = ?", (ref,))
    if not r:
        raise ApiError(404, "validation run not found")
    return _runview(r[0])


def list_runs():
    return [{k: r[k] for k in ("ref", "dataset_ref", "synthetic", "model", "model_ref", "suggested_status", "created_by", "created_at")} | {"synthetic": bool(r["synthetic"])} for r in D("SELECT * FROM validation_runs ORDER BY created_at DESC LIMIT 200")]


# ---------- model registry link ----------
def attach(user, model_ref, b):
    if not D("SELECT 1 FROM model_registry WHERE ref = ?", (model_ref,)):
        raise ApiError(404, "model not found in the registry")
    run_ref = b.get("run_ref")
    r = get_run(run_ref) if run_ref else run(user, b)
    status = r["suggested_status"]
    if r["synthetic"] and status == "VALIDATED":
        status = "PROVISIONAL"  # belt and braces: the rule is enforced again here
    D("DELETE FROM model_validation WHERE model_ref = ?", (model_ref,))
    insert("model_validation", dict(model_ref=model_ref, run_ref=r["ref"], validation_status=status, detail=json.dumps({"auc": r["metrics"]["auc"], "checks": r["checks"], "dataset_sha256": r["dataset_sha256"], "synthetic": r["synthetic"]}), updated_by=user["u"], updated_at=now()))
    D("UPDATE model_validation SET run_ref = ? WHERE model_ref = ?", (r["ref"], model_ref))
    D("UPDATE validation_runs SET model_ref = ? WHERE ref = ? AND model_ref IS NULL", (model_ref, r["ref"]))
    audit(user["u"], "MODEL_VALIDATION_ATTACHED", "model-registry", model_ref, {"run": r["ref"], "status": status})
    return validation_status(model_ref)


def validation_status(model_ref):
    v = D("SELECT * FROM model_validation WHERE model_ref = ?", (model_ref,))
    if not v:
        return {"model_ref": model_ref, "validation_status": "NOT_VALIDATED", "detail": None, "gate_enabled": gate_on()}
    return {"model_ref": model_ref, "validation_status": v[0]["validation_status"], "run_ref": v[0]["run_ref"], "detail": json.loads(v[0]["detail"]), "updated_at": v[0]["updated_at"], "gate_enabled": gate_on()}


def gate(model_ref):
    """Called before a registry model is approved for decision use."""
    if gate_on() and validation_status(model_ref)["validation_status"] != "VALIDATED":
        raise ApiError(409, "MODEL_VALIDATION_GATE: this model has no VALIDATED status. Validate it against a real, sourced ground-truth dataset first (Model validation page).")


def config():
    return {"thresholds": thresholds(), "gate_enabled": gate_on(), "model_version": model_version(),
            "method": "leave-area-out scoring of the real geo2 model; ROC-AUC with bootstrap CI; success-rate vs area; Brier/reliability; spatial block folds; optional temporal hold-out"}
