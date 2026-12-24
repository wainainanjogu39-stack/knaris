"""Routes: legal review workflow and geological model validation."""
from . import legal, modelval, state  # noqa: F401
from .roles import ALL  # noqa: F401
from .routes import Raw, route
from .state import ApiError  # noqa: F401

LREAD, LEDIT = legal.READ_ROLES, legal.EDIT_ROLES
LAPP = ["legal_officer", "platform_admin"]
MVREAD = ["platform_admin", "mining_officer", "geologist", "auditor", "executive"]
MVWRITE = ["platform_admin", "mining_officer", "geologist"]


@route("GET", "/legal/reviews", LREAD)
def lg_list(c): return legal.list_reviews(c.arg("status"), c.arg("subject_type"))


@route("POST", "/legal/reviews", LEDIT)
def lg_new(c): return legal.create(c.user, c.body)


@route("GET", "/legal/reviews/*", LREAD)
def lg_get(c): return legal.get(c.args[0])


@route("POST", "/legal/reviews/*/update", LEDIT)
def lg_upd(c): return legal.update(c.user, c.args[0], c.body)


@route("POST", "/legal/reviews/*/submit", LEDIT)
def lg_sub(c): return legal.submit(c.user, c.args[0], c.body)


@route("POST", "/legal/reviews/*/approve", LAPP)
def lg_ok(c): return legal.approve(c.user, c.args[0], c.body)


@route("POST", "/legal/reviews/*/reject", LAPP)
def lg_no(c): return legal.reject(c.user, c.args[0], c.body)


@route("POST", "/legal/sweep-expiry", LAPP)
def lg_sweep(c): return legal.sweep_expiry(c.user)


@route("POST", "/legal/readiness/seed", LAPP)
def lg_seed(c): return legal.seed_readiness(c.user)


@route("GET", "/legal/readiness", LREAD)
def lg_ready(c): return legal.readiness()


@route("GET", "/legal/pack", LREAD)
def lg_pack(c): return legal.pack()


@route("GET", "/legal/pack.html", LREAD)
def lg_pack_html(c): return Raw(legal.pack_html(), "text/html; charset=utf-8", {"Content-Disposition": "attachment; filename=knaris-legal-readiness-pack.html"})


# ---- model validation
@route("GET", "/modelval/config", MVREAD)
def mv_cfg(c): return modelval.config()


@route("GET", "/modelval/datasets", MVREAD)
def mv_ds(c): return modelval.list_datasets()


@route("POST", "/modelval/datasets", MVWRITE)
def mv_new(c): return modelval.create_dataset(c.user, c.body)


@route("GET", "/modelval/datasets/*", MVREAD)
def mv_get(c): return modelval.dataset(c.args[0])


@route("POST", "/modelval/datasets/*/import-csv", MVWRITE)
def mv_csv(c): return modelval.import_csv(c.user, c.args[0], c.body)


@route("POST", "/modelval/datasets/*/import-geojson", MVWRITE)
def mv_gj(c): return modelval.import_geojson(c.user, c.args[0], c.body)


@route("GET", "/modelval/runs", MVREAD)
def mv_runs(c): return modelval.list_runs()


@route("POST", "/modelval/runs", MVWRITE)
def mv_run(c): return modelval.run(c.user, c.body)


@route("GET", "/modelval/runs/*", MVREAD)
def mv_run_get(c): return modelval.get_run(c.args[0])


@route("POST", "/ai/models/*/validate", MVWRITE)
def mv_attach(c): return modelval.attach(c.user, c.args[0], c.body)


@route("GET", "/ai/models/*/validation", MVREAD)
def mv_status(c): return modelval.validation_status(c.args[0])
