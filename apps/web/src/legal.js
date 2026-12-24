// Legal review workflow and geological model validation pages.
(function () {
  var K = window.K, h = K.h, useState = K.useState;
  var LEGAL = ["legal_officer", "platform_admin"];
  var TYPES = ["royalty_rule", "compliance_rule", "enforcement_workflow", "data_sharing_agreement", "public_disclosure", "integration_contract"];

  function download(path, name, type) {
    return K.apiText(path).then(function (t) {
      var a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([t], { type: type }));
      a.download = name; document.body.appendChild(a); a.click(); a.remove();
    });
  }

  function Actions(p) {
    var r = p.row, st = useState(""), msg = st[0], setMsg = st[1], me = K.session.me, legal = LEGAL.indexOf(me.role) >= 0;
    function act(path, body) { setMsg(""); K.api("/legal/reviews/" + r.ref + path, "POST", body || {}).then(function () { p.reload(); }).catch(function (e) { setMsg(e.message); }); }
    var btn = function (label, fn) { return h("button", { className: "ghost", onClick: fn, key: label }, label); };
    var out = [];
    if (r.status === "DRAFT" || r.status === "REJECTED") out.push(btn("Submit", function () {
      var s = r.statutory_reference || prompt("Statutory reference (Act and section)"), o = prompt("Paste the legal opinion text (it is hashed and stored)");
      if (s && o) act("/submit", { statutory_reference: s, summary: r.summary || "see statutory reference", opinion_text: o });
    }));
    if (r.status === "IN_REVIEW" && legal) {
      out.push(btn(r.reviewer ? "Give 2nd approval" : "Approve (1 of 2)", function () {
        var body = {}; if (r.reviewer) { body.valid_until = prompt("Clearance valid until (YYYY-MM-DD)"); if (!body.valid_until) return; }
        act("/approve", body);
      }));
      out.push(btn("Reject", function () { var n = prompt("What must change?"); if (n) act("/reject", { note: n }); }));
    }
    return h("span", null, out, msg ? h("span", { className: "err small" }, " " + msg) : null);
  }

  K.pages.legal = function Legal() {
    var f = useState(""), status = f[0], setStatus = f[1], l = K.useLoad(function () { return Promise.all([K.api("/legal/reviews" + K.qs({ status: status })), K.api("/legal/readiness")]); }, [status]);
    var me = K.session.me, legal = LEGAL.indexOf(me.role) >= 0, er = useState(""), err = er[0], setErr = er[1];
    var rd = l.data && l.data[1], rows = l.data && l.data[0];
    function run(path) { setErr(""); K.api(path, "POST", {}).then(function (r) { alert(JSON.stringify(r)); l.reload(); }).catch(function (e) { setErr(e.message); }); }
    return h(K.Page, { title: "Legal review", note: "Records who approved what, on which statutory reference, with which opinion (sha256) and until when. Two different legal officers must approve; clearances expire. This is a control, not legal advice." },
      h(K.Status, l),
      rd ? h(K.Cards, { items: [{ value: rd.gate_enabled ? "ON" : "off", label: "Legal gate (LEGAL_GATE)" }, { value: rd.reviews, label: "Register items" }, { value: rd.approved_current, label: "Currently approved" }, { value: rd.ready_pct === null ? "n/a" : rd.ready_pct + "%", label: "Legal readiness", copper: true }] }) : null,
      rd ? h("p", { className: "muted small" }, rd.meaning) : null,
      h("p", null,
        legal ? h("button", { onClick: function () { run("/legal/readiness/seed"); } }, "Load standing legal questions") : null, " ",
        legal ? h("button", { className: "ghost", onClick: function () { run("/legal/sweep-expiry"); } }, "Expire overdue clearances") : null, " ",
        h("button", { className: "ghost", onClick: function () { download("/legal/pack.html", "knaris-legal-readiness-pack.html", "text/html").catch(function (e) { setErr(e.message); }); } }, "Download readiness pack (HTML)"), " ",
        h("button", { className: "ghost", onClick: function () { download("/legal/pack", "knaris-legal-readiness-pack.json", "application/json").catch(function (e) { setErr(e.message); }); } }, "Download (JSON)")),
      err ? h("p", { className: "err" }, err) : null,
      h("h3", null, "Open a review"),
      h(K.Form, { submitLabel: "Create draft", fields: [{ name: "subject_type", label: "Subject type", required: true, options: TYPES }, { name: "subject_ref", label: "Subject reference (rule id, system name, workflow key)", required: true },
        { name: "statutory_reference", label: "Statutory reference (Act, section)" }, { name: "summary", label: "Summary", type: "long" }, { name: "review_by", label: "Review by (YYYY-MM-DD)" }],
        onSubmit: function (v) { return K.api("/legal/reviews", "POST", v).then(function () { l.reload(); }); } }),
      h("h3", null, "Reviews"),
      h("label", null, "Status ", h("select", { value: status, onChange: function (e) { setStatus(e.target.value); } }, ["", "DRAFT", "IN_REVIEW", "APPROVED", "REJECTED", "EXPIRED"].map(function (s) { return h("option", { key: s, value: s }, s || "all"); }))),
      rows ? h(K.Table, { rows: rows, cols: ["ref", "subject_type", "subject_ref", "status", "statutory_reference", "reviewer", "second_reviewer", "valid_until", "actions"],
        render: { actions: function (r) { return h(Actions, { row: r, reload: l.reload }); }, status: function (r) { return h("span", null, K.chip(r.status), r.current ? " current" : ""); } } }) : null);
  };

  var T = K.toolPage, YN = ["true", "false"];
  K.pages.modelval = T("Model validation", "Tests the exploration model against real, sourced ground truth (confirmed occurrences = 1, drilled-barren = 0). Evidence near each test point is hidden so a deposit cannot predict itself. Synthetic datasets only prove the machinery: they can never produce VALIDATED.", [
    { title: "Rules and thresholds", path: "/modelval/config", auto: true, note: "Minimum sample sizes and the AUC bar are configurable by the programme (MV_* settings)." },
    { title: "Datasets", path: "/modelval/datasets", auto: true },
    { title: "Create dataset", method: "POST", path: "/modelval/datasets", params: [{ name: "name", label: "Name", required: true }, { name: "mineral", label: "Mineral (optional)" }, { name: "synthetic", label: "Synthetic?", required: true, options: YN }, { name: "source", label: "Source (agency / survey / publication)" }, { name: "description", label: "Description", type: "long" }],
      build: function (r) { r.synthetic = r.synthetic === "true"; return r; } },
    { title: "Import CSV", method: "POST", path: "/modelval/datasets/{ref}/import-csv", note: "generic columns: lon, lat, label, weight, source_ref, date_known. 'usgs_mrds' reads USGS MRDS exports (latitude, longitude, dep_id, commod1-3) as positives.",
      params: [{ name: "ref", label: "Dataset reference (KN-VDS-…)", required: true }, { name: "mapper", label: "Mapper", options: ["generic", "usgs_mrds"], def: "generic" }, { name: "mineral", label: "Commodity filter (usgs_mrds)" }, { name: "csv", label: "CSV text", type: "long", required: true }] },
    { title: "Import GeoJSON points", method: "POST", path: "/modelval/datasets/{ref}/import-geojson", note: "FeatureCollection of Points; properties: label (1/0), weight, source_ref, date_known.",
      params: [{ name: "ref", label: "Dataset reference", required: true }, { name: "geojson", label: "GeoJSON", json: true, required: true }] },
    { title: "Run validation", method: "POST", path: "/modelval/runs", note: "Reports AUC with a bootstrap 95% interval, top-X% lift, success-rate vs area, Brier/reliability, spatial folds and an optional temporal hold-out. Use buffer_km of at least 15 for real work.",
      params: [{ name: "dataset_ref", label: "Dataset reference", required: true }, { name: "buffer_km", label: "Hide evidence within (km)", type: "number", def: 25 }, { name: "folds", label: "Spatial folds", type: "number", def: 5 }, { name: "block_deg", label: "Block size (degrees)", type: "number", def: 0.5 },
        { name: "bootstrap", label: "Bootstrap resamples", type: "number", def: 500 }, { name: "n_background", label: "Background cells", type: "number", def: 300 }, { name: "cutoff_date", label: "Temporal cut-off (YYYY-MM-DD, optional)" }] },
    { title: "Runs", path: "/modelval/runs", auto: true },
    { title: "Show a run", path: "/modelval/runs/{ref}", params: [{ name: "ref", label: "Run reference (KN-VRN-…)", required: true }] },
    { title: "Attach validation to a registry model", method: "POST", path: "/ai/models/{ref}/validate", note: "Sets the model's validation status (NOT_VALIDATED, FAILED, PROVISIONAL, VALIDATED). With the gate on, only VALIDATED models can be approved for operational use.",
      params: [{ name: "ref", label: "Model reference (KN-MDL-…)", required: true }, { name: "run_ref", label: "Existing run (or leave blank and give a dataset)" }, { name: "dataset_ref", label: "Dataset reference (runs a new validation)" }] }]);
})();
