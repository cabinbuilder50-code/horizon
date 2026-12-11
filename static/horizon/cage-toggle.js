// Horizon Cage on/off toggle. Fetches /horizon/cage and POSTs on click.
// Icon button: Volume2 when on, VolumeX when off. Do not replace innerHTML.
(function () {
  function ready(fn) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn);
    else fn();
  }
  ready(function () {
    var btn = document.getElementById("hz-cage-toggle");
    if (!btn) return;
    function paint(on) {
      btn.classList.toggle("is-on", !!on);
      btn.classList.toggle("is-off", !on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      btn.title = "Speak replies through Cage on the Desktop speakers (now " + (on ? "on" : "off") + "; click to turn " + (on ? "off" : "on") + ")";
      btn.setAttribute("aria-label", (on ? "Cage speech on" : "Cage speech off") + ". Speak replies through Cage on the Desktop speakers");
      var onIcon = btn.querySelector(".hz-cage-icon-on");
      var offIcon = btn.querySelector(".hz-cage-icon-off");
      if (onIcon) onIcon.hidden = !on;
      if (offIcon) offIcon.hidden = on;
      // visible label next to the icon (appended, innerHTML untouched)
      var lab = btn.querySelector(".hz-cage-state");
      if (!lab) {
        lab = document.createElement("span");
        lab.className = "hz-cage-state";
        lab.style.cssText = "font-size:11px;font-weight:600;margin-left:4px;white-space:nowrap";
        btn.appendChild(lab);
        btn.style.width = "auto";
        btn.style.display = "inline-flex";
        btn.style.alignItems = "center";
        btn.style.paddingLeft = "8px";
        btn.style.paddingRight = "8px";
      }
      lab.textContent = "Cage " + (on ? "on" : "off");
    }
    function load() {
      fetch("/horizon/cage", { credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (d) { paint(!!d.enabled); })
        .catch(function () {});
    }
    btn.addEventListener("click", function () {
      var next = !btn.classList.contains("is-on");
      fetch("/horizon/cage", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: next })
      })
        .then(function (r) { return r.json(); })
        .then(function (d) { paint(!!d.enabled); })
        .catch(function () {});
    });
    load();
  });
})();
