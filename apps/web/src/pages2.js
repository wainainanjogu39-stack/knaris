// Command centre, traceability, knowledge graph, 3D viewer, ask-KNARIS, AI governance, evidence, tips, admin, capability catalogue.
(function () {
  var K = window.K, h = K.h, useState = K.useState, useEffect = K.useEffect, useRef = K.useRef;
  var isOfficer = function () { return ["mining_officer", "revenue_officer"].indexOf(K.session.me.role) >= 0; };
  var ask = function (msg) { return prompt(msg) || ""; };

  // ---------- command centre with live alert feed (polls every 10 s)
  K.pages.command = function Command() {
    var d = K.useLoad(function () { return K.api("/command/situation"); });
    var fs = useState([]), feed = fs[0], setFeed = fs[1], tick = useState(null), at = tick[0], setAt = tick[1], last = useRef("");
    useEffect(function () {
      var stop = false;
      function poll() {
        K.api("/command/alerts" + K.qs({ since: last.current })).then(function (r) {
          if (stop) return; setAt(new Date().toLocaleTimeString());
          if (r.length) { last.current = r[0].ts; setFeed(function (f) { var seen = {}; return r.concat(f).filter(function (x) { var k = x.kind + x.ref; if (seen[k]) return false; seen[k] = 1; return true; }).slice(0, 50); }); }
        }).catch(function () {});
      }
      poll(); var t = setInterval(poll, 10000);
      return function () { stop = true; clearInterval(t); };
    }, []);
    var s = d.data, k = s && s.kpis, cards = [];
    if (k) {
      if (k.production) cards.push({ label: "Extraction batches", value: k.production.batches }, { label: "⚠ Production exceptions", value: k.production.exceptions });
      if (k.logistics) cards.push({ label: "Exports awaiting customs", value: k.logistics.exports_pending_clearance }, { label: "⚠ Export exceptions", value: k.logistics.export_exceptions });
      if (k.revenue) cards.push({ label: "Revenue outstanding (KES)", value: Math.round(k.revenue.arrears).toLocaleString(), copper: true });
      if (k.compliance) cards.push({ label: "Open risk signals", value: k.compliance.open_signals }, { label: "Open audit cases", value: k.compliance.open_cases });
    }
    return h(K.Page, { title: "National situation room", note: "Live operational picture. The alert feed refreshes every 10 seconds." },
      h("p", null, h("span", { className: "chip s-ok" }, "● Live"), " ", h("span", { className: "muted small" }, at ? "last checked " + at : "connecting…")), h(K.Status, d),
      s ? h("div", null, h(K.Cards, { items: cards.concat([{ label: "Overdue licence fees", value: s.overdue_fees }, { label: "Open emergencies", value: s.emergencies.length }]) }),
        h("h3", null, "Live alert feed"), h(K.Table, { rows: feed, cols: ["ts", "kind", "severity", "text", "ref"], empty: "No alerts." }),
        h("h3", null, "Critical & high signals"), h(K.Table, { rows: s.critical_signals, cols: ["ref", "kind", "severity", "explanation", "created_at"], empty: "None open." }),
        h("h3", null, "Emergency incidents"), h(K.Table, { rows: s.emergencies, cols: ["ref", "kind", "county", "severity", "description"], empty: "None open." }),
        h("h3", null, "Price alerts"), h(K.Table, { rows: s.price_alerts, cols: ["mineral", "direction", "change", "from", "to", "as_of"], empty: "No large price moves." }),
        s.security_alerts.length ? h("div", null, h("h3", null, "Security alerts"), h(K.Table, { rows: s.security_alerts, cols: ["ts", "rule", "severity", "detail"] })) : null) : null);
  };

  // ---------- traceability
  K.pages.trace = function Trace() {
    var a = useState("KN-EXT-000001"), ref = a[0], setRef = a[1], b = useState(null), t = b[0], setT = b[1], c = useState(""), qr = c[0], setQr = c[1], e = useState(""), err = e[0], setErr = e[1];
    function load(ev) {
      if (ev) ev.preventDefault(); setErr(""); setT(null); setQr("");
      K.api("/trace/batch/" + encodeURIComponent(ref)).then(function (x) { setT(x); return K.apiText("/trace/batch/" + encodeURIComponent(ref) + "/qr" + K.qs({ base: location.origin + location.pathname })); })
        .then(function (svg) { setQr("data:image/svg+xml;utf8," + encodeURIComponent(svg)); }).catch(function (x) { setErr(x.message); });
    }
    return h(K.Page, { title: "Traceability", note: "Follow a batch from mine to export. Anyone can verify its QR code on the public portal without logging in." },
      h("form", { onSubmit: load, className: "grid" }, h("label", null, "Batch reference", h("input", { value: ref, onChange: function (x) { setRef(x.target.value); } })), h("button", null, "Show lifecycle")),
      err ? h("p", { className: "err" }, err) : null,
      t ? h("div", { className: "card" }, h("div", { className: "row" }, qr ? h("img", { src: qr, alt: "QR code for " + t.code, width: 160, height: 160 }) : null,
        h("div", null, h("h3", null, t.code), h("p", null, t.mineral + " · " + t.stages + " lifecycle stages"), h("p", { className: "small" }, "Public check: ", h("a", { href: "#/verify/" + t.code }, location.origin + location.pathname + "#/verify/" + t.code)))),
        h(K.Table, { rows: t.timeline, cols: ["ts", "kind", "ref", "detail"] })) : null,
      h(K.Tool, { items: [
        { title: "Issue certificate of origin", method: "POST", path: "/certificates", params: [{ name: "export_ref", label: "Export reference", required: true, def: "KN-EXP-000001" }], roles: ["mining_officer", "exporter", "company_admin"], note: "Requires customs clearance and a registered batch lineage." },
        { title: "Stock reconciliation by operator", path: "/trace/reconciliation", roles: ["platform_admin", "mining_officer", "revenue_officer", "auditor", "executive"] },
        { title: "Transport analytics (route deviation, weights, cost)", path: "/trace/transport" }] }));
  };

  // ---------- knowledge graph (radial layout)
  K.pages.graph = function Graph() {
    var a = useState("KN-CON-000001"), ref = a[0], setRef = a[1], b = useState(null), g = b[0], setG = b[1], e = useState(""), err = e[0], setErr = e[1];
    function load(r) { setErr(""); K.api("/analytics/graph" + K.qs({ ref: r, depth: 2 })).then(setG).catch(function (x) { setErr(x.message); setG(null); }); }
    useEffect(function () { load(ref); }, []);
    var nodes = {}, depth = {};
    if (g) {
      g.nodes.forEach(function (n) { nodes[n.ref] = n; });
      depth[g.root] = 0; var q = [g.root];
      while (q.length) { var cur = q.shift(); g.edges.forEach(function (ed) { var o = ed.from === cur ? ed.to : ed.to === cur ? ed.from : null; if (o && depth[o] === undefined) { depth[o] = depth[cur] + 1; q.push(o); } }); }
    }
    var rings = {}; Object.keys(depth).forEach(function (r) { (rings[depth[r]] = rings[depth[r]] || []).push(r); });
    var pos = {}; Object.keys(rings).forEach(function (d) { rings[d].forEach(function (r, i) { var ang = (2 * Math.PI * i) / rings[d].length - Math.PI / 2, rad = 120 * d; pos[r] = [320 + (d === "0" ? 0 : rad * Math.cos(ang)), 250 + (d === "0" ? 0 : rad * Math.sin(ang) * 0.85)]; }); });
    return h(K.Page, { title: "Knowledge graph", note: "Connected records around any reference. Click a node to re-centre. Only records your role may see are shown." },
      h("form", { onSubmit: function (x) { x.preventDefault(); load(ref); }, className: "grid" }, h("label", null, "Record reference", h("input", { value: ref, onChange: function (x) { setRef(x.target.value); } })), h("button", null, "Explore")),
      err ? h("p", { className: "err" }, err) : null,
      g ? h("div", { className: "card" }, h("svg", { viewBox: "0 0 640 500", width: "100%", role: "img", "aria-label": "Knowledge graph" },
        g.edges.map(function (ed, i) { return pos[ed.from] && pos[ed.to] ? h("g", { key: i }, h("line", { x1: pos[ed.from][0], y1: pos[ed.from][1], x2: pos[ed.to][0], y2: pos[ed.to][1], stroke: "#9fb3c8" }), h("text", { x: (pos[ed.from][0] + pos[ed.to][0]) / 2, y: (pos[ed.from][1] + pos[ed.to][1]) / 2, fontSize: 9, fill: "#6b7785", textAnchor: "middle" }, ed.rel)) : null; }),
        Object.keys(pos).map(function (r) { var n = nodes[r], root = r === g.root; return h("g", { key: r, style: { cursor: "pointer" }, onClick: function () { setRef(r); load(r); } },
          h("circle", { cx: pos[r][0], cy: pos[r][1], r: root ? 26 : 20, fill: root ? "#B87333" : "#087E83", opacity: 0.92 }),
          h("text", { x: pos[r][0], y: pos[r][1] + 4, fontSize: 8, fill: "#fff", textAnchor: "middle" }, r.slice(-10)),
          h("text", { x: pos[r][0], y: pos[r][1] + (root ? 40 : 34), fontSize: 9, fill: "#102A43", textAnchor: "middle" }, String((n && n.label) || "").slice(0, 22))); })),
        h(K.Table, { rows: g.nodes, cols: ["ref", "type", "label"] })) : null);
  };

  // ---------- 3D viewer (canvas, drag to rotate, wheel to zoom)
  function Viewer3D(p) {
    var cv = useRef(null), st = useRef({ yaw: 0.7, pitch: 0.55, zoom: 1, drag: null });
    function draw() {
      var c = cv.current; if (!c || !p.data) return; var x = c.getContext("2d"), W = c.width, H = c.height, s = st.current; x.clearRect(0, 0, W, H);
      var lines = [], pts = [], d = p.data;
      if (d.mode === "deposit") d.holes.forEach(function (hole) {
        hole.intervals.forEach(function (iv) { lines.push([iv.p0, iv.p1, iv.grade || 0, hole.hole_id]); });
        if (!hole.intervals.length) lines.push([hole.collar, hole.end, 0, hole.hole_id]);
      });
      else if (d.mode === "national") { var la0 = d.deposits.length ? d.deposits[0].lat : 0, lo0 = d.deposits.length ? d.deposits[0].lon : 0; d.deposits.forEach(function (q) { pts.push([[(q.lon - lo0) * 111000 * Math.cos(la0 * Math.PI / 180), (q.lat - la0) * 110574, 0], q.tonnage_t || 1, q.name]); }); }
      var all = lines.reduce(function (a, l) { return a.concat([l[0], l[1]]); }, []).concat(pts.map(function (q) { return q[0]; }));
      if (!all.length) { x.fillStyle = "#6b7785"; x.fillText("No data to show", 20, 30); return; }
      var cx = all.reduce(function (a, q) { return a + q[0]; }, 0) / all.length, cy = all.reduce(function (a, q) { return a + q[1]; }, 0) / all.length, cz = all.reduce(function (a, q) { return a + q[2]; }, 0) / all.length;
      var ext = Math.max.apply(null, all.map(function (q) { return Math.max(Math.abs(q[0] - cx), Math.abs(q[1] - cy), Math.abs(q[2] - cz)); })) || 1, k = (Math.min(W, H) * 0.42 / ext) * s.zoom;
      function proj(q) { var X = q[0] - cx, Y = q[1] - cy, Z = q[2] - cz, a = X * Math.cos(s.yaw) - Y * Math.sin(s.yaw), b = X * Math.sin(s.yaw) + Y * Math.cos(s.yaw), c2 = b * Math.cos(s.pitch) - Z * Math.sin(s.pitch), z2 = b * Math.sin(s.pitch) + Z * Math.cos(s.pitch); return [W / 2 + a * k, H / 2 - z2 * k, c2]; }
      var maxG = Math.max.apply(null, lines.map(function (l) { return l[2]; }).concat([0.0001]));
      lines.forEach(function (l) { var a = proj(l[0]), b = proj(l[1]), t = l[2] / maxG; x.strokeStyle = l[2] ? "rgb(" + Math.round(40 + 190 * t) + "," + Math.round(160 - 90 * t) + ",60)" : "#9fb3c8"; x.lineWidth = l[2] ? 5 : 2; x.beginPath(); x.moveTo(a[0], a[1]); x.lineTo(b[0], b[1]); x.stroke(); });
      var seen = {}; lines.forEach(function (l) { if (!seen[l[3]]) { seen[l[3]] = 1; var a = proj(l[0]); x.fillStyle = "#102A43"; x.beginPath(); x.arc(a[0], a[1], 4, 0, 7); x.fill(); x.fillText(l[3], a[0] + 6, a[1] - 6); } });
      var maxT = Math.max.apply(null, pts.map(function (q) { return q[1]; }).concat([1]));
      pts.forEach(function (q) { var a = proj(q[0]); x.fillStyle = "rgba(184,115,51,.8)"; x.beginPath(); x.arc(a[0], a[1], 6 + 14 * Math.sqrt(q[1] / maxT), 0, 7); x.fill(); x.fillStyle = "#102A43"; x.fillText(q[2], a[0] + 10, a[1]); });
    }
    useEffect(draw, [p.data]);
    function down(e) { st.current.drag = [e.clientX, e.clientY]; }
    function move(e) { var s = st.current; if (!s.drag) return; s.yaw += (e.clientX - s.drag[0]) * 0.01; s.pitch = Math.max(-1.5, Math.min(1.5, s.pitch + (e.clientY - s.drag[1]) * 0.01)); s.drag = [e.clientX, e.clientY]; draw(); }
    return h("canvas", { ref: cv, width: 760, height: 460, className: "viewer", role: "img", "aria-label": "3D model. Drag to rotate, scroll to zoom.", onMouseDown: down, onMouseMove: move, onMouseUp: function () { st.current.drag = null; }, onMouseLeave: function () { st.current.drag = null; },
      onWheel: function (e) { e.preventDefault && e.preventDefault(); st.current.zoom = Math.max(0.3, Math.min(6, st.current.zoom * (e.deltaY < 0 ? 1.1 : 0.9))); draw(); } });
  }
  K.pages.model3d = function Model3D() {
    var deps = K.useLoad(function () { return K.api("/deposits"); }), a = useState(""), ref = a[0], setRef = a[1];
    var d = K.useLoad(function () { return K.api("/geo/3d" + K.qs({ deposit: ref })); }, [ref]);
    return h(K.Page, { title: "3D resource model", note: "Drill-hole traces coloured by grade (grey = unmineralised, green → copper = rising grade). Drag to rotate, scroll to zoom. Choose a deposit, or the national view of deposits sized by tonnage." },
      h("label", null, "Deposit", h("select", { value: ref, onChange: function (e) { setRef(e.target.value); } }, [h("option", { key: "", value: "" }, "National view")].concat((deps.data || []).map(function (x) { return h("option", { key: x.ref, value: x.ref }, x.ref + " " + x.name); })))),
      h(K.Status, d), d.data ? h(Viewer3D, { data: d.data }) : null, d.data && d.data.holes ? h(K.Table, { rows: d.data.holes.map(function (x) { return { hole_id: x.hole_id, intervals: x.intervals.length, max_grade: Math.max.apply(null, x.intervals.map(function (i) { return i.grade || 0; }).concat([0])) }; }), cols: ["hole_id", "intervals", "max_grade"] }) : null);
  };

  // ---------- ask KNARIS (deterministic natural-language query)
  K.pages.ask = function Ask() {
    var a = useState(""), q = a[0], setQ = a[1], b = useState(null), r = b[0], setR = b[1], e = useState(""), err = e[0], setErr = e[1];
    function go(text) { setErr(""); setR(null); K.api("/analytics/query", "POST", { question: text }).then(setR).catch(function (x) { setErr(x.message); }); }
    var ex = ["total production of titanium in Kwale", "licences expiring in 120 days", "unpaid royalties", "top counties by production", "price of titanium", "open high signals", "how many deposits", "list accidents"];
    return h(K.Page, { title: "Ask KNARIS", note: "Plain-English questions over the records your role may see. This is a fixed-intent parser (not a language model): it never builds database commands from your text, and every answer cites its records." },
      h("form", { onSubmit: function (x) { x.preventDefault(); go(q); }, className: "grid" }, h("label", { className: "full" }, "Question", h("input", { value: q, onChange: function (x) { setQ(x.target.value); }, placeholder: "e.g. total production of gold in Migori" })), h("button", null, "Ask")),
      h("p", { className: "small" }, "Try: ", ex.map(function (t) { return h("button", { key: t, type: "button", className: "ghost small", onClick: function () { setQ(t); go(t); } }, t); })),
      err ? h("p", { className: "err" }, err) : null,
      r ? h("div", { className: "card" }, h("p", null, h("b", null, "Understood as: "), r.interpreted_as), r.answer ? h("p", { className: "big" }, r.answer) : null, r.rows && r.rows.length ? h(K.Result, { data: r.rows }) : null,
        r.citations && r.citations.length ? h("p", { className: "small muted" }, "Records: " + r.citations.join(", ")) : null, r.suggestions ? h("p", { className: "small" }, "Try one of: " + r.suggestions.join(" · ")) : null, h("p", { className: "small muted" }, r.method)) : null);
  };

  // ---------- AI governance: agents, human review queue, model registry, performance, audit
  K.pages.ai = function AI() {
    var out = K.useLoad(function () { return K.api("/ai/outputs"); }), mod = K.useLoad(function () { return K.api("/ai/models"); }), perf = K.useLoad(function () { return K.api("/ai/models/performance"); });
    var m = useState(""), msg = m[0], setMsg = m[1], st = useState(null), selftest = st[0], setSelf = st[1];
    var review = function (ref, dec) { var note = ask("Reviewer note (required)"); if (!note) return; K.api("/ai/outputs/" + ref + "/review", "POST", { decision: dec, note: note }).then(out.reload).catch(function (e) { alert(e.message); }); };
    var canRun = ["platform_admin", "mining_officer", "revenue_officer", "auditor", "executive"].indexOf(K.session.me.role) >= 0;
    return h(K.Page, { title: "AI governance", note: "AI outputs are drafts. They carry citations, wait in a review queue, and need approval by a different officer. They can never create a penalty, notice or licence action." },
      canRun ? h("p", null, h("button", { onClick: function () { K.api("/ai/run", "POST", {}).then(function (r) { setMsg(r.outputs.length + " outputs queued for review"); out.reload(); }).catch(function (e) { setMsg(e.message); }); } }, "Run all analysis agents"), " ", h("span", { className: "muted" }, msg)) : null,
      h("h3", null, "Review queue"), h(K.Status, out),
      out.data ? h(K.Table, { rows: out.data, cols: ["ref", "agent", "title", "content", "citations", "model", "status", "requested_by", "reviewed_by"], render: {
        content: function (r) { return h("details", null, h("summary", null, "read"), h("pre", { className: "small wrap" }, r.content)); }, citations: function (r) { return String(r.citations).replace(/[\[\]"]/g, "").slice(0, 80); },
        status: function (r) { return r.status === "PENDING_REVIEW" && isOfficer() ? h("span", null, K.chip("PENDING"), " ", h("button", { className: "small", onClick: function () { review(r.ref, "approve"); } }, "Approve"), " ", h("button", { className: "ghost small", onClick: function () { review(r.ref, "reject"); } }, "Reject")) : K.chip(r.status); } } }) : null,
      h("h3", null, "Model registry"), mod.data ? h(K.Table, { rows: mod.data, cols: ["ref", "name", "version", "purpose", "status", "approved_by"], render: { status: function (r) { return r.status === "APPROVED" || !isOfficer() ? K.chip(r.status) : h("span", null, K.chip(r.status), " ", h("button", { className: "small", onClick: function () { K.api("/ai/models/" + r.ref + "/approve", "POST", {}).then(mod.reload).catch(function (e) { alert(e.message); }); } }, "Approve")); } } }) : null,
      h("h3", null, "Model performance (from officer reviews)"), perf.data ? h(K.Table, { rows: perf.data.detectors, cols: ["detector", "signals", "reviewed", "confirmed", "false_positive", "precision", "alert"] }) : null,
      ["platform_admin", "security_officer", "auditor"].indexOf(K.session.me.role) >= 0 ? h("div", null, h("h3", null, "AI security self-test"), h("p", null, h("button", { onClick: function () { K.api("/ai/adversarial-selftest").then(setSelf); } }, "Run adversarial tests")),
        selftest ? h("div", null, h("p", null, selftest.all_passed ? h("span", { className: "chip s-ok" }, "✔ All tests passed") : h("span", { className: "chip s-crit" }, "⚠ Failures")), h(K.Table, { rows: selftest.results.map(function (x) { return { input: x.input, outcome: x.outcome, result: x.pass ? "VERIFIED" : "REJECTED" }; }), cols: ["input", "outcome", "result"] })) : null) : null);
  };

  // ---------- evidence & tips
  K.pages.evidence = function Evidence() {
    var d = K.useLoad(function () { return K.api("/evidence"); }), v = useState(null), ver = v[0], setVer = v[1];
    var canAdd = ["investigator", "mining_officer", "inspector"].indexOf(K.session.me.role) >= 0;
    function add(vals, file) {
      return new Promise(function (res, rej) {
        function send(b64) { K.api("/evidence", "POST", { case_ref: vals.case_ref, kind: vals.kind, description: vals.description, content_b64: b64 }).then(function () { d.reload(); res(); }).catch(rej); }
        if (!file) return rej(new Error("Choose a file (max about 500 KB)"));
        var fr = new FileReader(); fr.onload = function () { send(String(fr.result).split(",")[1]); }; fr.onerror = function () { rej(new Error("Could not read file")); }; fr.readAsDataURL(file);
      });
    }
    var fileRef = useRef(null);
    return h(K.Page, { title: "Evidence management", note: "Every file is fingerprinted (SHA-256) when registered; the fingerprint is anchored in the tamper-evident audit chain, so any later change is detected." },
      canAdd ? h("div", null, h(K.Form, { fields: [{ name: "case_ref", label: "Case or violation reference", required: true }, { name: "kind", label: "Kind", def: "photo" }, { name: "description", label: "Description", required: true }], submitLabel: "Register evidence", onSubmit: function (vals) { return add(vals, fileRef.current && fileRef.current.files[0]); } }),
        h("label", null, "File ", h("input", { type: "file", ref: fileRef }))) : null,
      ver ? h("div", { className: "card" }, h("b", null, "Integrity check: "), K.chip(ver.verdict === "INTACT" ? "VERIFIED" : "EXCEPTION"), h(K.Result, { data: ver })) : null,
      h(K.Status, d), d.data ? h(K.Table, { rows: d.data, cols: ["ref", "case_ref", "kind", "description", "sha256", "size", "captured_by", "created_at"], render: {
        ref: function (r) { return h("span", null, r.ref, " ", h("button", { className: "small ghost", onClick: function () { K.api("/evidence/" + r.ref + "/verify").then(setVer); } }, "verify")); } } }) : null);
  };
  K.pages.tips = function Tips() {
    var d = K.useLoad(function () { return K.api("/whistleblower"); });
    var upd = function (id, status) { var notes = ask("Notes (optional)"); K.api("/whistleblower/" + id + "/update", "POST", { status: status, notes: notes }).then(d.reload).catch(function (e) { alert(e.message); }); };
    return h(K.Page, { title: "Confidential tips & complaints", note: "Tips arrive anonymously: no name, address or IP is stored, so nothing here can identify a reporter." },
      h(K.Status, d), d.data ? h(K.Table, { rows: d.data, cols: ["created_at", "category", "county", "body", "status", "notes"], render: { status: function (r) { return h("span", null, K.chip(r.status), " ", ["TRIAGED", "UNDER_INVESTIGATION", "REFERRED", "CLOSED"].map(function (s) { return h("button", { key: s, className: "small ghost", onClick: function () { upd(r.id, s); } }, s.toLowerCase().replace("_", " ")); })); } } }) : null,
      h("h3", null, "Community complaints"), h(K.Result, { data: null }), h(ComplaintsList));
  };
  function ComplaintsList() { var d = K.useLoad(function () { return K.api("/complaints"); }); return d.data ? h(K.Table, { rows: d.data, cols: ["ref", "county", "category", "description", "status", "created_at"] }) : h(K.Status, d); }

  // ---------- administration
  K.pages.admin = function Admin() {
    var r0 = K.session.me.role, adm = r0 === "platform_admin", sec = adm || r0 === "security_officer", none = function () { return Promise.resolve(null); };
    var us = K.useLoad(function () { return adm ? K.api("/admin/users") : none(); }), ks = K.useLoad(function () { return sec ? K.api("/admin/api-keys") : none(); }), sh = K.useLoad(function () { return sec ? K.api("/admin/secrets-health") : none(); });
    var cp = K.useLoad(function () { return K.api("/admin/audit-checkpoints"); }), dv = K.useLoad(function () { return sec ? K.api("/devices") : none(); });
    var sk = useState(null), shown = sk[0], setShown = sk[1], vr = useState(null), cver = vr[0], setCver = vr[1];
    var act = function (path, body) { return K.api(path, "POST", body || {}).then(function () { us.reload(); ks.reload(); dv.reload(); }).catch(function (e) { alert(e.message); }); };
    var role = K.session.me.role, isAdmin = role === "platform_admin";
    var ROLES = ["platform_admin", "mining_officer", "revenue_officer", "auditor", "security_officer", "inspector", "laboratory_officer", "county_officer", "company_admin", "exporter", "geologist", "environment_officer", "investigator", "executive", "asm_officer", "transport_officer", "legal_officer"];
    return h(K.Page, { title: "Administration & security assurance", note: "Identity, API keys, devices, secrets health and tamper-evident audit checkpoints." },
      isAdmin ? h("div", null, h("h3", null, "Users"),
        h(K.Form, { fields: [{ name: "username", label: "Username", required: true }, { name: "role", label: "Role", required: true, options: ROLES }, { name: "operator_ref", label: "Operator (company users)" }], submitLabel: "Create user",
          onSubmit: function (v) { return K.api("/admin/users", "POST", v).then(function (r) { setShown("Temporary password for " + r.username + ": " + r.temporary_password + " (shown once)"); us.reload(); }); } }),
        us.data ? h(K.Table, { rows: us.data, cols: ["username", "role", "mfa_enabled", "disabled", "created_at"], render: { username: function (r) { return h("span", null, r.username, " ",
          h("button", { className: "small ghost", onClick: function () { var nr = ask("New role (" + ROLES.join(", ") + ")"); if (nr) act("/admin/users/" + r.username + "/update", { role: nr }); } }, "role"), " ",
          h("button", { className: "small ghost", onClick: function () { act("/admin/users/" + r.username + "/update", { disabled: !r.disabled }); } }, r.disabled ? "enable" : "disable"), " ",
          h("button", { className: "small ghost", onClick: function () { act("/admin/users/" + r.username + "/reset-mfa"); } }, "reset MFA"), " ",
          h("button", { className: "small ghost", onClick: function () { act("/admin/users/" + r.username + "/revoke-sessions"); } }, "end sessions")); }, mfa_enabled: function (r) { return r.mfa_enabled ? "✔" : "—"; }, disabled: function (r) { return r.disabled ? K.chip("EXCEPTION") : ""; } } }) : null) : null,
      shown ? h("div", { className: "card" }, h("code", { className: "key" }, shown)) : null,
      ["platform_admin", "security_officer"].indexOf(role) >= 0 ? h("div", null, h("h3", null, "API keys (open data)"),
      h(K.Form, { fields: [{ name: "name", label: "Partner / purpose", required: true }, { name: "scopes", label: "Scopes", def: "production,licences,prices,exports,projects,community" }, { name: "quota_per_min", label: "Quota per minute", type: "number", def: 60 }], submitLabel: "Create key",
        onSubmit: function (v) { return K.api("/admin/api-keys", "POST", v).then(function (r) { setShown("API key (shown once): " + r.api_key); ks.reload(); }); } }),
      ks.data ? h(K.Table, { rows: ks.data, cols: ["name", "scopes", "quota_per_min", "uses", "last_used", "revoked"], render: { name: function (r) { return h("span", null, r.name, " ", r.revoked ? null : h("button", { className: "small ghost", onClick: function () { act("/admin/api-keys/" + r.id + "/revoke"); } }, "revoke")); }, revoked: function (r) { return r.revoked ? K.chip("REJECTED") : ""; } } }) : null) : null,
      h("h3", null, "Secrets & configuration health (values are never shown)"), sh.data ? h(K.Table, { rows: sh.data.checks.map(function (c) { return { check: c.check, status: c.status === "OK" ? "VERIFIED" : "EXCEPTION", detail: c.detail }; }), cols: ["check", "status", "detail"] }) : null,
      h("h3", null, "Audit checkpoints"), h("p", null, ["security_officer", "auditor"].indexOf(role) < 0 ? h("span", { className: "muted small" }, "Checkpoints are created by the security officer or auditor.") : h("button", { onClick: function () { K.api("/admin/audit-checkpoint", "POST", {}).then(function (r) { setShown("Checkpoint saved. Copy this and store it outside the system: " + JSON.stringify({ seq: r.seq, head_hash: r.head_hash, signature: r.signature })); cp.reload(); }).catch(function (e) { alert(e.message); }); } }, "Create checkpoint")),
      cver ? h("div", { className: "card" }, h(K.Result, { data: cver })) : null,
      cp.data ? h(K.Table, { rows: cp.data, cols: ["created_at", "seq", "head_hash"], render: { seq: function (r) { return h("span", null, r.seq, " ", h("button", { className: "small ghost", onClick: function () { K.api("/admin/audit-checkpoint/" + r.id + "/verify").then(setCver); } }, "verify")); }, head_hash: function (r) { return r.head_hash.slice(0, 20) + "…"; } } }) : null,
      h("h3", null, "Field devices"), dv.data ? h(K.Table, { rows: dv.data, cols: ["id", "username", "created_at", "revoked"], render: { id: function (r) { return h("span", null, r.id.slice(0, 8), " ", r.revoked ? null : h("button", { className: "small ghost", onClick: function () { act("/devices/" + r.id + "/revoke"); } }, "revoke")); }, revoked: function (r) { return r.revoked ? K.chip("REJECTED") : ""; } } }) : null);
  };

  // ---------- capability catalogue
  K.pages.capabilities = function Capabilities() {
    var d = K.useLoad(function () { return K.api("/capabilities"); }), f = useState(""), status = f[0], setStatus = f[1], q = useState(""), text = q[0], setText = q[1];
    var c = d.data;
    var rows = c ? c.items.filter(function (i) { return (!status || i.status === status) && (!text || (i.title + " " + i.note + " " + i.where.join(" ")).toLowerCase().indexOf(text.toLowerCase()) >= 0); }) : [];
    var COL = { built: "VERIFIED", sandbox: "SUBMITTED", partial: "SUBMITTED", platform: "VERIFIED", infra: "EXCEPTION", org: "EXCEPTION" };
    return h(K.Page, { title: "KNARIS 2.0 capability catalogue", note: c ? c.statement : "" }, h(K.Status, d),
      c ? h("div", null, h("div", { className: "cards" }, Object.keys(c.summary).map(function (k) { return h("div", { key: k, className: "card", style: { cursor: "pointer" }, onClick: function () { setStatus(status === k ? "" : k); } }, h("div", { className: "n" }, c.summary[k]), h("div", null, k), h("div", { className: "muted small" }, c.legend[k])); })),
        h("div", { className: "grid" }, h("label", null, "Search", h("input", { value: text, onChange: function (e) { setText(e.target.value); } })), h("label", null, "Status", h("select", { value: status, onChange: function (e) { setStatus(e.target.value); } }, [h("option", { key: "", value: "" }, "All")].concat(Object.keys(c.summary).map(function (k) { return h("option", { key: k, value: k }, k); }))))),
        h("p", { className: "muted small" }, rows.length + " of " + c.total + " capabilities"),
        h(K.Table, { rows: rows, cols: ["id", "section", "title", "status", "where", "note"], render: { status: function (r) { return h("span", { className: "chip s-" + ({ VERIFIED: "ok", SUBMITTED: "warn", EXCEPTION: "crit" }[COL[r.status]]) }, ({ built: "✔", sandbox: "⏳", partial: "⏳", platform: "✔", infra: "⚠", org: "⚠" }[r.status]) + " " + r.status); }, where: function (r) { return h("span", { className: "small" }, r.where.join("  ·  ")); } } })) : null);
  };
})();
