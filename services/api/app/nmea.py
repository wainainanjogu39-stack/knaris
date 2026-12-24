"""Wire-format parsers for field hardware (no dependencies): NMEA 0183 GNSS sentences and weighbridge indicator frames.

Weighbridge frames recognised (the exact bytes are in tests/test_imagery_hardware.py):
  Mettler-Toledo SICS      "S S      1234.5 kg"   S=stable  "S D     1234.5 kg" dynamic   "S I" busy   "S +"/"S -" over/under range
  Ohaus / Avery style      "ST,GS,   1234.5 kg"    ST/US stable/unstable, GS/NT gross/net
  generic indicator        "W: 001234 kg"  or  "ST W: 001234 kg"
  CSV                      "1234.5,300.0,934.5,kg"  (gross,tare,net,unit)  or  "net,934.5,kg"
Frames from other vendors are NOT recognised: the parser says so (returns None) instead of guessing, and the edge agent can send already-parsed numbers instead."""
import re
from datetime import datetime, timezone

UNITS = {"kg": "kg", "g": "g", "t": "t", "lb": "lb", "lbs": "lb"}
TO_KG = {"kg": 1.0, "g": 0.001, "t": 1000.0, "lb": 0.45359237}


def _num(s):
    s = s.strip().replace(" ", "")
    return float(s)


def parse_frame(raw):
    """Return {weight, unit, stable, mode, format} or None when the frame is not understood."""
    if isinstance(raw, bytes):
        raw = raw.decode("ascii", "replace")
    f = raw.strip("\x02\x03\r\n\x00 ")
    if not f or len(f) > 120:
        return None
    m = re.fullmatch(r"S\s+([SDI+\-])\s*([+-]?\d+(?:\.\d+)?)?\s*([A-Za-z]+)?", f)  # Mettler-Toledo SICS "S S  1234.5 kg"
    if m:
        st, val, unit = m.groups()
        if st in "I+-" or val is None or (unit or "").lower() not in UNITS:
            return {"weight": None, "unit": None, "stable": False, "mode": "gross", "format": "sics", "error": {"I": "indicator busy", "+": "over range", "-": "under range"}.get(st, "no value")}
        return {"weight": _num(val), "unit": UNITS[unit.lower()], "stable": st == "S", "mode": "gross", "format": "sics"}
    m = re.fullmatch(r"(ST|US|OL),\s*(GS|NT|TR),\s*([+-]?\d+(?:\.\d+)?)\s*([A-Za-z]+)", f)  # "ST,GS,   1234.5 kg"
    if m:
        st, mode, val, unit = m.groups()
        if unit.lower() not in UNITS or st == "OL":
            return {"weight": None, "unit": None, "stable": False, "mode": "gross", "format": "ohaus", "error": "over range or unknown unit"}
        return {"weight": _num(val), "unit": UNITS[unit.lower()], "stable": st == "ST", "mode": {"GS": "gross", "NT": "net", "TR": "tare"}[mode], "format": "ohaus"}
    m = re.fullmatch(r"(?:(ST|US)\s+)?W:\s*([+-]?\d+(?:\.\d+)?)\s*([A-Za-z]+)", f)  # "W: 001234 kg"
    if m:
        st, val, unit = m.groups()
        if unit.lower() not in UNITS:
            return None
        return {"weight": _num(val), "unit": UNITS[unit.lower()], "stable": st != "US", "mode": "gross", "format": "generic"}
    m = re.fullmatch(r"(?:(gross|tare|net),)?\s*([+-]?\d+(?:\.\d+)?)\s*(?:,\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?))?\s*,\s*([A-Za-z]+)", f, re.I)  # CSV
    if m:
        mode, a, b, c, unit = m.groups()
        if unit.lower() not in UNITS:
            return None
        out = {"weight": _num(a), "unit": UNITS[unit.lower()], "stable": True, "mode": (mode or "gross").lower(), "format": "csv"}
        if b is not None:
            out.update(tare=_num(b), net=_num(c))
        return out
    return None


def to_kg(v, unit):
    return float(v) * TO_KG[unit]


# ---------------- NMEA 0183 ----------------
TALKERS = {"GP", "GN", "GL", "GA", "BD", "GB", "GQ"}


def checksum_ok(sentence):
    s = sentence.strip()
    if not s.startswith("$") or "*" not in s:
        return False
    body, _, cs = s[1:].partition("*")
    try:
        want = int(cs[:2], 16)
    except ValueError:
        return False
    x = 0
    for ch in body:
        x ^= ord(ch)
    return x == want


def make_sentence(body):
    """Build '$body*HH' (used by tests and the simulator)."""
    x = 0
    for ch in body:
        x ^= ord(ch)
    return f"${body}*{x:02X}"


def _coord(v, hemi, deg_digits):
    if not v or not hemi:
        return None
    d, mnt = float(v[:deg_digits]), float(v[deg_digits:])
    r = d + mnt / 60
    return -r if hemi in "SW" else r


def _utc(hhmmss, ddmmyy=None):
    if not hhmmss or len(hhmmss) < 6:
        return None
    t = datetime.now(timezone.utc)
    if ddmmyy and len(ddmmyy) == 6:
        y, mo, d = 2000 + int(ddmmyy[4:6]), int(ddmmyy[2:4]), int(ddmmyy[0:2])
    else:
        y, mo, d = t.year, t.month, t.day
    return datetime(y, mo, d, int(hhmmss[0:2]), int(hhmmss[2:4]), int(float(hhmmss[4:])), tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_sentence(line):
    """Return a fix dict for a valid $xxRMC / $xxGGA sentence, None for valid-but-irrelevant ones; raises ValueError for a bad checksum or void fix."""
    line = line.strip()
    if not line.startswith("$"):
        raise ValueError("not an NMEA sentence")
    if not checksum_ok(line):
        raise ValueError("bad or missing checksum")
    f = line[1:line.index("*")].split(",")
    tag = f[0]
    if len(tag) != 5 or tag[:2] not in TALKERS:
        return None
    kind = tag[2:]
    try:
        if kind == "RMC":
            if f[2] != "A":
                raise ValueError("void fix (status V)")
            return {"type": "RMC", "lat": _coord(f[3], f[4], 2), "lon": _coord(f[5], f[6], 3), "speed_kmh": float(f[7] or 0) * 1.852, "heading": float(f[8]) if f[8] else None, "ts": _utc(f[1], f[9])}
        if kind == "GGA":
            if int(f[6] or 0) == 0:
                raise ValueError("no fix (quality 0)")
            return {"type": "GGA", "lat": _coord(f[2], f[3], 2), "lon": _coord(f[4], f[5], 3), "sats": int(f[7] or 0), "hdop": float(f[8]) if f[8] else None, "altitude": float(f[9]) if f[9] else None, "ts": _utc(f[1])}
    except (IndexError, ValueError) as e:
        if isinstance(e, ValueError) and str(e).startswith(("void", "no fix")):
            raise
        raise ValueError("malformed sentence")
    return None


def parse_nmea_block(text):
    """Parse many lines. Pairs each GGA with the RMC of the same time to get speed/date. Returns (fixes, errors)."""
    fixes, errs, rmc_by_t = [], [], {}
    for ln in str(text).splitlines():
        if not ln.strip():
            continue
        try:
            p = parse_sentence(ln)
        except ValueError as e:
            errs.append({"line": ln[:80], "error": str(e)})
            continue
        if not p:
            continue
        if p["type"] == "RMC":
            rmc_by_t[p["ts"][11:19]] = p
            fixes.append(p)
        else:
            r = rmc_by_t.get((p["ts"] or "")[11:19])
            if r:
                r.update(altitude=p.get("altitude"), sats=p.get("sats"), hdop=p.get("hdop"))
            else:
                fixes.append(p)
    return fixes, errs
