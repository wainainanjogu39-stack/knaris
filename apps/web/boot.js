// Loads React + Leaflet from ./vendor (saved by the deploy tools, so it works offline/self-hosted) and falls back to the CDN.
(function () {
  var LIBS = [
    { local: "vendor/react.production.min.js", cdn: "https://cdnjs.cloudflare.com/ajax/libs/react/18.3.1/umd/react.production.min.js", ok: function () { return window.React; } },
    { local: "vendor/react-dom.production.min.js", cdn: "https://cdnjs.cloudflare.com/ajax/libs/react-dom/18.3.1/umd/react-dom.production.min.js", ok: function () { return window.ReactDOM; } },
    { local: "vendor/leaflet.js", cdn: "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.js", ok: function () { return window.L; }, optional: true }
  ];
  var APP = ["src/core.js", "src/pages.js", "src/ops.js", "src/tools.js", "src/pages2.js", "src/public.js", "src/field.js", "src/trust.js", "src/legal.js", "src/connect.js", "src/hardware.js", "src/app.js"];
  function load(src) {
    return new Promise(function (res, rej) { var s = document.createElement("script"); s.src = src; s.onload = res; s.onerror = rej; document.head.appendChild(s); });
  }
  async function lib(l) {
    try { await load(l.local); } catch (e) { /* fall through to CDN */ }
    if (!l.ok()) { try { await load(l.cdn); } catch (e) { /* handled below */ } }
    if (!l.ok() && !l.optional) throw new Error("Could not load " + l.local + " (offline and not cached yet?)");
  }
  var css = document.createElement("link"); css.rel = "stylesheet"; css.href = "vendor/leaflet.css";
  css.onerror = function () { css.onerror = null; css.href = "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.css"; };
  document.head.appendChild(css);
  (async function () {
    try {
      for (var i = 0; i < LIBS.length; i++) await lib(LIBS[i]);
      for (var j = 0; j < APP.length; j++) await load(APP[j]);
    } catch (e) {
      document.getElementById("root").innerHTML = '<p class="boot err">' + e.message + "</p>";
    }
  })();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(function () {});
})();
