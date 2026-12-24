"""Passwords, signed tokens and TOTP multi-factor authentication (RFC 6238) - standard library only."""
import base64, hashlib, hmac, json, secrets, struct, time
from . import state
from .state import ApiError

MFA_ROLES = {"platform_admin", "revenue_officer", "auditor", "security_officer"}
OPERATOR_BOUND = {"company_admin", "exporter"}


def hash_pw(pw, salt=None):
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + "$" + hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def check_pw(pw, stored):
    salt, h = stored.split("$")
    return hmac.compare_digest(hash_pw(pw, bytes.fromhex(salt)).split("$")[1], h)


def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def sign(body):
    return b64(hmac.new(state.secret().encode(), body.encode(), hashlib.sha256).digest())


def make_token(user, mfa_ok):
    claims = {"u": user["username"], "r": user["role"], "o": user.get("operator_id"), "c": user.get("county"),
              "m": bool(mfa_ok), "ep": int(user.get("token_epoch") or 0), "exp": int(time.time()) + 12 * 3600}
    body = b64(json.dumps(claims, separators=(",", ":")).encode())
    return body + "." + sign(body)


def read_token(tok):
    try:
        body, sig = tok.split(".")
        if not hmac.compare_digest(sig, sign(body)):
            raise ValueError
        d = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if d["exp"] < time.time():
            raise ValueError
        return d
    except Exception:
        raise ApiError(401, "invalid or expired token")


def mfa_required(role):
    return state.cfg("REQUIRE_MFA", "1") == "1" and role in MFA_ROLES


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp(secret_b32, at=None, step=30):
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8))
    h = hmac.new(key, struct.pack(">Q", int((at or time.time()) // step)), "sha1").digest()
    o = h[-1] & 15
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7fffffff) % 10**6:06d}"


def verify_totp(secret_b32, code, window=1):
    t = time.time()
    return any(hmac.compare_digest(totp(secret_b32, t + i * 30), str(code).strip()) for i in range(-window, window + 1))
