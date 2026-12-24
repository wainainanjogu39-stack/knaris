// Weighbridge / GPS device management and satellite imagery pages.
(function () {
  var K = window.K, h = K.h, useState = K.useState;
  var WRITE = ["platform_admin", "mining_officer", "transport_officer"];

  function Section(p) { return h("div", { className: "card" }, h("h3", null, p.title), p.note ? h("p", { className: "muted small" }, p.note) : null, p.children); }

  K.pages.hardware = function Hardware() {
    var dev = K.useLoad(function () { return K.api("/hw/devices"); }), al = K.useLoad(function () { return K.api("/hw/alerts"); }),
      rd = K.useLoad(function () { return K.api("/hw/readings?limit=25"); }), hl = K.useLoad(function () { return K.api("/hw/health"); }),
      st = useState(null), shown = st[0], setShown = st[1], can = WRITE.indexOf(K.session.me.role) >= 0;
    var reload = function () { dev.reload(); al.reload(); rd.reload(); hl.reload(); };
    return h(K.Page, { title: "Weighbridge & GPS devices", note: "Devices sign every message with their own key; replayed, forged or out-of-range data is rejected. For real trackers use Traccar (free, self-hostable) as the bridge and forward positions to /hw/ingest/positions. For weighbridges run tools/edge_agent.py next to the indicator." },
      shown ? h("div", { className: "card" }, h("p", null, h("b", null, "Device key (shown once): "), h("code", { className: "key" }, shown.device_key)), h("p", { className: "small muted" }, shown.note), h("button", { className: "ghost", onClick: function () { setShown(null); } }, "I have stored it")) : null,
      h(K.Status, hl), hl.data ? h(K.Cards, { items: [{ value: hl.data.devices !== undefined ? hl.data.devices : (hl.data.total || 0), label: "devices" }, { value: hl.data.stale !== undefined ? hl.data.stale : (hl.data.stale_devices || []).length || 0, label: "stale (silent)" }, { value: (al.data || []).filter(function (a) { return a.status === "OPEN"; }).length, label: "open alerts" }] }) : null,
      can ? h(Section, { title: "Register a device", note: "Weighbridges need their calibration certificate; GPS trackers are linked to a registered vehicle." },
        h(K.Form, { submitLabel: "Register", fields: [{ name: "kind", label: "Kind", required: true, options: ["weighbridge", "gps_tracker", "equipment_tracker"] }, { name: "serial", label: "Serial / device id", required: true }, { name: "label", label: "Label" },
          { name: "calibration_ref", label: "Calibration ref (weighbridge)" }, { name: "calibration_valid_to", label: "Calibration valid to (weighbridge)", placeholder: "YYYY-MM-DD" }, { name: "vehicle_ref", label: "Vehicle ref (GPS)" }, { name: "equipment_ref", label: "Equipment ref (equipment tracker)" }, { name: "site_ref", label: "Site ref (optional)" }],
          onSubmit: function (v) { return K.api("/hw/devices", "POST", v).then(function (r) { setShown(r); reload(); }); } })) : null,
      h(Section, { title: "Devices" }, h(K.Status, dev), h(K.Table, { rows: dev.data || [], cols: ["serial", "kind", "label", "link_ref", "status", "last_seen", "calibration_valid_to"], render: { serial: function (r) {
        return h("span", null, r.serial, " ", can && !r.revoked ? h("span", null, h("button", { className: "ghost", onClick: function () { K.api("/hw/devices/" + r.serial + "/rotate-key", "POST", {}).then(function (x) { setShown(x); }).catch(function (e) { alert(e.message); }); } }, "Rotate key"), " ",
          h("button", { className: "ghost", onClick: function () { var why = prompt("Reason for revoking"); if (why) K.api("/hw/devices/" + r.serial + "/revoke", "POST", { reason: why }).then(reload).catch(function (e) { alert(e.message); }); } }, "Revoke")) : null); } } })),
      h(Section, { title: "Alerts", note: "Corridor departures, long stops, silent trackers, zero drift, tare mismatches." }, h(K.Status, al), h(K.Table, { rows: al.data || [], cols: ["ref", "kind", "severity", "message", "status", "created_at"], render: { ref: function (r) {
        return h("span", null, r.ref, " ", can && r.status === "OPEN" ? h("button", { className: "ghost", onClick: function () { K.api("/hw/alerts/" + r.ref + "/ack", "POST", {}).then(reload); } }, "Acknowledge") : null); } } })),
      h(Section, { title: "Latest weighbridge readings" }, h(K.Status, rd), h(K.Table, { rows: rd.data || [], cols: ["ts", "plate", "gross", "tare", "net", "unit", "status", "flags"] })));
  };

  K.pages.imagery = function Imagery() {
    var lic = useState("KN-LIC-000001"), l = lic[0], setL = lic[1], sc = useState(null), res = sc[0], setRes = sc[1], er = useState(""), err = er[0], setErr = er[1];
    var stat = K.useLoad(function () { return K.api("/imagery/status"); }), mon = K.useLoad(function () { return K.api("/imagery/monitor"); }), det = K.useLoad(function () { return K.api("/imagery/detections"); });
    var can = ["platform_admin", "mining_officer", "geologist", "environment_officer"].indexOf(K.session.me.role) >= 0;
    function search(body) { setErr(""); return K.api("/imagery/search", "POST", Object.assign({ licence_ref: l }, body)).then(setRes).catch(function (e) { setErr(e.message); }); }
    var scenes = res ? res.scenes : [];
    return h(K.Page, { title: "Satellite imagery", note: "Sentinel-2 scene discovery through a STAC API (free, no key). Scenes show what the satellite saw and when; detections are recorded by an analyst and feed the existing outside-boundary checks. Nothing is auto-detected from thumbnails." },
      h(K.Status, stat), stat.data ? h(Section, { title: "Provider" }, h("pre", { className: "small" }, JSON.stringify(stat.data, null, 1))) : null,
      can ? h(Section, { title: "Find scenes for a licence" }, h("label", null, "Licence reference ", h("input", { value: l, onChange: function (e) { setL(e.target.value); } })), " ",
        h("button", { onClick: function () { search({ max_cloud: 30 }); } }, "Search last 30 days"), " ", h("button", { className: "ghost", onClick: function () { K.api("/imagery/monitor/run", "POST", {}).then(function () { mon.reload(); }).catch(function (e) { setErr(e.message); }); } }, "Check all licences for new scenes"), err ? h("p", { className: "err" }, err) : null) : null,
      res ? h(Section, { title: "Scenes (" + res.source + ")" }, res.note ? h("p", { className: "muted small" }, res.note) : null, h("div", { className: "cards" }, scenes.map(function (s) {
        return h("div", { className: "card", key: s.scene_id }, s.thumbnail ? h("img", { src: s.thumbnail, alt: "scene preview", style: { width: "100%", maxHeight: 140, objectFit: "cover" } }) : null,
          h("div", { className: "small" }, (s.datetime || "").slice(0, 10), " · cloud ", s.cloud_cover !== null && s.cloud_cover !== undefined ? Math.round(s.cloud_cover) + "%" : "n/a"), h("div", { className: "muted small" }, s.scene_id)); }))) : null,
      can ? h(Section, { title: "Record a detection", note: "Analyst-confirmed excavation, clearing or stockpile. Point as longitude, latitude." },
        h(K.Form, { submitLabel: "Record", fields: [{ name: "scene_id", label: "Scene id", required: true }, { name: "licence_ref", label: "Licence ref", def: "KN-LIC-000001", required: true }, { name: "kind", label: "Kind", options: ["excavation", "clearing", "stockpile", "tailings", "other"], required: true },
          { name: "confidence", label: "Confidence 0-1", type: "number", def: 0.7 }, { name: "lon", label: "Longitude", type: "number", required: true }, { name: "lat", label: "Latitude", type: "number", required: true }, { name: "note", label: "Note" }],
          onSubmit: function (v) { return K.api("/imagery/detections", "POST", { scene_id: v.scene_id, licence_ref: v.licence_ref, kind: v.kind, confidence: Number(v.confidence), note: v.note, geojson: { type: "Point", coordinates: [Number(v.lon), Number(v.lat)] } }).then(det.reload); } })) : null,
      h(Section, { title: "Detections" }, h(K.Status, det), h(K.Table, { rows: det.data || [], cols: ["ref", "kind", "confidence", "method", "analyst", "inside_licence", "created_at"] })),
      h(Section, { title: "Monitoring status" }, h(K.Status, mon), h(K.Table, { rows: Array.isArray(mon.data) ? mon.data : (mon.data && mon.data.licences) || [], cols: ["licence", "last_check", "last_scene_datetime", "last_status", "new_scenes"] })));
  };
})();
