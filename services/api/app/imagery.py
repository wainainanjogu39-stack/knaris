"""Satellite imagery: free, keyless Sentinel-2 scene discovery through a STAC API, coverage monitoring, analyst detections and map-tile configuration.

What this module DOES: finds and caches real scene metadata (Sentinel-2 L2A by default) over licence boundaries, tells analysts when new
cloud-free scenes exist, lets analysts (or an external remote-sensing tool / paid provider) record DETECTIONS that feed the existing
satellite_observations table, so the activity-outside-boundary detector and /geo/imagery work unchanged on real findings.
What it does NOT do: it never decides that anything was detected from a thumbnail or from scene metadata, and it does no computer vision.
Optional TITILER_URL (a self-hosted titiler) can render a boundary-clipped preview or statistics from a scene's COG - that hook is tested only against a mock.

Providers: IMAGERY_STAC_URL (default Element84 Earth Search https://earth-search.aws.element84.com/v1; Copernicus Data Space STAC or a self-hosted
STAC work the same way), IMAGERY_COLLECTION (default sentinel-2-l2a). All calls go through netsafe: in the government profile nothing leaves the server
until EGRESS_ALLOWLIST contains the STAC host; cached scenes stay readable either way."""
import json, urllib.parse
from . import netsafe, resources, routes, security, state
from .geom import haversine  # noqa: F401
from .intel import point_in_polygon, _emit
from .state import ApiError, now, uid, insert, next_ref, audit, cfg

D = lambda sql, p=(): state.DB.run(sql, p)
DEFAULT_STAC = "https://earth-search.aws.element84.com/v1"
KENYA = (33.0, -5.5, 42.5, 6.0)  # lon_min, lat_min, lon_max, lat_max with a small margin
KINDS = {"excavation", "clearing", "stockpile", "tailings", "other"}
GIBS = "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/{layer}/default/{{date}}/GoogleMapsCompatible_Level9/{{z}}/{{y}}/{{x}}.jpg"


def stac_url():
    return cfg("IMAGERY_STAC_URL", DEFAULT_STAC).rstrip("/")


def collection():
    return cfg("IMAGERY_COLLECTION", "sentinel-2-l2a")


def _meta(k, v):
    D("DELETE FROM imagery_meta WHERE k = ?", (k,))
    D("INSERT INTO imagery_meta (k, v) VALUES (?,?)", (k, str(v)))


def _get_meta(k):
    r = D("SELECT v FROM imagery_meta WHERE k = ?", (k,))
    return r[0]["v"] if r else None


# ---------- geometry helpers ----------
def _in_kenya(lon, lat):
    return KENYA[0] <= lon <= KENYA[2] and KENYA[1] <= lat <= KENYA[3]


def licence_bbox(lic):
    """[min_lon, min_lat, max_lon, max_lat] from the licence boundary, else a ~2 km box around its first site."""
    b = D("SELECT geojson FROM licence_boundaries WHERE licence_id = ?", (lic["id"],))
    if b:
        pts = json.loads(b[0]["geojson"])["coordinates"][0]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return [min(xs), min(ys), max(xs), max(ys)]
    s = D("SELECT lat, lon FROM sites WHERE licence_id = ? AND lat IS NOT NULL", (lic["id"],))
    if s:
        d = 0.02
        return [s[0]["lon"] - d, s[0]["lat"] - d, s[0]["lon"] + d, s[0]["lat"] + d]
    raise ApiError(400, "this licence has no boundary and no site coordinates yet; set a boundary first")


def _bbox_arg(b):
    try:
        bb = [float(x) for x in b]
        assert len(bb) == 4 and bb[0] < bb[2] and bb[1] < bb[3] and _in_kenya(bb[0], bb[1]) and _in_kenya(bb[2], bb[3])
        assert bb[2] - bb[0] <= 2 and bb[3] - bb[1] <= 2
        return bb
    except Exception:
        raise ApiError(400, "bbox must be [min_lon, min_lat, max_lon, max_lat] inside Kenya and no larger than 2 x 2 degrees")


def _date(v, name):
    s = str(v or "")
    if len(s) < 10 or not (s[:4].isdigit() and s[4] == "-" and s[5:7].isdigit() and s[7] == "-" and s[8:10].isdigit()):
        raise ApiError(400, f"{name} must be a date like 2026-12-01")
    return s[:10]


# ---------- STAC ----------
def _scene(f):
    p, a = f.get("properties") or {}, f.get("assets") or {}
    keep = {}
    for k in ("visual", "thumbnail", "rendered_preview", "red", "green", "blue", "nir", "swir16", "swir22", "scl", "B04", "B08", "B11", "TCI", "TCI_10m"):
        if k in a and isinstance(a[k], dict) and str(a[k].get("href", "")).startswith("https://"):
            keep[k] = a[k]["href"]
    thumb = keep.get("thumbnail") or keep.get("rendered_preview") or ""
    mgrs = p.get("grid:code") or p.get("s2:mgrs_tile") or ""
    if not mgrs and p.get("mgrs:utm_zone"):
        mgrs = f"{p.get('mgrs:utm_zone')}{p.get('mgrs:latitude_band', '')}{p.get('mgrs:grid_square', '')}"
    return {"scene_id": str(f.get("id", ""))[:120], "datetime": str(p.get("datetime") or p.get("start_datetime") or "")[:25], "cloud_cover": p.get("eo:cloud_cover"),
            "mgrs": str(mgrs)[:20], "bbox": f.get("bbox"), "footprint": f.get("geometry"), "thumbnail": thumb, "assets": keep}


def stac_search(bbox, d_from, d_to, max_cloud=30, limit=20):
    if security.rate_limited("imagery:provider", int(cfg("IMAGERY_RATE", "30"))):
        raise ApiError(429, "imagery provider rate limit reached; try again in a minute (cached scenes remain available)")
    body = {"collections": [collection()], "bbox": bbox, "datetime": f"{d_from}T00:00:00Z/{d_to}T23:59:59Z", "limit": max(1, min(int(limit), 100)),
            "sortby": [{"field": "properties.datetime", "direction": "desc"}]}
    if cfg("IMAGERY_CLOUD_FILTER", "query") == "query":
        body["query"] = {"eo:cloud_cover": {"lt": float(max_cloud)}}
    status, data = netsafe.get_json(stac_url() + "/search", method="POST", body=body, headers={"Accept": "application/geo+json, application/json"}, timeout=int(cfg("IMAGERY_TIMEOUT", "25")))
    if status != 200 or not isinstance(data, dict) or not isinstance(data.get("features"), list):
        raise ApiError(502, f"STAC provider returned HTTP {status} without a feature list")
    out = [_scene(f) for f in data["features"] if isinstance(f, dict)]
    return [s for s in out if s["scene_id"] and (s["cloud_cover"] is None or s["cloud_cover"] <= float(max_cloud))]


def _store(licence_id, scenes):
    new = 0
    for s in scenes:
        ex = D("SELECT id FROM imagery_scenes WHERE scene_id = ? AND licence_id = ?", (s["scene_id"], licence_id))
        if ex:
            D("UPDATE imagery_scenes SET fetched_at = ?, cloud_cover = ? WHERE id = ?", (now(), s["cloud_cover"], ex[0]["id"]))
            continue
        insert("imagery_scenes", dict(id=uid(), scene_id=s["scene_id"], collection=collection(), provider=urllib.parse.urlparse(stac_url()).hostname, licence_id=licence_id, datetime=s["datetime"],
                                      cloud_cover=s["cloud_cover"], mgrs=s["mgrs"], bbox=json.dumps(s["bbox"]), footprint=json.dumps(s["footprint"]), thumbnail=s["thumbnail"],
                                      assets=json.dumps(s["assets"]), fetched_at=now()))
        new += 1
    return new


def _cached(licence_id, limit=50, max_cloud=100):
    rows = D("SELECT * FROM imagery_scenes WHERE licence_id = ? ORDER BY datetime DESC LIMIT ?", (licence_id, int(limit)))
    return [_pub(r) for r in rows if r["cloud_cover"] is None or r["cloud_cover"] <= max_cloud]


def _pub(r):
    return {"scene_id": r["scene_id"], "datetime": r["datetime"], "cloud_cover": r["cloud_cover"], "mgrs": r["mgrs"], "thumbnail": r["thumbnail"], "assets": json.loads(r["assets"] or "{}"),
            "provider": r["provider"], "reviewed_by": r["reviewed_by"], "review_result": r["review_result"], "fetched_at": r["fetched_at"]}


def _provider_down(e):
    return e.code in (502, 503, 504, 403, 429)


def search(user, b):
    lic = None
    if b.get("licence_ref"):
        lic = resources.find("licences", str(b["licence_ref"]))
        if not lic:
            raise ApiError(404, "licence not found")
        bbox = licence_bbox(lic)
    else:
        bbox = _bbox_arg(b.get("bbox") or [])
    d_to = _date(b.get("to") or now()[:10], "to")
    d_from = _date(b.get("from") or _days_before(d_to, 30), "from")
    if d_from > d_to:
        raise ApiError(400, "from must not be after to")
    max_cloud = float(b.get("max_cloud", 30))
    if not 0 <= max_cloud <= 100:
        raise ApiError(400, "max_cloud must be 0-100")
    limit = int(b.get("limit", 20))
    try:
        scenes = stac_search(bbox, d_from, d_to, max_cloud, limit)
        _meta("last_success", now())
        _meta("last_error", "")
        new = _store(lic["id"], scenes) if lic else 0
        if lic:
            audit(user["u"], "IMAGERY_SEARCH", "licences", lic["ref"], {"scenes": len(scenes), "new": new, "from": d_from, "to": d_to})
        return {"source": "provider", "provider": stac_url(), "collection": collection(), "licence": lic["ref"] if lic else None, "bbox": bbox, "scenes": scenes, "new_scenes_cached": new}
    except ApiError as e:
        if not _provider_down(e):
            raise
        _meta("last_error", f"{e.code} {e.msg}")
        _meta("last_error_at", now())
        cached = _cached(lic["id"], limit, max_cloud) if lic else []
        if cached:
            return {"source": "cache", "provider_error": e.msg, "licence": lic["ref"], "bbox": bbox, "scenes": [c for c in cached if d_from <= c["datetime"][:10] <= d_to] or cached,
                    "note": "The imagery provider could not be reached, so previously cached scenes are shown."}
        raise ApiError(e.code, e.msg + (" - in the government profile add the STAC host to EGRESS_ALLOWLIST" if cfg("DEPLOYMENT_PROFILE") == "government" and e.code in (503, 403) else "") + "; no cached scenes exist yet for this request")


def _days_before(d, n):
    from datetime import date, timedelta
    y, m, dd = int(d[:4]), int(d[5:7]), int(d[8:10])
    return (date(y, m, dd) - timedelta(days=n)).isoformat()


def scenes(user, licence_ref):
    lic = resources.find("licences", licence_ref or "")
    if not lic:
        raise ApiError(404, "licence not found")
    return {"licence": lic["ref"], "scenes": _cached(lic["id"], 100)}


def review(user, b):
    lic = resources.find("licences", str(b.get("licence_ref", "")))
    res = str(b.get("result", ""))
    if not lic or res not in ("no_change", "detections_recorded", "cloud_obscured", "unusable"):
        raise ApiError(400, "licence_ref and result (no_change, detections_recorded, cloud_obscured, unusable) are required")
    r = D("SELECT id FROM imagery_scenes WHERE scene_id = ? AND licence_id = ?", (str(b.get("scene_id", "")), lic["id"]))
    if not r:
        raise ApiError(404, "scene not cached for this licence")
    D("UPDATE imagery_scenes SET reviewed_by = ?, reviewed_at = ?, review_result = ? WHERE id = ?", (user["u"], now(), res, r[0]["id"]))
    audit(user["u"], "IMAGERY_SCENE_REVIEWED", "licences", lic["ref"], {"scene": b["scene_id"], "result": res})
    return {"scene_id": b["scene_id"], "review_result": res, "reviewed_by": user["u"]}


def monitor_run(user):
    """Look for new scenes over every licence that has a boundary or site. Quota-safe: at most IMAGERY_MONITOR_BATCH licences per run and a per-licence minimum interval."""
    batch, min_h = int(cfg("IMAGERY_MONITOR_BATCH", "10")), float(cfg("IMAGERY_MIN_INTERVAL_H", "12"))
    results, done, today = [], 0, now()[:10]
    from datetime import datetime, timedelta, timezone
    for lic in D("SELECT * FROM licences ORDER BY created_at"):
        if done >= batch:
            results.append({"note": f"batch limit of {batch} licences reached; run again later for the rest"})
            break
        chk = D("SELECT * FROM imagery_checks WHERE licence_id = ?", (lic["id"],))
        if chk and chk[0]["last_check"]:
            age = (datetime.now(timezone.utc) - datetime.strptime(chk[0]["last_check"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)) / timedelta(hours=1)
            if age < min_h:
                continue
        try:
            bbox = licence_bbox(lic)
        except ApiError:
            continue
        since = (chk[0]["last_scene_datetime"] or "")[:10] if chk and chk[0]["last_scene_datetime"] else _days_before(today, 30)
        try:
            sc = stac_search(bbox, since, today, float(cfg("IMAGERY_MONITOR_CLOUD", "30")), 20)
        except ApiError as e:
            _meta("last_error", f"{e.code} {e.msg}")
            _meta("last_error_at", now())
            results.append({"licence": lic["ref"], "error": e.msg})
            if _provider_down(e):
                break  # no point asking again for every other licence
            continue
        _meta("last_success", now())
        new = _store(lic["id"], sc)
        latest = max([s["datetime"] for s in sc] + [(chk[0]["last_scene_datetime"] if chk and chk[0]["last_scene_datetime"] else "")])
        D("DELETE FROM imagery_checks WHERE licence_id = ?", (lic["id"],))
        D("INSERT INTO imagery_checks VALUES (?,?,?,?,?,?)", (lic["id"], now(), latest, "ok", "", new))
        results.append({"licence": lic["ref"], "scenes_found": len(sc), "new_scenes": new})
        done += 1
    audit(user["u"], "IMAGERY_MONITOR_RUN", "imagery", "monitor", {"licences_checked": done})
    return {"checked": done, "results": results, "note": "New scenes are listed for analyst review. Nothing is reported as a detection until an analyst records one."}


def monitor_status():
    out = []
    for lic in D("SELECT id, ref, mineral, county FROM licences ORDER BY ref"):
        c = D("SELECT * FROM imagery_checks WHERE licence_id = ?", (lic["id"],))
        n = D("SELECT COUNT(*) AS c FROM imagery_scenes WHERE licence_id = ?", (lic["id"],))[0]["c"]
        pend = D("SELECT COUNT(*) AS c FROM imagery_scenes WHERE licence_id = ? AND reviewed_by IS NULL", (lic["id"],))[0]["c"]
        out.append({"licence": lic["ref"], "county": lic["county"], "last_check": c[0]["last_check"] if c else None, "latest_scene": c[0]["last_scene_datetime"] if c else None,
                    "scenes_cached": n, "awaiting_review": pend})
    return out


# ---------- detections ----------
def _first_point(g):
    """Representative [lon, lat] of a Point / Polygon / MultiPolygon geometry (a point guaranteed to lie inside the polygon where possible)."""
    t, c = g.get("type"), g.get("coordinates")
    if t == "Point":
        return float(c[0]), float(c[1])
    if t == "MultiPolygon":
        c, t = c[0], "Polygon"
    if t == "Polygon":
        ring = c[0]
        if len(ring) < 4:
            raise ValueError("polygon ring needs at least 4 points")
        n = len(ring) - 1
        cx, cy = sum(p[0] for p in ring[:-1]) / n, sum(p[1] for p in ring[:-1]) / n
        return (cx, cy) if point_in_polygon(cx, cy, ring) else (float(ring[0][0]), float(ring[0][1]))
    raise ValueError("geometry must be Point, Polygon or MultiPolygon")


def _features(g):
    if not isinstance(g, dict):
        raise ApiError(400, "geojson is required")
    if g.get("type") == "FeatureCollection":
        fs = g.get("features") or []
    elif g.get("type") == "Feature":
        fs = [g]
    else:
        fs = [{"type": "Feature", "geometry": g, "properties": {}}]
    if not fs or len(fs) > 500:
        raise ApiError(400, "provide 1-500 features")
    return fs


def _containing_licence(lon, lat):
    for r in D("SELECT licence_id, geojson FROM licence_boundaries"):
        if point_in_polygon(lon, lat, json.loads(r["geojson"])["coordinates"][0]):
            return r["licence_id"]
    return None


def record_detections(user, b, method=None):
    method = method or str(b.get("method", "manual"))
    if method not in ("manual", "provider"):
        raise ApiError(400, "method must be manual or provider")
    provider = str(b.get("provider", ""))[:60]
    if method == "provider" and not provider:
        raise ApiError(400, "provider (the name of the tool or vendor that produced the detections) is required for method=provider")
    default_lic = None
    if b.get("licence_ref"):
        default_lic = resources.find("licences", str(b["licence_ref"]))
        if not default_lic:
            raise ApiError(404, "licence not found")
    created, errors = [], []
    for i, f in enumerate(_features(b.get("geojson"))):
        pr = f.get("properties") or {}
        try:
            kind = str(pr.get("kind", b.get("kind", "excavation")))
            conf = float(pr.get("confidence", b.get("confidence", 0.5)))
            if kind not in KINDS or not 0 <= conf <= 1:
                raise ValueError(f"kind must be one of {sorted(KINDS)} and confidence 0-1")
            lon, lat = _first_point(f.get("geometry") or {})
            if not _in_kenya(lon, lat):
                raise ValueError("location is outside Kenya")
            lic_id = None
            ref = pr.get("licence_ref") or (default_lic and default_lic["ref"])
            if ref:
                lic = resources.find("licences", str(ref))
                if not lic:
                    raise ValueError(f"licence {ref} not found")
                lic_id = lic["id"]
            else:
                lic_id = _containing_licence(lon, lat)
            when = str(pr.get("observed_at") or b.get("observed_at") or now())[:25]
            if len(when) < 10 or not when[:4].isdigit():
                raise ValueError("observed_at must be an ISO date or timestamp")
        except (ValueError, TypeError, KeyError, IndexError) as e:
            errors.append({"feature": i, "error": str(e)})
            continue
        src = ("PROVIDER:" + provider) if method == "provider" else "ANALYST:" + user["u"]
        with state.LOCK:
            obs_ref = next_ref("satellite_observations", "KN-OBS")
            insert("satellite_observations", dict(id=uid(), ref=obs_ref, licence_id=lic_id, lat=lat, lon=lon, kind=kind, observed_at=when, source=src))
            inside = None
            if lic_id:
                bd = D("SELECT geojson FROM licence_boundaries WHERE licence_id = ?", (lic_id,))
                inside = int(point_in_polygon(lon, lat, json.loads(bd[0]["geojson"])["coordinates"][0])) if bd else None
            dref = next_ref("imagery_detections", "KN-DET")
            insert("imagery_detections", dict(id=uid(), ref=dref, scene_id=str(pr.get("scene_id", b.get("scene_id", "")))[:120], licence_id=lic_id, kind=kind, confidence=conf, geojson=json.dumps(f.get("geometry"))[:20000],
                                              lat=lat, lon=lon, method=method, provider=provider, analyst=user["u"], note=str(pr.get("note", b.get("note", "")))[:500], obs_ref=obs_ref, inside_licence=inside, created_at=now()))
        if lic_id is None:
            _emit([], "unlicensed_activity_detected", "imagery-detections", dref, "medium", min(conf, 0.6),
                  f"{src} recorded possible {kind} at ({lat:.4f}, {lon:.4f}) which lies inside no licence boundary. Imagery indicator - verify by field inspection before any action.", {"observation": obs_ref, "method": method})
        created.append({"detection": dref, "observation": obs_ref, "kind": kind, "lat": round(lat, 5), "lon": round(lon, 5), "licence_id_known": lic_id is not None, "inside_licence": inside})
    if created:
        audit(user["u"], "IMAGERY_DETECTIONS_RECORDED", "imagery", created[0]["detection"], {"count": len(created), "method": method, "provider": provider, "errors": len(errors)})
    return {"created": len(created), "detections": created, "failed": errors,
            "note": "Detections feed the satellite observations used by the activity-outside-boundary check. Run Risk signals to refresh signals."}


def list_detections(licence_ref=None):
    q, p = "SELECT d.*, l.ref AS licence FROM imagery_detections d LEFT JOIN licences l ON l.id = d.licence_id", ()
    if licence_ref:
        lic = resources.find("licences", licence_ref)
        q, p = q + " WHERE d.licence_id = ?", (lic["id"] if lic else "",)
    rows = D(q + " ORDER BY d.created_at DESC LIMIT 200", p)
    for r in rows:
        r.pop("geojson", None)
        r.pop("licence_id", None)
    return rows


# ---------- titiler hook (optional, UNVERIFIED against a real titiler) ----------
def _titiler(scene_id, licence_ref):
    base = cfg("TITILER_URL").rstrip("/")
    if not base:
        raise ApiError(503, "TITILER_URL is not configured (point it at a self-hosted titiler to enable previews and statistics)")
    lic = resources.find("licences", licence_ref or "")
    if not lic:
        raise ApiError(404, "licence not found")
    s = D("SELECT assets FROM imagery_scenes WHERE scene_id = ? AND licence_id = ?", (scene_id, lic["id"]))
    if not s:
        raise ApiError(404, "scene not cached for this licence; search for it first")
    href = json.loads(s[0]["assets"] or "{}").get("visual") or json.loads(s[0]["assets"] or "{}").get("TCI")
    if not href or not href.startswith("https://"):
        raise ApiError(404, "scene has no visual (true colour) asset")
    return base, lic, href


def preview(scene_id, licence_ref, width=640):
    base, lic, href = _titiler(scene_id, licence_ref)
    x0, y0, x1, y1 = licence_bbox(lic)
    w = max(128, min(int(width), 1024))
    h = max(64, int(w * (y1 - y0) / max(x1 - x0, 1e-9)))
    h = min(h, 1024)
    url = f"{base}/cog/bbox/{x0},{y0},{x1},{y1}/{w}x{h}.png?" + urllib.parse.urlencode({"url": href})
    status, _, raw = netsafe.request(url, headers={"Accept": "image/png"}, timeout=40, max_bytes=6_000_000)
    if status != 200:
        raise ApiError(502, f"titiler returned HTTP {status}")
    return routes.Raw(raw, "image/png")


def statistics(scene_id, licence_ref):
    base, lic, href = _titiler(scene_id, licence_ref)
    bd = D("SELECT geojson FROM licence_boundaries WHERE licence_id = ?", (lic["id"],))
    if not bd:
        raise ApiError(400, "statistics are computed inside the licence boundary; set a boundary first")
    feat = {"type": "Feature", "properties": {}, "geometry": json.loads(bd[0]["geojson"])}
    status, data = netsafe.get_json(f"{base}/cog/statistics?" + urllib.parse.urlencode({"url": href}), method="POST", body=feat, timeout=60)
    if status != 200:
        raise ApiError(502, f"titiler returned HTTP {status}")
    return {"scene_id": scene_id, "licence": lic["ref"], "statistics": data, "note": "Raw band statistics from the titiler server; interpretation is for the analyst."}


# ---------- map tiles & status ----------
def tiles():
    from datetime import date, timedelta
    yday = (date.today() - timedelta(days=1)).isoformat()
    gov = cfg("DEPLOYMENT_PROFILE") == "government"
    layers = []
    if cfg("IMAGERY_TILE_URL"):
        layers.append({"id": "custom", "label": cfg("IMAGERY_TILE_LABEL", "Government imagery tiles"), "url": cfg("IMAGERY_TILE_URL"), "maxNativeZoom": int(cfg("IMAGERY_TILE_MAXZOOM", "18")), "attribution": cfg("IMAGERY_TILE_ATTRIBUTION", "Government imagery")})
    if cfg("IMAGERY_GIBS", "0" if gov else "1") == "1":
        for lid, label, layer in (("viirs", "NASA VIIRS true colour (daily, about 250 m)", "VIIRS_SNPP_CorrectedReflectance_TrueColor"), ("modis", "NASA MODIS Terra true colour (daily, about 250 m)", "MODIS_Terra_CorrectedReflectance_TrueColor")):
            layers.append({"id": lid, "label": label, "url": GIBS.format(layer=layer), "maxNativeZoom": 9, "attribution": "Imagery: NASA GIBS / EOSDIS (public domain)", "date_param": True})
    return {"default_date": yday, "layers": layers, "note": "Regional-scale context only. Resolution is too coarse to see individual pits; use Sentinel-2 scenes (10 m) or an inspection for site-level evidence.",
            "browser_fetches_from_provider": [urllib.parse.urlparse(l["url"].replace("{", "x").replace("}", "x")).hostname for l in layers]}


def status():
    host = urllib.parse.urlparse(stac_url()).hostname
    try:
        netsafe.check_destination(stac_url() + "/search")
        reach, why = True, ""
    except ApiError as e:
        reach, why = False, e.msg
    return {"provider": stac_url(), "provider_host": host, "collection": collection(), "provider_allowed_by_egress_policy": reach, "egress_note": why,
            "mode": "online" if reach else "cache-only", "last_success": _get_meta("last_success"), "last_error": _get_meta("last_error") or None, "last_error_at": _get_meta("last_error_at"),
            "scenes_cached": D("SELECT COUNT(*) AS c FROM imagery_scenes")[0]["c"], "detections": D("SELECT COUNT(*) AS c FROM imagery_detections")[0]["c"],
            "licences_monitored": D("SELECT COUNT(*) AS c FROM imagery_checks")[0]["c"], "titiler_configured": bool(cfg("TITILER_URL")), "rate_limit_per_minute": int(cfg("IMAGERY_RATE", "30")),
            "monitor_batch": int(cfg("IMAGERY_MONITOR_BATCH", "10")), "min_interval_hours": float(cfg("IMAGERY_MIN_INTERVAL_H", "12")),
            "honest_limits": "Scene discovery is real; detection is analyst work. No computer vision, no automatic change detection."}
