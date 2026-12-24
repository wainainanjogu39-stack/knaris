"""Authoritative data import: official mining-cadastre / licence-register boundaries, protected areas and land parcels.

Pipeline:  register source (authority, licence terms, version, CRS, sha256)  ->  stage  ->  validation report (geometry, Kenya bounds, duplicates,
overlaps, diff against the register)  ->  approval by a DIFFERENT person (dual control)  ->  apply with provenance and before-images  ->  rollback of the
latest applied batch  ->  reconciliation (register vs authority).
HONEST LIMITS: nothing here knows what the authoritative data *should* say; it makes loading it safe, traceable and reversible. No real cadastre
endpoint has been contacted in testing (a local mock ArcGIS server proves the mechanics). Sized for small instances: bodies are capped at 1 MB per
request by the gateway (use chunked uploads up to 5 MB), 20,000 features and ~25 s of processing by default (REGISTRY_MAX_FEATURES, REGISTRY_MAX_SECONDS).
CRS conversion from Arc 1960 is a 3-parameter shift (see geoconv) - accurate to metres-to-tens-of-metres, not survey grade."""
import base64, hashlib, json, time
from datetime import datetime, timezone
from . import geoconv, integrations, netsafe, resources, state
from .state import ApiError, audit, cfg, insert, next_ref, now, uid

D = lambda sql, p=(): state.DB.run(sql, p)
TARGETS = {"licences": {"key": "licence_ref", "geom": ("Polygon",)}, "protected_areas": {"key": "name", "geom": ("Polygon", "MultiPolygon")}, "land_parcels": {"key": "parcel_id", "geom": ("Polygon", "MultiPolygon")}}
FORMATS = ("geojson", "shapefile_zip", "csv", "arcgis")
MAX_UPLOAD = 5_000_000
MAX_PART = 760_000  # base64 text per part so that a JSON request stays under the 1 MB gateway limit
SHARE = lambda: {"max_features": int(cfg("REGISTRY_MAX_FEATURES", "20000")), "seconds": float(cfg("REGISTRY_MAX_SECONDS", "25"))}


def _tx(fn):
    with state.LOCK:
        D("BEGIN")
        try:
            r = fn()
            D("COMMIT")
            return r
        except Exception:
            D("ROLLBACK")
            raise


def _tick(deadline):
    if time.monotonic() > deadline:
        raise ApiError(413, f"processing exceeded {SHARE()['seconds']:.0f} s on this instance; split the dataset into smaller files or raise REGISTRY_MAX_SECONDS on a bigger host")


# ---------- chunked upload (the gateway caps one request at 1 MB) ----------
def upload_start(user):
    u = dict(id=uid(), created_by=user["u"], created_at=now(), total_bytes=0)
    insert("registry_uploads", u)
    return {"upload_id": u["id"], "max_total_bytes": MAX_UPLOAD, "max_part_chars": MAX_PART, "note": "send base64 parts with POST /registry/uploads/<id>/part, then create the source with upload_id"}


def upload_part(user, uid_, b):
    u = D("SELECT * FROM registry_uploads WHERE id = ?", (uid_,))
    if not u or u[0]["created_by"] != user["u"]:
        raise ApiError(404, "upload not found")
    data, seq = str(b.get("data_b64", "")), b.get("seq")
    if not isinstance(seq, int) or not 0 <= seq < 20 or not data or len(data) > MAX_PART:
        raise ApiError(400, f"seq must be an integer 0-19 and data_b64 a non-empty string of at most {MAX_PART} characters")
    try:
        n = len(base64.b64decode(data, validate=True))
    except Exception:
        raise ApiError(400, "data_b64 is not valid base64")
    old = D("SELECT data FROM registry_upload_parts WHERE upload_id = ? AND seq = ?", (uid_, seq))
    total = u[0]["total_bytes"] + n - (len(base64.b64decode(old[0]["data"])) if old else 0)
    if total > MAX_UPLOAD:
        raise ApiError(413, "upload exceeds 5 MB; this instance is sized for small imports - split the dataset")
    D("DELETE FROM registry_upload_parts WHERE upload_id = ? AND seq = ?", (uid_, seq))
    D("INSERT INTO registry_upload_parts VALUES (?,?,?)", (uid_, seq, data))
    D("UPDATE registry_uploads SET total_bytes = ? WHERE id = ?", (total, uid_))
    return {"upload_id": uid_, "parts": D("SELECT COUNT(*) AS c FROM registry_upload_parts WHERE upload_id = ?", (uid_,))[0]["c"], "total_bytes": total}


def _upload_bytes(user, upload_id):
    u = D("SELECT * FROM registry_uploads WHERE id = ?", (upload_id,))
    if not u or u[0]["created_by"] != user["u"]:
        raise ApiError(404, "upload not found")
    parts = D("SELECT seq, data FROM registry_upload_parts WHERE upload_id = ? ORDER BY seq", (upload_id,))
    if not parts or [p["seq"] for p in parts] != list(range(len(parts))):
        raise ApiError(400, "upload parts are missing or not consecutive from 0")
    return b"".join(base64.b64decode(p["data"]) for p in parts)


def _drop_upload(upload_id):
    D("DELETE FROM registry_upload_parts WHERE upload_id = ?", (upload_id,))
    D("DELETE FROM registry_uploads WHERE id = ?", (upload_id,))


# ---------- ArcGIS REST ----------
def fetch_arcgis(url, where="1=1", out_fields="*", page=500, esri_json=False, order_by=None, deadline=None):
    base = str(url).split("?")[0].rstrip("/")
    if not base.endswith("/query"):
        base += "/query"
    feats, offset, cap = [], 0, SHARE()["max_features"]
    token = cfg("ARCGIS_TOKEN")
    while True:
        _tick(deadline)
        q = {"f": "json" if esri_json else "geojson", "where": where, "outFields": out_fields, "outSR": "4326", "returnGeometry": "true", "resultOffset": offset, "resultRecordCount": page}
        if order_by:
            q["orderByFields"] = order_by
        if token:
            q["token"] = token
        from urllib.parse import urlencode
        status, data = netsafe.get_json(base + "?" + urlencode(q), timeout=25)
        if status != 200 or not isinstance(data, dict):
            raise ApiError(502, f"ArcGIS service answered HTTP {status}")
        if data.get("error"):
            raise ApiError(502, "ArcGIS service error: " + str(data["error"].get("message", "unknown"))[:200])
        got = data.get("features") or []
        if esri_json:
            got = [{"type": "Feature", "properties": f.get("attributes") or {}, "geometry": geoconv.esri_to_geojson(f.get("geometry"))} for f in got]
        feats += got
        if len(feats) > cap:
            raise ApiError(413, f"more than {cap} features; narrow the query with 'where' or raise REGISTRY_MAX_FEATURES")
        if not got or not (data.get("exceededTransferLimit") or len(got) >= page):
            return feats
        offset += len(got)


# ---------- reading input ----------
def _geojson_crs(fc):
    n = ((fc.get("crs") or {}).get("properties") or {}).get("name", "")
    return geoconv.parse_epsg(n) if n else None


def _read_input(user, b, deadline):
    fmt, opt = str(b.get("format", "")), b.get("options") or {}
    if fmt not in FORMATS:
        raise ApiError(400, f"format must be one of {list(FORMATS)}")
    raw, epsg = None, None
    if b.get("upload_id"):
        raw = _upload_bytes(user, str(b["upload_id"]))
    elif b.get("data_b64"):
        try:
            raw = base64.b64decode(b["data_b64"], validate=True)
        except Exception:
            raise ApiError(400, "data_b64 is not valid base64")
    if raw is not None and len(raw) > MAX_UPLOAD:
        raise ApiError(413, "data exceeds 5 MB for this instance")
    if fmt == "geojson":
        fc = b.get("geojson")
        if fc is None and raw is not None:
            try:
                fc = json.loads(raw)
            except ValueError:
                raise ApiError(400, "not valid JSON")
        if not isinstance(fc, dict) or fc.get("type") != "FeatureCollection" or not isinstance(fc.get("features"), list):
            raise ApiError(400, "geojson must be a FeatureCollection")
        return fc["features"], _geojson_crs(fc), (raw if raw is not None else json.dumps(fc, sort_keys=True).encode())
    if fmt == "shapefile_zip":
        if raw is None:
            raise ApiError(400, "shapefile_zip needs data_b64 (or upload_id) holding the zip")
        feats, epsg = geoconv.read_shapefile_zip(raw)
        return feats, epsg, raw
    if fmt == "csv":
        text = b.get("csv") if b.get("csv") is not None else (raw.decode("utf-8-sig", "replace") if raw is not None else None)
        if not text:
            raise ApiError(400, "csv text is required")
        return geoconv.read_csv_features(text, opt.get("geometry_col"), opt.get("lat_col"), opt.get("lon_col")), None, text.encode()
    if not b.get("url"):
        raise ApiError(400, "arcgis format needs the layer url (e.g. https://host/arcgis/rest/services/Cadastre/MapServer/0)")
    feats = fetch_arcgis(b["url"], str(opt.get("where", "1=1")), str(opt.get("out_fields", "*")), int(opt.get("page_size", 500)), bool(opt.get("esri_json")), opt.get("order_by"), deadline)
    return feats, 4326, json.dumps(feats, sort_keys=True, default=str).encode()


# ---------- validation ----------
def _norm(g):
    def r(c):
        return round(c, 6) if isinstance(c, (int, float)) else [r(x) for x in c]
    return json.dumps(r(g["coordinates"]), separators=(",", ":"))


def _outer_rings(g):
    return [g["coordinates"][0]] if g["type"] == "Polygon" else [p[0] for p in g["coordinates"]]


def _geometry_issues(g, allowed):
    out = []
    if not g:
        return [("error", "NO_GEOMETRY", "feature has no geometry")]
    if g.get("type") not in allowed:
        code = "UNSUPPORTED_MULTIPART" if g.get("type") == "MultiPolygon" and "MultiPolygon" not in allowed else "BAD_GEOMETRY_TYPE"
        return [("error", code, f"{g.get('type')} is not accepted for this target (allowed: {', '.join(allowed)}); split multi-part geometries into separate licences")]
    try:
        rings = [r for poly in (g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]) for r in poly]
        for ring in rings:
            if len(ring) < 4:
                out.append(("error", "TOO_FEW_POINTS", "a ring needs at least 4 points"))
                continue
            if any(not all(isinstance(v, (int, float)) and abs(v) < 1e9 and v == v for v in p[:2]) for p in ring):
                out.append(("error", "NON_FINITE", "coordinates must be finite numbers"))
                continue
            if ring[0][:2] != ring[-1][:2]:
                out.append(("error", "OPEN_RING", "ring is not closed"))
            if any(abs(p[0]) > 180 or abs(p[1]) > 90 for p in ring):
                out.append(("error", "PROJECTED_COORDS", "coordinates are outside lon/lat range: the data looks projected - set crs (e.g. 32737 or 21037)"))
                continue
            if any(not (geoconv.KENYA[0] <= p[0] <= geoconv.KENYA[2] and geoconv.KENYA[1] <= p[1] <= geoconv.KENYA[3]) for p in ring):
                out.append(("error", "OUTSIDE_KENYA", "a vertex lies outside Kenya's bounding box (check crs and axis order)"))
                continue
            si = geoconv.self_intersects(ring)
            if si:
                out.append(("error", "SELF_INTERSECTION", "ring crosses itself"))
                continue
            if si is None:
                out.append(("warn", "CHECK_SKIPPED", "ring has too many vertices to test for self-intersection within the time budget"))
            if abs(geoconv.signed_area(ring)) < 1e-12:
                out.append(("error", "ZERO_AREA", "ring encloses no area"))
    except (KeyError, TypeError, IndexError):
        return [("error", "BAD_GEOMETRY", "malformed coordinates")]
    return out


def _stage(user, source, feats, epsg, opt, deadline):
    """Parse -> reproject -> validate -> diff. Returns (rows, summary)."""
    target, spec = source["target"], TARGETS[source["target"]]
    kf = opt.get("key_field") or spec["key"]
    sf, mf = opt.get("status_field"), opt.get("mineral_field")
    status_map = {str(k).lower(): v for k, v in (opt.get("status_map") or {}).items()}
    rows, seen = [], {}
    for i, f in enumerate(feats):
        _tick(deadline)
        props = f.get("properties") or {}
        key = str(props.get(kf) if props.get(kf) is not None else "").strip()
        issues = []
        try:
            g = geoconv.reproject_geometry(f.get("geometry"), epsg) if epsg not in (None, 4326) else f.get("geometry")
        except (KeyError, TypeError, ValueError, IndexError):
            g, issues = None, [("error", "BAD_GEOMETRY", "could not convert coordinates")]
        if not key:
            issues.append(("error", "MISSING_KEY", f"property '{kf}' is empty"))
        elif key in seen:
            issues.append(("error", "DUPLICATE_KEY", f"key {key!r} also appears in feature {seen[key] + 1}"))
        else:
            seen[key] = i
        issues += _geometry_issues(g, spec["geom"]) if not issues or issues[0][1] != "BAD_GEOMETRY" else []
        diff = {}
        if target == "licences" and key:
            lic = resources.find("licences", key)
            if not lic:
                issues.append(("error", "NOT_IN_REGISTER", "no licence with this reference exists in KNARIS; boundaries can only be loaded for registered licences"))
            else:
                diff["licence_id"], diff["register_status"], diff["mineral"] = lic["id"], lic["status"], (str(props.get(mf)).lower() if mf and props.get(mf) else lic["mineral"])
                if sf and props.get(sf) not in (None, ""):
                    raw_st = str(props[sf]).strip()
                    diff["authority_status"] = str(status_map.get(raw_st.lower(), raw_st))[:30]
                    if diff["authority_status"] != (lic["status"] or ""):
                        diff["status_change"] = {"from": lic["status"], "to": diff["authority_status"]}
                ex = D("SELECT geojson FROM licence_boundaries WHERE licence_id = ?", (lic["id"],))
                if not ex:
                    diff["geometry"] = "NEW"
                elif g and _norm(json.loads(ex[0]["geojson"])) == _norm(g):
                    diff["geometry"] = "UNCHANGED"
                else:
                    diff["geometry"] = "CHANGED"
        elif target == "protected_areas" and key:
            diff["geometry"] = "CHANGED" if D("SELECT 1 FROM protected_areas WHERE ref = ?", (key,)) else "NEW"
        elif target == "land_parcels" and key:
            diff["geometry"] = "CHANGED" if D("SELECT 1 FROM land_parcels WHERE parcel_id = ?", (key,)) else "NEW"
        rows.append({"k": key, "props": props, "geometry": g, "issues": issues, "diff": diff})
    overlaps = _overlaps_within(rows, deadline) if target == "licences" else []
    for ov in overlaps:
        for k in (ov["a"], ov["b"]):
            for r in rows:
                if r["k"] == k and not any(x[1] == "OVERLAP_SAME_MINERAL" for x in r["issues"]):
                    r["issues"].append(("warn", "OVERLAP_SAME_MINERAL", f"overlaps {ov['b'] if k == ov['a'] else ov['a']} (same mineral {ov['mineral']}); the authority may intend this, a licensing officer should confirm"))
    return rows, overlaps


def _overlaps_within(rows, deadline, limit=200):
    cand = [(r["k"], r["diff"].get("mineral"), _outer_rings(r["geometry"])[0], r["diff"].get("licence_id")) for r in rows
            if r["geometry"] and r["geometry"]["type"] == "Polygon" and not any(x[0] == "error" for x in r["issues"]) and r["diff"].get("licence_id")]
    staged_ids = {c[3] for c in cand}
    for b in D("SELECT lb.licence_id, lb.geojson, l.ref, l.mineral FROM licence_boundaries lb JOIN licences l ON l.id = lb.licence_id"):  # boundaries not part of this batch
        if b["licence_id"] not in staged_ids:
            cand.append((b["ref"], b["mineral"], json.loads(b["geojson"])["coordinates"][0], b["licence_id"]))
    out = []
    staged_keys = {r["k"] for r in rows}
    for i in range(len(cand)):
        _tick(deadline)
        for j in range(i + 1, len(cand)):
            a, c = cand[i], cand[j]
            if a[1] != c[1] or (a[0] not in staged_keys and c[0] not in staged_keys):
                continue
            if geoconv.rings_overlap(a[2], c[2]):
                out.append({"a": a[0], "b": c[0], "mineral": a[1]})
                if len(out) >= limit:
                    return out
    return out


def _summarise(rows, overlaps, source, extra=None):
    by_status, codes, diffc = {"VALID": 0, "WARN": 0, "ERROR": 0}, {}, {}
    for r in rows:
        lv = {x[0] for x in r["issues"]}
        r["status"] = "ERROR" if "error" in lv else "WARN" if "warn" in lv else "VALID"
        by_status[r["status"]] += 1
        for x in r["issues"]:
            codes[x[1]] = codes.get(x[1], 0) + 1
        d = r["diff"].get("geometry")
        if d:
            diffc[d] = diffc.get(d, 0) + 1
    s = {"features": len(rows), "by_status": by_status, "issue_codes": codes, "geometry_diff": diffc, "status_changes": sum(1 for r in rows if r["diff"].get("status_change")),
         "overlaps_same_mineral": overlaps[:50], "overlap_pairs": len(overlaps), "applicable": sum(1 for r in rows if r["status"] != "ERROR" and (r["diff"].get("geometry") != "UNCHANGED" or r["diff"].get("status_change"))),
         "accuracy_note": "Arc 1960 data is converted with a 3-parameter shift (metres to tens of metres); request WGS 84 or a grid-shift transformation for survey-grade work." if (source.get("crs") or "").startswith(("EPSG:21", "EPSG:4210")) else None}
    s.update(extra or {})
    return s


# ---------- public API ----------
def create_source(user, b):
    t0 = time.monotonic()
    deadline = t0 + SHARE()["seconds"]
    authority, dataset, target = str(b.get("authority", "")).strip()[:120], str(b.get("dataset", "")).strip()[:120], str(b.get("target", "licences"))
    terms = str(b.get("licence_terms", "")).strip()[:500]
    if not authority or not dataset:
        raise ApiError(400, "authority (who publishes the data) and dataset (its name) are required")
    if target not in TARGETS:
        raise ApiError(400, f"target must be one of {list(TARGETS)}")
    if not terms:
        raise ApiError(400, "licence_terms is required: record the agreement or open-data licence that permits KNARIS to hold this data")
    opt = b.get("options") or {}
    if not isinstance(opt, dict):
        raise ApiError(400, "options must be an object")
    feats, file_epsg, raw = _read_input(user, b, deadline)
    if len(feats) > SHARE()["max_features"]:
        raise ApiError(413, f"{len(feats)} features exceed the limit of {SHARE()['max_features']} for this instance; split the dataset")
    given = geoconv.parse_epsg(b.get("crs"))
    epsg = given or file_epsg
    if b.get("format") == "shapefile_zip" and epsg is None:
        raise ApiError(400, "the shapefile has no readable .prj; state the crs (e.g. 4326, 32737, 21037)")
    src = dict(id=uid(), ref=next_ref("data_sources", "KN-SRC"), authority=authority, dataset=dataset, target=target, format=b["format"], licence_terms=terms,
               version=str(b.get("version") or now()[:10])[:40], crs=f"EPSG:{epsg or 4326}", retrieved_at=str(b.get("retrieved_at") or now()), sha256=hashlib.sha256(raw).hexdigest(),
               full_snapshot=1 if b.get("full_snapshot") else 0, options=json.dumps(opt, default=str)[:2000], status="STAGED", created_by=user["u"], created_at=now())
    rows, overlaps = _stage(user, src, feats, epsg, opt, deadline)
    summary = _summarise(rows, overlaps, src, {"input_crs": src["crs"], "crs_source": "stated" if given else "file .prj" if file_epsg else "assumed WGS 84", "processing_seconds": round(time.monotonic() - t0, 2)})
    if src["full_snapshot"] and target == "licences":
        keys = {r["k"] for r in rows}
        summary["removed_from_authority"] = [x["ref"] for x in D("SELECT l.ref FROM registry_provenance p JOIN data_sources s ON s.id = p.source_id JOIN licences l ON l.id = p.licence_id WHERE s.authority = ? AND s.dataset = ?", (authority, dataset)) if x["ref"] not in keys][:200]
    src["summary"] = json.dumps(summary, default=str)

    def save():
        insert("data_sources", src)
        for r in rows:
            D("INSERT INTO registry_staging VALUES (?,?,?,?,?,?,?,?)", (uid(), src["id"], r["k"], json.dumps(r["props"], default=str)[:3000], json.dumps(r["geometry"]) if r["geometry"] else None, r["status"], json.dumps([{"level": x[0], "code": x[1], "message": x[2]} for x in r["issues"]]), json.dumps(r["diff"])))
    _tx(save)
    if b.get("upload_id"):
        _drop_upload(str(b["upload_id"]))
    audit(user["u"], "REGISTRY_SOURCE_STAGED", "data-sources", src["ref"], {"authority": authority, "dataset": dataset, "target": target, "sha256": src["sha256"], "features": len(rows), "by_status": summary["by_status"]})
    return {**_public(src), "summary": summary, "next": "review the validation report, then a different officer approves (POST /registry/sources/<ref>/approve) before apply"}


def _public(s):
    return {k: v for k, v in s.items() if k not in ("options", "id")}


def _get(ref):
    s = D("SELECT * FROM data_sources WHERE ref = ?", (ref,))
    if not s:
        raise ApiError(404, "data source not found")
    return s[0]


def list_sources():
    out = D("SELECT ref, authority, dataset, target, format, version, crs, status, retrieved_at, created_by, approved_by, created_at, applied_at, summary FROM data_sources ORDER BY created_at DESC LIMIT 100")
    for s in out:
        sm = json.loads(s.pop("summary") or "{}")
        s["features"], s["by_status"], s["applicable"] = sm.get("features"), sm.get("by_status"), sm.get("applicable")
    return out


def detail(ref):
    s = _get(ref)
    out = {k: v for k, v in s.items() if k not in ("id", "options", "summary")}
    out["summary"], out["options"] = json.loads(s["summary"] or "{}"), json.loads(s["options"] or "{}")
    return out


def features(ref, status=None, limit=100):
    s = _get(ref)
    q, p = "SELECT k, status, issues, diff, props FROM registry_staging WHERE source_id = ?", [s["id"]]
    if status:
        q, p = q + " AND status = ?", p + [status.upper()]
    rows = D(q + " ORDER BY k LIMIT ?", tuple(p + [max(1, min(int(limit), 500))]))
    for r in rows:
        r["issues"], r["diff"], r["props"] = json.loads(r["issues"]), json.loads(r["diff"]), json.loads(r["props"])
    return rows


def approve(user, ref, b):
    s = _get(ref)
    if s["status"] != "STAGED":
        raise ApiError(409, f"source is {s['status']}; only STAGED sources can be approved")
    if s["created_by"] == user["u"]:
        raise ApiError(403, "dual control: the person who staged the data cannot approve it")
    sm = json.loads(s["summary"])
    if not sm["applicable"]:
        raise ApiError(409, "nothing in this source can be applied (all features are in error or unchanged)")
    D("UPDATE data_sources SET status = 'APPROVED', approved_by = ?, approved_at = ? WHERE id = ?", (user["u"], now(), s["id"]))
    audit(user["u"], "REGISTRY_SOURCE_APPROVED", "data-sources", ref, {"applicable": sm["applicable"], "errors_skipped": sm["by_status"]["ERROR"], "note": str(b.get("note", ""))[:200]})
    return {"ref": ref, "status": "APPROVED", "approved_by": user["u"], "will_apply": sm["applicable"], "will_skip_errors": sm["by_status"]["ERROR"]}


def reject(user, ref, b):
    s = _get(ref)
    if s["status"] not in ("STAGED", "APPROVED"):
        raise ApiError(409, f"source is {s['status']} and cannot be rejected")
    reason = str(b.get("reason", "")).strip()[:300]
    if not reason:
        raise ApiError(400, "reason is required")
    D("UPDATE data_sources SET status = 'REJECTED' WHERE id = ?", (s["id"],))
    audit(user["u"], "REGISTRY_SOURCE_REJECTED", "data-sources", ref, {"reason": reason})
    return {"ref": ref, "status": "REJECTED"}


def _apply_one(source, row, diff, geom, props):
    t, k, ts = source["target"], row["k"], now()
    if t == "licences":
        lid = diff["licence_id"]
        eb = D("SELECT geojson, source FROM licence_boundaries WHERE licence_id = ?", (lid,))
        lic = D("SELECT status FROM licences WHERE id = ?", (lid,))[0]
        before = {"boundary": eb[0]["geojson"] if eb else None, "boundary_source": eb[0]["source"] if eb else None, "status": lic["status"], "provenance": (D("SELECT * FROM registry_provenance WHERE licence_id = ?", (lid,)) or [None])[0]}
        if diff.get("geometry") != "UNCHANGED":
            integrations._store_boundary(lid, geom, "AUTHORITY:" + source["ref"])
        if diff.get("status_change"):
            D("UPDATE licences SET status = ? WHERE id = ?", (diff["status_change"]["to"], lid))
        D("DELETE FROM registry_provenance WHERE licence_id = ?", (lid,))
        D("INSERT INTO registry_provenance VALUES (?,?,?,?,?,?)", (lid, source["id"], source["ref"], source["authority"], source["version"], ts))
        after = {"geometry": diff.get("geometry"), "status": diff.get("status_change", {}).get("to", lic["status"])}
    else:
        table, kc = ("protected_areas", "ref") if t == "protected_areas" else ("land_parcels", "parcel_id")
        ex = D(f"SELECT * FROM {table} WHERE {kc} = ?", (k,))
        before = ex[0] if ex else None
        D(f"DELETE FROM {table} WHERE {kc} = ?", (k,))
        if t == "protected_areas":
            D("INSERT INTO protected_areas VALUES (?,?,?,?,?,?,?)", (uid(), k, str(props.get("name") or props.get("NAME") or k)[:200], str(props.get(row["opt"].get("category_field", "category")) or "")[:80], json.dumps(geom), source["id"], ts))
        else:
            D("INSERT INTO land_parcels VALUES (?,?,?,?,?,?)", (uid(), k, str(props.get(row["opt"].get("owner_field", "owner")) or "")[:200], json.dumps(geom), source["id"], ts))
        after = {"geometry": "applied"}
    D("INSERT INTO registry_applied VALUES (?,?,?,?,?,?,?)", (uid(), source["id"], t, k, json.dumps(before, default=str), json.dumps(after, default=str), ts))


def apply(user, ref):
    s = _get(ref)
    if s["status"] != "APPROVED":
        raise ApiError(409, f"source is {s['status']}; apply needs APPROVED (dual-control approval first)")
    opt = json.loads(s["options"] or "{}")
    ok, failed, skipped = 0, [], 0
    for r in D("SELECT * FROM registry_staging WHERE source_id = ? ORDER BY k", (s["id"],)):
        diff = json.loads(r["diff"])
        if r["status"] == "ERROR" or (diff.get("geometry") == "UNCHANGED" and not diff.get("status_change")):
            skipped += 1
            continue
        try:
            _tx(lambda: _apply_one(s, {"k": r["k"], "opt": opt}, diff, json.loads(r["geojson"]) if r["geojson"] else None, json.loads(r["props"])))
            ok += 1
        except ApiError as e:
            failed.append({"key": r["k"], "error": e.msg})
            D("UPDATE registry_staging SET status = 'FAILED' WHERE id = ?", (r["id"],))
    D("UPDATE data_sources SET status = 'APPLIED', applied_at = ? WHERE id = ?", (now(), s["id"]))
    audit(user["u"], "REGISTRY_SOURCE_APPLIED", "data-sources", ref, {"applied": ok, "skipped": skipped, "failed": len(failed), "target": s["target"], "sha256": s["sha256"]})
    return {"ref": ref, "status": "APPLIED", "applied": ok, "skipped": skipped, "failed": failed, "rollback": f"POST /registry/sources/{ref}/rollback undoes this batch while it is the latest for '{s['target']}'"}


def rollback(user, ref):
    s = _get(ref)
    if s["status"] != "APPLIED":
        raise ApiError(409, "only an APPLIED source can be rolled back")
    later = D("SELECT ref FROM data_sources WHERE target = ? AND status = 'APPLIED' AND applied_at > ? AND ref <> ?", (s["target"], s["applied_at"], ref))
    if later:
        raise ApiError(409, f"{later[0]['ref']} was applied after this one; roll that back first (only the latest batch can be undone)")

    def undo():
        for a in D("SELECT * FROM registry_applied WHERE source_id = ? ORDER BY ts DESC, id", (s["id"],)):
            before = json.loads(a["before_state"])
            if s["target"] == "licences":
                lic = resources.find("licences", a["k"])
                if not lic:
                    continue
                D("DELETE FROM licence_boundaries WHERE licence_id = ?", (lic["id"],))
                if before.get("boundary"):
                    D("INSERT INTO licence_boundaries (id, licence_id, geojson, source, updated_at) VALUES (?,?,?,?,?)", (uid(), lic["id"], before["boundary"], before.get("boundary_source"), now()))
                D("UPDATE licences SET status = ? WHERE id = ?", (before.get("status"), lic["id"]))
                D("DELETE FROM registry_provenance WHERE licence_id = ?", (lic["id"],))
                if before.get("provenance"):
                    p = before["provenance"]
                    D("INSERT INTO registry_provenance VALUES (?,?,?,?,?,?)", (p["licence_id"], p["source_id"], p["source_ref"], p["authority"], p["version"], p["applied_at"]))
            else:
                table, kc = ("protected_areas", "ref") if s["target"] == "protected_areas" else ("land_parcels", "parcel_id")
                D(f"DELETE FROM {table} WHERE {kc} = ?", (a["k"],))
                if before:
                    cols = list(before)
                    D(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(before[c] for c in cols))
        D("UPDATE data_sources SET status = 'ROLLED_BACK', rolled_back_at = ? WHERE id = ?", (now(), s["id"]))
    _tx(undo)
    audit(user["u"], "REGISTRY_SOURCE_ROLLED_BACK", "data-sources", ref, {"target": s["target"]})
    return {"ref": ref, "status": "ROLLED_BACK"}


def reconcile(ref=None):
    if ref:
        s = _get(ref)
    else:
        r = D("SELECT * FROM data_sources WHERE target = 'licences' AND status IN ('APPLIED','APPROVED','STAGED') ORDER BY created_at DESC LIMIT 1")
        if not r:
            raise ApiError(404, "no licence data source has been loaded yet")
        s = r[0]
    if s["target"] != "licences":
        raise ApiError(400, "reconciliation compares the licence register; pick a licences source")
    rows = D("SELECT k, status, diff, issues, geojson FROM registry_staging WHERE source_id = ?", (s["id"],))
    auth_keys, status_mismatch, boundary_pending, not_in_register = set(), [], [], []
    for r in rows:
        d, iss = json.loads(r["diff"]), json.loads(r["issues"])
        auth_keys.add(r["k"])
        if any(i["code"] == "NOT_IN_REGISTER" for i in iss):
            not_in_register.append(r["k"])
            continue
        lic = resources.find("licences", r["k"])  # compare with the register as it is NOW, not as it was when staged
        if not lic or r["status"] == "ERROR":
            continue
        if d.get("authority_status") and d["authority_status"] != (lic["status"] or ""):
            status_mismatch.append({"licence": r["k"], "from": lic["status"], "to": d["authority_status"]})
        cur = D("SELECT geojson FROM licence_boundaries WHERE licence_id = ?", (lic["id"],))
        if r["geojson"] and (not cur or _norm(json.loads(cur[0]["geojson"])) != _norm(json.loads(r["geojson"]))):
            boundary_pending.append({"licence": r["k"], "difference": "NEW" if not cur else "CHANGED"})
    only_register = [l["ref"] for l in D("SELECT ref FROM licences ORDER BY ref") if l["ref"] not in auth_keys]
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(s["retrieved_at"].replace("Z", "+00:00"))).days
    except ValueError:
        age = None
    stale_days = int(cfg("REGISTRY_STALE_DAYS", "30"))
    no_prov = D("SELECT COUNT(*) AS c FROM licence_boundaries lb WHERE NOT EXISTS (SELECT 1 FROM registry_provenance p WHERE p.licence_id = lb.licence_id)")[0]["c"]
    return {"source": s["ref"], "authority": s["authority"], "dataset": s["dataset"], "version": s["version"], "source_status": s["status"],
            "complete_snapshot": bool(s["full_snapshot"]), "licences_only_in_authority_data": not_in_register,
            "licences_only_in_register": only_register if s["full_snapshot"] else {"count": len(only_register), "note": "not meaningful: this source was not declared a full snapshot (full_snapshot=true)"},
            "status_mismatches": status_mismatch, "boundaries_not_yet_aligned": boundary_pending, "boundaries_without_authority_provenance": no_prov,
            "data_age_days": age, "stale": age is None or age > stale_days, "stale_after_days": stale_days}


def run_overlaps(user):
    """Licence boundaries against protected areas / no-go zones (risk signals) and against land parcels (existing land_overlap logic)."""
    found = []
    pas = [(p["ref"], p["name"], _outer_rings(json.loads(p["geojson"]))) for p in D("SELECT * FROM protected_areas")]
    from .intel import _emit
    for b in D("SELECT lb.geojson, l.ref FROM licence_boundaries lb JOIN licences l ON l.id = lb.licence_id"):
        ring = json.loads(b["geojson"])["coordinates"][0]
        for ref, name, rings in pas:
            if any(geoconv.rings_overlap(ring, r) for r in rings):
                found.append({"licence": b["ref"], "protected_area": name})
                _emit([], "protected_area_overlap", "licences", b["ref"], "high", 0.7, f"Licence {b['ref']} boundary overlaps protected area / no-go zone '{name}'. Confirm lawful access before any field operation.", {"protected_area": ref})
    parcels = [{"parcel_id": p["parcel_id"], "owner": p["owner"], "polygon": json.loads(p["geojson"]) if json.loads(p["geojson"])["type"] == "Polygon" else {"type": "Polygon", "coordinates": json.loads(p["geojson"])["coordinates"][0]}} for p in D("SELECT * FROM land_parcels")]
    land = integrations.land_overlap(parcels) if parcels else []
    audit(user["u"], "REGISTRY_OVERLAP_CHECK", "registry", "overlaps", {"protected_area_overlaps": len(found), "land_overlaps": len(land)})
    return {"protected_area_overlaps": found, "land_parcel_overlaps": land, "protected_areas_checked": len(pas), "parcels_checked": len(parcels)}


def list_layer(kind):
    if kind == "protected-areas":
        return [{"ref": r["ref"], "name": r["name"], "category": r["category"], "updated_at": r["updated_at"]} for r in D("SELECT ref, name, category, updated_at FROM protected_areas ORDER BY name")]
    return [{"parcel_id": r["parcel_id"], "owner": r["owner"], "updated_at": r["updated_at"]} for r in D("SELECT parcel_id, owner, updated_at FROM land_parcels ORDER BY parcel_id LIMIT 500")]
