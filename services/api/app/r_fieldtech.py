"""Routes: satellite imagery (STAC scene discovery, detections, map tiles) and weighbridge / GPS hardware ingestion.
Device ingest routes are public at the user-login level and authenticate each device by its own key (see hardware.py)."""
from . import hardware, imagery, nmea, security, state
from .roles import ALL
from .routes import route
from .state import ApiError

HWR = ["platform_admin", "mining_officer", "transport_officer", "security_officer", "auditor"]
HWW = ["platform_admin", "mining_officer", "transport_officer"]
IMR = ["platform_admin", "mining_officer", "geologist", "environment_officer", "auditor", "executive", "investigator"]
IMW = ["platform_admin", "mining_officer", "geologist", "environment_officer"]


# ---------------- imagery ----------------
@route("GET", "/imagery/tiles", ALL)
def im_tiles(c): return imagery.tiles()


@route("GET", "/imagery/status", IMR)
def im_status(c): return imagery.status()


@route("POST", "/imagery/search", IMW)
def im_search(c): return imagery.search(c.user, c.body)


@route("GET", "/imagery/scenes", IMR)
def im_scenes(c): return imagery.scenes(c.user, c.arg("licence"))


@route("POST", "/imagery/review", IMW)
def im_review(c): return imagery.review(c.user, c.body)


@route("POST", "/imagery/monitor/run", IMW)
def im_monitor(c): return imagery.monitor_run(c.user)


@route("GET", "/imagery/monitor", IMR)
def im_monitor_status(c): return imagery.monitor_status()


@route("POST", "/imagery/detections", IMW)
def im_det(c): return imagery.record_detections(c.user, c.body)


@route("POST", "/imagery/detections/import", IMW)
def im_det_import(c): return imagery.record_detections(c.user, c.body, method="provider")


@route("GET", "/imagery/detections", IMR)
def im_det_list(c): return imagery.list_detections(c.arg("licence"))


@route("GET", "/imagery/preview", IMW)
def im_preview(c): return imagery.preview(c.arg("scene", ""), c.arg("licence", ""), int(c.arg("width", "640")))


@route("GET", "/imagery/statistics", IMW)
def im_stats(c): return imagery.statistics(c.arg("scene", ""), c.arg("licence", ""))


# ---------------- device management (staff) ----------------
@route("GET", "/hw/devices", HWR)
def hw_list(c): return hardware.list_devices()


@route("POST", "/hw/devices", HWW)
def hw_new(c): return hardware.register(c.user, c.body)


@route("POST", "/hw/devices/*/rotate-key", HWW)
def hw_rotate(c): return hardware.rotate_key(c.user, c.args[0])


@route("POST", "/hw/devices/*/revoke", HWW + ["security_officer"])
def hw_revoke(c): return hardware.revoke(c.user, c.args[0], c.body)


@route("POST", "/hw/devices/*/calibration", HWW)
def hw_cal(c): return hardware.set_calibration(c.user, c.args[0], c.body)


@route("GET", "/hw/health", HWR)
def hw_health(c): return hardware.health()


@route("GET", "/hw/readings", HWR)
def hw_readings(c): return hardware.list_readings(c.arg("device"), int(c.arg("limit", "100")))


@route("POST", "/hw/readings/*/link", ["mining_officer"])
def hw_link(c): return hardware.link_reading(c.user, c.args[0], c.body)


@route("GET", "/hw/alerts", HWR)
def hw_alerts(c): return hardware.list_alerts(c.arg("status"))


@route("POST", "/hw/alerts/*/ack", HWW)
def hw_ack(c): return hardware.ack_alert(c.user, c.args[0])


@route("GET", "/hw/tares", HWR)
def hw_tares(c): return hardware.list_tares()


@route("POST", "/hw/tares", HWW)
def hw_tare(c): return hardware.set_tare(c.user, c.body)


@route("GET", "/hw/tracks", HWR)
def hw_tracks(c): return hardware.last_known()


# ---------------- device ingest (authenticated per device, not per user) ----------------
def _body_dict(c):
    b = c.body
    if not isinstance(b, dict):
        raise ApiError(400, "JSON object expected")
    return b


@route("POST", "/hw/ingest/weighbridge", public=True)
def in_wb(c):
    dev = hardware.authenticate(c)
    return hardware.weighbridge_reading(dev, _body_dict(c), c.ip)


def _fixes(c, dev_ident):
    b = _body_dict(c)
    try:
        if isinstance(b.get("position"), dict):
            return [hardware.fix_from_traccar(b)]
        return [hardware.fix_from_native(p) for p in (b.get("positions") or [])[:501]]
    except (KeyError, TypeError, ValueError) as e:
        raise ApiError(400, f"malformed position data: {e}")


@route("POST", "/hw/ingest/positions", public=True)
def in_pos(c):
    ident = c.header("X-Device-Id") or c.arg("id") or ""
    if not ident:
        try:
            b = c.body
            ident = ((b.get("device") or {}).get("uniqueId") or b.get("device_id") or "") if isinstance(b, dict) else ""
        except ApiError:
            ident = ""
    dev = hardware.authenticate(c, str(ident))
    fixes = _fixes(c, ident)
    if not fixes:
        raise ApiError(400, "no positions supplied")
    return hardware.ingest_positions(dev, fixes)


@route("GET", "/hw/ingest/osmand", public=True)
def in_osmand(c):
    dev = hardware.authenticate(c)
    try:
        fix = hardware.fix_from_osmand(c.q)
    except (TypeError, ValueError):
        raise ApiError(400, "lat, lon and timestamp are required and must be valid")
    return hardware.ingest_positions(dev, [fix])


@route("POST", "/hw/ingest/nmea", public=True)
def in_nmea(c):
    dev = hardware.authenticate(c)
    text = c.raw.decode("ascii", "replace")[:60000]
    fixes, errs = nmea.parse_nmea_block(text)
    fx = [hardware.fix_from_native({"lat": f["lat"], "lon": f["lon"], "ts": f["ts"], "speed_kmh": f.get("speed_kmh") or 0, "heading": f.get("heading"), "altitude": f.get("altitude")}) for f in fixes if f.get("lat") is not None]
    if not fx:
        raise ApiError(400, "no valid GNSS fix in the NMEA data", {"errors": errs[:5]})
    out = hardware.ingest_positions(dev, fx)
    out["nmea_errors"] = errs[:5]
    return out
