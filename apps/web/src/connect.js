// Live connectors (agency contracts, dry runs, dead letters, signed push) and authoritative data import (cadastre / protected areas / land parcels).
// Mock-agency tests prove the machinery only: no real agency system has been contacted.
(function () {
  var K = window.K, h = K.h, useState = K.useState;
  if (!K) return;
  var G = function (title, path, params, note, extra) { return Object.assign({ title: title, path: path, params: params || [], note: note }, extra || {}); };
  var P = function (title, path, params, note, extra) { return Object.assign({ title: title, method: "POST", path: path, params: params || [], note: note }, extra || {}); };
  var SYSTEMS = ["customs", "collection", "laboratory", "cadastre", "nema", "kpa", "knbs", "land", "marketdata", "treasury", "county", "eac", "identity", "kebs", "kenha", "ministry"];
  var SYS = { name: "system", label: "System", required: true, options: SYSTEMS };
  var REF = { name: "ref", label: "Source reference (KN-SRC-…)", required: true };

  K.pages.connectors = K.toolPage("Live connectors", "Contract-driven pulls from agency APIs and signed pushes to them. Secrets live only in server environment variables, never in a contract. Real runs need INTEGRATION_MODE=live (and, where enabled, a cleared legal review); a dry run only reads and previews. Verified against a mock agency, not against KRA, Treasury or any real system.", [
    G("Connector status", "/connectors", [], "One row per external system: contract, configuration gaps, circuit breaker, last run, open dead letters.", { auto: true }),
    G("Health (configuration check)", "/connectors/health/{system}", [SYS], "Checks the contract and the environment variables; it does not call the agency."),
    G("Contract templates", "/connectors/templates", [], "TEMPLATES ONLY: field names are guesses until the agency publishes its API specification."),
    G("Saved contract", "/connectors/contracts/{system}", [SYS]),
    P("Check a contract (lint)", "/connectors/validate", [SYS, { name: "contract", label: "Contract (JSON)", json: true, required: true, def: "{}" }], "Reports missing fields, plain-http URLs, missing authentication and unmapped required fields."),
    P("Save a contract", "/connectors/contracts/{system}", [SYS, { name: "auth", label: "auth (JSON)", json: true, def: '{"type":"bearer"}' }, { name: "pull", label: "pull (JSON)", json: true, def: '{"path":"/records","root":"data","pagination":{"style":"page","size":100}}' }, { name: "mapping", label: "mapping (JSON)", json: true, def: "{}" }, { name: "key_path", label: "Record id path" }], "Administrators and security officers only. Rejected when it has errors.", { roles: ["platform_admin", "security_officer"] }),
    P("Run a pull", "/connectors/run/{system}", [SYS, { name: "dry_run", label: "Dry run (preview only)", options: ["true", "false"], def: "true" }], "A dry run reads from the agency and shows what would be applied; nothing is stored.", { build: function (b) { b.dry_run = b.dry_run !== "false"; return b; } }),
    P("Push queued messages", "/connectors/push/{system}", [SYS, { name: "dry_run", label: "Dry run", options: ["true", "false"], def: "true" }], "Sends the outbox (county, EAC, …) HMAC-SHA256 signed, one idempotency key per message.", { build: function (b) { b.dry_run = b.dry_run !== "false"; return b; } }),
    G("Run history", "/connectors/runs", [{ name: "system", label: "System (optional)", options: SYSTEMS }]),
    G("Dead letters (records the system could not apply)", "/connectors/dead-letters", [{ name: "system", label: "System (optional)", options: SYSTEMS }, { name: "status", label: "Status", options: ["OPEN", "REPLAYED", "DISCARDED"], def: "OPEN" }]),
    P("Replay a dead letter", "/connectors/dead-letters/{id}/replay", [{ name: "id", label: "Dead letter id", required: true }]),
    P("Discard a dead letter", "/connectors/dead-letters/{id}/discard", [{ name: "id", label: "Dead letter id", required: true }, { name: "reason", label: "Reason", required: true }]),
    P("Reset circuit breaker", "/connectors/breaker/{system}/reset", [SYS], "Closes the breaker after the agency has recovered.", { roles: ["platform_admin", "security_officer"] })]);

  function ShapeUpload() {
    var st = useState(""), msg = st[0], setMsg = st[1], fs = useState({ authority: "", dataset: "", target: "licences", licence_terms: "", version: "", crs: "" }), f = fs[0], setF = fs[1], file = useState(null), pick = file[1];
    var on = function (n) { return function (e) { var o = {}; o[n] = e.target.value; setF(Object.assign({}, f, o)); }; };
    function b64(buf) { var s = "", u = new Uint8Array(buf); for (var i = 0; i < u.length; i += 8192) s += String.fromCharCode.apply(null, u.subarray(i, i + 8192)); return btoa(s); }
    async function go(e) {
      e.preventDefault();
      var fl = file[0];
      if (!fl) { setMsg("Choose a .zip containing the .shp, .dbf and .prj."); return; }
      if (fl.size > 5000000) { setMsg("Over 5 MB: this instance is sized for small imports. Split the dataset."); return; }
      try {
        setMsg("Uploading…");
        var buf = await fl.arrayBuffer(), up = await K.api("/registry/uploads", "POST", {}), PART = 500000, n = Math.ceil(buf.byteLength / PART);
        for (var i = 0; i < n; i++) await K.api("/registry/uploads/" + up.upload_id + "/part", "POST", { seq: i, data_b64: b64(buf.slice(i * PART, (i + 1) * PART)) });
        var body = { authority: f.authority, dataset: f.dataset, target: f.target, licence_terms: f.licence_terms, format: "shapefile_zip", upload_id: up.upload_id };
        if (f.version) body.version = f.version; if (f.crs) body.crs = f.crs;
        var r = await K.api("/registry/sources", "POST", body);
        setMsg("Staged " + r.ref + ": " + JSON.stringify(r.summary.by_status) + ". Open the source to review the validation report; a different officer must approve it.");
      } catch (x) { setMsg(x.message); }
    }
    var inp = function (n, l, req) { return h("label", { key: n }, l + (req ? " *" : ""), h("input", { value: f[n], onChange: on(n), required: !!req })); };
    return h("div", { className: "card tool" }, h("h3", null, "Upload a shapefile (zip)"), h("p", { className: "muted small" }, "Read in the server with no GIS software. A .prj is used to detect the coordinate system; otherwise enter an EPSG code (4326, 32737, 21037 …). Arc 1960 is converted with a 3-parameter shift, accurate to metres–tens of metres, not survey grade."),
      h("form", { className: "grid", onSubmit: go }, inp("authority", "Authority (publisher)", 1), inp("dataset", "Dataset name", 1), h("label", null, "Target", h("select", { value: f.target, onChange: on("target") }, ["licences", "protected_areas", "land_parcels"].map(function (t) { return h("option", { key: t, value: t }, t); }))),
        inp("licence_terms", "Licence / agreement permitting use", 1), inp("version", "Dataset version"), inp("crs", "CRS (EPSG, blank = from .prj)"),
        h("label", null, "Zip file", h("input", { type: "file", accept: ".zip", onChange: function (e) { pick(e.target.files[0] || null); } })), h("button", null, "Upload and validate")), msg ? h("p", { className: "small" }, msg) : null);
  }

  var IMPORT_TOOLS = [
    G("Data sources", "/registry/sources", [], "Every authoritative dataset, its status and validation counts.", { auto: true }),
    P("Stage GeoJSON / CSV / ArcGIS layer", "/registry/sources", [
      { name: "authority", label: "Authority (publisher)", required: true }, { name: "dataset", label: "Dataset name", required: true }, { name: "target", label: "Target", options: ["licences", "protected_areas", "land_parcels"], def: "licences" },
      { name: "format", label: "Format", options: ["geojson", "csv", "arcgis"], def: "geojson", required: true }, { name: "licence_terms", label: "Licence / agreement permitting use", required: true }, { name: "version", label: "Dataset version" }, { name: "crs", label: "CRS (EPSG, blank = WGS 84)" },
      { name: "geojson", label: "GeoJSON FeatureCollection", json: true }, { name: "csv", label: "CSV text (needs wkt or lat/lon columns)", type: "long" }, { name: "url", label: "ArcGIS layer URL (…/MapServer/0)" },
      { name: "options", label: "Options (JSON: key_field, status_field, status_map, mineral_field, where, page_size …)", json: true }, { name: "full_snapshot", label: "Complete snapshot of the dataset?", options: ["true", "false"], def: "false" }],
      "Nothing changes in the register at this step: the data is staged and validated. ArcGIS fetches go only to hosts allowed by EGRESS_ALLOWLIST.", { build: function (b) { b.full_snapshot = b.full_snapshot === "true"; return b; } }),
    G("Source detail and validation report", "/registry/sources/{ref}", [REF]),
    G("Features with issues", "/registry/sources/{ref}/features", [REF, { name: "status", label: "Status", options: ["ERROR", "WARN", "VALID", "FAILED"] }, { name: "limit", label: "Max rows", type: "number", def: 100 }]),
    P("Approve (a different officer from the one who staged it)", "/registry/sources/{ref}/approve", [REF, { name: "note", label: "Note" }]),
    P("Reject", "/registry/sources/{ref}/reject", [REF, { name: "reason", label: "Reason", required: true }]),
    P("Apply to the register", "/registry/sources/{ref}/apply", [REF], "Writes boundaries with provenance and before-images. Features in error are skipped."),
    P("Roll back the latest applied batch", "/registry/sources/{ref}/rollback", [REF], "Restores the previous boundaries, statuses and provenance."),
    G("Reconcile register against authority", "/registry/reconcile", [{ name: "source", label: "Source reference (blank = latest)" }], "Licences missing either side, status mismatches, boundaries not yet aligned, data age."),
    P("Check overlaps with protected areas and land parcels", "/registry/overlaps", [], "Raises risk signals for licence boundaries that overlap protected areas or registered parcels."),
    G("Protected areas loaded", "/registry/protected-areas"), G("Land parcels loaded", "/registry/land-parcels")];

  K.pages.registryImport = function RegistryImport() {
    return h(K.Page, { title: "Authoritative data import", note: "Load official cadastre, protected-area and land-parcel data safely: validate, approve with a second person, apply with provenance, roll back if wrong. Staging changes nothing in the register." },
      K.can(["platform_admin", "mining_officer"]) ? h(ShapeUpload) : null, h(K.Tool, { items: IMPORT_TOOLS }));
  };
})();
