"""Contract-driven live connectors: pull from an agency API (auth, pagination, declarative field mapping), push signed payloads out.

HONEST LIMITS: no real KRA / Treasury / lab / cadastre system has been contacted. The shipped templates are TEMPLATES - their field names are
guesses until the agency supplies its API specification and signs the data-sharing agreement. Tests use a local mock agency to prove the machinery
(auth, paging, mapping, idempotency, retry, circuit breaker, dead letters, signed push, SSRF refusal), not any agency's real behaviour.
Secrets come only from environment variables (<SYSTEM>_API_KEY, _USERNAME/_PASSWORD, _CLIENT_ID/_CLIENT_SECRET/_TOKEN_URL, _CLIENT_CERT/_CLIENT_KEY/_CA_FILE,
_PUSH_SECRET), never from a contract."""
import base64, copy, hashlib, hmac, json, os, random, time
from datetime import datetime, timezone
from urllib.parse import urlencode
from . import integrations, netsafe, security, state
from .state import ApiError, audit, cfg, now, uid

D = lambda sql, p=(): state.DB.run(sql, p)
_sleep = time.sleep
_TOKENS = {}  # system -> (token, expires_epoch)
REQUIRED = {"customs": ["export_ref", "clearance_status"], "laboratory": ["sample_ref", "grade"], "cadastre": ["licence_ref"], "nema": ["operator_ref", "eia_no", "eia_status"],
            "kpa": ["export_ref", "cargo_weight"], "knbs": ["year"], "marketdata": ["mineral", "as_of", "price"], "land": ["parcels"], "collection": ["amount"]}
AUTH_TYPES = ("none", "bearer", "api_key", "basic", "oauth2_client_credentials", "mtls")
PAGINATION = ("none", "page", "offset", "cursor", "next_link")
TRANSFORMS = {"upper": lambda v: str(v).upper(), "lower": lambda v: str(v).lower(), "strip": lambda v: str(v).strip(), "str": str, "float": float, "int": lambda v: int(float(v)),
              "kes_cents_to_kes": lambda v: round(float(v) / 100, 2), "date_iso": lambda v: _date_iso(v)}


def _date_iso(v):
    s = str(v).strip()
    if s.isdigit() and len(s) >= 10:
        return datetime.fromtimestamp(int(s[:10]), timezone.utc).strftime("%Y-%m-%d")
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y%m%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return datetime.fromisoformat(s.replace("Z", "+00:00")).strftime("%Y-%m-%d")


TEMPLATES = {
    "customs": {"TEMPLATE": "KRA customs clearance - FIELD NAMES ARE GUESSES until KRA supplies its API specification", "system": "customs", "auth": {"type": "oauth2_client_credentials", "mtls": True},
                "pull": {"path": "/clearances", "query": {"updated_since": "{since}", "limit": "100"}, "root": "data", "pagination": {"style": "next_link", "next_link_path": "links.next", "max_pages": 50}},
                "key_path": "declaration.id", "mapping": {"export_ref": "declaration.exporter_reference", "clearance_status": {"path": "status", "map": {"RELEASED": "CLEARED", "ON_HOLD": "HELD", "DENIED": "REJECTED"}}, "customs_ref": {"path": "entry_number", "transform": "upper"}}},
    "collection": {"TEMPLATE": "Treasury / IFMIS-style revenue collection - FIELD NAMES ARE GUESSES until the Treasury supplies its API specification", "system": "collection", "auth": {"type": "bearer"},
                   "pull": {"path": "/receipts", "query": {"from": "{since_date}", "page_size": "200"}, "root": "receipts", "pagination": {"style": "page", "page_param": "page", "size_param": "page_size", "size": 200, "start": 1, "max_pages": 50}},
                   "key_path": "receipt_no", "mapping": {"source_ref": "receipt_no", "assessment_ref": "assessment_reference", "amount": {"path": "amount_cents", "transform": "kes_cents_to_kes"}, "currency": {"path": "currency", "default": "KES"}}},
    "laboratory": {"TEMPLATE": "Accredited laboratory LIMS - FIELD NAMES ARE GUESSES until the laboratory supplies its API specification", "system": "laboratory", "auth": {"type": "api_key", "header": "X-API-Key"},
                   "pull": {"path": "/results", "query": {"since": "{since}"}, "root": "results", "pagination": {"style": "cursor", "cursor_param": "cursor", "next_cursor_path": "next_cursor", "max_pages": 50}},
                   "key_path": "certificate_id", "mapping": {"sample_ref": "sample.client_ref", "grade": {"path": "assay.value", "transform": "float"}, "uncertainty": {"path": "assay.uncertainty", "transform": "float", "default": 0}, "method": "assay.method", "certificate": "certificate_id"}},
    "cadastre": {"TEMPLATE": "Mining cadastre licence feed - FIELD NAMES ARE GUESSES until the cadastre supplies its API specification (for geometry use the registry import)", "system": "cadastre", "auth": {"type": "basic"},
                 "pull": {"path": "/licences", "query": {"modified_after": "{since}", "offset": "0"}, "root": "items", "pagination": {"style": "offset", "offset_param": "offset", "size_param": "limit", "size": 100, "max_pages": 50}},
                 "key_path": "licence_no", "mapping": {"licence_ref": "licence_no", "status": {"path": "status", "transform": "upper"}}}}


# ---------- contracts ----------
def _file_contracts():
    p = cfg("INTEGRATION_CONTRACTS_FILE")
    if not p:
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get_contract(system):
    r = D("SELECT contract FROM connector_contracts WHERE system = ?", (system,))
    if r:
        return json.loads(r[0]["contract"])
    return _file_contracts().get(system)


def lint(system, c):
    """Returns {errors, warnings}. Errors block saving; warnings are advice."""
    err, warn = [], []
    if system not in integrations.SYSTEMS:
        err.append(f"unknown system {system!r}")
    if not isinstance(c, dict):
        return {"errors": ["contract must be a JSON object"], "warnings": []}
    if c.get("TEMPLATE"):
        warn.append("this is still a TEMPLATE: replace the guessed field names with the agency's published API specification")
    a = c.get("auth") or {}
    if a.get("type") not in AUTH_TYPES:
        err.append(f"auth.type must be one of {list(AUTH_TYPES)}")
    elif a["type"] == "none":
        warn.append("no authentication: only acceptable for a public open-data feed")
    pull = c.get("pull")
    if pull is not None:
        if not str(pull.get("path", "")).startswith("/"):
            err.append("pull.path must start with /")
        if (pull.get("pagination") or {}).get("style", "none") not in PAGINATION:
            err.append(f"pull.pagination.style must be one of {list(PAGINATION)}")
        m = c.get("mapping")
        if not isinstance(m, dict) or not m:
            err.append("mapping is required for pull: it turns the agency's JSON into KNARIS fields")
        else:
            for k, v in m.items():
                if isinstance(v, dict) and v.get("transform") and v["transform"] not in TRANSFORMS:
                    err.append(f"mapping.{k}: unknown transform {v['transform']!r} (use {sorted(TRANSFORMS)})")
                if not isinstance(v, (str, dict)):
                    err.append(f"mapping.{k} must be a path string or an object")
            need = REQUIRED.get(system, [])
            miss = [k for k in need if k not in m]
            if system == "collection" and not any(k in m for k in ("source_ref", "fee_ref")):
                miss.append("source_ref or fee_ref")
            if miss:
                err.append("required KNARIS fields are not mapped: " + ", ".join(miss))
        if not c.get("key_path"):
            warn.append("no key_path: records are de-duplicated by a hash of the whole record, so any change in the agency's record re-applies it")
    elif not c.get("push"):
        err.append("contract needs a pull and/or a push section")
    base = str(c.get("base_url") or cfg(system.upper() + "_BASE_URL"))
    if base.startswith("http://"):
        warn.append("base URL is plain http: only allowed for hosts listed in EGRESS_ALLOW_HTTP on a trusted internal link")
    if not base:
        warn.append(f"no base URL: set {system.upper()}_BASE_URL (or base_url in the contract) before going live")
    for k in ("timeout", "retries", "rate_per_min"):
        if k in c and not isinstance(c[k], (int, float)):
            err.append(f"{k} must be a number")
    return {"errors": err, "warnings": warn}


def save_contract(user, system, c):
    res = lint(system, c)
    if res["errors"]:
        raise ApiError(400, "contract rejected: " + "; ".join(res["errors"]), {"lint": res})
    D("DELETE FROM connector_contracts WHERE system = ?", (system,))
    D("INSERT INTO connector_contracts VALUES (?,?,?,?)", (system, json.dumps(c), user["u"], now()))
    audit(user["u"], "CONNECTOR_CONTRACT_SAVED", "connectors", system, {"template": bool(c.get("TEMPLATE"))})
    return {"system": system, "saved": True, "lint": res}


# ---------- request plumbing ----------
def _secrets(system):
    s = system.upper()
    return [v for v in (cfg(s + "_API_KEY"), cfg(s + "_PASSWORD"), cfg(s + "_CLIENT_SECRET"), cfg(s + "_PUSH_SECRET"), cfg(s + "_WEBHOOK_SECRET")) if v and len(v) >= 4]


def _scrub(system, text):
    t = str(text)
    for v in _secrets(system):
        t = t.replace(v, "***")
    return t[:400]


def _auth(system, c):
    s, a = system.upper(), c.get("auth") or {}
    t, h, cert, ca = a.get("type", "none"), {}, None, cfg(s + "_CA_FILE") or None
    if t == "bearer" or (t == "api_key" and not a.get("header")):
        key = cfg(s + "_API_KEY")
        if not key:
            raise ApiError(503, f"{s}_API_KEY is not set")
        h["Authorization"] = "Bearer " + key
    elif t == "api_key":
        key = cfg(s + "_API_KEY")
        if not key:
            raise ApiError(503, f"{s}_API_KEY is not set")
        h[a["header"]] = key
    elif t == "basic":
        u, p = cfg(s + "_USERNAME") or cfg(s + "_CLIENT_ID"), cfg(s + "_PASSWORD") or cfg(s + "_CLIENT_SECRET")
        if not u or not p:
            raise ApiError(503, f"{s}_USERNAME and {s}_PASSWORD are not set")
        h["Authorization"] = "Basic " + base64.b64encode(f"{u}:{p}".encode()).decode()
    elif t == "oauth2_client_credentials":
        h["Authorization"] = "Bearer " + _oauth_token(system, c, ca)
    if t == "mtls" or a.get("mtls"):
        cf, ck = cfg(s + "_CLIENT_CERT"), cfg(s + "_CLIENT_KEY")
        if not cf or not ck:
            raise ApiError(503, f"{s}_CLIENT_CERT and {s}_CLIENT_KEY are not set (mutual TLS)")
        cert = (cf, ck)
    return h, cert, ca


def _oauth_token(system, c, ca):
    s = system.upper()
    tok = _TOKENS.get(system)
    if tok and tok[1] > time.time() + 30:
        return tok[0]
    url, cid, sec = cfg(s + "_TOKEN_URL"), cfg(s + "_CLIENT_ID"), cfg(s + "_CLIENT_SECRET")
    if not (url and cid and sec):
        raise ApiError(503, f"{s}_TOKEN_URL, {s}_CLIENT_ID and {s}_CLIENT_SECRET are not set")
    form = {"grant_type": "client_credentials", "client_id": cid, "client_secret": sec}
    if (c.get("auth") or {}).get("scope"):
        form["scope"] = c["auth"]["scope"]
    cert = (cfg(s + "_CLIENT_CERT"), cfg(s + "_CLIENT_KEY")) if (c.get("auth") or {}).get("mtls") and cfg(s + "_CLIENT_CERT") else None
    status, _, raw = netsafe.request(url, "POST", {"Content-Type": "application/x-www-form-urlencoded"}, urlencode(form).encode(), timeout=20, cert=cert, ca_file=ca)
    try:
        d = json.loads(raw)
        token = d["access_token"]
    except (ValueError, KeyError, TypeError):
        raise ApiError(502, f"token endpoint answered HTTP {status} without an access_token")
    _TOKENS[system] = (token, time.time() + float(d.get("expires_in", 300)))
    return token


def _breaker_state(system):
    r = D("SELECT * FROM connector_state WHERE system = ?", (system,))
    if not r:
        D("INSERT INTO connector_state (system, failures) VALUES (?, 0)", (system,))
        r = D("SELECT * FROM connector_state WHERE system = ?", (system,))
    return r[0]


def _breaker_check(system, c):
    st, br = _breaker_state(system), c.get("breaker") or {}
    if st["opened_at"]:
        opened = datetime.fromisoformat(st["opened_at"].replace("Z", "+00:00")).timestamp()
        if time.time() - opened < float(br.get("cooldown_s", 300)):
            raise ApiError(503, f"circuit open for {system} after repeated failures; retrying after the cooldown ({br.get('cooldown_s', 300)} s) or an administrator reset", {"circuit": "open"})
        return "half-open"
    return "closed"


def _breaker_result(system, c, ok, err=None):
    br = c.get("breaker") or {}
    if ok:
        D("UPDATE connector_state SET failures = 0, opened_at = NULL, last_ok = ?, last_error = NULL WHERE system = ?", (now(), system))
        return
    st = _breaker_state(system)
    n = (st["failures"] or 0) + 1
    opened = now() if (st["opened_at"] or n >= int(br.get("failures", 5))) else None
    D("UPDATE connector_state SET failures = ?, opened_at = ?, last_error = ? WHERE system = ?", (n, opened, _scrub(system, err), system))


def reset_breaker(user, system):
    D("UPDATE connector_state SET failures = 0, opened_at = NULL WHERE system = ?", (system,))
    audit(user["u"], "CONNECTOR_BREAKER_RESET", "connectors", system, {})
    return {"system": system, "circuit": "closed"}


def _http(system, c, url, method="GET", headers=None, body=None):
    """One logical call: auth, retry with exponential backoff + jitter on network errors, 5xx and 429, circuit-breaker bookkeeping."""
    if security.rate_limited("connector:" + system, int(c.get("rate_per_min", 60))):
        raise ApiError(429, f"connector rate limit reached for {system}")
    _breaker_check(system, c)
    ah, cert, ca = _auth(system, c)
    retries, last = int(c.get("retries", 3)), None
    for n in range(retries + 1):
        try:
            status, hd, raw = netsafe.request(url, method, {**ah, **(headers or {})}, body, timeout=float(c.get("timeout", 20)), cert=cert, ca_file=ca)
            if status == 429 or status >= 500:
                last = ApiError(502, f"agency answered HTTP {status}")
                if status == 429 and hd.get("Retry-After", "").isdigit():
                    _sleep(min(int(hd["Retry-After"]), 30))
            else:
                _breaker_result(system, c, True)
                return status, hd, raw
        except ApiError as e:
            if e.code in (400, 403, 503):
                raise  # policy refusal or missing configuration: retrying cannot help
            last = e
        if n < retries:
            _sleep(min(30, 0.5 * 2 ** n) + random.uniform(0, 0.25))
    _breaker_result(system, c, False, getattr(last, "msg", "failed"))
    raise ApiError(502, _scrub(system, f"{system}: {last.msg} after {retries + 1} attempts"))


# ---------- mapping ----------
def dig(obj, path):
    for part in str(path).split("."):
        if part == "":
            continue
        if isinstance(obj, list):
            try:
                obj = obj[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(obj, dict):
            obj = obj.get(part)
        else:
            return None
        if obj is None:
            return None
    return obj


def map_record(rec, mapping):
    out = {}
    for k, spec in mapping.items():
        if isinstance(spec, str):
            spec = {"path": spec}
        if "const" in spec:
            out[k] = spec["const"]
            continue
        v = dig(rec, spec.get("path", ""))
        if v is None:
            v = spec.get("default")
        if v is not None and spec.get("map"):
            v = spec["map"].get(str(v), spec["map"].get("*", v))
        if v is not None and spec.get("transform"):
            v = TRANSFORMS[spec["transform"]](v)
        if v is not None:
            out[k] = v
    return out


def missing(system, payload, c):
    need = list(c.get("required") or REQUIRED.get(system, []))
    miss = [k for k in need if payload.get(k) in (None, "")]
    if system == "collection" and not (payload.get("source_ref") or payload.get("fee_ref")):
        miss.append("source_ref|fee_ref")
    return miss


def _templ(v, since):
    return str(v).replace("{since}", since).replace("{since_date}", since[:10])


def _pages(system, c, base, since):
    pull = c["pull"]
    pg = pull.get("pagination") or {}
    style, size, mx = pg.get("style", "none"), int(pg.get("size", 100)), int(pg.get("max_pages", 20))
    q = {k: _templ(v, since) for k, v in (pull.get("query") or {}).items()}
    page, offset, cursor, url = int(pg.get("start", 1)), int(q.get(pg.get("offset_param", "offset"), 0) or 0), None, None
    for _ in range(mx):
        if url is None:
            qq = dict(q)
            if style == "page":
                qq[pg.get("page_param", "page")] = page
                qq.setdefault(pg.get("size_param", "page_size"), size)
            elif style == "offset":
                qq[pg.get("offset_param", "offset")], qq[pg.get("size_param", "limit")] = offset, size
            elif style == "cursor" and cursor:
                qq[pg.get("cursor_param", "cursor")] = cursor
            full = base.rstrip("/") + pull["path"] + ("?" + urlencode(qq) if qq else "")
        else:
            full = url
        status, _, raw = _http(system, c, full, pull.get("method", "GET"))
        if status != 200:
            raise ApiError(502, f"agency answered HTTP {status}")
        try:
            doc = json.loads(raw)
        except ValueError:
            raise ApiError(502, "agency returned non-JSON")
        items = dig(doc, pull["root"]) if pull.get("root") else doc
        if not isinstance(items, list):
            raise ApiError(502, f"expected a list at '{pull.get('root', '')}' in the agency response")
        yield items
        if style == "none" or not items:
            return
        if style == "page":
            page += 1
        elif style == "offset":
            offset += len(items)
            if len(items) < size:
                return
        elif style == "cursor":
            cursor = dig(doc, pg.get("next_cursor_path", "next_cursor"))
            if not cursor:
                return
        elif style == "next_link":
            url = dig(doc, pg.get("next_link_path", "links.next"))
            if not url:
                return
            if str(url).startswith("/"):
                url = base.rstrip("/") + url
        if style == "page" and len(items) < size:
            return


# ---------- gates ----------
def _gate(system, subject):
    """Refuse live data sharing until the legal review workflow (if present and its gate is on) has cleared this system."""
    import importlib
    try:
        legal = importlib.import_module(__package__ + ".legal")
    except ImportError:
        return
    fn = getattr(legal, "is_cleared", None)
    on = getattr(legal, "gate_enabled", None)
    on = on() if callable(on) else cfg("LEGAL_GATE", "1" if cfg("DEPLOYMENT_PROFILE") == "government" else "0") == "1"
    if fn and on and not fn(subject, system):
        raise ApiError(403, f"legal review has not cleared live data sharing with '{system}' (workflow subject '{subject}'); complete it under Legal review first")


def _record(system, direction, user, t0, dry, mode, received, applied, skipped, failed, error=None):
    D("INSERT INTO connector_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (uid(), system, direction, t0, int((time.time() - state_t[0]) * 1000), mode, 1 if dry else 0, received, applied, skipped, failed, _scrub(system, error) if error else None, user["u"]))


state_t = [0.0]


def _dead(system, payload, error, key):
    D("INSERT INTO connector_dead_letters (id, system, ts, payload, error, attempts, status, source_key) VALUES (?,?,?,?,?,1,'OPEN',?)", (uid(), system, now(), json.dumps(payload, default=str)[:6000], _scrub(system, error), key))


# ---------- pull ----------
def run(user, system, dry_run=False):
    if system not in integrations.SYSTEMS:
        raise ApiError(404, "unknown system")
    c = get_contract(system)
    if not c or not c.get("pull"):
        raise ApiError(404, f"no pull contract for {system}; save one first (see /connectors/templates)")
    if c.get("enabled") is False:
        raise ApiError(409, f"connector for {system} is disabled in its contract")
    mode = integrations.mode()
    if not dry_run:
        if mode != "live":
            raise ApiError(409, "pull runs need INTEGRATION_MODE=live; use dry_run to read from the agency and preview without applying anything")
        _gate(system, "data_sharing")
    lint_res = lint(system, c)
    if lint_res["errors"]:
        raise ApiError(400, "contract has errors: " + "; ".join(lint_res["errors"]))
    base = str(c.get("base_url") or cfg(system.upper() + "_BASE_URL"))
    if not base:
        raise ApiError(503, f"{system.upper()}_BASE_URL is not set")
    since = (D("SELECT cursor FROM connector_state WHERE system = ?", (system,)) or [{}])[0].get("cursor") or "1970-01-01T00:00:00Z"
    t0, state_t[0] = now(), time.time()
    received = applied = skipped = failed = 0
    preview, errors = [], []
    try:
        for items in _pages(system, c, base, since):
            for rec in items:
                received += 1
                key = str(dig(rec, c["key_path"])) if c.get("key_path") and dig(rec, c["key_path"]) is not None else None
                kh = hashlib.sha256(((key or json.dumps(rec, sort_keys=True, default=str)) + ("|" + json.dumps(rec, sort_keys=True, default=str) if key and c.get("reapply_on_change") else "")).encode()).hexdigest()
                if D("SELECT 1 FROM connector_seen WHERE system = ? AND key_hash = ?", (system, kh)):
                    skipped += 1
                    continue
                try:
                    payload = map_record(rec, c["mapping"])
                except (ValueError, TypeError, KeyError) as e:
                    failed += 1
                    errors.append(f"mapping: {e}")
                    if not dry_run:
                        _dead(system, rec, f"mapping failed: {e}", key)
                    continue
                miss = missing(system, payload, c)
                if miss:
                    failed += 1
                    errors.append("missing " + ", ".join(miss))
                    if not dry_run:
                        _dead(system, payload, "missing required fields: " + ", ".join(miss), key)
                    continue
                if dry_run:
                    applied += 1
                    if len(preview) < 20:
                        preview.append(payload)
                    continue
                try:
                    integrations.process_inbound(system, payload)
                    D("INSERT INTO connector_seen VALUES (?,?,?)", (system, kh, now()))
                    applied += 1
                except (ApiError, KeyError, ValueError, TypeError) as e:
                    failed += 1
                    msg = e.msg if isinstance(e, ApiError) else f"{type(e).__name__}: {e}"
                    errors.append(msg)
                    _dead(system, payload, msg, key)
    except ApiError as e:
        _record(system, "pull", user, t0, dry_run, mode, received, applied, skipped, failed, e.msg)
        audit(user["u"], "CONNECTOR_RUN_FAILED", "connectors", system, {"error": _scrub(system, e.msg), "dry_run": dry_run})
        raise
    if not dry_run:
        D("UPDATE connector_state SET cursor = ? WHERE system = ?", (t0, system))
        integrations._mark(system, {"received": received, "applied": applied, "skipped": skipped, "failed": failed})
    _record(system, "pull", user, t0, dry_run, mode, received, applied, skipped, failed, "; ".join(errors[:3]) if errors else None)
    audit(user["u"], "CONNECTOR_RUN", "connectors", system, {"dry_run": dry_run, "received": received, "applied": applied, "skipped": skipped, "failed": failed})
    out = {"system": system, "mode": mode, "dry_run": dry_run, "received": received, "applied" if not dry_run else "would_apply": applied, "skipped_already_seen": skipped, "failed_to_dead_letters" if not dry_run else "would_fail": failed,
           "note": "machinery verified against a mock agency only; the real agency's behaviour is untested"}
    if dry_run:
        out["preview"] = preview
        out["problems"] = errors[:10]
    return out


# ---------- dead letters ----------
def dead_letters(system=None, status="OPEN"):
    q, p = "SELECT id, system, ts, error, attempts, status, source_key, payload FROM connector_dead_letters WHERE status = ?", [status]
    if system:
        q, p = q + " AND system = ?", p + [system]
    rows = D(q + " ORDER BY ts DESC LIMIT 200", tuple(p))
    for r in rows:
        r["payload"] = json.loads(r["payload"])
    return rows


def replay(user, dl_id):
    r = D("SELECT * FROM connector_dead_letters WHERE id = ?", (dl_id,))
    if not r or r[0]["status"] != "OPEN":
        raise ApiError(404, "open dead letter not found")
    r = r[0]
    if integrations.mode() != "live":
        raise ApiError(409, "replay applies data and needs INTEGRATION_MODE=live")
    _gate(r["system"], "data_sharing")
    try:
        res = integrations.process_inbound(r["system"], json.loads(r["payload"]))
    except (ApiError, KeyError, ValueError, TypeError) as e:
        msg = e.msg if isinstance(e, ApiError) else f"{type(e).__name__}: {e}"
        D("UPDATE connector_dead_letters SET attempts = attempts + 1, error = ? WHERE id = ?", (_scrub(r["system"], msg), dl_id))
        audit(user["u"], "CONNECTOR_REPLAY_FAILED", "connectors", dl_id, {"system": r["system"], "error": _scrub(r["system"], msg)})
        raise ApiError(422, "replay failed again: " + _scrub(r["system"], msg))
    D("UPDATE connector_dead_letters SET status = 'REPLAYED' WHERE id = ?", (dl_id,))
    audit(user["u"], "CONNECTOR_REPLAYED", "connectors", dl_id, {"system": r["system"]})
    return {"id": dl_id, "status": "REPLAYED", "result": res}


def discard(user, dl_id, b):
    reason = str(b.get("reason", "")).strip()[:200]
    if not reason:
        raise ApiError(400, "reason is required")
    if not D("SELECT 1 FROM connector_dead_letters WHERE id = ? AND status = 'OPEN'", (dl_id,)):
        raise ApiError(404, "open dead letter not found")
    D("UPDATE connector_dead_letters SET status = 'DISCARDED' WHERE id = ?", (dl_id,))
    audit(user["u"], "CONNECTOR_DEAD_LETTER_DISCARDED", "connectors", dl_id, {"reason": reason})
    return {"id": dl_id, "status": "DISCARDED"}


# ---------- outbound push ----------
def sign_body(secret, raw):
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def push(user, system, dry_run=False, limit=50):
    if system not in integrations.SYSTEMS:
        raise ApiError(404, "unknown system")
    c = get_contract(system)
    if not c or not c.get("push"):
        raise ApiError(404, f"no push contract for {system}")
    secret = cfg(system.upper() + "_PUSH_SECRET") or cfg(system.upper() + "_WEBHOOK_SECRET")
    if not secret:
        raise ApiError(503, f"{system.upper()}_PUSH_SECRET (or _WEBHOOK_SECRET) is not set: outbound payloads must be signed")
    queued = D("SELECT o.* FROM message_outbox o LEFT JOIN connector_push_state s ON s.outbox_id = o.id WHERE o.system = ? AND o.status IN ('QUEUED','FAILED') AND COALESCE(s.attempts, 0) < ? ORDER BY o.ts LIMIT ?",
               (system, int(c["push"].get("max_attempts", 5)), max(1, min(int(limit), 200))))
    if dry_run:
        return {"system": system, "dry_run": True, "would_send": len(queued), "ids": [q["id"] for q in queued]}
    if integrations.mode() != "live":
        raise ApiError(409, "push needs INTEGRATION_MODE=live; use dry_run to preview the queue")
    _gate(system, "data_sharing")
    base = str(c.get("base_url") or cfg(system.upper() + "_BASE_URL"))
    if not base:
        raise ApiError(503, f"{system.upper()}_BASE_URL is not set")
    t0, state_t[0] = now(), time.time()
    sent = failed = 0
    for q in queued:
        raw = q["payload"].encode()
        hdr = {"X-KNARIS-Signature": sign_body(secret, raw), "Idempotency-Key": q["id"], "Content-Type": "application/json", **(c["push"].get("headers") or {})}
        prev = D("SELECT attempts FROM connector_push_state WHERE outbox_id = ?", (q["id"],))
        try:
            status, _, body = _http(system, c, base.rstrip("/") + c["push"].get("path", "/"), c["push"].get("method", "POST"), hdr, raw)
            ok = 200 <= status < 300
            err = None if ok else f"agency answered HTTP {status}"
        except ApiError as e:
            ok, err = False, e.msg
        n = (prev[0]["attempts"] if prev else 0) + 1
        D("DELETE FROM connector_push_state WHERE outbox_id = ?", (q["id"],))
        D("INSERT INTO connector_push_state VALUES (?,?,?,?,?)", (q["id"], n, None if ok else _scrub(system, err), now() if ok else None, now()))
        D("UPDATE message_outbox SET status = ? WHERE id = ?", ("SENT" if ok else "FAILED", q["id"]))
        sent, failed = sent + ok, failed + (not ok)
    _record(system, "push", user, t0, False, "live", len(queued), sent, 0, failed)
    audit(user["u"], "CONNECTOR_PUSH", "connectors", system, {"sent": sent, "failed": failed})
    return {"system": system, "sent": sent, "failed": failed, "signature": "HMAC-SHA256 hex of the raw body in X-KNARIS-Signature; Idempotency-Key = outbox id"}


# ---------- status ----------
def _configured(system, c):
    s, a = system.upper(), (c or {}).get("auth") or {}
    t = a.get("type", "none")
    need = {"bearer": [s + "_API_KEY"], "api_key": [s + "_API_KEY"], "basic": [(s + "_USERNAME", s + "_CLIENT_ID"), (s + "_PASSWORD", s + "_CLIENT_SECRET")],
            "oauth2_client_credentials": [s + "_TOKEN_URL", s + "_CLIENT_ID", s + "_CLIENT_SECRET"], "mtls": [s + "_CLIENT_CERT", s + "_CLIENT_KEY"]}.get(t, [])
    if a.get("mtls") and t != "mtls":
        need += [s + "_CLIENT_CERT", s + "_CLIENT_KEY"]
    miss = [x if isinstance(x, str) else x[0] for x in need if not any(cfg(y) for y in ([x] if isinstance(x, str) else x))]
    return miss


def status():
    out = []
    for name, label in integrations.SYSTEMS.items():
        c = get_contract(name)
        st = D("SELECT * FROM connector_state WHERE system = ?", (name,))
        last = D("SELECT started_at, direction, received, applied, failed, error, dry_run FROM connector_runs WHERE system = ? ORDER BY started_at DESC LIMIT 1", (name,))
        dl = D("SELECT COUNT(*) AS c FROM connector_dead_letters WHERE system = ? AND status = 'OPEN'", (name,))[0]["c"]
        out.append({"system": name, "label": label, "contract": "none" if not c else "TEMPLATE" if c.get("TEMPLATE") else "saved", "pull": bool(c and c.get("pull")), "push": bool(c and c.get("push")),
                    "base_url_configured": bool((c or {}).get("base_url") or cfg(name.upper() + "_BASE_URL")), "missing_secrets": _configured(name, c) if c else None,
                    "circuit": "open" if st and st[0]["opened_at"] else "closed", "consecutive_failures": st[0]["failures"] if st else 0, "last_ok": st[0]["last_ok"] if st else None,
                    "last_run": last[0] if last else None, "open_dead_letters": dl, "mode": integrations.mode()})
    return out


def health(system):
    if system not in integrations.SYSTEMS:
        raise ApiError(404, "unknown system")
    c = get_contract(system)
    if not c:
        return {"system": system, "contract": None, "ready": False, "problems": ["no contract saved"]}
    problems = lint(system, c)["errors"] + [f"missing environment variable {m}" for m in _configured(system, c)]
    if not (c.get("base_url") or cfg(system.upper() + "_BASE_URL")):
        problems.append(f"{system.upper()}_BASE_URL is not set")
    st = _breaker_state(system)
    return {"system": system, "ready": not problems, "problems": problems, "warnings": lint(system, c)["warnings"], "circuit": "open" if st["opened_at"] else "closed", "consecutive_failures": st["failures"],
            "last_ok": st["last_ok"], "last_error": st["last_error"], "network_checked": False, "note": "configuration check only - use a dry run to test the agency connection"}


def runs(system=None):
    return D("SELECT * FROM connector_runs WHERE system = ? ORDER BY started_at DESC LIMIT 100", (system,)) if system else D("SELECT * FROM connector_runs ORDER BY started_at DESC LIMIT 100")


def live_pull_for(name):
    """Called by integrations._live_pull in live mode: uses the saved contract; falls back to the old <SYSTEM>/knaris/sync convention when no contract exists."""
    c = get_contract(name)
    if c and c.get("pull"):
        r = run({"u": "system:connector", "r": "platform_admin"}, name, dry_run=False)
        return {"received": r["received"], "applied": r["applied"]}
    return None
