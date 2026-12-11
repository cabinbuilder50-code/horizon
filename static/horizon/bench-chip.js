/* HD-99 + HD-100: Benchmark command chip, dual mode. When the Benchmark bot is the active bot
   (input-bar pill #hz-botname-in[data-bot=benchmark]) show, next to the bot pill / model selector:
   1) "benchmark all" (click fills the chat box) + copy button;
   2) a small slug field + a button that fills the chat box with "benchmark <slug>" (slug trimmed and lowercased; empty = nothing).
   The slug field suggests the bots from GET /horizon/agents (same origin), excluding benchmark and Grok (xai) bots (HD-102 locals only). Hidden for every other bot. */
(function () {
  var CMD = "benchmark all", ID = "hz-bench-chip", DL = "hz-bench-slugs";
  function input() { return document.querySelector('textarea[x-model="inputMessage"]') || document.querySelector(".input-container textarea"); }
  function fill(text) {
    var t = input(); if (!t || !text) return false;
    t.value = text; t.dispatchEvent(new Event("input", { bubbles: true })); t.focus();
    try { t.setSelectionRange(text.length, text.length); } catch (e) {}
    return true;
  }
  function slugOf(v) { return String(v || "").trim().toLowerCase().replace(/\s+/g, "-"); }
  function copy(btn) {
    var done = function () { btn.textContent = "copied"; setTimeout(function () { btn.textContent = "copy"; }, 1200); };
    if (navigator.clipboard && window.isSecureContext) { navigator.clipboard.writeText(CMD).then(done, function () { legacy(); done(); }); }
    else { legacy(); done(); }
    function legacy() { var a = document.createElement("textarea"); a.value = CMD; a.setAttribute("readonly", ""); a.style.position = "fixed"; a.style.opacity = "0";
      document.body.appendChild(a); a.select(); try { document.execCommand("copy"); } catch (e) {} a.remove(); }
  }
  function loadSlugs(dl) {
    fetch("/horizon/agents", { cache: "no-store" }).then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
      if (!d || !Array.isArray(d.agents)) return;
      dl.textContent = "";
      d.agents.forEach(function (a) { if (a && a.slug && a.slug !== "benchmark" && a.backend !== "xai") { var o = document.createElement("option"); o.value = a.slug; dl.appendChild(o); } });
    }).catch(function () {});
  }
  function chip() {
    var c = document.createElement("span"); c.id = ID; c.className = "hz-bench-chip";
    var code = document.createElement("code"); code.className = "hz-bench-cmd"; code.textContent = CMD; code.title = "Full sweep: every discovered bot. Click to put it in the chat box";
    code.addEventListener("click", function (e) { e.preventDefault(); e.stopPropagation(); fill(CMD); });
    var b = document.createElement("button"); b.type = "button"; b.className = "hz-bench-copy"; b.textContent = "copy"; b.title = "Copy to clipboard";
    b.addEventListener("click", function (e) { e.preventDefault(); e.stopPropagation(); copy(b); });
    var one = document.createElement("span"); one.className = "hz-bench-one";
    var inp = document.createElement("input"); inp.type = "text"; inp.className = "hz-bench-slug"; inp.placeholder = "bot slug";
    inp.setAttribute("list", DL); inp.setAttribute("aria-label", "Bot slug for benchmark <slug>"); inp.spellcheck = false; inp.autocomplete = "off";
    var dl = document.createElement("datalist"); dl.id = DL;
    var go = document.createElement("button"); go.type = "button"; go.className = "hz-bench-go"; go.textContent = "benchmark"; go.title = "Put \"benchmark <slug>\" in the chat box";
    var run = function (e) { e.preventDefault(); e.stopPropagation(); var s = slugOf(inp.value); if (!s) { inp.focus(); return; } fill("benchmark " + s); };
    go.addEventListener("click", run);
    inp.addEventListener("keydown", function (e) { if (e.key === "Enter") run(e); else e.stopPropagation(); });
    inp.addEventListener("click", function (e) { e.stopPropagation(); });
    one.appendChild(inp); one.appendChild(dl); one.appendChild(go);
    c.appendChild(code); c.appendChild(b); c.appendChild(one);
    loadSlugs(dl);
    return c;
  }
  function update() {
    var pill = document.getElementById("hz-botname-in"), c = document.getElementById(ID);
    var on = !!(pill && pill.getAttribute("data-bot") === "benchmark");
    if (!on) { if (c) c.remove(); return; }
    if (!c) { c = chip(); }
    if (pill.nextSibling !== c) pill.parentNode.insertBefore(c, pill.nextSibling);
  }
  window.__hzBenchChip = { update: update, command: CMD, slugOf: slugOf };
  function start() {
    update();
    new MutationObserver(function () { update(); }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-bot"] });
    setInterval(update, 1500);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
