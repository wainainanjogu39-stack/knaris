// Assurance & readiness page: live control checks and the register of go-live requirements.
(function () {
  var K = window.K, h = K.h;
  K.pages.assurance = function Assurance() {
    var c = K.useLoad(function () { return K.api("/assurance/controls"); }), r = K.useLoad(function () { return K.api("/assurance/requirements"); });
    function dl() { K.apiText("/assurance/pack").then(function (t) { var a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([t], { type: "application/json" })); a.download = "knaris-assurance-pack.json"; document.body.appendChild(a); a.click(); a.remove(); }).catch(function (e) { alert(e.message); }); }
    return h(K.Page, { title: "Assurance & readiness", note: "What is configured now and what each go-live requirement still needs. This page does not certify the system: penetration testing, legal opinions, agency agreements, real data and field acceptance come from outside parties." },
      h(K.Status, c), c.data ? h(K.Cards, { items: [{ value: c.data.total - c.data.attention + "/" + c.data.total, label: "controls OK" }, { value: c.data.attention, label: "need attention", copper: true }] }) : null,
      c.data ? h(K.Table, { rows: c.data.controls, cols: ["area", "control", "status", "detail", "how_to_fix"], render: { status: function (x) { return K.chip(x.status === "OK" ? "APPROVED" : "OPEN"); } } }) : null,
      h("h3", null, "Go-live requirements"), h(K.Status, r),
      (r.data || []).map(function (q) {
        return h("div", { className: "card", key: q.n }, h("h4", null, q.n + ". " + q.requirement, " ", h("span", { className: "chip s-warn" }, q.software_status)),
          h("p", { className: "small" }, h("b", null, "Provided by the software"), h("ul", null, q.provided_by_software.map(function (x, i) { return h("li", { key: i }, x); }))),
          h("p", { className: "small" }, h("b", null, "Needs outside parties"), h("ul", null, q.needs_outside_parties.map(function (x, i) { return h("li", { key: i }, x); }))),
          h("p", { className: "muted small" }, "Evidence: " + q.evidence)); }),
      h("button", { onClick: dl }, "Download readiness pack (JSON)"));
  };
})();
