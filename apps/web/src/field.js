// Offline field inspection app. Records are signed (HMAC with a per-device key issued by the server) and stored ENCRYPTED
// (AES-GCM, key derived from the inspector's PIN, never stored) in IndexedDB until they can be synced.
(function () {
  var K = window.K, h = K.h, useState = K.useState, useEffect = K.useEffect;
  var enc = new TextEncoder(), dec = new TextDecoder();
  var hex = function (b) { return Array.prototype.map.call(new Uint8Array(b), function (x) { return ("0" + x.toString(16)).slice(-2); }).join(""); };
  var b64 = function (b) { return btoa(String.fromCharCode.apply(null, new Uint8Array(b))); };
  var unb64 = function (s) { return Uint8Array.from(atob(s), function (c) { return c.charCodeAt(0); }); };

  // ---- tiny promise wrapper over IndexedDB ----
  var dbp;
  function db() {
    return dbp || (dbp = new Promise(function (res, rej) {
      var r = indexedDB.open("knaris-field", 1);
      r.onupgradeneeded = function () { r.result.createObjectStore("kv"); r.result.createObjectStore("queue"); };
      r.onsuccess = function () { res(r.result); }; r.onerror = function () { rej(r.error); };
    }));
  }
  function tx(store, mode, fn) { return db().then(function (d) { return new Promise(function (res, rej) { var q = fn(d.transaction(store, mode).objectStore(store)); q.onsuccess = function () { res(q.result); }; q.onerror = function () { rej(q.error); }; }); }); }
  var kvGet = function (k) { return tx("kv", "readonly", function (s) { return s.get(k); }); };
  var kvPut = function (k, v) { return tx("kv", "readwrite", function (s) { return s.put(v, k); }); };
  var qPut = function (k, v) { return tx("queue", "readwrite", function (s) { return s.put(v, k); }); };
  var qDel = function (k) { return tx("queue", "readwrite", function (s) { return s.delete(k); }); };
  var qAll = function () { return tx("queue", "readonly", function (s) { return s.getAll(); }); };
  var qKeys = function () { return tx("queue", "readonly", function (s) { return s.getAllKeys(); }); };

  // ---- crypto ----
  async function deriveKey(pin, salt) {
    var base = await crypto.subtle.importKey("raw", enc.encode(pin), "PBKDF2", false, ["deriveKey"]);
    return crypto.subtle.deriveKey({ name: "PBKDF2", salt: salt, iterations: 200000, hash: "SHA-256" }, base, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  }
  async function seal(key, obj) { var iv = crypto.getRandomValues(new Uint8Array(12)); var ct = await crypto.subtle.encrypt({ name: "AES-GCM", iv: iv }, key, enc.encode(JSON.stringify(obj))); return { iv: b64(iv), ct: b64(ct) }; }
  async function open(key, box) { return JSON.parse(dec.decode(await crypto.subtle.decrypt({ name: "AES-GCM", iv: unb64(box.iv) }, key, unb64(box.ct)))); }
  async function hmacHex(secret, text) { var k = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]); return hex(await crypto.subtle.sign("HMAC", k, enc.encode(text))); }
  // must equal Python json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False); all signed values are strings
  var canonical = function (p) { var o = {}; Object.keys(p).sort().forEach(function (k) { o[k] = p[k]; }); return JSON.stringify(o); };

  // ---- photo: downscale + JPEG-compress on the device, fingerprint the compressed bytes
  async function compressPhoto(file) {
    var bmp = await createImageBitmap(file), out = null;
    for (var step = 0, dims = [1024, 800, 640], qual = [0.6, 0.5, 0.4]; step < 3; step++) {
      var sc = Math.min(1, dims[step] / Math.max(bmp.width, bmp.height)), cv = document.createElement("canvas"); cv.width = Math.round(bmp.width * sc); cv.height = Math.round(bmp.height * sc);
      cv.getContext("2d").drawImage(bmp, 0, 0, cv.width, cv.height);
      var blob = await new Promise(function (r) { cv.toBlob(r, "image/jpeg", qual[step]); });
      out = await blob.arrayBuffer(); if (out.byteLength <= 180000) break;
    }
    return { b64: b64(out), hash: hex(await crypto.subtle.digest("SHA-256", out)), bytes: out.byteLength };
  }

  var TYPES = { inspection: "Site inspection", production_report: "Production report", incident: "Incident report", asm_production: "Artisanal daily production" };
  var blank = { site_ref: "", findings: "", lat: "", lon: "", photo_hash: "", photo_b64: "", checklist: {}, mineral: "", quantity: "", unit: "kg", period: "", category: "", description: "", severity: "medium", miner_ref: "", date: "" };

  K.pages.field = function Field() {
    var s1 = useState(null), key = s1[0], setKey = s1[1], s2 = useState(null), dev = s2[0], setDev = s2[1], s3 = useState(navigator.onLine), online = s3[0], setOnline = s3[1];
    var s4 = useState([]), queue = s4[0], setQueue = s4[1], s5 = useState(""), msg = s5[0], setMsg = s5[1], s6 = useState(""), pin = s6[0], setPin = s6[1];
    var s7 = useState(blank), form = s7[0], setForm = s7[1], s8 = useState(null), hasDevice = s8[0], setHasDevice = s8[1], s9 = useState([]), sites = s9[0], setSites = s9[1];
    var t1 = useState("record"), tab = t1[0], setTab = t1[1], t2 = useState("inspection"), type = t2[0], setType = t2[1], t3 = useState([]), assigns = t3[0], setAssigns = t3[1];
    var t4 = useState([]), checklists = t4[0], setChecklists = t4[1], t5 = useState(""), lookup = t5[0], setLookup = t5[1], t6 = useState(null), found = t6[0], setFound = t6[1], t7 = useState(false), scanning = t7[0], setScanning = t7[1];
    var role = K.session.me.role, types = role === "asm_officer" ? ["asm_production", "incident", "inspection"] : role === "company_admin" ? ["production_report", "incident"] : role === "inspector" ? ["inspection", "incident"] : ["inspection", "incident", "production_report"];

    useEffect(function () {
      var on = function () { setOnline(true); }, off = function () { setOnline(false); };
      window.addEventListener("online", on); window.addEventListener("offline", off);
      kvGet("device").then(function (d) { setHasDevice(!!d); });
      ["sites", "assigns", "checklists"].forEach(function (k) { kvGet(k).then(function (v) { if (v) ({ sites: setSites, assigns: setAssigns, checklists: setChecklists })[k](v); }); });
      if (navigator.onLine && K.session.token) {
        K.api("/sites").then(function (r) { var l = r.map(function (x) { return x.ref + " " + x.name; }); setSites(l); kvPut("sites", l); }).catch(function () {});
        K.api("/field/assignments").then(function (r) { setAssigns(r); kvPut("assigns", r); }).catch(function () {});
        K.api("/field/checklists").then(function (r) { setChecklists(r); kvPut("checklists", r); }).catch(function () {});
      }
      return function () { window.removeEventListener("online", on); window.removeEventListener("offline", off); };
    }, []);

    async function refresh(k) {
      var keys = await qKeys(), vals = await qAll(), out = [];
      for (var i = 0; i < vals.length; i++) { try { out.push(Object.assign({ key: keys[i] }, await open(k, vals[i]))); } catch (e) { /* wrong key */ } }
      setQueue(out);
    }
    async function setup() {
      if (pin.length < 4) return setMsg("Choose a PIN of at least 4 characters.");
      if (!navigator.onLine) return setMsg("Register the device while online (once).");
      try {
        var d = await K.api("/devices/register", "POST", {});
        var salt = crypto.getRandomValues(new Uint8Array(16)), k = await deriveKey(pin, salt);
        await kvPut("salt", b64(salt)); await kvPut("device", await seal(k, d));
        setKey(k); setDev(d); setHasDevice(true); setMsg("Device registered. Your PIN protects all offline data; it cannot be recovered."); refresh(k);
      } catch (e) { setMsg(e.message); }
    }
    async function unlock() {
      try { var k = await deriveKey(pin, unb64(await kvGet("salt"))); var d = await open(k, await kvGet("device")); setKey(k); setDev(d); setMsg(""); refresh(k); } catch (e) { setMsg("Wrong PIN."); }
    }
    function gps() { navigator.geolocation.getCurrentPosition(function (p) { setForm(Object.assign({}, form, { lat: p.coords.latitude.toFixed(6), lon: p.coords.longitude.toFixed(6) })); }, function () { setMsg("Could not read GPS."); }, { enableHighAccuracy: true, timeout: 15000 }); }
    async function photo(e) {
      var f = e.target.files[0]; if (!f) return;
      try { var p = await compressPhoto(f); setForm(Object.assign({}, form, { photo_hash: p.hash, photo_b64: p.bytes <= 180000 ? p.b64 : "" })); setMsg("Photo compressed to " + Math.round(p.bytes / 1024) + " KB"); } catch (x) { setMsg("Could not process the photo: " + x.message); }
    }
    var str = function (o) { var r = {}; Object.keys(o).forEach(function (k) { if (o[k] !== "" && o[k] !== undefined && typeof o[k] !== "object") r[k] = String(o[k]); }); return r; };
    async function save(e) {
      e.preventDefault();
      var f = form, base = { type: type, client_id: crypto.randomUUID(), captured_at: new Date().toISOString() }, payload;
      var site = f.site_ref.split(" ")[0];
      if (type === "inspection") payload = Object.assign(base, str({ site_ref: site, findings: f.findings, lat: f.lat, lon: f.lon, photo_hash: f.photo_hash, photo_b64: f.photo_b64, checklist: Object.keys(f.checklist).map(function (k) { return k + ":" + f.checklist[k]; }).join("; ") }));
      else if (type === "production_report") payload = Object.assign(base, str({ site_ref: site, mineral: f.mineral, quantity: f.quantity, unit: f.unit, period: f.period }));
      else if (type === "incident") payload = Object.assign(base, str({ site_ref: site, category: f.category, description: f.description, severity: f.severity, lat: f.lat, lon: f.lon }));
      else payload = Object.assign(base, str({ miner_ref: f.miner_ref, site_ref: f.site_ref, mineral: f.mineral, quantity: f.quantity, unit: f.unit, date: f.date }));
      var rec = { payload: payload, signature: await hmacHex(dev.device_key, canonical(payload)) };
      await qPut(payload.client_id, await seal(key, rec));
      setForm(blank); setMsg("Saved on this device (encrypted)."); refresh(key); if (navigator.onLine) sync();
    }
    async function sync() {
      if (!navigator.onLine) return setMsg("Offline - records stay on the device until you are connected.");
      var keys = await qKeys(), vals = await qAll(), items = [];
      for (var i = 0; i < keys.length; i++) items.push({ k: keys[i], rec: await open(key, vals[i]) });
      if (!items.length) return setMsg("Nothing to sync.");
      try {
        var r = await K.api("/field/sync", "POST", { device_id: dev.device_id, records: items.map(function (x) { return { payload: x.rec.payload, signature: x.rec.signature }; }) });
        for (var j = 0; j < r.results.length; j++) if (r.results[j].result === "CREATED" || r.results[j].result === "DUPLICATE_OK") await qDel(r.results[j].client_id);
        setMsg(r.results.map(function (x) { return x.result + (x.reason ? " (" + x.reason + ")" : ""); }).join(", ")); refresh(key);
      } catch (e) { setMsg("Sync failed: " + e.message); }
    }
    function doLookup(text) {
      var t = (text || lookup).trim(), m = t.match(/KNB-\d{6}-[0-9A-F]{4}/i), code = m ? m[0].toUpperCase() : t;
      setFound(null);
      K.api((/^KNB-/i.test(code) ? "/field/batch/" : "/field/licence/") + encodeURIComponent(code)).then(setFound).catch(function (x) { setFound({ error: x.message }); });
    }
    async function scan() {
      if (!("BarcodeDetector" in window)) return setMsg("Camera QR scanning is not supported by this browser - type or paste the code instead.");
      try {
        var stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } }), v = document.createElement("video"); v.srcObject = stream; await v.play(); setScanning(true);
        var det = new BarcodeDetector({ formats: ["qr_code"] }), t0 = Date.now();
        while (Date.now() - t0 < 30000) { var codes = await det.detect(v); if (codes.length) { stream.getTracks().forEach(function (t) { t.stop(); }); setScanning(false); setLookup(codes[0].rawValue); doLookup(codes[0].rawValue); return; } await new Promise(function (r) { setTimeout(r, 300); }); }
        stream.getTracks().forEach(function (t) { t.stop(); }); setScanning(false); setMsg("No QR code found - try again.");
      } catch (x) { setScanning(false); setMsg("Camera unavailable: " + x.message); }
    }
    var set = function (n) { return function (e) { var o = {}; o[n] = e.target.value; setForm(Object.assign({}, form, o)); }; };
    var L = function (label, input) { return h("label", null, label, input); };
    var siteInput = L("Site *", h("input", { list: "sitelist", required: type !== "incident", value: form.site_ref, onChange: set("site_ref"), placeholder: "KN-MINE-000001" }));

    var head = h("div", { className: "card" }, online ? h("span", { className: "chip s-ok" }, "✔ Online") : h("span", { className: "chip s-warn" }, "⏳ Offline - saving locally"), " ", h("span", { className: "muted small" }, queue.length + " waiting to sync"));
    if (!key) return h(K.Page, { title: "Field app (offline)" }, head,
      h("p", { className: "muted small" }, hasDevice ? "Enter your PIN to unlock this device." : "First use: choose a PIN, then register this device (needs internet once)."),
      h("div", { className: "grid" }, h("label", null, "PIN", h("input", { type: "password", value: pin, onChange: function (e) { setPin(e.target.value); } })), h("button", { onClick: hasDevice ? unlock : setup }, hasDevice ? "Unlock" : "Register device")), msg ? h("p", { className: "err" }, msg) : null);

    var tabs = h("div", { className: "tabs", role: "tablist" }, [["record", "New record"], ["assign", "My assignments (" + assigns.length + ")"], ["verify", "Verify"], ["queue", "Sync (" + queue.length + ")"]].map(function (t) { return h("button", { key: t[0], role: "tab", "aria-selected": tab === t[0], className: tab === t[0] ? "on" : "ghost", onClick: function () { setTab(t[0]); } }, t[1]); }));
    var body;
    if (tab === "record") {
      var cl = checklists[0] ? checklists[0].items.split("\n") : [];
      body = h("form", { onSubmit: save, className: "grid" },
        h("label", null, "Record type", h("select", { value: type, onChange: function (e) { setType(e.target.value); } }, types.map(function (t) { return h("option", { key: t, value: t }, TYPES[t]); }))),
        type === "asm_production" ? L("Miner reference *", h("input", { required: true, value: form.miner_ref, onChange: set("miner_ref"), placeholder: "KN-MNR-000001" })) : null,
        siteInput, h("datalist", { id: "sitelist" }, sites.map(function (x) { return h("option", { key: x, value: x }); })),
        type === "inspection" ? L("Findings *", h("input", { required: true, value: form.findings, onChange: set("findings") })) : null,
        type === "inspection" ? h("fieldset", { className: "full" }, h("legend", null, "Checklist" + (checklists[0] ? " - " + checklists[0].name : " (download while online)")), cl.map(function (it) { return h("label", { key: it }, it, h("select", { value: form.checklist[it] || "", onChange: function (e) { var c = Object.assign({}, form.checklist); c[it] = e.target.value; setForm(Object.assign({}, form, { checklist: c })); } }, ["", "yes", "no", "n/a"].map(function (o) { return h("option", { key: o, value: o }, o || "—"); }))); })) : null,
        (type === "production_report" || type === "asm_production") ? h("div", { className: "full grid" }, L("Mineral *", h("input", { required: true, value: form.mineral, onChange: set("mineral") })), L("Quantity *", h("input", { required: true, type: "number", step: "any", value: form.quantity, onChange: set("quantity") })),
          L("Unit", h("select", { value: form.unit, onChange: set("unit") }, ["kg", "t", "g", "ct"].map(function (u) { return h("option", { key: u, value: u }, u); }))), type === "production_report" ? L("Period (e.g. 2026-12)", h("input", { value: form.period, onChange: set("period") })) : L("Date *", h("input", { required: true, type: "date", value: form.date, onChange: set("date") }))) : null,
        type === "incident" ? h("div", { className: "full grid" }, L("Category *", h("input", { required: true, value: form.category, onChange: set("category") })), L("Description *", h("input", { required: true, value: form.description, onChange: set("description") })),
          L("Severity", h("select", { value: form.severity, onChange: set("severity") }, ["low", "medium", "high"].map(function (u) { return h("option", { key: u, value: u }, u); })))) : null,
        (type === "inspection" || type === "incident") ? h("div", { className: "full grid" }, L("Latitude", h("input", { value: form.lat, onChange: set("lat") })), L("Longitude", h("input", { value: form.lon, onChange: set("lon") })), h("button", { type: "button", className: "ghost", onClick: gps }, "Use GPS")) : null,
        type === "inspection" ? L("Photo evidence", h("input", { type: "file", accept: "image/*", capture: "environment", onChange: photo })) : null,
        type === "inspection" && form.photo_hash ? h("p", { className: "small muted full" }, "photo fingerprint " + form.photo_hash.slice(0, 12) + "…" + (form.photo_b64 ? " (will be uploaded)" : " (too large to upload; fingerprint only)")) : null,
        h("button", null, "Save " + TYPES[type].toLowerCase()));
    } else if (tab === "assign") {
      body = h("div", null, h(K.Table, { rows: assigns, cols: ["scheduled_for", "site_ref", "site_name", "purpose"], empty: "No assignments cached. Open this tab while online to download them." }),
        assigns.length ? h("p", { className: "muted small" }, "Tap a site below to start a record for it.") : null, assigns.map(function (a) { return h("button", { key: a.ref, className: "ghost small", onClick: function () { setForm(Object.assign({}, form, { site_ref: a.site_ref + " " + a.site_name })); setType("inspection"); setTab("record"); } }, a.site_ref); }));
    } else if (tab === "verify") {
      body = h("div", null, h("form", { className: "grid", onSubmit: function (e) { e.preventDefault(); doLookup(); } }, h("label", { className: "full" }, "Licence reference or batch QR code", h("input", { value: lookup, onChange: function (e) { setLookup(e.target.value); }, placeholder: "KN-LIC-000001 or KNB-000001-ABCD" })), h("button", null, "Check"), h("button", { type: "button", className: "ghost", disabled: scanning, onClick: scan }, scanning ? "Scanning…" : "Scan QR with camera")),
        h("p", { className: "muted small" }, "Verification needs a connection. Camera scanning works in browsers that support the BarcodeDetector API; otherwise type the code."),
        found ? (found.error ? h("p", { className: "err" }, found.error) : h("div", { className: "card" }, found.valid_today !== undefined ? K.chip(found.valid_today ? "VERIFIED" : "EXCEPTION") : K.chip(found.valid ? "VERIFIED" : "EXCEPTION"), h(K.Result, { data: found }))) : null);
    } else {
      body = h("div", null, h("p", null, h("button", { onClick: sync }, "Sync now")), h(K.Table, { rows: queue, cols: ["type", "site", "summary", "captured_at"], render: { type: function (r) { return TYPES[r.payload.type || "inspection"]; }, site: function (r) { return r.payload.site_ref; }, summary: function (r) { return r.payload.findings || r.payload.description || (r.payload.quantity ? r.payload.quantity + " " + r.payload.unit + " " + (r.payload.mineral || "") : ""); }, captured_at: function (r) { return r.payload.captured_at; } }, empty: "No unsynced records." }));
    }
    return h(K.Page, { title: "Field app (offline)", note: "Each record is signed with this device's key and encrypted on the device. Syncing is safe to repeat: duplicates are recognised." }, head, tabs, body, msg ? h("p", { className: "muted" }, msg) : null);
  };
})();
