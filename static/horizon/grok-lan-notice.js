// Horizon: LAN-exit notice when an xai/ model is selected. Markup is .hz-grok-lan in chat.html (Alpine x-show).
// Plus a one-time notice (localStorage) that Grok chat and /image, /video requests go to xAI's cloud.
(function () {
  var SEEN = "hz_grok_media_notice_v1";
  function selectedId() {
    try {
      var root = document.querySelector("[x-data]");
      if (root && root._x_dataStack && root._x_dataStack[0] && root._x_dataStack[0].currentModel) {
        return String(root._x_dataStack[0].currentModel);
      }
    } catch (e) {}
    return "";
  }
  function seen() {
    try { return localStorage.getItem(SEEN) === "1"; } catch (e) { return true; }
  }
  function oneTime() {
    if (seen() || document.getElementById("hz-grok-media-notice")) return;
    var box = document.createElement("div");
    box.id = "hz-grok-media-notice";
    box.setAttribute("role", "dialog");
    box.style.cssText = "position:fixed;right:16px;bottom:96px;z-index:9999;max-width:360px;background:#222222;color:#c2c2b0;border:2px solid #78824b;border-radius:2px;padding:10px 12px;font-family:'JetBrains Mono',ui-monospace,monospace;font-size:12px;line-height:1.5;";
    box.innerHTML =
      "<div style=\"color:#78824b;font-weight:600;margin-bottom:4px;\">Grok runs in xAI's cloud</div>" +
      "<div>Chats with a Grok model, and <b>/image &lt;prompt&gt;</b> or <b>/video &lt;prompt&gt;</b>, are sent from Horizon's server to api.x.ai and billed to your xAI key. " +
      "Results are saved in ~/horizon/media and shown here from 127.0.0.1. Video defaults: 3 s, 480p, lite model.</div>";
    var ok = document.createElement("button");
    ok.type = "button";
    ok.textContent = "GOT IT";
    ok.style.cssText = "margin-top:8px;background:#222222;color:#c2c2b0;border:2px solid #c2c2b0;border-radius:2px;padding:2px 10px;font:inherit;cursor:pointer;";
    ok.addEventListener("click", function () {
      try { localStorage.setItem(SEEN, "1"); } catch (e) {}
      box.remove();
    });
    box.appendChild(ok);
    document.body.appendChild(box);
  }
  function paint() {
    var on = selectedId().indexOf("xai/") === 0;
    var el = document.querySelector(".hz-grok-lan");
    if (el) {
      el.hidden = !on;
      el.setAttribute("aria-hidden", on ? "false" : "true");
    }
    if (on) oneTime();
  }
  document.addEventListener("click", function () { setTimeout(paint, 0); });
  document.addEventListener("DOMContentLoaded", paint);
  setTimeout(paint, 250);
  setTimeout(paint, 1500);
})();
