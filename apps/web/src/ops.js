// Intelligence, audit cases, map, integrations, security operations and audit trail.
(function () {
  var K = window.K, h = K.h, useState = K.useState, useEffect = K.useEffect, useRef = K.useRef;
  var isOfficer = function () { return ["mining_officer", "revenue_officer"].indexOf(K.session.me.role) >= 0; };

  K.pages.intelligence = function Intelligence() {
    var s = K.useLoad(function () { return K.api("/risk-signals"); });
    var f = K.useLoad(function () { return K.api("/intelligence/forecast"); });
    var st = useState(""), msg = st[0], setMsg = st[1];
    var review = function (ref, disposition) { var note = prompt("Reviewer note (required for the audit trail)") || ""; if (!note) return; K.api("/risk-signals/" + ref + "/review", "POST", { disposition: disposition, note: note }).then(s.reload).catch(function (e) { alert(e.message); }); };
    var openCase = function (ref) { K.api("/audit-cases", "POST", { signal_ref: ref }).then(function (c) { setMsg("Opened case " + c.ref); }).catch(function (e) { alert(e.message); }); };
    var fc = f.data;
    return h(K.Page, { title: "Risk intelligence", note: "Explainable indicators for HUMAN review. A signal is never a legal finding and never triggers a penalty automatically." },
      h("p", null, h("button", { onClick: function () { K.api("/intelligence/run", "POST", {}).then(function (r) { setMsg(r.new_signals + " new signal(s) from model " + r.model); s.reload(); }); } }, "Run analytics"), " ", h("span", { className: "muted" }, msg)),
      fc ? h("div", { className: "card" }, h("b", null, "Revenue forecast (ESTIMATE)"), fc.next_month ? h("p", null, "Next month: KES " + Number(fc.next_month).toLocaleString() + " (range " + Number(fc.range_low).toLocaleString() + " – " + Number(fc.range_high).toLocaleString() + "). " + fc.assumptions) : h("p", { className: "muted" }, fc.status)) : null,
      h(K.Status, s),
      s.data ? h(K.Table, { rows: s.data, cols: ["ref", "kind", "severity", "confidence", "explanation", "model_version", "status", "disposition", "reviewer"],
        render: { status: function (r) {
          return r.status === "OPEN" && isOfficer() ? h("span", null, K.chip("OPEN"), " ",
            h("button", { className: "small", onClick: function () { review(r.ref, "CONFIRMED"); } }, "Confirm"), " ",
            h("button", { className: "ghost small", onClick: function () { review(r.ref, "FALSE_POSITIVE"); } }, "False positive"), " ",
            h("button", { className: "ghost small", onClick: function () { openCase(r.ref); } }, "Open case")) : K.chip(r.status);
        } } }) : null);
  };

  K.pages.cases = function Cases() {
    var d = K.useLoad(function () { return K.api("/audit-cases"); });
    var STAGES = ["TRIAGE", "EVIDENCE_REVIEW", "NOTICE", "OPERATOR_RESPONSE", "DETERMINATION", "APPEAL_REVIEW", "CLOSED"];
    return h(K.Page, { title: "Audit cases", note: "Detection → triage → evidence → notice → response → determination → appeal → closed. Determinations are made and signed by a named officer with a stated legal basis." },
      isOfficer() ? h(K.Form, { fields: [{ name: "title", label: "New case title", required: true }], submitLabel: "Open case", onSubmit: function (v) { return K.api("/audit-cases", "POST", v).then(d.reload); } }) : null,
      isOfficer() ? h(K.Form, { fields: [{ name: "ref", label: "Case reference", required: true, placeholder: "KN-AUD-…" }, { name: "to", label: "Move to stage", required: true, options: STAGES }, { name: "text", label: "Reasoned note", required: true }, { name: "legal_basis", label: "Legal basis (determination)" }],
        submitLabel: "Advance case", onSubmit: function (v) { return K.api("/audit-cases/" + v.ref + "/advance", "POST", { to: v.to, text: v.text, legal_basis: v.legal_basis }).then(d.reload); } }) : null,
      h(K.Status, d), d.data ? h(K.Table, { rows: d.data, cols: ["ref", "title", "severity", "status", "assigned_to", "legal_basis", "determined_by", "history"],
        render: { history: function (r) { return h("details", null, h("summary", null, "timeline"), JSON.parse(r.history).map(function (x, i) { return h("div", { key: i, className: "small" }, x.ts + " · " + x.by + " → " + x.to + ": " + x.text); })); } } }) : null);
  };

  K.pages.map = function MapPage() {
    var d = K.useLoad(function () { return K.api("/geo/layers"); });
    var hm = useState(false), showHeat = hm[0], setHeat = hm[1], hd = useState(null), heat = hd[0], setHeatData = hd[1];
    useEffect(function () { if (showHeat && !heat) K.api("/geo/heatmap").then(setHeatData).catch(function () { setHeatData({ cells: [] }); }); }, [showHeat]);
    var el = useRef(null);
    useEffect(function () {
      if (!d.data || !window.L || !el.current) return;
      var L = window.L, map = L.map(el.current).setView([0.2, 37.9], 6), all = [];
      var osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "© OpenStreetMap contributors", maxZoom: 18 }).addTo(map);
      K.api("/imagery/tiles").then(function (t) {  // optional satellite base layers (NASA GIBS, or a government tile server)
        if (!t.layers || !t.layers.length) return;
        var base = { "Street map": osm };
        t.layers.forEach(function (ly) { base[ly.label] = L.tileLayer(ly.url.replace("{date}", t.default_date), { attribution: ly.attribution, maxNativeZoom: ly.maxNativeZoom, maxZoom: 18 }); });
        L.control.layers(base, null, { collapsed: true }).addTo(map);
      }).catch(function () {});
      d.data.licences.forEach(function (l) { if (l.boundary) { var p = L.geoJSON(l.boundary, { style: { color: "#087E83", weight: 2, fillOpacity: 0.15 } }).bindPopup(l.ref + " · " + l.mineral + " · " + l.county).addTo(map); all.push(p.getBounds()); } });
      d.data.sites.forEach(function (s) { L.circleMarker([s.lat, s.lon], { radius: 7, color: "#102A43", fillColor: "#102A43", fillOpacity: 0.9 }).bindPopup("Site " + s.ref + " · " + s.name).addTo(map); all.push(L.latLngBounds([[s.lat, s.lon]])); });
      d.data.observations.forEach(function (o) { var c = o.inside_boundary ? "#B87333" : "#B23A48"; L.circleMarker([o.lat, o.lon], { radius: 6, color: c, fillColor: c, fillOpacity: 0.9, dashArray: o.inside_boundary ? null : "3" }).bindPopup(o.kind + " (" + o.source + ") " + (o.inside_boundary ? "inside licence" : "OUTSIDE licence boundary")).addTo(map); all.push(L.latLngBounds([[o.lat, o.lon]])); });
      (d.data.deposits || []).forEach(function (q) { L.circleMarker([q.lat, q.lon], { radius: 8, color: "#6b3fa0", fillColor: "#b794f4", fillOpacity: 0.9 }).bindPopup("Deposit " + q.ref + " · " + q.name + " · " + q.mineral + " (" + q.stage + ")").addTo(map); all.push(L.latLngBounds([[q.lat, q.lon]])); });
      (d.data.asm_sites || []).forEach(function (q) { L.circleMarker([q.lat, q.lon], { radius: 5, color: "#8a6210", fillColor: "#f8edd2", fillOpacity: 1 }).bindPopup("Artisanal site " + q.name).addTo(map); all.push(L.latLngBounds([[q.lat, q.lon]])); });
      if (showHeat && heat) heat.cells.forEach(function (c) { L.circle([c.lat, c.lon], { radius: 14000, color: "#B23A48", weight: 1, fillColor: "#B23A48", fillOpacity: 0.15 + 0.5 * c.score }).bindPopup("Risk density " + c.score + " — " + Object.keys(c.drivers).join(", ")).addTo(map); });
      d.data.inspections.forEach(function (i) { L.circleMarker([i.lat, i.lon], { radius: 5, color: "#247A52", fillColor: "#fff", fillOpacity: 1 }).bindPopup("Inspection " + i.ref + ": " + i.findings).addTo(map); });
      if (all.length) { var b = all[0]; all.forEach(function (x) { b = b.extend(x); }); map.fitBounds(b.pad(0.3)); }
      return function () { map.remove(); };
    }, [d.data, showHeat, heat]);
    return h(K.Page, { title: "Geospatial view", note: "Licence boundaries (teal outline), sites (navy), satellite indicators (copper = inside licence, red dashed = OUTSIDE licence – verify by inspection), field inspections (green ring), deposits (purple), artisanal sites (amber). Map tiles need internet." },
      K.can(["platform_admin", "mining_officer", "revenue_officer", "auditor", "executive", "environment_officer", "investigator"]) ? h("label", null, h("input", { type: "checkbox", checked: showHeat, onChange: function (e) { setHeat(e.target.checked); }, style: { width: "auto" } }), " Show risk-density heatmap") : null,
      h(K.Status, d), !window.L ? h("p", { className: "err" }, "Map library not loaded.") : null, h("div", { ref: el, className: "map" }),
      d.data && !d.data.licences.some(function (l) { return l.boundary; }) ? h("p", { className: "muted" }, "No boundaries yet. Open Integrations and run the cadastre sync (sandbox).") : null);
  };

  K.pages.integrations = function Integrations() {
    var d = K.useLoad(function () { return K.api("/integrations"); });
    var st = useState(""), msg = st[0], setMsg = st[1];
    var can = ["platform_admin", "revenue_officer", "mining_officer"].indexOf(K.session.me.role) >= 0;
    var sync = function (n) { K.api("/integrations/" + n + "/sync", "POST", {}).then(function (r) { setMsg(n + ": " + JSON.stringify(r)); d.reload(); }).catch(function (e) { setMsg(n + ": " + e.message); }); };
    return h(K.Page, { title: "Integrations", note: "Sandbox adapters simulate each partner system. Live mode needs signed data-sharing agreements, credentials and the partner's API contract. Inbound data arrives via HMAC-signed webhooks only." },
      msg ? h("div", { className: "card small" }, msg) : null, h(K.Status, d),
      d.data ? h(K.Table, { rows: d.data, cols: ["name", "label", "mode", "webhook_secret_configured", "last_sync", "last_result"],
        render: { webhook_secret_configured: function (r) { return r.webhook_secret_configured ? K.chip("ACTIVE") : K.chip("PENDING"); },
          name: function (r) { return h("span", null, r.name, " ", can ? h("button", { className: "small ghost", onClick: function () { sync(r.name); } }, "sync") : null); } } }) : null);
  };

  K.pages.security = function Security() {
    var hl = K.useLoad(function () { return K.api("/security/health"); });
    var al = K.useLoad(function () { return K.api("/security/alerts"); });
    var ev = K.useLoad(function () { return K.api("/security/events"); });
    var sec = K.session.me.role === "security_officer";
    var x = hl.data;
    return h(K.Page, { title: "Security operations", note: "Failed logins, MFA failures, permission denials, bad webhook signatures, gateway-bypass attempts and audit tampering are logged and correlated into alerts." },
      x ? h(K.Cards, { items: [{ label: "Open alerts", value: x.open_alerts }, { label: "Failed logins", value: x.failed_logins_24h }, { label: "Permission denials", value: x.authz_denials },
        { label: "Audit chain", value: x.audit_chain.ok ? "✔ intact" : "⚠ BROKEN" }, { label: "Gateway enforced", value: x.gateway_enforced ? "✔ yes" : "no (direct)" }, { label: "MFA required", value: x.mfa_required ? "✔ yes" : "no" }] }) : h(K.Status, hl),
      h("h3", null, "Alerts"), al.data ? h(K.Table, { rows: al.data, cols: ["ts", "rule", "severity", "detail", "status"],
        render: sec ? { status: function (r) { return r.status === "OPEN" ? h("span", null, K.chip("OPEN"), " ", h("button", { className: "small", onClick: function () { K.api("/security/alerts/" + r.id + "/ack", "POST", {}).then(function () { al.reload(); hl.reload(); }); } }, "Acknowledge")) : K.chip(r.status); } } : null }) : null,
      h("h3", null, "Recent events"), ev.data ? h(K.Table, { rows: ev.data.slice(0, 50), cols: ["ts", "kind", "actor", "ip", "severity"] }) : null);
  };

  K.pages.audit = function AuditTrail() {
    var d = K.useLoad(function () { return K.api("/audit"); });
    var v = K.useLoad(function () { return K.api("/audit/verify").catch(function () { return null; }); });
    return h(K.Page, { title: "Audit trail", note: "Append-only and hash-chained: any edit or deletion of history breaks the chain." },
      v.data ? h("p", null, v.data.ok ? h("span", { className: "chip s-ok" }, "✔ Chain intact (" + v.data.events + " events)") : h("span", { className: "chip s-crit" }, "⚠ Tampering detected at event " + v.data.broken_at)) : null,
      h(K.Status, d), d.data ? h(K.Table, { rows: d.data, cols: ["seq", "ts", "actor", "action", "entity", "entity_id"] }) : null);
  };
})();
