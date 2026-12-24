// KNARIS web - core helpers (React without a build step: components use React.createElement as `h`).
(function () {
  var h = React.createElement, useState = React.useState, useEffect = React.useEffect, useCallback = React.useCallback, useRef = React.useRef;
  var K = (window.K = { h: h, useState: useState, useEffect: useEffect, useRef: useRef, useCallback: useCallback });
  K.API = (window.KNARIS_API || "").replace(/\/$/, "") + "/api/v1";
  K.session = { token: sessionStorage.getItem("knaris_tok"), me: null };
  K.onLogout = function () {};

  K.api = async function (path, method, body) {
    var r = await fetch(K.API + path, {
      method: method || "GET",
      headers: Object.assign({ "Content-Type": "application/json" }, K.session.token ? { Authorization: "Bearer " + K.session.token } : {}),
      body: body ? JSON.stringify(body) : undefined
    });
    var j = await r.json().catch(function () { return {}; });
    if (r.status === 401 && K.session.token && path !== "/auth/login") K.onLogout();
    if (!r.ok) { var e = new Error(j.error || "Request failed (" + r.status + ")"); e.data = j; e.status = r.status; throw e; }
    return j;
  };
  K.setToken = function (t) { K.session.token = t; if (t) sessionStorage.setItem("knaris_tok", t); else sessionStorage.removeItem("knaris_tok"); };

  K.useLoad = function (fn, deps) {
    var st = useState({ loading: true }), s = st[0], set = st[1];
    var load = useCallback(function () {
      set(function (x) { return Object.assign({}, x, { loading: true, err: null }); });
      fn().then(function (d) { set({ data: d, loading: false }); }).catch(function (e) { set({ err: e.message, loading: false }); });
    }, deps || []);
    useEffect(function () { load(); }, [load]);
    return Object.assign({}, s, { reload: load });
  };

  var CHIP = { VERIFIED: "ok", ACTIVE: "ok", ASSESSED: "ok", CONFIRMED: "ok", PAID: "ok", CLEARED: "ok", APPROVED: "ok", CREATED: "ok", ACKNOWLEDGED: "ok", REVIEWED: "ok", low: "ok",
    SUBMITTED: "warn", DRAFT: "warn", PENDING: "warn", PARTIAL: "warn", UNPAID: "warn", OPEN: "warn", medium: "warn", HELD: "warn", NEEDS_INFORMATION: "warn",
    EXCEPTION: "crit", REJECTED: "crit", UNMATCHED: "crit", OVERPAID: "crit", high: "crit", critical: "crit", CONFLICT: "crit", ILLUSTRATIVE_UNAPPROVED: "warn", FALSE_POSITIVE: "grey", CONFIRMED_SIGNAL: "crit" };
  var ICON = { ok: "✔", warn: "⏳", crit: "⚠", grey: "•" };
  K.chip = function (s) { var c = CHIP[s] || "grey"; return h("span", { className: "chip s-" + c }, ICON[c] + " " + String(s).replace(/_/g, " ")); };
  var CHIPCOLS = ["status", "legal_status", "clearance_status", "recon_status", "severity", "disposition", "result"];
  K.cell = function (c, v) { if (v === null || v === undefined || v === "") return ""; return CHIPCOLS.indexOf(c) >= 0 ? K.chip(v) : (typeof v === "number" ? (Math.round(v * 100) / 100).toLocaleString() : String(v)); };
  K.Table = function (p) {
    if (!p.rows || !p.rows.length) return h("p", { className: "muted" }, p.empty || "No records yet.");
    return h("div", { className: "tw" }, h("table", null,
      h("thead", null, h("tr", null, p.cols.map(function (c) { return h("th", { key: c }, c.replace(/_/g, " ")); }))),
      h("tbody", null, p.rows.map(function (r, i) {
        return h("tr", { key: r.id || r.ref || i }, p.cols.map(function (c) { return h("td", { key: c }, p.render && p.render[c] ? p.render[c](r) : K.cell(c, r[c])); }));
      }))));
  };
  K.cols = function (rows, hide) {
    if (!rows || !rows.length) return [];
    var skip = ["id", "created_by", "trace", "evidence", "history", "pw_hash", "prev_hash", "hash"].concat(hide || []);
    return Object.keys(rows[0]).filter(function (k) { return skip.indexOf(k) < 0 && !/_id$/.test(k) && !/_ids$/.test(k); });
  };
  K.Card = function (p) { return h("div", { className: "card" }, h("div", { className: "n" + (p.copper ? " cu" : "") }, p.value), h("div", { className: "muted" }, p.label)); };
  K.Cards = function (p) { return h("div", { className: "cards" }, p.items.map(function (i, k) { return h(K.Card, Object.assign({ key: k }, i)); })); };
  K.Status = function (p) { return p.loading ? h("p", { className: "muted" }, "Loading…") : p.err ? h("p", { className: "err" }, p.err) : null; };

  // Generic form: fields = [{name,label,type,required,options,placeholder}]
  K.Form = function (p) {
    var defaults = function () { var o = {}; (p.fields || []).forEach(function (f) { if (f.def !== undefined) o[f.name] = String(f.def); }); return o; };
    var st = useState(defaults), vals = st[0], setVals = st[1], er = useState(""), err = er[0], setErr = er[1], bs = useState(false), busy = bs[0], setBusy = bs[1];
    function submit(e) {
      e.preventDefault(); setErr(""); setBusy(true);
      Promise.resolve(p.onSubmit(vals)).then(function () { setVals(defaults()); }).catch(function (x) { setErr(x.message); }).then(function () { setBusy(false); });
    }
    return h("form", { onSubmit: submit, className: "grid" },
      p.fields.map(function (f) {
        var common = { name: f.name, required: !!f.required, value: vals[f.name] || "", onChange: function (e) { var v = e.target.value, o = {}; o[f.name] = v; setVals(Object.assign({}, vals, o)); } };
        var input = f.options
          ? h("select", common, [h("option", { key: "", value: "" }, "—")].concat(f.options.map(function (o) { return h("option", { key: o, value: o }, o); })))
          : f.type === "long" ? h("textarea", Object.assign({ rows: 3, placeholder: f.placeholder }, common))
          : h("input", Object.assign({ type: f.type || "text", step: f.type === "number" ? "any" : undefined, placeholder: f.placeholder }, common));
        return h("label", { key: f.name }, f.label || f.name.replace(/_/g, " "), f.required ? " *" : "", input);
      }),
      h("button", { disabled: busy }, p.submitLabel || "Save"), err ? h("p", { className: "err full" }, err) : null);
  };
  K.can = function (roles) { return !roles || (K.session.me && roles.indexOf(K.session.me.role) >= 0); };
  K.Page = function (p) { return h("div", null, h("h2", null, p.title), p.note ? h("p", { className: "muted small" }, p.note) : null, p.children); };

  // ---- extra helpers (KNARIS 2.0)
  K.pages = K.pages || {};
  K.apiText = async function (path) {
    var r = await fetch(K.API + path, { headers: K.session.token ? { Authorization: "Bearer " + K.session.token } : {} });
    if (!r.ok) throw new Error("Request failed (" + r.status + ")");
    return r.text();
  };
  K.qs = function (o) { var a = []; Object.keys(o).forEach(function (k) { if (o[k] !== "" && o[k] !== undefined && o[k] !== null) a.push(encodeURIComponent(k) + "=" + encodeURIComponent(o[k])); }); return a.length ? "?" + a.join("&") : ""; };

  // Generic renderer for API results: arrays of objects -> table, reports ({sections}) -> text, objects -> key/value + nested blocks.
  K.Result = function R(p) {
    var d = p.data, depth = p.depth || 0;
    if (d === null || d === undefined) return null;
    if (Array.isArray(d)) {
      if (!d.length) return h("p", { className: "muted" }, "None.");
      if (typeof d[0] === "object" && d[0] !== null && !Array.isArray(d[0])) {
        var cols = Object.keys(d[0]).filter(function (c) { return ["id", "created_by", "content_b64", "pw_hash"].indexOf(c) < 0; });
        var render = {};
        cols.forEach(function (c) { render[c] = function (r) { var v = r[c]; return v !== null && typeof v === "object" ? h("details", null, h("summary", null, Array.isArray(v) ? v.length + " items" : "details"), h("pre", { className: "small" }, JSON.stringify(v, null, 1).slice(0, 1500))) : K.cell(c, v); }; });
        return h(K.Table, { rows: d.slice(0, 150).map(function (r, i) { return Object.assign({ id: i }, r); }), cols: cols, render: render });
      }
      return h("p", null, d.join(", "));
    }
    if (typeof d === "object") {
      if (Array.isArray(d.sections)) return h("div", { className: "report" }, d.title ? h("h3", null, d.title) : null, d.notice ? h("p", { className: "muted small" }, d.notice) : null,
        d.sections.map(function (s, i) { return h("div", { key: i }, h("h4", null, s.heading), h("p", null, s.text), s.citations && s.citations.length ? h("p", { className: "small muted" }, "Sources: " + s.citations.join(", ")) : null); }));
      var scalars = [], blocks = [];
      Object.keys(d).forEach(function (k) { var v = d[k]; (v !== null && typeof v === "object" ? blocks : scalars).push(k); });
      return h("div", null,
        scalars.length ? h("table", { className: "kv" }, h("tbody", null, scalars.map(function (k) { return h("tr", { key: k }, h("th", null, k.replace(/_/g, " ")), h("td", null, K.cell(k, d[k]))); }))) : null,
        blocks.map(function (k) { return depth > 3 ? null : h("div", { key: k }, h("h4", null, k.replace(/_/g, " ")), h(R, { data: d[k], depth: depth + 1 })); }));
    }
    return h("p", null, String(d));
  };

  // Tool card: a form for one endpoint plus its result. item = {title, note, method, path, params:[{name,label,type,options,def,required,json}], build, auto, roles}
  function ToolItem(p) {
    var it = p.item, init = {};
    (it.params || []).forEach(function (x) { if (x.def !== undefined) init[x.name] = x.def; });
    var sv = useState(init), vals = sv[0], setVals = sv[1], sr = useState(null), res = sr[0], setRes = sr[1], se = useState(""), err = se[0], setErr = se[1], sl = useState(false), busy = sl[0], setBusy = sl[1];
    function run(e) {
      if (e) e.preventDefault();
      setErr(""); setBusy(true);
      var path = it.path, rest = {}, p2;
      try {
        (it.params || []).forEach(function (x) { var v = vals[x.name]; if (path.indexOf("{" + x.name + "}") >= 0) path = path.replace("{" + x.name + "}", encodeURIComponent(v || "")); else if (v !== undefined && v !== "") rest[x.name] = x.type === "number" ? Number(v) : x.json ? JSON.parse(v) : v; });
        var method = it.method || "GET";
        p2 = method === "GET" ? K.api(path + K.qs(rest)) : K.api(path, method, it.build ? it.build(rest) : rest);
      } catch (x) { setErr("Check your input: " + x.message); setBusy(false); return; }
      p2.then(function (r) { setRes(r); }).catch(function (x) { setErr(x.message); }).then(function () { setBusy(false); });
    }
    useEffect(function () { if (it.auto) run(); }, []);
    return h("div", { className: "card tool" }, h("h3", null, it.title), it.note ? h("p", { className: "muted small" }, it.note) : null,
      h("form", { onSubmit: run, className: "grid" },
        (it.params || []).map(function (x) {
          var c = { name: x.name, required: !!x.required, value: vals[x.name] === undefined ? "" : vals[x.name], onChange: function (e) { var o = {}; o[x.name] = e.target.value; setVals(Object.assign({}, vals, o)); } };
          var input = x.options ? h("select", c, [h("option", { key: "", value: "" }, "—")].concat(x.options.map(function (o) { return h("option", { key: o, value: o }, o); })))
            : x.json || x.type === "long" ? h("textarea", Object.assign({ rows: 3 }, c)) : h("input", Object.assign({ type: x.type === "number" ? "number" : "text", step: x.type === "number" ? "any" : undefined }, c));
          return h("label", { key: x.name }, x.label || x.name.replace(/_/g, " "), x.required ? " *" : "", input);
        }),
        h("button", { disabled: busy }, busy ? "Working…" : it.button || ((it.method || "GET") === "POST" ? "Run" : "Show"))),
      err ? h("p", { className: "err" }, err) : null, res !== null ? h("div", { className: "result" }, h(K.Result, { data: res })) : null);
  }
  K.Tool = function (p) { return h("div", null, p.items.filter(function (i) { return K.can(i.roles); }).map(function (it, i) { return h(ToolItem, { key: i, item: it }); })); };
  K.toolPage = function (title, note, items) { return function ToolPage() { return h(K.Page, { title: title, note: note }, h(K.Tool, { items: items })); }; };
})();
