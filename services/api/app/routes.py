"""Declarative route table: each endpoint declares its roles next to its handler. policy.json for the gateway is generated from this."""
import re
from .roles import ALL

ROUTES = []  # dicts: method, pattern, roles, fn, public


class Raw:
    def __init__(self, body, ctype="application/octet-stream", headers=None):
        self.body = body if isinstance(body, bytes) else body.encode()
        self.ctype, self.headers = ctype, headers or {}


class Ctx:
    def __init__(self, h, method, path, parts, user, q, ip):
        self.h, self.method, self.path, self.parts, self.user, self.q, self.ip = h, method, path, parts, user, q, ip
        self.args = []

    @property
    def body(self):
        return self.h.body()

    @property
    def raw(self):
        return self.h.raw_body()

    def header(self, name):
        return self.h.headers.get(name, "")

    def arg(self, name, default=None):
        v = self.q.get(name)
        return v[0] if v else default


def route(method, pattern, roles=ALL, public=False):
    def deco(fn):
        ROUTES.append(dict(method=method, pattern="/api/v1" + pattern, roles=list(roles), fn=fn, public=public))
        return fn
    return deco


def seg_match(pattern, path):
    a, b = pattern.strip("/").split("/"), path.strip("/").split("/")
    if len(a) != len(b):
        return None
    args = []
    for x, y in zip(a, b):
        if x == "*":
            args.append(y)
        elif x != y:
            return None
    return args


def find(method, path):
    for r in ROUTES:
        if r["method"] == method:
            args = seg_match(r["pattern"], path)
            if args is not None:
                return r, args
    return None, None
