"""Shared state, config helpers and the hash-chained audit log."""
import hashlib, json, os, secrets, uuid
from datetime import datetime, timezone
from .db import LOCK  # noqa

DB = None
_GEN_SECRET = secrets.token_hex(32)
UNITS = ["kg", "t", "g", "ct"]
UNIT_KG = {"kg": 1.0, "t": 1000.0, "g": 0.001, "ct": 0.0002}


class ApiError(Exception):
    def __init__(self, code, msg, extra=None):
        self.code, self.msg, self.extra = code, msg, extra or {}


def cfg(name, default=""):
    return os.environ.get(name, default)


def secret():
    return os.environ.get("SECRET_KEY") or _GEN_SECRET


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def uid():
    return str(uuid.uuid4())


def kg(q, unit):
    return float(q or 0) * UNIT_KG.get(unit or "kg", 1.0)


def next_ref(table, prefix):
    n = DB.run(f"SELECT COUNT(*) AS c FROM {table}")[0]["c"] + 1
    return f"{prefix}-{n:06d}"


def insert(table, row):
    cols = list(row)
    DB.run(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(row[c] for c in cols))


def audit(actor, action, entity, entity_id, detail=None):
    with LOCK:
        last = DB.run("SELECT seq, hash FROM audit_events ORDER BY seq DESC LIMIT 1")
        seq, prev = (last[0]["seq"] + 1, last[0]["hash"]) if last else (1, "")
        d, ts = json.dumps(detail or {}, sort_keys=True, default=str), now()
        h = hashlib.sha256("|".join([str(seq), ts, actor, action, entity, str(entity_id), d, prev]).encode()).hexdigest()
        DB.run("INSERT INTO audit_events VALUES (?,?,?,?,?,?,?,?,?)", (seq, ts, actor, action, entity, str(entity_id), d, prev, h))


def verify_chain():
    prev = ""
    for r in DB.run("SELECT * FROM audit_events ORDER BY seq"):
        h = hashlib.sha256("|".join([str(r["seq"]), r["ts"], r["actor"], r["action"], r["entity"], r["entity_id"], r["detail"], prev]).encode()).hexdigest()
        if r["prev_hash"] != prev or r["hash"] != h:
            return {"ok": False, "broken_at": r["seq"]}
        prev = h
    return {"ok": True, "events": len(DB.run("SELECT seq FROM audit_events"))}
