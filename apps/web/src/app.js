// App shell: login (+ MFA), grouped role-aware navigation (registers are generated from the server's catalogue), public portal and verification routes.
(function () {
  var K = window.K, h = K.h, useState = K.useState, useEffect = K.useEffect;
  var AN = ["platform_admin", "mining_officer", "revenue_officer", "auditor", "executive", "geologist", "environment_officer", "investigator"];
  var CORE = ["platform_admin", "mining_officer", "revenue_officer", "auditor"];
  var CMD = AN.concat(["security_officer"]);
  var PLAN = ["executive", "mining_officer", "revenue_officer", "platform_admin", "geologist"];
  var GEO = ["platform_admin", "mining_officer", "geologist", "executive"];
  var ENVR = ["platform_admin", "mining_officer", "environment_officer", "executive", "auditor"];
  var FINR = CORE.concat(["executive"]);
  var BIZ = CORE.concat(["company_admin", "exporter"]);
  var res = function (r, t, n) { return function () { return K.pages.resource(r, t, n); }; };
  var page = function (k) { return function () { return K.pages[k]; }; };
  var CUSTOM = [  // [group, [key, label, roles, factory]]
    ["Situation", [["overview", "Overview", null, page("dashboard")], ["command", "Command centre", CMD, page("command")], ["dashboards", "National dashboards", AN, page("nationalDashboards")], ["ask", "Ask KNARIS", null, page("ask")], ["map", "Map", null, page("map")]]],
    ["Registry & production", [["operators", "Operators", null, res("operators", "Operators")], ["licences", "Licences", null, res("licences", "Licences")], ["sites", "Sites", null, res("sites", "Sites")],
      ["production", "Production", null, res("extraction-batches", "Extraction batches")], ["weighing", "Weighing", BIZ, res("weight-tickets", "Weighbridge tickets")], ["sampling", "Sampling & lab", BIZ.concat(["laboratory_officer"]), res("samples", "Samples & assays")],
      ["processing", "Processing batches", BIZ, res("processing-batches", "Processing & material balance", "Inputs must reconcile with outputs, tailings and documented losses within tolerance; otherwise the batch is flagged EXCEPTION.")],
      ["consignments", "Consignments", BIZ, res("consignments", "Consignments")], ["sales", "Sales", BIZ, res("sales", "Sales")], ["exports", "Exports", BIZ, res("export-declarations", "Export declarations", "Exports exceeding their source consignment, or reusing an invoice number, are flagged EXCEPTION.")],
      ["inspections", "Inspections", CORE.concat(["inspector", "county_officer", "company_admin"]), res("inspections", "Inspections")]]],
    ["Traceability & transport", [["trace", "Batch tracing & QR", BIZ.concat(["executive", "transport_officer", "investigator"]), page("trace")], ["hardware", "Weighbridge & GPS devices", ["platform_admin", "mining_officer", "transport_officer", "security_officer", "auditor"], page("hardware")]]],
    ["Revenue", [["royalties", "Royalties & payments", BIZ, page("royalties")], ["revenueTools", "Revenue protection", FINR, page("revenueTools")], ["corrections", "Corrections", CORE, page("corrections")]]],
    ["Intelligence & AI", [["analytics", "Analytics & scoring", AN, page("analytics")], ["intelligence", "Risk signals", CORE.concat(["executive"]), page("intelligence")], ["cases", "Audit cases", CORE, page("cases")], ["graph", "Knowledge graph", AN, page("graph")],
      ["ai", "AI governance", AN, page("ai")], ["simulators", "Simulators & models", PLAN, page("simulators")], ["exploration", "Exploration intelligence", GEO, page("exploration")], ["model3d", "3D resource model", GEO.concat(["auditor"]), page("model3d")], ["modelval", "Model validation", GEO.concat(["auditor"]), page("modelval")],
      ["imagery", "Satellite imagery", GEO.concat(["environment_officer", "auditor"]), page("imagery")],
      ["environmentTools", "Environmental intelligence", ENVR, page("environmentTools")], ["reports", "Reports", AN, page("reports")]]],
    ["Enforcement", [["enforcementTools", "Overview & approvals", ["investigator", "mining_officer", "revenue_officer", "auditor", "executive"], page("enforcementTools")], ["evidence", "Evidence", ["investigator", "mining_officer", "auditor", "inspector"], page("evidence")], ["tips", "Tips & complaints", ["investigator"], page("tips")]]],
    ["Security & administration", [["security", "Security operations", ["security_officer", "platform_admin", "auditor"], page("security")], ["audit", "Audit trail", CORE.concat(["security_officer"]), page("audit")], ["integrations", "Integrations", CORE.concat(["security_officer"]), page("integrations")],
      ["verification", "Verification services", ["asm_officer", "mining_officer", "platform_admin", "investigator", "auditor", "transport_officer", "inspector", "executive"], page("integrations2")], ["admin", "Administration", ["platform_admin", "security_officer", "auditor"], page("admin")],
      ["assurance", "Assurance & readiness", ["platform_admin", "security_officer", "auditor"], page("assurance")], ["legal", "Legal review", ["platform_admin", "legal_officer", "auditor", "mining_officer", "revenue_officer", "investigator"], page("legal")],
      ["connectors", "Live connectors", CORE.concat(["security_officer"]), page("connectors")], ["registryImport", "Authoritative data import", ["platform_admin", "mining_officer", "auditor", "geologist"], page("registryImport")]]],
    ["Field", [["field", "Field app", ["inspector", "mining_officer", "company_admin", "asm_officer"], page("field")]]],
    ["About", [["capabilities", "Capability catalogue", null, page("capabilities")]]]];
  var GROUP_ORDER = ["Situation", "Registry & production", "Exploration & geology", "Mining operations", "Processing", "Traceability", "Traceability & transport", "Transport", "Revenue", "Environment", "Market & economy", "Investment", "Artisanal mining", "Enforcement", "Strategy & planning", "Intelligence & AI", "Security & administration", "Field", "About"];
  var cache = {};

  function buildNav() {
    var role = K.session.me.role, bound = ["company_admin", "exporter"].indexOf(role) >= 0, groups = {};
    CUSTOM.forEach(function (g) { groups[g[0]] = g[1].filter(function (n) { return K.can(n[2]); }).map(function (n) { return { key: n[0], label: n[1], make: n[3] }; }); });
    Object.keys(K.schema).forEach(function (r) {
      var s = K.schema[r];
      if (s.group === "Core" || r === "complaints") return;
      var ok = bound ? s.write.indexOf(role) >= 0 : (s.read.indexOf("*") >= 0 || s.read.indexOf(role) >= 0);
      if (!ok) return;
      (groups[s.group] = groups[s.group] || []).push({ key: "r:" + r, label: s.title, make: (function (rr, ss) { return function () { return K.pages.resource(rr, ss.title, ss.note); }; })(r, s) });
    });
    return GROUP_ORDER.filter(function (g) { return groups[g] && groups[g].length; }).map(function (g) { return [g, groups[g]]; });
  }
  var route = function () { return (location.hash.replace(/^#\/?/, "") || "overview").split("?")[0]; };

  function Enroll(p) {
    var s = useState(null), info = s[0], setInfo = s[1];
    useEffect(function () { K.api("/auth/mfa/setup", "POST", {}).then(setInfo).catch(function (e) { alert(e.message); }); }, []);
    return h("div", { className: "login" }, h("div", { className: "card login-card" }, h("h1", null, "Secure your account"),
      h("p", null, "Your role requires multi-factor authentication. In an authenticator app (Google/Microsoft Authenticator, Authy…) add an account manually with this key, then enter the 6-digit code."),
      info ? h("p", null, h("code", { className: "key" }, info.secret)) : h("p", { className: "muted" }, "Preparing…"),
      info ? h("p", { className: "small muted" }, "Or open: ", h("a", { href: info.otpauth_uri }, "otpauth link")) : null,
      h(K.Form, { fields: [{ name: "code", label: "6-digit code", required: true }], submitLabel: "Turn on MFA", onSubmit: function (v) { return K.api("/auth/mfa/enable", "POST", { code: v.code }).then(function (r) { K.setToken(r.token); p.done(); }); } })));
  }

  function Login(p) {
    var s = useState({ username: "officer", password: "", code: "" }), v = s[0], set = s[1], e = useState(""), err = e[0], setErr = e[1], m = useState(false), needCode = m[0], setNeed = m[1];
    var on = function (n) { return function (x) { var o = {}; o[n] = x.target.value; set(Object.assign({}, v, o)); }; };
    function go() { setErr(""); K.api("/auth/login", "POST", v).then(function (r) { K.setToken(r.token); p.done(r); }).catch(function (x) { if (x.data && x.data.mfa_required) setNeed(true); setErr(x.message); }); }
    return h("div", { className: "login" }, h("div", { className: "card login-card" }, h("h1", null, "KNARIS"),
      h("p", { className: "muted" }, "Kenya National Resource Intelligence System", h("br"), h("b", null, "Prototype - synthetic data only")),
      h("label", null, "Username", h("input", { value: v.username, onChange: on("username"), autoComplete: "username" })),
      h("label", null, "Password", h("input", { type: "password", value: v.password, onChange: on("password"), autoComplete: "current-password", onKeyDown: function (x) { if (x.key === "Enter") go(); } })),
      needCode ? h("label", null, "Authenticator code", h("input", { value: v.code, onChange: on("code"), inputMode: "numeric", autoComplete: "one-time-code" })) : null,
      h("button", { onClick: go }, "Sign in"), h("p", { className: "err" }, err),
      h("p", { className: "small muted" }, "Demo users: admin, officer, revenue, auditor, security, inspector, lab, county, company, company2, exporter, geologist, enviro, investigator, executive, asm, transport. ", h("a", { href: "#/public" }, "Public transparency portal →"))));
  }

  function Shell() {
    var r = useState(route()), page = r[0], setPage = r[1];
    useEffect(function () { var f = function () { setPage(route()); }; window.addEventListener("hashchange", f); return function () { window.removeEventListener("hashchange", f); }; }, []);
    var me = K.session.me, nav = buildNav(), flat = [];
    nav.forEach(function (g) { g[1].forEach(function (n) { flat.push(n); }); });
    var cur = flat.filter(function (n) { return n.key === page; })[0] || flat[0];
    cache[cur.key] = cache[cur.key] || cur.make();
    return h("div", { id: "app" },
      h("aside", null, h("div", { className: "brand" }, "KNARIS", h("small", null, "Resource Intelligence")),
        h("nav", null, nav.map(function (g) {
          var open = g[1].some(function (n) { return n.key === cur.key; }) || g[0] === "Situation";
          return h("details", { key: g[0] + (open ? "-o" : ""), open: open }, h("summary", null, g[0]), g[1].map(function (n) { return h("a", { key: n.key, href: "#/" + n.key, className: n.key === cur.key ? "on" : "" }, n.label); }));
        }))),
      h("main", null, h("header", null, h("span", null, me.username + " · " + me.role.replace(/_/g, " ") + (me.mfa ? " · MFA ✔" : "")), h("span", null, h("button", { className: "ghost", onClick: function () { var o = prompt("Current password"), n = o && prompt("New password (at least 10 characters)"); if (n) K.api("/auth/change-password", "POST", { old: o, new: n }).then(function (x) { K.setToken(x.token); alert("Password changed."); }).catch(function (e) { alert(e.message); }); } }, "Change password"), " ", h("button", { className: "ghost", onClick: function () { K.onLogout(); } }, "Sign out"))),
        h("section", { key: cur.key }, h(cache[cur.key]))));
  }

  function App() {
    var s = useState("boot"), view = s[0], setView = s[1], hs = useState(route()), hash = hs[0], setHash = hs[1];
    useEffect(function () { var f = function () { setHash(route()); }; window.addEventListener("hashchange", f); return function () { window.removeEventListener("hashchange", f); }; }, []);
    function enter() {
      Promise.all([K.api("/me"), K.api("/schema")]).then(function (x) { K.session.me = x[0]; K.schema = x[1]; setView(x[0].mfa_required && !x[0].mfa ? "enroll" : "app"); })
        .catch(function (e) { if (e.data && e.data.mfa_required) { K.api("/me").then(function (m) { K.session.me = m; K.schema = {}; setView("enroll"); }); } else setView("login"); });
    }
    K.onLogout = function () { K.setToken(null); K.session.me = null; cache = {}; setView("login"); };
    useEffect(function () { if (K.session.token) enter(); else setView("login"); }, []);
    if (hash.indexOf("public") === 0) return h(K.PublicPortal, { tab: hash.split("/")[1] });
    if (hash.indexOf("verify/") === 0) return h(K.PublicPortal, { tab: "verify", code: decodeURIComponent(hash.slice(7)) });
    if (view === "boot") return h("p", { className: "boot" }, "Loading…");
    if (view === "login") return h(Login, { done: enter });
    if (view === "enroll") return h(Enroll, { done: enter });
    return h(Shell);
  }

  ReactDOM.createRoot(document.getElementById("root")).render(h(App));
})();
