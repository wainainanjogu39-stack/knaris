"""Business-rule hooks run when a register record is created. PRE may validate/flag; FINAL runs once the reference exists."""
import hashlib, hmac
from . import state
from .state import ApiError, now

PRE, FINAL = {}, {}
today = lambda: now()[:10]


def pre(name):
    def deco(fn):
        PRE[name] = fn
        return fn
    return deco


@pre("ore-intake")
def _ore(row, user, status):
    p = state.DB.run("SELECT licence_valid_to FROM processing_plants WHERE id = ?", (row["plant_id"],))
    if not p or not p[0]["licence_valid_to"] or p[0]["licence_valid_to"] < today():
        return "EXCEPTION"  # intake at a plant without a valid processing licence


@pre("env-monitoring")
def _env(row, user, status):
    lim = state.DB.run("SELECT max_value FROM env_limits WHERE kind = ? AND parameter = ? ORDER BY created_at DESC", (row["kind"], row["parameter"]))
    if lim and row["value"] > lim[0]["max_value"]:
        return "EXCEPTION"


@pre("tailings-readings")
def _tail(row, user, status):
    if row["freeboard_m"] < 1.0:
        return "EXCEPTION"


@pre("transit-permits")
def _permit(row, user, status):
    tr = state.DB.run("SELECT * FROM transporters WHERE id = ?", (row["transporter_id"],))[0]
    ve = state.DB.run("SELECT * FROM vehicles WHERE id = ?", (row["vehicle_id"],))[0]
    if not tr["licence_valid_to"] or tr["licence_valid_to"] < today():
        raise ApiError(400, "transporter licence is expired or missing")
    if ve["transporter_id"] != tr["id"]:
        raise ApiError(400, "vehicle is not registered to this transporter")
    if ve.get("verified") == "no":
        raise ApiError(400, "vehicle has failed verification")
    if row["valid_to"] < today():
        raise ApiError(400, "valid_to is in the past")


def _permit_code(row):
    row["permit_code"] = "TP-" + hmac.new(state.secret().encode(), row["ref"].encode(), hashlib.sha256).hexdigest()[:8].upper()


FINAL["transit-permits"] = _permit_code
