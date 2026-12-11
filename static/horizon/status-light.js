// Horizon status light: a status dot on the model-picker pill plus a stats
// section inside the same popover (status, ping latency, last model, last
// error, manual refresh). The picker itself is untouched.
// Truthful Studio check: GET /v1/models (proxied to the Studio by Horizon),
// timed here. Horizon still answers 200 with only xai/ models when the Studio
// is down, so the Studio counts as up only if a non-xai/ model is listed.
// /health and /v1/models/status are local stubs and are never used.
// Also shows Leia (horizon__leia): GET /horizon/leia/status on the same poll and refresh (loaded, last action, response time in microseconds).
// Polls every 20 s, paused while the tab is hidden or any chat is generating.
(function () {
  var POLL_MS = 20000, SLOW_MS = 1500, TIMEOUT_MS = 10000, STORE = "hz-status-last";
  var st = { state: "unknown", ms: null, at: 0, studioModels: 0, err: null, model: null, busy: false, leia: null, leiaErr: null };
  try { var saved = JSON.parse(localStorage.getItem(STORE) || "{}"); st.err = saved.err || null; st.model = saved.model || null; } catch (e) {}
  function save() { try { localStorage.setItem(STORE, JSON.stringify({ err: st.err, model: st.model })); } catch (e) {} }

  function chatData() {
    var all = document.querySelectorAll("[x-data]");
    for (var j = 0; j < all.length; j++) {
      var stack = all[j]._x_dataStack;
      if (!stack) continue;
      for (var k = 0; k < stack.length; k++)
        if (stack[k] && typeof stack[k].selectModel === "function" && typeof stack[k].anyChatStreaming === "function") return stack[k];
    }
    return null;
  }
  function generating() { var d = chatData(); try { return !!(d && d.anyChatStreaming()); } catch (e) { return false; } }
  function apiKey() { var d = chatData(); try { if (d && d.getApiKey) return d.getApiKey(); } catch (e) {} return localStorage.getItem("omlx_chat_api_key") || "horizon-local"; }

  // Record last model used and last error from the page's own requests.
  // Passive: wraps fetch, adds no requests of its own.
  var origFetch = window.fetch;
  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : (input && input.url) || "";
    var track = /\/v1\/chat\/completions|\/horizon\/grok\/(image|video)/.test(url);
    if (track && init && typeof init.body === "string") {
      try { var m = JSON.parse(init.body).model; if (m) { st.model = m; save(); } } catch (e) {}
    }
    var p = origFetch.apply(this, arguments);
    if (track) {
      p.then(function (r) { if (!r.ok) noteErr("HTTP " + r.status + " from " + url.split("?")[0]); },
             function (e) { if (!e || e.name !== "AbortError") noteErr(((e && e.message) || "request failed") + " (" + url.split("?")[0] + ")"); });
    }
    return p;
  };
  function noteErr(msg) { st.err = { msg: String(msg).slice(0, 140), at: Date.now() }; save(); render(); }

  function leiaPing() {
    return origFetch("/horizon/leia/status", { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (j) { st.leia = j; st.leiaErr = null; })
      .catch(function (e) { st.leiaErr = (e && e.message) || "unreachable"; });
  }

  function ping(force) {
    if (st.busy) return;
    if (!force && (document.hidden || generating())) return;
    st.busy = true; render();
    leiaPing().then(render);
    var ctl = new AbortController(), t0 = performance.now();
    var timer = setTimeout(function () { ctl.abort(); }, TIMEOUT_MS);
    origFetch("/v1/models", { headers: { Authorization: "Bearer " + apiKey() }, cache: "no-store", signal: ctl.signal })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status + " from /v1/models"); return r.json().then(function (j) { return j; }); })
      .then(function (j) {
        st.ms = Math.round(performance.now() - t0);
        var n = (j.data || []).filter(function (m) { return !/^xai\//.test(m.id) && m.owned_by !== "xai"; }).length;
        st.studioModels = n;
        if (n === 0) { st.state = "down"; st.err = { msg: "Studio oMLX (<STUDIO_LAN_IP>:8000) lists no models", at: Date.now() }; save(); }
        else st.state = st.ms > SLOW_MS ? "slow" : "up";
      })
      .catch(function (e) {
        st.ms = null; st.state = "down";
        st.err = { msg: (e && e.name === "AbortError" ? "timed out after " + (TIMEOUT_MS / 1000) + " s" : (e && e.message) || "unreachable") + " (/v1/models)", at: Date.now() }; save();
      })
      .then(function () { clearTimeout(timer); st.at = Date.now(); st.busy = false; render(); });
  }

  function ago(t) {
    if (!t) return "never";
    var s = Math.max(0, Math.round((Date.now() - t) / 1000));
    if (s < 60) return s + " s ago"; if (s < 3600) return Math.round(s / 60) + " min ago";
    return new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  function esc(x) { return String(x).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function micros(n) { return n == null ? "–" : (n >= 1000 ? (n / 1000).toFixed(2) + " ms (" + n + " µs)" : n + " µs"); }
  function leiaRows() {
    var L = st.leia;
    if (!L) return '<dt>Leia</dt><dd class="' + (st.leiaErr ? "hz-sp-err" : "") + '">' + (st.leiaErr ? esc(st.leiaErr) : "checking") + '</dd>';
    var la = L.last_action;
    return '<dt>Leia</dt><dd>' + (L.loaded ? "loaded" : '<span class="hz-sp-err">not loaded</span>') + ' <span class="hz-sp-dim">self-check ' + micros(L.self_check_us) + '</span></dd>' +
      '<dt>Leia last</dt><dd>' + (la ? esc(la.text) + ": " + esc(la.name || "–") + (la.ok ? "" : ' <span class="hz-sp-err">failed</span>') + ' <span class="hz-sp-dim">' + ago(L.at * 1000) + '</span>' : '<span class="hz-sp-dim">no action since the server started</span>') + '</dd>' +
      '<dt>Leia time</dt><dd class="hz-num">' + (la ? micros(L.micros) : "–") + '</dd>';
  }
  var LABEL = { up: "Connected", slow: "Slow", down: "Down", unknown: "Checking" };
  var ICON = '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"></path><path d="M21 3v5h-5"></path><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"></path><path d="M8 16H3v5"></path></svg>';
  var ACT = '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2"></path></svg>';

  function render() {
    var dot = document.getElementById("hz-status-dot");
    if (dot) {
      dot.setAttribute("data-state", st.state);
      dot.title = "Studio oMLX: " + LABEL[st.state].toLowerCase() + (st.ms != null ? " (" + st.ms + " ms)" : "");
    }
    var panel = document.getElementById("hz-status-panel");
    if (!panel) return;
    var paused = generating();
    panel.innerHTML =
      '<div class="hz-sp-head"><span class="hz-sp-title">' + ACT + ' Studio oMLX</span>' +
      '<button type="button" class="hz-sp-refresh" id="hz-status-refresh" title="' + (paused ? "Paused while a reply is generating" : "Check now") + '"' + (paused || st.busy ? " disabled" : "") + '>' + ICON + (st.busy ? " Checking" : " Refresh") + '</button></div>' +
      '<dl class="hz-sp-grid">' +
      '<dt>Status</dt><dd><span class="hz-status-dot" data-state="' + st.state + '"></span> ' + LABEL[st.state] + '</dd>' +
      '<dt>Latency</dt><dd class="hz-num">' + (st.ms != null ? st.ms + " ms" : "–") + (st.at ? ' <span class="hz-sp-dim">' + ago(st.at) + "</span>" : "") + '</dd>' +
      '<dt>Last model</dt><dd class="hz-num">' + (st.model ? esc(st.model) : "–") + '</dd>' +
      '<dt>Last error</dt><dd class="' + (st.err ? "hz-sp-err" : "") + '">' + (st.err ? esc(st.err.msg) + ' <span class="hz-sp-dim">' + ago(st.err.at) + "</span>" : "none") + '</dd>' +
      leiaRows() +
      '</dl>';
  }

  function ready(fn) { if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn); else fn(); }
  ready(function () {
    document.addEventListener("click", function (e) {
      var b = e.target.closest && e.target.closest("#hz-status-refresh");
      if (b && !b.disabled) { e.preventDefault(); ping(true); }
    }, true);
    // Re-render when the picker popover opens (cheap, local) and tidy "ago" text.
    document.addEventListener("click", function (e) { if (e.target.closest && e.target.closest(".composer-pill")) setTimeout(function () { render(); if (Date.now() - st.at > 10000) ping(false); }, 0); }, true);
    document.addEventListener("visibilitychange", function () { if (!document.hidden && Date.now() - st.at > POLL_MS) ping(false); });
    render();
    setTimeout(function () { ping(false); }, 1200);
    setInterval(function () { ping(false); }, POLL_MS);
  });
})();
