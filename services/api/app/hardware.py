"""Field hardware: weighbridge indicators and GPS / telematics trackers.

Authentication of devices (they have no user login): every device has its own secret key (shown once at registration).
  * HMAC mode (required for weighbridges): headers X-Device-Id, X-Timestamp (epoch seconds, within +-300 s) and
    X-Signature = hex HMAC-SHA256(key, "<timestamp>." + raw request body). Weighbridge readings also carry a strictly increasing `seq`, which stops replay.
  * Static-key mode (GPS / equipment trackers only, because cheap trackers and the OsmAnd/Traccar forwarders cannot sign): the key travels as
    `Authorization: Bearer <key>`, `X-Device-Key` or `?key=`. Weaker (a leaked URL leaks the key), so HW_ALLOW_STATIC_KEY defaults to 1 in the demo profile and 0 in the government profile.
Bad credentials are rate-limited per source address and logged as security events. Revoking a device or rotating its key takes effect on the next request.

TRACKERS: real GPS trackers speak vendor TCP protocols (GT06, Teltonika, Queclink...), which a free web tier cannot listen for. The recommended bridge is Traccar
(open source, free, self-hostable, 200+ protocols): enable its position forwarding (JSON) to POST /api/v1/hw/ingest/positions, or an OsmAnd-style URL to GET /api/v1/hw/ingest/osmand.
What is verified here: our parsers against the documented JSON / query / NMEA formats and exact indicator frames, in automated tests. What is not: any physical tracker, Traccar server or indicator."""
import hashlib, hmac, json, secrets, statistics
from datetime import datetime, timedelta, timezone
from . import geom, nmea, resources, security, state
from .intel import point_in_polygon, _emit
from .state import ApiError, now, uid, insert, next_ref, audit, cfg

D = lambda sql, p=(): state.DB.run(sql, p)
KINDS = ("weighbridge", "gps_tracker", "equipment_tracker")
KENYA = (33.0, -5.5, 42.5, 6.0)
BLOCKING = {"calibration_missing", "calibration_expired", "tare_mismatch", "repeated_identical", "zero_drift", "frame_mismatch", "arithmetic_mismatch", "unstable_reading", "reweigh_discrepancy", "implausible_weight"}
SEVERE = {"calibration_missing", "calibration_expired", "frame_mismatch", "arithmetic_mismatch", "tare_mismatch"}
_last_sweep = [0.0]


def _f(name, default):
    return float(cfg(name, str(default)))


def _gov():
    return cfg("DEPLOYMENT_PROFILE") == "government"


# ---------------- time ----------------
def ts_norm(v):
    """Epoch seconds/milliseconds or ISO-8601 -> 'YYYY-MM-DDTHH:MM:SSZ'. Raises ValueError."""
    if v in (None, ""):
        return now()
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.replace(".", "", 1).isdigit()):
        x = float(v)
        x = x / 1000 if x > 1e11 else x
        return datetime.fromtimestamp(x, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    s = str(v).strip().replace("Z", "+00:00")
    d = datetime.fromisoformat(s)
    d = d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def _dt(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


# ---------------- device management ----------------
def _pub(d):
    d = {k: v for k, v in d.items() if k not in ("hmac_key",)}
    return d


def register(user, b):
    kind, serial = str(b.get("kind", "")), str(b.get("serial", "")).strip()
    if kind not in KINDS:
        raise ApiError(400, f"kind must be one of {list(KINDS)}")
    if not (3 <= len(serial) <= 40) or not all(c.isalnum() or c in "_.-" for c in serial):
        raise ApiError(400, "serial must be 3-40 characters: letters, digits, . _ -")
    if D("SELECT 1 FROM hw_devices WHERE serial = ?", (serial,)):
        raise ApiError(409, "a device with this serial already exists")
    link_kind = link_ref = site_ref = cal_ref = cal_to = None
    if kind == "gps_tracker":
        v = resources.find("vehicles", str(b.get("vehicle_ref", "")))
        if not v:
            raise ApiError(400, "vehicle_ref (a registered vehicle, e.g. KN-VEH-000001) is required for a GPS tracker")
        link_kind, link_ref = "vehicle", v["ref"]
    elif kind == "equipment_tracker":
        e = resources.find("equipment", str(b.get("equipment_ref", "")))
        if not e:
            raise ApiError(400, "equipment_ref (registered equipment, e.g. KN-EQ-000001) is required for an equipment tracker")
        link_kind, link_ref = "equipment", e["ref"]
    else:
        cal_ref, cal_to = str(b.get("calibration_ref", ""))[:60], str(b.get("calibration_valid_to", ""))[:10]
        if not cal_ref or len(cal_to) != 10 or not cal_to[:4].isdigit():
            raise ApiError(400, "a weighbridge needs calibration_ref and calibration_valid_to (YYYY-MM-DD) from its latest certificate")
        if b.get("site_ref"):
            s = resources.find("sites", str(b["site_ref"]))
            if not s:
                raise ApiError(400, "site_ref not found")
            site_ref, link_kind, link_ref = s["ref"], "site", s["ref"]
    key = secrets.token_hex(32)
    row = dict(id=uid(), serial=serial, kind=kind, label=str(b.get("label", ""))[:80], link_kind=link_kind, link_ref=link_ref, site_ref=site_ref, hmac_key=key, status="ACTIVE", revoked=0,
               last_seq=0, firmware=str(b.get("firmware", ""))[:40], calibration_ref=cal_ref, calibration_valid_to=cal_to, created_at=now(), created_by=user["u"])
    insert("hw_devices", row)
    audit(user["u"], "HW_DEVICE_REGISTERED", "hw-devices", serial, {"kind": kind, "link": link_ref})
    return {**_pub(row), "device_key": key, "note": "The key is shown once. Store it on the device or edge agent; rotate it if it is ever exposed.",
            "auth": "weighbridge: HMAC headers (required)" if kind == "weighbridge" else "tracker: HMAC headers, or static key via Authorization: Bearer"}


def _dev(ident):
    r = D("SELECT * FROM hw_devices WHERE serial = ? OR id = ?", (ident, ident))
    if not r:
        raise ApiError(404, "device not found")
    return r[0]


def list_devices():
    return [_pub(d) for d in D("SELECT * FROM hw_devices ORDER BY created_at DESC")]


def rotate_key(user, ident):
    d = _dev(ident)
    key = secrets.token_hex(32)
    D("UPDATE hw_devices SET hmac_key = ?, key_rotated_at = ?, last_seq = 0 WHERE id = ?", (key, now(), d["id"]))
    audit(user["u"], "HW_DEVICE_KEY_ROTATED", "hw-devices", d["serial"], {})
    return {"serial": d["serial"], "device_key": key, "note": "The old key stopped working immediately. Shown once."}


def revoke(user, ident, b):
    d = _dev(ident)
    D("UPDATE hw_devices SET revoked = 1, status = 'REVOKED' WHERE id = ?", (d["id"],))
    audit(user["u"], "HW_DEVICE_REVOKED", "hw-devices", d["serial"], {"reason": str(b.get("reason", ""))[:200]})
    return {"serial": d["serial"], "status": "REVOKED"}


def set_calibration(user, ident, b):
    d = _dev(ident)
    if d["kind"] != "weighbridge":
        raise ApiError(400, "only weighbridges have calibration")
    ref, to = str(b.get("calibration_ref", ""))[:60], str(b.get("calibration_valid_to", ""))[:10]
    if not ref or len(to) != 10:
        raise ApiError(400, "calibration_ref and calibration_valid_to (YYYY-MM-DD) are required")
    D("UPDATE hw_devices SET calibration_ref = ?, calibration_valid_to = ? WHERE id = ?", (ref, to, d["id"]))
    audit(user["u"], "HW_CALIBRATION_UPDATED", "hw-devices", d["serial"], {"calibration_ref": ref, "valid_to": to})
    return {"serial": d["serial"], "calibration_ref": ref, "calibration_valid_to": to}


def set_tare(user, b):
    plate, tare = str(b.get("plate", "")).upper().replace(" ", "")[:20], b.get("tare_kg")
    try:
        tare = float(tare)
        assert plate and 500 <= tare <= 60000
    except Exception:
        raise ApiError(400, "plate and tare_kg (500-60000) are required")
    D("DELETE FROM hw_tares WHERE plate = ?", (plate,))
    D("INSERT INTO hw_tares VALUES (?,?,?,?)", (plate, tare, "registered by " + user["u"], now()))
    audit(user["u"], "HW_TARE_REGISTERED", "hw-tares", plate, {"tare_kg": tare})
    return {"plate": plate, "tare_kg": tare}


def list_tares():
    return D("SELECT * FROM hw_tares ORDER BY plate")


def health():
    sweep(force=True)
    out, today = [], now()[:10]
    for d in D("SELECT * FROM hw_devices ORDER BY serial"):
        limit = _f("HW_STALE_WB_MIN", 1440) if d["kind"] == "weighbridge" else _f("HW_STALE_MIN", 60)
        if d["revoked"]:
            st = "revoked"
        elif not d["last_seen"]:
            st = "never_seen"
        else:
            age = (datetime.now(timezone.utc) - _dt(d["last_seen"])).total_seconds() / 60
            st = "stale" if age > limit else "ok"
        warn = []
        if d["kind"] == "weighbridge":
            if not d["calibration_valid_to"] or d["calibration_valid_to"] < today:
                warn.append("calibration expired")
            elif d["calibration_valid_to"] <= (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%d"):
                warn.append("calibration expires within 30 days")
        if d["battery_pct"] is not None and d["battery_pct"] < _f("HW_BATT_LOW", 20):
            warn.append("battery low")
        out.append({"serial": d["serial"], "kind": d["kind"], "label": d["label"], "link": d["link_ref"], "health": st, "last_seen": d["last_seen"], "battery_pct": d["battery_pct"], "warnings": warn})
    return {"devices": out, "summary": {s: sum(1 for x in out if x["health"] == s) for s in ("ok", "stale", "never_seen", "revoked")}, "stale_after_minutes": {"tracker": _f("HW_STALE_MIN", 60), "weighbridge": _f("HW_STALE_WB_MIN", 1440)}}


# ---------------- ingest authentication ----------------
def _bad(c, why, dev=None):
    if security.rate_limited("hwfail:" + c.ip, int(cfg("HW_FAIL_RATE", "20"))):
        raise ApiError(429, "too many failed device authentications from this address")
    security.log_event("HW_AUTH_FAILED", actor=(dev or {}).get("serial", ""), ip=c.ip, severity="high", detail={"why": why})
    raise ApiError(401, "invalid device credentials")


def authenticate(c, ident=None):
    """Return the authenticated device row. Raises 401/403/429."""
    ident = ident or c.header("X-Device-Id") or c.arg("id") or ""
    r = D("SELECT * FROM hw_devices WHERE serial = ?", (ident,)) if ident else []
    if not r:
        _bad(c, "unknown device")
    d = r[0]
    if d["revoked"]:
        security.log_event("HW_REVOKED_DEVICE", actor=d["serial"], ip=c.ip, severity="high", detail={})
        raise ApiError(403, "this device has been revoked")
    sig = c.header("X-Signature").strip().lower()
    if sig:
        try:
            ts = int(c.header("X-Timestamp"))
        except ValueError:
            _bad(c, "missing timestamp", d)
        if abs(ts - int(datetime.now(timezone.utc).timestamp())) > int(cfg("HW_CLOCK_SKEW", "300")):
            _bad(c, "timestamp outside the allowed window", d)
        good = hmac.new(d["hmac_key"].encode(), f"{ts}.".encode() + c.raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(good, sig):
            _bad(c, "bad signature", d)
    else:
        if d["kind"] == "weighbridge":
            _bad(c, "weighbridges must sign requests", d)
        if cfg("HW_ALLOW_STATIC_KEY", "0" if _gov() else "1") != "1":
            _bad(c, "static key mode disabled", d)
        h = c.header("Authorization")
        key = h[7:] if h.startswith("Bearer ") else (c.header("X-Device-Key") or c.arg("key") or "")
        if not key or not hmac.compare_digest(key, d["hmac_key"]):
            _bad(c, "bad key", d)
    if security.rate_limited("hw:" + d["id"], int(cfg("HW_RATE", "120"))):
        raise ApiError(429, "device rate limit exceeded")
    return d


def _seen(d, **extra):
    sets, vals = ["last_seen = ?"], [now()]
    for k, v in extra.items():
        sets.append(f"{k} = ?")
        vals.append(v)
    D(f"UPDATE hw_devices SET {', '.join(sets)} WHERE id = ?", tuple(vals + [d["id"]]))


# ---------------- alerts ----------------
def alert(dev, kind, severity, message, entity_ref=None, evidence=None, cooldown_min=None):
    cd = _f("HW_ALERT_COOLDOWN_MIN", 60) if cooldown_min is None else cooldown_min
    last = D("SELECT created_at FROM hw_alerts WHERE device_id = ? AND kind = ? ORDER BY created_at DESC LIMIT 1", (dev["id"], kind))
    if last and cd and (datetime.now(timezone.utc) - _dt(last[0]["created_at"])).total_seconds() < cd * 60:
        return None
    with state.LOCK:
        ref = next_ref("hw_alerts", "KN-HWA")
        insert("hw_alerts", dict(id=uid(), ref=ref, device_id=dev["id"], kind=kind, severity=severity, message=message[:400], entity_ref=entity_ref, evidence=json.dumps(evidence or {}, default=str)[:2000], status="OPEN", created_at=now()))
    if severity == "high":
        audit("device:" + dev["serial"], "HW_ALERT", "hw-alerts", ref, {"kind": kind, "entity": entity_ref})
    return ref


def list_alerts(status=None):
    q = "SELECT a.*, d.serial, d.kind AS device_kind FROM hw_alerts a LEFT JOIN hw_devices d ON d.id = a.device_id"
    rows = D(q + (" WHERE a.status = ?" if status else "") + " ORDER BY a.created_at DESC LIMIT 200", (status,) if status else ())
    return [{k: v for k, v in r.items() if k not in ("id", "device_id")} for r in rows]


def ack_alert(user, ref):
    r = D("SELECT ref FROM hw_alerts WHERE ref = ?", (ref,))
    if not r:
        raise ApiError(404, "alert not found")
    D("UPDATE hw_alerts SET status = 'ACKNOWLEDGED', acked_by = ?, acked_at = ? WHERE ref = ?", (user["u"], now(), ref))
    audit(user["u"], "HW_ALERT_ACKNOWLEDGED", "hw-alerts", ref, {})
    return {"ref": ref, "status": "ACKNOWLEDGED"}


def list_readings(device=None, limit=100):
    q = "SELECT r.id, r.ts, r.kind, r.plate, r.gross, r.tare, r.net, r.unit, r.status, r.flags, r.ticket_ref, r.batch_ref, r.created_at, d.serial FROM hw_readings r LEFT JOIN hw_devices d ON d.id = r.device_id"
    rows = D(q + (" WHERE d.serial = ?" if device else "") + " ORDER BY r.created_at DESC LIMIT ?", ((device,) if device else ()) + (max(1, min(int(limit), 500)),))
    for r in rows:
        r["flags"] = json.loads(r["flags"] or "[]")
    return rows


# ---------------- weighbridge ----------------
def _kg(v, unit):
    return nmea.to_kg(v, unit)


def weighbridge_reading(dev, b, ip=""):
    if dev["kind"] != "weighbridge":
        raise ApiError(403, "this device is not a weighbridge")
    try:
        seq = int(b.get("seq"))
    except (TypeError, ValueError):
        raise ApiError(400, "seq (a strictly increasing integer) is required")
    with state.LOCK:
        cur = D("SELECT last_seq FROM hw_devices WHERE id = ?", (dev["id"],))[0]["last_seq"] or 0
        if seq <= cur:
            security.log_event("HW_REPLAY", actor=dev["serial"], ip=ip, severity="high", detail={"seq": seq, "last": cur})
            raise ApiError(409, "seq must be greater than the last accepted seq (replayed or out-of-order message)", {"last_seq": cur})
        D("UPDATE hw_devices SET last_seq = ? WHERE id = ?", (seq, dev["id"]))
    _seen(dev)
    flags, kind = [], str(b.get("type", "weigh"))
    if kind not in ("weigh", "zero_check"):
        raise ApiError(400, "type must be weigh or zero_check")
    try:
        when = ts_norm(b.get("ts"))
    except ValueError:
        raise ApiError(400, "ts must be epoch seconds or ISO-8601")
    frame, parsed = str(b.get("raw_frame", ""))[:120], None
    if frame:
        parsed = nmea.parse_frame(frame)
        if not parsed or parsed.get("weight") is None:
            flags.append({"code": "frame_mismatch", "detail": "raw indicator frame could not be understood: " + (parsed or {}).get("error", "unknown format")})
            parsed = None
        elif not parsed["stable"]:
            flags.append({"code": "unstable_reading", "detail": "indicator reported an unstable (in-motion) weight"})
    try:
        unit = str(b.get("unit") or (parsed or {}).get("unit") or "kg").lower()
        unit = {"lbs": "lb"}.get(unit, unit)
        if unit not in nmea.TO_KG:
            raise ValueError
        g = b.get("gross")
        gross = float(g) if g not in (None, "") else (_kg_val(parsed, unit) if parsed and parsed["mode"] == "gross" else None)
        tare = float(b["tare"]) if b.get("tare") not in (None, "") else None
        net = float(b["net"]) if b.get("net") not in (None, "") else None
    except (TypeError, ValueError, KeyError):
        raise ApiError(400, "gross, tare, net must be numbers and unit one of kg, g, t, lb")
    if parsed and parsed["mode"] == "gross" and gross is not None and b.get("gross") not in (None, ""):
        pk, gk = _kg(parsed["weight"], parsed["unit"]), _kg(gross, unit)
        if abs(pk - gk) > max(1.0, 0.005 * gk):
            flags.append({"code": "frame_mismatch", "detail": f"declared gross {gk:.1f} kg differs from the indicator frame {pk:.1f} kg"})
    if gross is None:
        raise ApiError(400, "gross (or a raw_frame carrying the gross weight) is required")
    gk = _kg(gross, unit)
    tk = _kg(tare, unit) if tare is not None else None
    plate = str(b.get("plate", "")).upper().replace(" ", "")[:20]
    rid = uid()
    if kind == "zero_check":
        tol = _f("HW_ZERO_TOL_KG", 5)
        st = "ACCEPTED"
        if abs(gk) > tol:
            st = "EXCEPTION"
            flags.append({"code": "zero_drift", "detail": f"empty platform reads {gk:.1f} kg (tolerance {tol:g} kg)"})
            alert(dev, "zero_drift", "high", f"Weighbridge {dev['serial']} reads {gk:.1f} kg with an empty platform", dev["serial"], {"gross_kg": gk}, cooldown_min=30)
            _emit([], "weighbridge_zero_drift", "hw-devices", dev["serial"] + "@" + when[:10], "medium", 0.7, f"Weighbridge {dev['serial']} read {gk:.1f} kg on an empty platform (tolerance {tol:g} kg). Recalibration or tampering check needed.", {"gross_kg": gk})
        insert("hw_readings", dict(id=rid, device_id=dev["id"], seq=seq, ts=when, kind=kind, plate="", gross=gk, unit="kg", raw_frame=frame, payload=json.dumps(b, default=str)[:2000], status=st, flags=json.dumps(flags), created_at=now()))
        return {"reading": rid, "type": "zero_check", "status": st, "flags": flags}
    # ---- weigh checks (all explainable) ----
    today = now()[:10]
    if not dev["calibration_valid_to"] or not dev["calibration_ref"]:
        flags.append({"code": "calibration_missing", "detail": "no calibration certificate is recorded for this weighbridge"})
    elif dev["calibration_valid_to"] < today:
        flags.append({"code": "calibration_expired", "detail": f"calibration {dev['calibration_ref']} expired on {dev['calibration_valid_to']}"})
    if tk is None and plate:
        reg = D("SELECT tare_kg FROM hw_tares WHERE plate = ?", (plate,))
        tk = reg[0]["tare_kg"] if reg else None
        if tk is not None:
            flags.append({"code": "info_tare_from_registry", "detail": f"tare {tk:.0f} kg taken from the registered tare of {plate}"})
    if tk is None:
        raise ApiError(400, "tare is required (or register the vehicle tare with POST /hw/tares)")
    nk = gk - tk
    if net is not None and abs(_kg(net, unit) - nk) > max(1.0, 0.001 * abs(nk)):
        flags.append({"code": "arithmetic_mismatch", "detail": f"reported net {_kg(net, unit):.1f} kg is not gross - tare ({nk:.1f} kg)"})
    if gk > _f("HW_MAX_KG", 120000) or nk <= 0:
        flags.append({"code": "implausible_weight", "detail": f"gross {gk:.0f} kg / net {nk:.0f} kg is outside the plausible range (net must be positive, gross at most {_f('HW_MAX_KG', 120000):.0f} kg)"})
    if plate:
        reg = D("SELECT tare_kg FROM hw_tares WHERE plate = ?", (plate,))
        ref_tare, basis = None, ""
        if reg:
            ref_tare, basis = reg[0]["tare_kg"], "registered tare"
        else:
            prev = [r["tare"] for r in D("SELECT tare FROM hw_readings WHERE plate = ? AND kind = 'weigh' AND tare IS NOT NULL ORDER BY created_at DESC LIMIT 10", (plate,))]
            if len(prev) >= 3:
                ref_tare, basis = statistics.median(prev), f"median of {len(prev)} earlier weighings"
        if ref_tare and abs(tk - ref_tare) / ref_tare > _f("HW_TARE_TOL", 0.05):
            flags.append({"code": "tare_mismatch", "detail": f"tare {tk:.0f} kg differs from the {basis} ({ref_tare:.0f} kg) by more than {_f('HW_TARE_TOL', 0.05) * 100:.0f}%"})
        rew = D("SELECT net, created_at FROM hw_readings WHERE plate = ? AND kind = 'weigh' AND net IS NOT NULL ORDER BY created_at DESC LIMIT 1", (plate,))
        if rew and (datetime.now(timezone.utc) - _dt(rew[0]["created_at"])).total_seconds() < 1800 and rew[0]["net"] and abs(nk - rew[0]["net"]) / rew[0]["net"] > 0.05:
            flags.append({"code": "reweigh_discrepancy", "detail": f"the same vehicle was weighed within 30 minutes at net {rew[0]['net']:.0f} kg, now {nk:.0f} kg"})
    prev3 = D("SELECT gross FROM hw_readings WHERE device_id = ? AND kind = 'weigh' ORDER BY created_at DESC LIMIT 3", (dev["id"],))
    if len(prev3) == 3 and all(abs(r["gross"] - gk) < 1e-6 for r in prev3):
        flags.append({"code": "repeated_identical", "detail": f"four consecutive readings of exactly {gk:.1f} kg (physical loads are never identical to the gram)"})
    late = (datetime.now(timezone.utc) - _dt(when)).total_seconds()
    if late > 3600:
        flags.append({"code": "info_late_upload", "detail": f"reading was buffered for {late / 3600:.1f} h before upload"})
    blocking = [f for f in flags if f["code"] in BLOCKING]
    status = "EXCEPTION" if blocking else "ACCEPTED"
    ticket = None
    batch_ref = str(b.get("batch_ref", ""))[:40]
    if batch_ref and nk > 0:
        try:
            t = resources.create("weight-tickets", {"u": "device:" + dev["serial"], "r": "mining_officer"}, {"batch_id": batch_ref, "scale_id": dev["serial"], "calibration_ref": dev["calibration_ref"] or "NONE", "vehicle": plate, "gross": gk, "tare": tk, "unit": "kg"})
            ticket = t["ref"]
            if blocking:
                D("UPDATE weight_tickets SET status = 'EXCEPTION' WHERE ref = ?", (ticket,))
        except ApiError as e:
            flags.append({"code": "info_batch_not_linked", "detail": f"batch {batch_ref} could not be linked: {e.msg}"})
    insert("hw_readings", dict(id=rid, device_id=dev["id"], seq=seq, ts=when, kind="weigh", plate=plate, gross=gk, tare=tk, net=nk, unit="kg", ticket_no=str(b.get("ticket_no", ""))[:40], batch_ref=batch_ref,
                               raw_frame=frame, payload=json.dumps(b, default=str)[:2000], status=status, flags=json.dumps(flags), ticket_ref=ticket, created_at=now()))
    if blocking:
        sev = "high" if any(f["code"] in SEVERE for f in blocking) else "medium"
        _emit([], "weighbridge_integrity", "weight-tickets" if ticket else "hw-readings", ticket or "HWR-" + rid[:8], sev, 0.75,
              f"Weighbridge {dev['serial']} reading for {plate or 'unknown vehicle'} failed checks: " + "; ".join(f["detail"] for f in blocking) + ". Verify the scale and ticket before relying on this weight.",
              {"device": dev["serial"], "flags": [f["code"] for f in blocking], "gross_kg": gk, "tare_kg": tk, "net_kg": nk})
    audit("device:" + dev["serial"], "WEIGHBRIDGE_READING", "hw-readings", rid, {"status": status, "ticket": ticket, "net_kg": round(nk, 2), "flags": [f["code"] for f in flags]})
    return {"reading": rid, "status": status, "ticket": ticket, "net_kg": round(nk, 2), "flags": flags,
            "awaiting_batch_link": ticket is None}


def _kg_val(parsed, unit):
    return parsed["weight"] if parsed["unit"] == unit else nmea.to_kg(parsed["weight"], parsed["unit"]) / nmea.TO_KG[unit]


def link_reading(user, rid, b):
    r = D("SELECT * FROM hw_readings WHERE id = ?", (rid,))
    if not r or r[0]["kind"] != "weigh":
        raise ApiError(404, "weighbridge reading not found")
    r = r[0]
    if r["ticket_ref"]:
        raise ApiError(409, "this reading already has a ticket")
    if r["status"] == "REJECTED":
        raise ApiError(409, "rejected readings cannot be linked")
    dev = D("SELECT * FROM hw_devices WHERE id = ?", (r["device_id"],))[0]
    t = resources.create("weight-tickets", user, {"batch_id": str(b.get("batch_ref", "")), "scale_id": dev["serial"], "calibration_ref": dev["calibration_ref"] or "NONE", "vehicle": r["plate"], "gross": r["gross"], "tare": r["tare"], "unit": "kg"})
    if r["status"] == "EXCEPTION":
        D("UPDATE weight_tickets SET status = 'EXCEPTION' WHERE ref = ?", (t["ref"],))
    D("UPDATE hw_readings SET ticket_ref = ?, batch_ref = ? WHERE id = ?", (t["ref"], str(b["batch_ref"]), rid))
    audit(user["u"], "HW_READING_LINKED", "hw-readings", rid, {"ticket": t["ref"]})
    return {"reading": rid, "ticket": t["ref"], "status": r["status"]}


# ---------------- GPS ----------------
def _kenya(lon, lat):
    return KENYA[0] <= lon <= KENYA[2] and KENYA[1] <= lat <= KENYA[3]


def fix_from_native(p):
    return dict(lat=float(p["lat"]), lon=float(p["lon"]), ts=ts_norm(p.get("ts") or p.get("timestamp")), speed_kmh=float(p.get("speed_kmh") or 0), heading=p.get("heading"),
                altitude=p.get("altitude"), battery_pct=(float(p["battery_pct"]) if p.get("battery_pct") not in (None, "") else None))


def fix_from_traccar(body):
    pos = body["position"]
    attrs = pos.get("attributes") or {}
    batt = attrs.get("batteryLevel")
    return dict(lat=float(pos["latitude"]), lon=float(pos["longitude"]), ts=ts_norm(pos.get("fixTime") or pos.get("deviceTime")), speed_kmh=float(pos.get("speed") or 0) * 1.852, heading=pos.get("course"),
                altitude=pos.get("altitude"), battery_pct=float(batt) if batt is not None else None)


def fix_from_osmand(q):
    g = lambda k, d=None: (q.get(k) or [d])[0]
    unit = g("speed_unit", "kmh")
    sp = float(g("speed", 0) or 0)
    sp = sp * 3.6 if unit == "ms" else sp * 1.852 if unit == "knots" else sp
    return dict(lat=float(g("lat")), lon=float(g("lon")), ts=ts_norm(g("timestamp")), speed_kmh=sp, heading=g("bearing") or g("heading"), altitude=g("altitude"), battery_pct=float(g("batt")) if g("batt") not in (None, "") else None)


def _active_permit(vehicle_ref):
    v = resources.find("vehicles", vehicle_ref)
    if not v:
        return None
    r = D("SELECT * FROM transit_permits WHERE vehicle_id = ? AND valid_to >= ? ORDER BY created_at DESC LIMIT 1", (v["id"], now()[:10]))
    return r[0] if r else None


def _boundaries():
    return [(r["ref"], json.loads(r["geojson"])["coordinates"][0]) for r in D("SELECT l.ref, lb.geojson FROM licence_boundaries lb JOIN licences l ON l.id = lb.licence_id")]


def ingest_positions(dev, fixes):
    if dev["kind"] not in ("gps_tracker", "equipment_tracker"):
        raise ApiError(403, "this device is not a tracker")
    if len(fixes) > 500:
        raise ApiError(413, "at most 500 positions per request")
    _seen(dev)
    st = (D("SELECT * FROM hw_track_state WHERE device_id = ?", (dev["id"],)) or [None])[0]
    permit = _active_permit(dev["link_ref"]) if dev["kind"] == "gps_tracker" else None
    equip = resources.find("equipment", dev["link_ref"]) if dev["kind"] == "equipment_tracker" else None
    route = geom.parse_route(permit["route"]) if permit else []
    bounds = _boundaries()
    eq_lic = None
    if equip and equip.get("site_id"):
        s = D("SELECT licence_id FROM sites WHERE id = ?", (equip["site_id"],))
        eq_lic = s[0]["licence_id"] if s else None
    acc, rej, stored, skipped = 0, [], 0, 0
    state_row = dict(st) if st else dict(device_id=dev["id"], lat=None, lon=None, ts=None, speed_kmh=0, stopped_since=None, inside_licence=None, off_route=0, silent_alerted=0, stop_alerted=0, stored_ts=None, battery_pct=None, battery_alerted=0, outside_alerted=0)
    for i, f in enumerate(sorted(fixes, key=lambda x: x["ts"])):
        lat, lon, ts, sp = f["lat"], f["lon"], f["ts"], f["speed_kmh"]
        why = None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or not _kenya(lon, lat):
            why = "outside_kenya"
        elif sp > _f("HW_MAX_SPEED_KMH", 160) or sp < 0:
            why = "impossible_speed"
        elif (_dt(ts) - datetime.now(timezone.utc)).total_seconds() > 600:
            why = "timestamp_in_future"
        elif state_row["ts"] and ts <= state_row["ts"]:
            skipped += 1
            continue
        elif state_row["ts"] and state_row["lat"] is not None:
            dt = (_dt(ts) - _dt(state_row["ts"])).total_seconds()
            km = geom.haversine(state_row["lat"], state_row["lon"], lat, lon)
            if dt > 0 and km / (dt / 3600) > _f("HW_MAX_JUMP_KMH", 250) and km > 0.5:
                why = "impossible_jump"
        if why:
            rej.append({"index": i, "ts": ts, "reason": why})
            continue
        acc += 1
        # alerts that depend on the sequence of fixes
        batt = f.get("battery_pct")
        if batt is not None:
            state_row["battery_pct"] = batt
            if batt < _f("HW_BATT_LOW", 20) and not state_row["battery_alerted"]:
                alert(dev, "battery_low", "medium", f"Tracker {dev['serial']} battery at {batt:.0f}%", dev["link_ref"], {"battery_pct": batt}, cooldown_min=360)
                state_row["battery_alerted"] = 1
            elif batt >= _f("HW_BATT_LOW", 20) + 10:
                state_row["battery_alerted"] = 0
        if dev["kind"] == "gps_tracker":
            if sp < 3:
                state_row["stopped_since"] = state_row["stopped_since"] or ts
                mins = (_dt(ts) - _dt(state_row["stopped_since"])).total_seconds() / 60
                if permit and mins >= _f("HW_STOP_MIN", 30) and not state_row["stop_alerted"]:
                    ends = [route[0], route[-1]] if route else []
                    if not any(geom.haversine(lat, lon, *e) < 1.0 for e in ends):
                        alert(dev, "unscheduled_stop", "medium", f"Shipment vehicle {dev['link_ref']} stationary for {mins:.0f} min at ({lat:.4f}, {lon:.4f}) away from route start/end", permit["ref"], {"minutes": round(mins), "lat": lat, "lon": lon}, cooldown_min=0)
                        state_row["stop_alerted"] = 1
            else:
                state_row["stopped_since"], state_row["stop_alerted"] = None, 0
            if permit and len(route) >= 2:
                dist = geom.dist_to_route((lat, lon), route)
                if dist > _f("HW_CORRIDOR_KM", 5):
                    if not state_row["off_route"]:
                        a = alert(dev, "off_route", "high", f"Vehicle {dev['link_ref']} is {dist:.1f} km from the permitted route of {permit['ref']}", permit["ref"], {"distance_km": round(dist, 2), "lat": lat, "lon": lon}, cooldown_min=0)
                        _emit([], "shipment_off_route", "transit-permits", permit["ref"], "high", 0.7, f"GPS shows vehicle {dev['link_ref']} {dist:.1f} km from the route permitted on {permit['ref']} (corridor {_f('HW_CORRIDOR_KM', 5):g} km). Possible diversion - verify with the transporter and check the seal.", {"alert": a, "lat": lat, "lon": lon})
                    state_row["off_route"] = 1
                else:
                    state_row["off_route"] = 0
        inside = next((ref for ref, ring in bounds if point_in_polygon(lon, lat, ring)), None)
        if inside != state_row["inside_licence"]:
            if inside:
                alert(dev, "geofence_enter", "info", f"{dev['link_ref']} entered licence {inside}", inside, {"lat": lat, "lon": lon}, cooldown_min=0)
            elif state_row["inside_licence"]:
                alert(dev, "geofence_exit", "info", f"{dev['link_ref']} left licence {state_row['inside_licence']}", state_row["inside_licence"], {"lat": lat, "lon": lon}, cooldown_min=0)
            state_row["inside_licence"] = inside
        if equip and eq_lic:
            lic = D("SELECT ref FROM licences WHERE id = ?", (eq_lic,))
            bd = D("SELECT geojson FROM licence_boundaries WHERE licence_id = ?", (eq_lic,))
            if bd and lic:
                out = not point_in_polygon(lon, lat, json.loads(bd[0]["geojson"])["coordinates"][0])
                if out and not state_row["outside_alerted"]:
                    alert(dev, "equipment_outside_licence", "medium", f"Equipment {dev['link_ref']} is outside the boundary of its licence {lic[0]['ref']}", dev["link_ref"], {"lat": lat, "lon": lon}, cooldown_min=0)
                state_row["outside_alerted"] = int(out)
        # thinning: keep a stored ping every HW_MIN_PING_S seconds
        if not state_row["stored_ts"] or (_dt(ts) - _dt(state_row["stored_ts"])).total_seconds() >= _f("HW_MIN_PING_S", 30):
            if dev["kind"] == "gps_tracker" and permit:
                with state.LOCK:
                    insert("gps_pings", dict(id=uid(), ref=next_ref("gps_pings", "KN-GPS"), permit_id=permit["id"], lat=lat, lon=lon, ts=ts, status="SUBMITTED", created_at=now(), created_by="device:" + dev["serial"]))
                stored += 1
                state_row["stored_ts"] = ts
            elif dev["kind"] == "equipment_tracker" and equip:
                with state.LOCK:
                    insert("equipment_pings", dict(id=uid(), ref=next_ref("equipment_pings", "KN-EQP"), equipment_id=equip["id"], lat=lat, lon=lon, ts=ts, status="SUBMITTED", created_at=now(), created_by="device:" + dev["serial"]))
                stored += 1
                state_row["stored_ts"] = ts
        state_row.update(lat=lat, lon=lon, ts=ts, speed_kmh=sp, silent_alerted=0)
    D("DELETE FROM hw_track_state WHERE device_id = ?", (dev["id"],))
    insert("hw_track_state", state_row)
    if acc:
        D("UPDATE hw_devices SET battery_pct = ? WHERE id = ?", (state_row["battery_pct"], dev["id"]))
    if rej:
        audit("device:" + dev["serial"], "HW_POSITIONS_REJECTED", "hw-devices", dev["serial"], {"count": len(rej), "reasons": sorted({r["reason"] for r in rej})})
    sweep()
    return {"accepted": acc, "stored": stored, "duplicates_or_stale": skipped, "rejected": rej[:20],
            "shipment_permit": permit["ref"] if permit else None,
            "note": None if (permit or dev["kind"] == "equipment_tracker") else "no active transit permit for this vehicle: positions update the last-known location only"}


def sweep(force=False):
    """Detect trackers that went silent while their vehicle has an active transit permit. Cheap; throttled to once a minute per process."""
    import time as _t
    if not force and _t.time() - _last_sweep[0] < 60:
        return
    _last_sweep[0] = _t.time()
    limit = _f("HW_SILENT_MIN", 30)
    for d in D("SELECT * FROM hw_devices WHERE kind = 'gps_tracker' AND revoked = 0 AND last_seen IS NOT NULL"):
        age = (datetime.now(timezone.utc) - _dt(d["last_seen"])).total_seconds() / 60
        if age < limit:
            continue
        p = _active_permit(d["link_ref"])
        if not p:
            continue
        st = D("SELECT silent_alerted FROM hw_track_state WHERE device_id = ?", (d["id"],))
        if st and st[0]["silent_alerted"]:
            continue
        alert(d, "gps_silent", "high", f"No GPS data from {d['link_ref']} for {age:.0f} min while permit {p['ref']} is active", p["ref"], {"minutes_silent": round(age)}, cooldown_min=0)
        _emit([], "tracker_silent_on_shipment", "transit-permits", p["ref"], "medium", 0.6, f"The GPS tracker on {d['link_ref']} has been silent for {age:.0f} minutes while transit permit {p['ref']} is active. Possible device tampering or coverage gap - contact the transporter.", {"device": d["serial"]})
        D("UPDATE hw_track_state SET silent_alerted = 1 WHERE device_id = ?", (d["id"],))


def last_known():
    rows = D("SELECT d.serial, d.kind, d.link_ref, s.lat, s.lon, s.ts, s.speed_kmh, s.inside_licence FROM hw_track_state s JOIN hw_devices d ON d.id = s.device_id WHERE d.revoked = 0 ORDER BY s.ts DESC")
    return rows
