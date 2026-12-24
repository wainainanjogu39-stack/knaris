"""Outbound HTTP for connectors, imagery and registry pulls - one guarded path so every external call has the same protections.

* SSRF guard: the destination is resolved first; loopback, private, link-local, multicast and cloud-metadata addresses are refused
  unless the host is listed in EGRESS_ALLOW_PRIVATE (comma list; a government network will list its internal agency gateways here).
* Allowlist: EGRESS_ALLOWLIST (comma list of host names). Demo/free-tier profile: empty = any public https host. Government profile:
  empty = every outbound call is refused (fail closed).
* https only (http needs the host in EGRESS_ALLOW_HTTP). Timeouts, response size cap, redirects are NOT followed.
* Optional mutual TLS: pass cert=(certfile, keyfile) and ca_file for a private government CA.
Standard library only."""
import ipaddress, json, socket, ssl, urllib.error, urllib.parse, urllib.request
from .state import ApiError, cfg

MAX_BYTES = 8_000_000
METADATA = {"169.254.169.254", "fd00:ec2::254", "100.100.100.200"}


def _hosts(name):
    return {h.strip().lower() for h in cfg(name).split(",") if h.strip()}


def _is_gov():
    return cfg("DEPLOYMENT_PROFILE") == "government"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def check_destination(url):
    u = urllib.parse.urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme not in ("https", "http") or not host:
        raise ApiError(400, "only absolute http(s) URLs are allowed")
    allow = _hosts("EGRESS_ALLOWLIST")
    if _is_gov() and not allow:
        raise ApiError(503, "outbound calls are disabled in the government profile until EGRESS_ALLOWLIST lists the approved hosts")
    if allow and host not in allow:
        raise ApiError(403, f"host {host} is not in EGRESS_ALLOWLIST")
    if u.scheme == "http" and host not in _hosts("EGRESS_ALLOW_HTTP"):
        raise ApiError(403, "plain http is refused; use https (or list the host in EGRESS_ALLOW_HTTP for a trusted internal link)")
    private_ok = host in _hosts("EGRESS_ALLOW_PRIVATE")
    try:
        infos = socket.getaddrinfo(host, u.port or (443 if u.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise ApiError(502, f"cannot resolve {host}")
    for fam, _, _, _, sa in infos:
        ip = ipaddress.ip_address(sa[0])
        bad = ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified or str(ip) in METADATA
        if bad and not private_ok:
            raise ApiError(403, f"{host} resolves to a non-public address; list it in EGRESS_ALLOW_PRIVATE if it is a trusted internal service")
    return u


def request(url, method="GET", headers=None, body=None, timeout=20, max_bytes=MAX_BYTES, cert=None, ca_file=None):
    """Returns (status, headers_dict, raw_bytes). Raises ApiError on policy refusal, 502 on network failure, 504 on timeout."""
    u = check_destination(url)
    data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
    hdr = {"User-Agent": "KNARIS/2.1", "Accept": "application/json", **(headers or {})}
    if isinstance(body, (dict, list)):
        hdr.setdefault("Content-Type", "application/json")
    ctx = None
    if u.scheme == "https":
        ctx = ssl.create_default_context(cafile=ca_file or cfg("EGRESS_CA_FILE") or None)
        if cert:
            ctx.load_cert_chain(cert[0], cert[1])
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ctx) if ctx else urllib.request.HTTPHandler)
    req = urllib.request.Request(url, data=data, headers=hdr, method=method)
    try:
        with opener.open(req, timeout=timeout) as r:
            raw = r.read(max_bytes + 1)
            status, rh = r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        raw, status, rh = e.read(max_bytes + 1), e.code, dict(e.headers)
    except (socket.timeout, TimeoutError):
        raise ApiError(504, "the external service timed out")
    except (urllib.error.URLError, ssl.SSLError, OSError) as e:
        raise ApiError(502, f"external service unreachable: {getattr(e, 'reason', e)}")
    if len(raw) > max_bytes:
        raise ApiError(502, "response larger than the allowed size")
    return status, rh, raw


def get_json(url, **kw):
    status, h, raw = request(url, **kw)
    try:
        return status, json.loads(raw or b"null")
    except ValueError:
        raise ApiError(502, f"external service returned non-JSON (HTTP {status})")
