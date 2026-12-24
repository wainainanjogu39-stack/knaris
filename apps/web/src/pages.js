// Registry, production, revenue and correction pages.
(function () {
  var K = window.K, h = K.h, useState = K.useState;
  K.pages = {};

  function fieldsFor(res) {
    var s = K.schema[res];
    return s.fields.map(function (f) {
      var t = f[1];
      return { name: f[0], required: !!f[2], type: t === "num" ? "number" : t === "date" ? "date" : t === "long" ? "long" : "text", options: t === "unit" ? s.units : t.indexOf("enum:") === 0 ? t.slice(5).split("|") : null,
        placeholder: t.indexOf("ref:") === 0 ? "reference, e.g. " + (K.schema[t.slice(4)] ? "KN-…" : "KN-…") : "" };
    });
  }

  function ImportPanel(p) {
    var s = useState(""), text = s[0], setText = s[1], r = useState(null), out = r[0], setOut = r[1], e = useState(""), err = e[0], setErr = e[1];
    return h("details", { className: "card" }, h("summary", null, "Import many records from CSV"),
      h("p", { className: "muted small" }, "First line = column names exactly as in the form (e.g. " + fieldsFor(p.res).slice(0, 4).map(function (f) { return f.name; }).join(",") + "). Up to 500 rows; rows with errors are reported, the rest are saved."),
      h("textarea", { rows: 5, value: text, onChange: function (x) { setText(x.target.value); }, style: { width: "100%" } }), h("p", null, h("button", { onClick: function () { setErr(""); K.api("/import/" + p.res, "POST", { csv: text }).then(function (x) { setOut(x); p.done(); }).catch(function (x) { setErr(x.message); }); } }, "Import")),
      err ? h("p", { className: "err" }, err) : null, out ? h("p", null, out.created + " created" + (out.failed.length ? ", " + out.failed.length + " failed: " + out.failed.map(function (f) { return "line " + f.line + " (" + f.error + ")"; }).join("; ") : "")) : null);
  }

  K.pages.resource = function (res, title, note) {
    return function Resource() {
      var d = K.useLoad(function () { return K.api("/" + res); }, [res]);
      var canWrite = K.schema[res] && K.schema[res].write.indexOf(K.session.me.role) >= 0;
      return h(K.Page, { title: title, note: note || (K.schema[res] && K.schema[res].note) },
        canWrite ? h("div", null, h(K.Form, { fields: fieldsFor(res), submitLabel: "Create", onSubmit: function (v) { return K.api("/" + res, "POST", v).then(d.reload); } }), K.session.me.role !== "company_admin" ? h(ImportPanel, { res: res, done: d.reload }) : null)
          : h("p", { className: "muted small" }, "Read-only for your role."),
        h(K.Status, d), d.data ? h(K.Table, { rows: d.data, cols: K.cols(d.data, ["created_at"]) }) : null);
    };
  };

  K.pages.dashboard = function Dashboard() {
    var d = K.useLoad(function () { return K.api("/summary"); });
    var s = d.data;
    if (!s) return h(K.Page, { title: "Overview" }, h(K.Status, d));
    var groups = [];
    var money = function (n) { return Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: 0 }); };
    if (s.registry) groups.push(["Registry", Object.keys(s.registry).map(function (k) { return { label: k, value: s.registry[k] }; })]);
    if (s.production) groups.push(["Production", [{ label: "Extraction batches", value: s.production.batches }, { label: "⚠ Exceptions", value: s.production.exceptions }]]);
    if (s.processing) groups.push(["Processing", [{ label: "Processing batches", value: s.processing.batches }, { label: "⚠ Balance exceptions", value: s.processing.balance_exceptions }]]);
    if (s.logistics) groups.push(["Logistics & trade", [{ label: "Consignments", value: s.logistics.consignments }, { label: "Export declarations", value: s.logistics.exports }, { label: "Awaiting customs", value: s.logistics.exports_pending_clearance }, { label: "⚠ Export exceptions", value: s.logistics.export_exceptions }]]);
    if (s.revenue) groups.push(["Revenue (KES)", [{ label: "Assessed", value: money(s.revenue.assessed), copper: true }, { label: "Confirmed payments", value: money(s.revenue.confirmed_payments), copper: true }, { label: "Outstanding", value: money(s.revenue.arrears), copper: true }]]);
    if (s.compliance) groups.push(["Compliance", [{ label: "Open risk signals", value: s.compliance.open_signals }, { label: "Open audit cases", value: s.compliance.open_cases }, { label: "Corrections awaiting approval", value: s.compliance.pending_corrections }]]);
    if (s.security) groups.push(["Security", [{ label: "Open alerts", value: s.security.open_alerts }]]);
    return h(K.Page, { title: "Overview", note: "Prototype with synthetic data. Royalty rates are illustrative placeholders pending legal approval." },
      groups.map(function (g) { return h("div", { key: g[0] }, h("h3", null, g[0]), h(K.Cards, { items: g[1] })); }),
      s.production && s.production.by_mineral.length ? h("div", null, h("h3", null, "Declared production by mineral"), h(K.Table, { rows: s.production.by_mineral, cols: ["mineral", "qty", "unit"] })) : null);
  };

  K.pages.royalties = function Royalties() {
    var a = K.useLoad(function () { return K.api("/royalty-assessments"); });
    var p = K.useLoad(function () { return K.api("/payments"); });
    var st = useState(null), recon = st[0], setRecon = st[1];
    var rev = K.session.me.role === "revenue_officer";
    var refresh = function () { a.reload(); p.reload(); };
    return h(K.Page, { title: "Royalties & payments", note: "Payments become CONFIRMED only from an authorised collection source (signed webhook). Nobody can mark a payment received by hand." },
      rev ? h(K.Form, { fields: [{ name: "batch_id", label: "Batch reference", required: true, placeholder: "KN-EXT-…" }, { name: "unit_value", label: "Unit value (KES per unit)", type: "number", required: true }], submitLabel: "Assess royalty",
        onSubmit: function (v) { return K.api("/royalty-assessments", "POST", v).then(refresh); } }) : h("p", { className: "muted small" }, "Only a revenue officer can create assessments (segregation of duties)."),
      rev ? h("p", null, h("button", { onClick: function () { K.api("/payment-reconciliation-jobs", "POST", {}).then(function (r) { setRecon(r); refresh(); }); } }, "Run reconciliation")) : null,
      recon ? h("div", { className: "card" }, "Reconciliation: " + recon.paid + " paid, " + recon.partial + " partial, " + recon.unpaid + " unpaid, " + recon.overpaid + " overpaid, " + recon.unmatched_receipts + " unmatched receipts. Outstanding: KES " + Number(recon.arrears_total).toLocaleString()) : null,
      h("h3", null, "Assessments"), h(K.Status, a),
      a.data ? h(K.Table, { rows: a.data, cols: ["ref", "mineral", "quantity", "unit_value", "rate", "gross", "currency", "status", "recon_status", "legal_status"],
        render: rev ? { recon_status: function (r) { return h("span", null, K.chip(r.recon_status || "UNPAID"), " ", h("button", { className: "ghost small", title: "Sandbox only", onClick: function () { K.api("/integrations/collection/simulate-payment", "POST", { assessment_ref: r.ref, amount: r.gross }).then(refresh); } }, "simulate payment")); } } : null }) : null,
      h("h3", null, "Payments"), p.data ? h(K.Table, { rows: p.data, cols: ["ref", "amount", "currency", "source", "source_ref", "status", "confirmed_at"] }) : null);
  };

  K.pages.corrections = function Corrections() {
    var d = K.useLoad(function () { return K.api("/corrections"); });
    var officer = ["mining_officer", "revenue_officer"].indexOf(K.session.me.role) >= 0;
    var decide = function (ref, what) { return K.api("/corrections/" + ref + "/" + what, "POST", {}).then(d.reload).catch(function (e) { alert(e.message); }); };
    return h(K.Page, { title: "Corrections", note: "Finalised records are never edited in place. A correction needs a reason and approval by a DIFFERENT officer; the old value stays in the audit trail." },
      officer ? h(K.Form, { fields: [{ name: "entity", label: "Register", required: true, options: ["extraction-batches", "weight-tickets", "samples", "consignments", "operators"] }, { name: "ref", label: "Record reference", required: true }, { name: "field", label: "Field", required: true }, { name: "new_value", label: "New value", required: true }, { name: "reason", label: "Reason", required: true }],
        submitLabel: "Request correction", onSubmit: function (v) { return K.api("/corrections", "POST", v).then(d.reload); } }) : null,
      h(K.Status, d), d.data ? h(K.Table, { rows: d.data, cols: ["ref", "entity", "entity_ref", "field", "old_value", "new_value", "reason", "requested_by", "status", "decided_by"],
        render: officer ? { status: function (r) { return r.status === "PENDING" ? h("span", null, K.chip("PENDING"), " ", h("button", { className: "small", onClick: function () { decide(r.ref, "approve"); } }, "Approve"), " ", h("button", { className: "ghost small", onClick: function () { decide(r.ref, "reject"); } }, "Reject")) : K.chip(r.status); } } : null }) : null);
  };
})();
