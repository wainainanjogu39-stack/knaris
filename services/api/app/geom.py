"""Small geometry helpers (no dependencies)."""
import math

R_EARTH = 6371.0088


def haversine(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * R_EARTH * math.asin(math.sqrt(a))


def parse_route(text):
    pts = []
    for part in str(text or "").split(";"):
        try:
            la, lo = [float(x) for x in part.split(",")]
            pts.append((la, lo))
        except ValueError:
            continue
    return pts


def route_length(pts):
    return sum(haversine(*pts[i], *pts[i + 1]) for i in range(len(pts) - 1))


def dist_to_segment(p, a, b):
    """Approximate km from point p to segment a-b (local equirectangular projection)."""
    k = math.cos(math.radians((a[0] + b[0]) / 2))
    px, py, ax, ay, bx, by = p[1] * k, p[0], a[1] * k, a[0], b[1] * k, b[0]
    dx, dy = bx - ax, by - ay
    t = 0 if dx == dy == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return haversine(p[0], p[1], ay + t * dy, (ax + t * dx) / k)


def dist_to_route(p, pts):
    if len(pts) == 1:
        return haversine(*p, *pts[0])
    return min(dist_to_segment(p, pts[i], pts[i + 1]) for i in range(len(pts) - 1))
