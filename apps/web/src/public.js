// Public transparency portal (no login): statistics, licence search, map, investment, complaints, anonymous tips, QR / certificate verification.
(function () {
  var K = window.K, h = K.h, useState = K.useState, useEffect = K.useEffect, useRef = K.useRef;

  function Verify(p) {
    var a = useState(p.code || ""), code = a[0], setCode = a[1], b = useState(null), r = b[0], setR = b[1], e = useState(""), err = e[0], setErr = e[1];
    function go(c) { setErr(""); setR(null); var t = (c || code).trim().toUpperCase(); K.api((t.indexOf("KNC-") === 0 ? "/public/certificates/" : "/public/verify/") + encodeURIComponent(t)).then(setR).catch(function (x) { setErr(x.message); }); }
    useEffect(function () { if (p.code) go(p.code); }, []);
    return h("div", null, h("h3", null, "Verify a mineral batch or certificate of origin"), h("p", { className: "muted small" }, "Scan the QR code on a batch or certificate, or type the code (starts KNB- for a batch, KNC- for a certificate)."),
      h("form", { onSubmit: function (x) { x.preventDefault(); go(); }, className: "grid" }, h("label", null, "Code", h("input", { value: code, onChange: function (x) { setCode(x.target.value); }, placeholder: "KNB-000001-ABCD" })), h("button", null, "Verify")),
      err ? h("p", { className: "err" }, err) : null,
      r ? h("div", { className: "card" }, h("p", { className: "big" }, r.valid ? h("span", { className: "chip s-ok" }, "✔ Valid and registered") : h("span", { className: "chip s-crit" }, "⚠ Not valid" + (r.reason ? ": " + r.reason : ""))), r.valid ? h(K.Result, { data: r }) : null) : null);
  }
  K.Verify = Verify;

  function PublicMap() {
    var d = K.useLoad(function () { return K.api("/public/map"); }), el = useRef(null);
    useEffect(function () {
      if (!d.data || !window.L || !el.current) return;
      var L = window.L, map = L.map(el.current).setView([0.2, 37.9], 6), all = [];
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "© OpenStreetMap contributors", maxZoom: 18 }).addTo(map);
      d.data.licences.forEach(function (l) { if (l.boundary) { var g = L.geoJSON(l.boundary, { style: { color: "#087E83", weight: 2, fillOpacity: 0.15 } }).bindPopup(l.ref + " · " + l.mineral + " · " + l.county).addTo(map); all.push(g.getBounds()); } });
      d.data.sites.forEach(function (s) { L.circleMarker([s.lat, s.lon], { radius: 6, color: "#102A43", fillOpacity: 0.9 }).bindPopup(s.name + " (" + s.county + ")").addTo(map); all.push(L.latLngBounds([[s.lat, s.lon]])); });
      if (all.length) { var b = all[0]; all.forEach(function (x) { b = b.extend(x); }); map.fitBounds(b.pad(0.4)); }
      return function () { map.remove(); };
    }, [d.data]);
    return h("div", null, h("h3", null, "Licensed areas and mine sites"), h("p", { className: "muted small" }, d.data ? d.data.note : ""), h(K.Status, d), !window.L ? h("p", { className: "err" }, "Map library not loaded.") : null, h("div", { ref: el, className: "map" }));
  }

  function Licences() {
    var a = useState(""), county = a[0], setCounty = a[1], b = useState(""), mineral = b[0], setMineral = b[1];
    var d = K.useLoad(function () { return K.api("/public/licences" + K.qs({ county: county, mineral: mineral })); }, [county, mineral]);
    return h("div", null, h("h3", null, "Licence register"), h("div", { className: "grid" }, h("label", null, "County", h("input", { value: county, onChange: function (e) { setCounty(e.target.value); } })), h("label", null, "Mineral", h("input", { value: mineral, onChange: function (e) { setMineral(e.target.value); } }))), h(K.Status, d), d.data ? h(K.Result, { data: d.data }) : null);
  }

  function Report() {
    var s = useState(null), tip = s[0], setTip = s[1], c = useState(null), cmp = c[0], setCmp = c[1], t = useState(""), track = t[0], setTrack = t[1], r = useState(null), tstat = r[0], setTstat = r[1], e = useState(""), terr = e[0], setTerr = e[1];
    return h("div", null,
      h("h3", null, "Report an environmental or community complaint"), h("p", { className: "muted small" }, "No account needed. Give as much detail as you can; you will get a reference to follow up."),
      h(K.Form, { fields: [{ name: "county", label: "County", required: true }, { name: "category", label: "Type (dust, water, noise, blasting…)", required: true }, { name: "description", label: "What is happening?", type: "long", required: true }, { name: "contact", label: "Contact (optional)" }], submitLabel: "Send complaint", onSubmit: function (v) { return K.api("/public/complaints", "POST", v).then(setCmp); } }),
      cmp ? h("div", { className: "card" }, "Thank you. Your reference is ", h("code", { className: "key" }, cmp.tracking_ref)) : null,
      h("h3", null, "Report suspected illegal mining or wrongdoing - anonymously"), h("p", { className: "muted small" }, "We do not record your name, address or device. You will receive a tracking code: keep it, it is the only way to check progress."),
      h(K.Form, { fields: [{ name: "category", label: "Type", options: ["illegal mining", "unlicensed trading", "smuggling", "corruption", "safety", "environment", "other"], required: true }, { name: "county", label: "County" }, { name: "body", label: "What did you see? (20+ characters)", type: "long", required: true }], submitLabel: "Submit anonymously", onSubmit: function (v) { return K.api("/public/whistleblower", "POST", v).then(setTip); } }),
      tip ? h("div", { className: "card" }, h("p", null, "Your tracking code (write it down): "), h("code", { className: "key" }, tip.tracking_code), h("p", { className: "small muted" }, tip.message)) : null,
      h("h4", null, "Check progress of an anonymous report"), h("form", { className: "grid", onSubmit: function (x) { x.preventDefault(); setTerr(""); K.api("/public/whistleblower/" + encodeURIComponent(track.trim())).then(setTstat).catch(function (y) { setTerr(y.message); setTstat(null); }); } }, h("label", null, "Tracking code", h("input", { value: track, onChange: function (x) { setTrack(x.target.value); }, placeholder: "WB-XXXX-XXXX-XXXX-XXXX" })), h("button", null, "Check")),
      terr ? h("p", { className: "err" }, terr) : null, tstat ? h("p", null, "Status: ", K.chip(tstat.status), " (received " + tstat.received + ")") : null);
  }

  var TABS = [["overview", "Overview"], ["licences", "Licences"], ["companies", "Companies"], ["map", "Map"], ["projects", "Projects"], ["investment", "Investment"], ["trade", "Trade & revenue"], ["community", "Community & disclosures"], ["report", "Report a concern"], ["verify", "Verify a code"]];
  K.PublicPortal = function PublicPortal(p) {
    var tab = p.tab || "overview";
    var get = function (path) { return function () { var d = K.useLoad(function () { return K.api(path); }); return h("div", null, h(K.Status, d), d.data ? h(K.Result, { data: d.data }) : null); }; };
    var Section = { overview: get("/public/stats"), companies: get("/public/companies"), projects: get("/public/projects"), investment: get("/public/investment") }[tab];
    var body;
    if (tab === "licences") body = h(Licences); else if (tab === "map") body = h(PublicMap); else if (tab === "report") body = h(Report); else if (tab === "verify") body = h(Verify, { code: p.code });
    else if (tab === "trade") body = h("div", null, h("h3", null, "Exports"), h(get("/public/exports")), h("h3", null, "Royalty"), h(get("/public/royalty")), h("h3", null, "Compliance and enforcement (aggregate)"), h(get("/public/compliance")));
    else if (tab === "community") body = h("div", null, h("h3", null, "Community spending"), h(get("/public/community")), h("h3", null, "Contract and concession disclosures"), h(get("/public/disclosures")));
    else body = h(Section);
    return h("div", { className: "public" }, h("h1", null, "KNARIS - public transparency portal"), h("p", { className: "muted" }, "Aggregated, non-sensitive information only. Figures covering fewer than 3 operators are withheld so no single company can be identified. Prototype with synthetic data."),
      h("nav", { className: "tabs", "aria-label": "Portal sections" }, TABS.map(function (t) { return h("a", { key: t[0], href: "#/public" + (t[0] === "overview" ? "" : "/" + t[0]), className: tab === t[0] ? "on" : "" }, t[1]); })), body, h("p", null, h("a", { href: "#/" }, "← Staff sign-in")));
  };
})();
