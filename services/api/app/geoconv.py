"""Geodesy and GIS file parsing for authoritative-data import. Pure Python, standard library only.

CRS support: WGS 84 (4326), WGS 84 / UTM 36-37 N and S (32636, 32637, 32736, 32737), Arc 1960 geographic (4210) and Arc 1960 / UTM
35-37 N and S (21095-21097, 21035-21037).  UTM uses the Krueger n-series (sub-millimetre for the ellipsoid maths).
ACCURACY OF THE DATUM STEP: Arc 1960 -> WGS 84 uses the 3-parameter shift (-160, -8, -300 m) published for Kenya/Tanzania. Its published
accuracy is of the order of 20 m (EPSG metadata), typically a few metres to ~20 m. That is fine for screening overlaps and map display but is NOT
survey-grade: a national cadastre should be supplied in WGS 84 or transformed with the national grid-shift file (hook: register_datum_shift).
Shapefile: .shp/.dbf/.prj inside a zip (Point, MultiPoint, PolyLine, Polygon incl. Z/M variants). GeoJSON, WKT and Esri JSON helpers included."""
import csv, io, json, math, re, struct, zipfile
from .state import ApiError

KENYA = (33.5, -5.0, 42.0, 5.6)  # lon_min, lat_min, lon_max, lat_max (same box as integrations.KENYA)
MAX_ZIP_UNCOMPRESSED = 25_000_000
WGS84 = (6378137.0, 1 / 298.257223563)
CLARKE1880 = (6378249.145, 1 / 293.465)
ARC1960_TO_WGS84 = (-160.0, -8.0, -300.0)
_SHIFTS = {}  # name -> fn(lon, lat) -> (lon, lat) for a grid-based national transformation (future work hook)


def register_datum_shift(name, fn):
    """Install a grid-based transformation (e.g. a national NTv2 reader) for 'arc1960'; it replaces the 3-parameter shift."""
    _SHIFTS[name] = fn


# ---------- ellipsoid maths ----------
def _tm_consts(a, f):
    n = f / (2 - f)
    A = a / (1 + n) * (1 + n ** 2 / 4 + n ** 4 / 64)
    alpha = [n / 2 - 2 * n ** 2 / 3 + 5 * n ** 3 / 16 + 41 * n ** 4 / 180,
             13 * n ** 2 / 48 - 3 * n ** 3 / 5 + 557 * n ** 4 / 1440,
             61 * n ** 3 / 240 - 103 * n ** 4 / 140,
             49561 * n ** 4 / 161280]
    beta = [n / 2 - 2 * n ** 2 / 3 + 37 * n ** 3 / 96 - n ** 4 / 360,
            n ** 2 / 48 + n ** 3 / 15 - 437 * n ** 4 / 1440,
            17 * n ** 3 / 480 - 37 * n ** 4 / 840,
            4397 * n ** 4 / 161280]
    delta = [2 * n - 2 * n ** 2 / 3 - 2 * n ** 3 + 116 * n ** 4 / 45,
             7 * n ** 2 / 3 - 8 * n ** 3 / 5 - 227 * n ** 4 / 45,
             56 * n ** 3 / 15 - 136 * n ** 4 / 35,
             4279 * n ** 4 / 630]
    return n, A, alpha, beta, delta


def tm_forward(lat, lon, lon0, k0, e0, n0, ell):
    a, f = ell
    n, A, alpha, _, _ = _tm_consts(a, f)
    phi, dl = math.radians(lat), math.radians(lon - lon0)
    c = 2 * math.sqrt(n) / (1 + n)
    t = math.sinh(math.atanh(math.sin(phi)) - c * math.atanh(c * math.sin(phi)))
    xi1, eta1 = math.atan2(t, math.cos(dl)), math.asinh(math.sin(dl) / math.hypot(t, math.cos(dl)))
    xi = xi1 + sum(alpha[j] * math.sin(2 * (j + 1) * xi1) * math.cosh(2 * (j + 1) * eta1) for j in range(4))
    eta = eta1 + sum(alpha[j] * math.cos(2 * (j + 1) * xi1) * math.sinh(2 * (j + 1) * eta1) for j in range(4))
    return e0 + k0 * A * eta, n0 + k0 * A * xi


def tm_inverse(e, nn, lon0, k0, e0, n0, ell):
    a, f = ell
    n, A, _, beta, delta = _tm_consts(a, f)
    xi, eta = (nn - n0) / (k0 * A), (e - e0) / (k0 * A)
    xi1 = xi - sum(beta[j] * math.sin(2 * (j + 1) * xi) * math.cosh(2 * (j + 1) * eta) for j in range(4))
    eta1 = eta - sum(beta[j] * math.cos(2 * (j + 1) * xi) * math.sinh(2 * (j + 1) * eta) for j in range(4))
    chi = math.asin(math.sin(xi1) / math.cosh(eta1))
    phi = chi + sum(delta[j] * math.sin(2 * (j + 1) * chi) for j in range(4))
    lam = math.radians(lon0) + math.atan2(math.sinh(eta1), math.cos(xi1))
    return math.degrees(lam), math.degrees(phi)


def _geodetic_to_ecef(lat, lon, ell):
    a, f = ell
    e2 = f * (2 - f)
    p, l = math.radians(lat), math.radians(lon)
    N = a / math.sqrt(1 - e2 * math.sin(p) ** 2)
    return N * math.cos(p) * math.cos(l), N * math.cos(p) * math.sin(l), N * (1 - e2) * math.sin(p)


def _ecef_to_geodetic(x, y, z, ell):
    a, f = ell
    e2 = f * (2 - f)
    lon = math.atan2(y, x)
    p = math.hypot(x, y)
    lat = math.atan2(z, p * (1 - e2))
    for _ in range(10):
        N = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
        lat2 = math.atan2(z + e2 * N * math.sin(lat), p)
        if abs(lat2 - lat) < 1e-13:
            lat = lat2
            break
        lat = lat2
    return math.degrees(lon), math.degrees(lat)


def arc1960_to_wgs84(lon, lat):
    if "arc1960" in _SHIFTS:
        return _SHIFTS["arc1960"](lon, lat)
    x, y, z = _geodetic_to_ecef(lat, lon, CLARKE1880)
    dx, dy, dz = ARC1960_TO_WGS84
    return _ecef_to_geodetic(x + dx, y + dy, z + dz, WGS84)


def wgs84_to_arc1960(lon, lat):
    x, y, z = _geodetic_to_ecef(lat, lon, WGS84)
    dx, dy, dz = ARC1960_TO_WGS84
    return _ecef_to_geodetic(x - dx, y - dy, z - dz, CLARKE1880)


# ---------- CRS registry ----------
def _utm(zone, south, arc):
    return dict(kind="utm", lon0=6 * zone - 183, k0=0.9996, e0=500000.0, n0=10000000.0 if south else 0.0, ell=CLARKE1880 if arc else WGS84, arc=arc)


CRS = {4326: dict(kind="geo", arc=False), 4210: dict(kind="geo", arc=True)}
for _z in (36, 37):
    CRS[32600 + _z], CRS[32700 + _z] = _utm(_z, False, False), _utm(_z, True, False)  # WGS 84 / UTM N, S
for _z in (35, 36, 37):
    CRS[21060 + _z], CRS[21000 + _z] = _utm(_z, False, True), _utm(_z, True, True)  # Arc 1960 / UTM: 21095-21097 = N, 21035-21037 = S


def parse_epsg(v):
    if v in (None, "", "auto"):
        return None
    m = re.search(r"(\d{4,5})", str(v))
    if not m or int(m.group(1)) not in CRS:
        raise ApiError(400, f"unsupported CRS {v!r}; supported EPSG codes: {sorted(CRS)}")
    return int(m.group(1))


def to_wgs84(epsg, x, y):
    c = CRS[epsg]
    if c["kind"] == "geo":
        lon, lat = x, y
    else:
        lon, lat = tm_inverse(x, y, c["lon0"], c["k0"], c["e0"], c["n0"], c["ell"])
    return arc1960_to_wgs84(lon, lat) if c["arc"] else (lon, lat)


def from_wgs84(epsg, lon, lat):
    c = CRS[epsg]
    if c["arc"]:
        lon, lat = wgs84_to_arc1960(lon, lat)
    if c["kind"] == "geo":
        return lon, lat
    return tm_forward(lat, lon, c["lon0"], c["k0"], c["e0"], c["n0"], c["ell"])


def sniff_prj(wkt):
    """Best-effort EPSG from a .prj (ESRI WKT). Returns None when it cannot tell - the caller must then require an explicit crs."""
    w = wkt or ""
    z = re.search(r"UTM[_ ]zone[_ ](\d{2})([NS])", w, re.I)
    arc = bool(re.search(r"Arc[_ ]1960", w, re.I))
    if z:
        zone, south = int(z.group(1)), z.group(2).upper() == "S"
        code = (21000 + zone if south else 21060 + zone) if arc else (32700 + zone if south else 32600 + zone)
        return code if code in CRS else None
    if re.search(r"GCS_Arc_1960|GEOGCS\[\"Arc 1960", w, re.I):
        return 4210
    if re.search(r"GCS_WGS_1984|WGS[_ ]84", w, re.I) and "PROJCS" not in w.upper():
        return 4326
    m = re.findall(r'AUTHORITY\["EPSG","(\d+)"\]', w)
    return int(m[-1]) if m and int(m[-1]) in CRS else None


def reproject_geometry(g, epsg):
    if epsg in (None, 4326) or not g:
        return g

    def pt(p):
        lon, lat = to_wgs84(epsg, p[0], p[1])
        return [round(lon, 8), round(lat, 8)]

    def walk(c, depth):
        return pt(c) if depth == 0 else [walk(x, depth - 1) for x in c]
    depth = {"Point": 0, "MultiPoint": 1, "LineString": 1, "MultiLineString": 2, "Polygon": 2, "MultiPolygon": 3}.get(g.get("type"))
    if depth is None:
        return g
    return {"type": g["type"], "coordinates": walk(g["coordinates"], depth)}


# ---------- geometry helpers ----------
def signed_area(ring):
    return sum(ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1] for i in range(len(ring) - 1)) / 2


def _orient(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _seg_cross(p1, p2, p3, p4):
    """True when the segments cross at a single interior point (touching ends / shared edges do not count)."""
    d1, d2, d3, d4 = _orient(p3, p4, p1), _orient(p3, p4, p2), _orient(p1, p2, p3), _orient(p1, p2, p4)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4)


def self_intersects(ring, max_vertices=4000):
    n = len(ring) - 1
    if n > max_vertices:
        return None  # too large to test within the time budget: caller reports a warning
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _seg_cross(ring[i], ring[i + 1], ring[j], ring[j + 1]):
                return True
    return False


def bbox(ring):
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


def _pip(x, y, ring):
    inside = False
    for i in range(len(ring) - 1):
        (x1, y1), (x2, y2) = ring[i][:2], ring[i + 1][:2]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def rings_overlap(ra, rb):
    """Do two polygon outer rings share area? Proper edge crossings or one ring wholly inside the other (shared edges alone do not count)."""
    a, b = bbox(ra), bbox(rb)
    if a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]:
        return False
    if len(ra) * len(rb) <= 250_000:
        for i in range(len(ra) - 1):
            for j in range(len(rb) - 1):
                if _seg_cross(ra[i], ra[i + 1], rb[j], rb[j + 1]):
                    return True
    cx = lambda r: (sum(p[0] for p in r[:-1]) / (len(r) - 1), sum(p[1] for p in r[:-1]) / (len(r) - 1))
    return _pip(*cx(ra), rb) or _pip(*cx(rb), ra) or (_pip(ra[0][0], ra[0][1], rb) and _pip(rb[0][0], rb[0][1], ra)) or any(_pip(p[0], p[1], rb) and not _on_ring(p, rb) for p in ra[:-1]) and any(_pip(p[0], p[1], ra) and not _on_ring(p, ra) for p in rb[:-1])


def _on_ring(p, ring):
    return any(abs(p[0] - q[0]) < 1e-9 and abs(p[1] - q[1]) < 1e-9 for q in ring)


def rings_to_geometry(rings):
    """Group rings into Polygon/MultiPolygon. Outer rings are clockwise (shapefile and Esri convention); holes counter-clockwise."""
    outers, holes = [], []
    for r in rings:
        if len(r) < 4:
            continue
        (outers if signed_area(r) <= 0 else holes).append(r)
    if not outers and holes:  # producer used the opposite convention
        outers, holes = holes, []
    polys = [[o] for o in outers]
    for h in holes:
        for p in polys:
            if _pip(h[0][0], h[0][1], p[0]):
                p.append(h)
                break
    if not polys:
        return None
    return {"type": "Polygon", "coordinates": polys[0]} if len(polys) == 1 else {"type": "MultiPolygon", "coordinates": polys}


def esri_to_geojson(g):
    if not g:
        return None
    if "rings" in g:
        return rings_to_geometry([[list(p[:2]) for p in r] for r in g["rings"]])
    if "paths" in g:
        paths = [[list(p[:2]) for p in r] for r in g["paths"]]
        return {"type": "LineString", "coordinates": paths[0]} if len(paths) == 1 else {"type": "MultiLineString", "coordinates": paths}
    if "x" in g and "y" in g:
        return {"type": "Point", "coordinates": [g["x"], g["y"]]}
    return None


# ---------- WKT ----------
def parse_wkt(text):
    t = re.sub(r"^SRID=\d+;", "", str(text).strip(), flags=re.I)
    m = re.match(r"^(POINT|LINESTRING|POLYGON|MULTIPOLYGON)\s*(Z|M|ZM)?\s*(\(.*\))\s*$", t, re.I | re.S)
    if not m:
        raise ValueError("unsupported WKT (POINT, LINESTRING, POLYGON, MULTIPOLYGON only)")
    kind, body = m.group(1).upper(), m.group(3)
    pos = [0]

    def parse():
        assert body[pos[0]] == "("
        pos[0] += 1
        items = []
        while True:
            while body[pos[0]] in " \n\t":
                pos[0] += 1
            if body[pos[0]] == "(":
                items.append(parse())
            else:
                j = pos[0]
                while body[j] not in ",)":
                    j += 1
                items.append([float(v) for v in body[pos[0]:j].split()[:2]])
                pos[0] = j
            while body[pos[0]] in " \n\t":
                pos[0] += 1
            if body[pos[0]] == ",":
                pos[0] += 1
                continue
            assert body[pos[0]] == ")"
            pos[0] += 1
            return items
    try:
        c = parse()
    except (AssertionError, IndexError, ValueError):
        raise ValueError("malformed WKT")
    return {"type": {"POINT": "Point", "LINESTRING": "LineString", "POLYGON": "Polygon", "MULTIPOLYGON": "MultiPolygon"}[kind], "coordinates": c[0] if kind == "POINT" else c}


# ---------- shapefile ----------
def _read_dbf(raw):
    if len(raw) < 32:
        raise ValueError("dbf too short")
    nrec, hlen, rlen = struct.unpack("<IHH", raw[4:12])
    fields, pos = [], 32
    while pos + 32 <= hlen and raw[pos] != 0x0D:
        name = raw[pos:pos + 11].split(b"\x00")[0].decode("ascii", "replace")
        fields.append((name, chr(raw[pos + 11]), raw[pos + 16]))
        pos += 32
    rows = []
    for i in range(nrec):
        off = hlen + i * rlen
        rec = raw[off:off + rlen]
        if len(rec) < rlen:
            break
        deleted, p, row = rec[0:1] == b"*", 1, {}
        for name, typ, ln in fields:
            b = rec[p:p + ln]
            p += ln
            try:
                s = b.decode("utf-8")
            except UnicodeDecodeError:
                s = b.decode("latin-1")
            s = s.strip()
            if typ in "NF":
                try:
                    row[name] = (int(s) if re.fullmatch(r"-?\d+", s) else float(s)) if s else None
                except ValueError:
                    row[name] = None
            elif typ == "L":
                row[name] = {"T": True, "Y": True, "F": False, "N": False}.get(s.upper())
            elif typ == "D" and len(s) == 8:
                row[name] = f"{s[:4]}-{s[4:6]}-{s[6:]}"
            else:
                row[name] = s or None
        rows.append(None if deleted else row)
    return rows


def _read_shp(raw):
    if len(raw) < 100 or struct.unpack(">i", raw[:4])[0] != 9994:
        raise ValueError("not a shapefile (.shp header missing)")
    out, pos = [], 100
    while pos + 8 <= len(raw):
        _, clen = struct.unpack(">ii", raw[pos:pos + 8])
        rec = raw[pos + 8:pos + 8 + clen * 2]
        pos += 8 + clen * 2
        stype = struct.unpack("<i", rec[:4])[0] if len(rec) >= 4 else 0
        base = {1: 1, 11: 1, 21: 1, 3: 3, 13: 3, 23: 3, 5: 5, 15: 5, 25: 5, 8: 8, 18: 8, 28: 8}.get(stype)
        if stype == 0:
            out.append(None)
        elif base == 1:
            x, y = struct.unpack("<dd", rec[4:20])
            out.append({"type": "Point", "coordinates": [x, y]})
        elif base == 8:
            n = struct.unpack("<i", rec[36:40])[0]
            out.append({"type": "MultiPoint", "coordinates": [list(struct.unpack("<dd", rec[40 + 16 * i:56 + 16 * i])) for i in range(n)]})
        elif base in (3, 5):
            nparts, npts = struct.unpack("<ii", rec[36:44])
            parts = list(struct.unpack(f"<{nparts}i", rec[44:44 + 4 * nparts]))
            po = 44 + 4 * nparts
            pts = [list(struct.unpack("<dd", rec[po + 16 * i:po + 16 * i + 16])) for i in range(npts)]
            lines = [pts[parts[i]:(parts[i + 1] if i + 1 < nparts else npts)] for i in range(nparts)]
            if base == 3:
                out.append({"type": "LineString", "coordinates": lines[0]} if len(lines) == 1 else {"type": "MultiLineString", "coordinates": lines})
            else:
                out.append(rings_to_geometry(lines))
        else:
            raise ValueError(f"unsupported shapefile geometry type {stype}")
    return out


def read_shapefile_zip(raw):
    """Returns (features, epsg_from_prj_or_None). Features are GeoJSON-style dicts in the file's own CRS."""
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise ApiError(400, "upload is not a valid zip archive")
    if sum(i.file_size for i in z.infolist()) > MAX_ZIP_UNCOMPRESSED:
        raise ApiError(413, "zip expands to more than 25 MB; split the dataset (this instance is sized for small imports)")
    names = {n.lower(): n for n in z.namelist() if not n.endswith("/")}
    shp = [n for n in names if n.endswith(".shp")]
    if len(shp) != 1:
        raise ApiError(400, "the zip must contain exactly one .shp (with its .dbf and .prj)")
    stem = shp[0][:-4]
    if stem + ".dbf" not in names:
        raise ApiError(400, "the zip must contain the .dbf attribute file next to the .shp")
    try:
        geoms = _read_shp(z.read(names[shp[0]]))
        rows = _read_dbf(z.read(names[stem + ".dbf"]))
    except (ValueError, struct.error, IndexError) as e:
        raise ApiError(400, f"could not read the shapefile: {e}")
    epsg = sniff_prj(z.read(names[stem + ".prj"]).decode("utf-8", "replace")) if stem + ".prj" in names else None
    feats = [{"type": "Feature", "properties": r, "geometry": g} for g, r in zip(geoms, rows) if r is not None]
    return feats, epsg


def read_csv_features(text, geometry_col=None, lat_col=None, lon_col=None):
    rd = csv.DictReader(io.StringIO(text))
    cols = [c.strip() for c in (rd.fieldnames or [])]
    low = {c.lower(): c for c in cols}
    geometry_col = geometry_col or next((low[k] for k in ("wkt", "geometry", "geom") if k in low), None)
    lat_col = lat_col or next((low[k] for k in ("lat", "latitude", "y") if k in low), None)
    lon_col = lon_col or next((low[k] for k in ("lon", "lng", "long", "longitude", "x") if k in low), None)
    if not geometry_col and not (lat_col and lon_col):
        raise ApiError(400, "CSV needs a WKT column (wkt/geometry) or lat and lon columns")
    feats = []
    for row in rd:
        row = {(k or "").strip(): v for k, v in row.items()}
        try:
            g = parse_wkt(row.pop(geometry_col)) if geometry_col else {"type": "Point", "coordinates": [float(row[lon_col]), float(row[lat_col])]}
        except (ValueError, KeyError, TypeError):
            g = None
        feats.append({"type": "Feature", "properties": row, "geometry": g})
    return feats
