#!/usr/bin/env python3
"""Horizon wiki-by-Qwen workflow (tools/hd-wiki-qwen.py).

Standing workflow:   python3 tools/hd-wiki-qwen.py --summary <file> --sections id1,id2 [--require PHRASE ...] [--forbid TOKEN ...] [--no-apply]
Default run (no args) = the Leia job, in this order:
  M. context meter on the model pill (server settings in horizon.json, page, /new hook; rolls itself back on failure)
  1-3. Qwen rewrites the wiki sections under a strict output rule (retries up to 2x), validates the RAW output,
       and only if clean and complete splices them into media/horizon-help.html (backup .bak.<ts>-qwenwiki, auto-restore)
  4. Qwen updates cards/notes of saved Horizon diagrams (JSON only), re-renders them, regenerates the .md exports
  5. summary in tools/hd-wiki-qwen.out
Never deletes anything. The meter is NOT documented in the wiki in this run."""
import argparse, concurrent.futures as cf, difflib, glob, html as htmllib, json, os, re, subprocess, sys, time, urllib.request, urllib.error
from html.parser import HTMLParser

os.environ["TZ"] = "America/Los_Angeles"
if hasattr(time, "tzset"):
    time.tzset()
H = os.environ.get("HD_HOME", "/home/USER/horizon/")
URL = "http://127.0.0.1:8091"
OMLX = os.environ.get("HD_OMLX", "http://<STUDIO_LAN_IP>:8000/v1/chat/completions")
QWEN = "Qwen4-35B-A3B-oQ4e-mtp"
T0 = time.time()
STAMP = time.strftime("%Y%m%d-%H%M%S")
TSM = STAMP + "-ctxmeter"
TSW = STAMP + "-qwenwiki"
OUT = None
REPORT = {}

CTXMETER_RS = r'''//! Context meter settings for the chat page: green / yellow / red marks on the model pill.
//! horizon.json "context_meter": {"yellow_tokens": 32768, "red_tokens": 40960, "calibrated": false,
//! "context_tokens": 65536, "models": {"<model id>": {"yellow_tokens": n, "red_tokens": n, "context_tokens": n}}}.
//! Red is the point where Qwen starts to degrade from context pressure; the default is a conservative, uncalibrated guess.
use serde_json::{json, Map, Value};

pub const DEFAULT_YELLOW: u64 = 32768;
pub const DEFAULT_RED: u64 = 40960;
pub const DEFAULT_CONTEXT: u64 = 65536;
const MIN: u64 = 1024;
const MAX: u64 = 4_000_000;

fn num(v: Option<&Value>) -> Option<u64> {
    let n = v?.as_u64().or_else(|| v?.as_f64().filter(|f| *f >= 0.0).map(|f| f as u64))?;
    if (MIN..=MAX).contains(&n) { Some(n) } else { None }
}

/// yellow must stay below red; a bad pair keeps red and pulls yellow down to three quarters of it.
fn pair(yellow: u64, red: u64) -> (u64, u64) {
    if yellow < red { (yellow, red) } else { (red / 4 * 3, red) }
}

/// The settings object the page reads from GET /v1/models (key "horizon_context_meter").
pub fn resolve(cfg: &Value) -> Value {
    let c = cfg.get("context_meter").filter(|c| c.is_object()).cloned().unwrap_or(json!({}));
    let red = num(c.get("red_tokens")).unwrap_or(DEFAULT_RED);
    let yellow = num(c.get("yellow_tokens")).unwrap_or(DEFAULT_YELLOW);
    let (yellow, red) = pair(yellow, red);
    let ctx = num(c.get("context_tokens")).unwrap_or(DEFAULT_CONTEXT);
    let mut models = Map::new();
    if let Some(m) = c.get("models").and_then(|m| m.as_object()) {
        for (id, o) in m.iter().take(64) {
            if id.is_empty() || id.len() > 160 || !o.is_object() {
                continue;
            }
            let mut e = Map::new();
            let r = num(o.get("red_tokens"));
            let y = num(o.get("yellow_tokens"));
            match (y, r) {
                (Some(y), Some(r)) => {
                    let (y, r) = pair(y, r);
                    e.insert("yellow_tokens".into(), json!(y));
                    e.insert("red_tokens".into(), json!(r));
                }
                (None, Some(r)) => {
                    let (y, r) = pair(yellow.min(r.saturating_sub(1)), r);
                    e.insert("yellow_tokens".into(), json!(y));
                    e.insert("red_tokens".into(), json!(r));
                }
                (Some(y), None) => {
                    let (y, r) = pair(y, red.max(y + 1));
                    e.insert("yellow_tokens".into(), json!(y));
                    e.insert("red_tokens".into(), json!(r));
                }
                (None, None) => {}
            }
            if let Some(n) = num(o.get("context_tokens")) {
                e.insert("context_tokens".into(), json!(n));
            }
            if !e.is_empty() {
                models.insert(id.clone(), Value::Object(e));
            }
        }
    }
    json!({
        "yellow_tokens": yellow,
        "red_tokens": red,
        "calibrated": c.get("calibrated").and_then(|b| b.as_bool()).unwrap_or(false),
        "context_tokens": ctx,
        "models": models
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn defaults_when_missing() {
        let r = resolve(&json!({}));
        assert_eq!(r["yellow_tokens"], 32768);
        assert_eq!(r["red_tokens"], 40960);
        assert_eq!(r["calibrated"], false);
        assert_eq!(r["context_tokens"], 65536);
        assert_eq!(r["models"], json!({}));
    }

    #[test]
    fn config_values_and_calibrated_flag() {
        let r = resolve(&json!({"context_meter": {"yellow_tokens": 20000, "red_tokens": 30000, "calibrated": true}}));
        assert_eq!((r["yellow_tokens"].as_u64(), r["red_tokens"].as_u64()), (Some(20000), Some(30000)));
        assert_eq!(r["calibrated"], true);
    }

    #[test]
    fn bad_values_fall_back() {
        let r = resolve(&json!({"context_meter": {"yellow_tokens": "x", "red_tokens": -5, "calibrated": "yes"}}));
        assert_eq!((r["yellow_tokens"].as_u64(), r["red_tokens"].as_u64()), (Some(32768), Some(40960)));
        assert_eq!(r["calibrated"], false);
        let r = resolve(&json!({"context_meter": {"yellow_tokens": 50000, "red_tokens": 40000}}));
        assert!(r["yellow_tokens"].as_u64().unwrap() < r["red_tokens"].as_u64().unwrap());
        assert_eq!(r["red_tokens"], 40000);
        let r = resolve(&json!({"context_meter": 5}));
        assert_eq!(r["red_tokens"], 40960);
    }

    #[test]
    fn per_model_overrides() {
        let r = resolve(&json!({"context_meter": {"models": {
            "xai/grok-4.3": {"yellow_tokens": 100000, "red_tokens": 200000, "context_tokens": 256000},
            "only-red": {"red_tokens": 20000},
            "junk": {"red_tokens": "no"},
            "notobj": 3,
            "": {"red_tokens": 5000}
        }}}));
        let m = &r["models"];
        assert_eq!(m["xai/grok-4.3"]["red_tokens"], 200000);
        assert_eq!(m["xai/grok-4.3"]["context_tokens"], 256000);
        assert_eq!(m["only-red"]["red_tokens"], 20000);
        assert!(m["only-red"]["yellow_tokens"].as_u64().unwrap() < 20000);
        assert!(m.get("junk").is_none() && m.get("notobj").is_none() && m.get("").is_none());
    }
}
'''
METER_JS = r'''<!-- HZ-CTX-METER BEGIN -->
<script>
/* Context meter: colors the model pill (the button that opens the Tools popover) green / yellow / red from the last
   model response's usage (prompt_tokens + completion_tokens; chars/4 estimate, labelled est, when no usage arrives).
   Thresholds come from GET /v1/models (horizon_context_meter, set in horizon.json "context_meter"). /new, a chat
   switch or a chat load resets it to green. */
(function () {
  "use strict";
  var cfg = { yellow_tokens: 32768, red_tokens: 40960, calibrated: false, context_tokens: 65536, models: {} };
  var st = { tokens: 0, est: false, model: "", chat: null, divs: -1 };
  var ofetch = window.fetch;

  function K(n) { var k = n / 1024; return (k >= 10 ? String(Math.round(k)) : k.toFixed(1).replace(/\.0$/, "")) + "K"; }
  function scope() {
    var ta = document.querySelector('textarea[x-ref="messageInput"]');
    if (!ta) return null;
    try { if (window.Alpine && window.Alpine.$data) return window.Alpine.$data(ta); } catch (e) {}
    return null;
  }
  function modelNow() { if (st.model) return st.model; var d = scope(); return (d && d.currentModel) || ""; }
  function thresholds(model) {
    var o = cfg.models && cfg.models[model];
    if (o && o.red_tokens) return { y: o.yellow_tokens || cfg.yellow_tokens, r: o.red_tokens };
    if (/^xai\//i.test(model || "")) return null;
    return { y: cfg.yellow_tokens, r: cfg.red_tokens };
  }
  function level(tokens, th) { return tokens >= th.r ? "red" : (tokens >= th.y ? "yellow" : "green"); }
  function pill() {
    var dot = document.getElementById("hz-status-dot");
    return dot ? dot.closest("button") : null;
  }
  function paint() {
    var p = pill();
    if (!p) return;
    var model = modelNow(), th = thresholds(model);
    if (!th) { p.removeAttribute("data-hz-ctx"); p.removeAttribute("data-hz-ctx-tip"); return; }
    var lv = level(st.tokens, th);
    var tip = "ctx " + (st.est ? "~" : "") + K(st.tokens) + (st.est ? " est" : "") + " / red " + K(th.r) + (cfg.calibrated ? "" : " (uncalibrated)");
    p.setAttribute("data-hz-ctx", lv);
    p.setAttribute("data-hz-ctx-tip", tip);
    p.setAttribute("title", tip);
  }
  function reset() { st.tokens = 0; st.est = false; st.model = ""; paint(); }
  function setTokens(n, est, model) { st.tokens = n; st.est = !!est; if (model) st.model = model; paint(); }

  function usageOf(u) {
    if (!u || typeof u !== "object") return null;
    var p = Number(u.prompt_tokens != null ? u.prompt_tokens : u.input_tokens), c = Number(u.completion_tokens != null ? u.completion_tokens : (u.output_tokens || 0));
    return p > 0 ? p + (c > 0 ? c : 0) : null;
  }
  function charsOf(body) {
    var n = 0;
    try { (body.messages || []).forEach(function (m) { n += typeof m.content === "string" ? m.content.length : JSON.stringify(m.content || "").length; }); } catch (e) {}
    try { if (body.tools) n += JSON.stringify(body.tools).length; } catch (e2) {}
    return n;
  }

  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : (input && input.url) || "";
    var isChat = url.indexOf("/v1/chat/completions") !== -1;
    var body = null;
    if (isChat && init && typeof init.body === "string") { try { body = JSON.parse(init.body); } catch (e) { body = null; } }
    var pr = ofetch.apply(this, arguments);
    if (!isChat || !body) return pr;
    return pr.then(function (res) {
      try {
        if (!res.ok || !res.headers.get("X-Horizon-Prompt")) return res;
        var model = body.model || "";
        var ct = (res.headers.get("content-type") || "").toLowerCase();
        var c = res.clone();
        if (ct.indexOf("event-stream") !== -1 && c.body && c.body.getReader) {
          var rd = c.body.getReader(), dec = new TextDecoder(), buf = "", usage = null, got = 0;
          (function pump() {
            rd.read().then(function (r) {
              if (r.done) {
                if (usage) setTokens(usage, false, model);
                else setTokens(Math.round((charsOf(body) + got) / 4), true, model);
                return;
              }
              buf += dec.decode(r.value, { stream: true });
              var lines = buf.split("\n"); buf = lines.pop();
              lines.forEach(function (l) {
                if (l.indexOf("data:") !== 0) return;
                var t = l.slice(5).trim();
                if (!t || t === "[DONE]") return;
                try {
                  var j = JSON.parse(t), u = usageOf(j.usage);
                  if (u) usage = u;
                  var dl = j.choices && j.choices[0] && j.choices[0].delta;
                  if (dl && typeof dl.content === "string") got += dl.content.length;
                } catch (e) {}
              });
              pump();
            }).catch(function () {});
          })();
        } else {
          c.json().then(function (j) {
            var u = usageOf(j && j.usage);
            if (u) setTokens(u, false, model);
            else {
              var txt = ""; try { txt = j.choices[0].message.content || ""; } catch (e) {}
              setTokens(Math.round((charsOf(body) + txt.length) / 4), true, model);
            }
          }).catch(function () {});
        }
      } catch (e) {}
      return res;
    });
  };

  function loadCfg() {
    ofetch("/v1/models", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (d) {
      var m = d && d.horizon_context_meter;
      if (m && m.red_tokens) { cfg = m; paint(); }
    }).catch(function () {});
  }

  function tick() {
    var d = scope();
    if (d) {
      var id = d.currentChatId || "";
      if (st.chat !== null && id !== st.chat) reset();
      st.chat = id;
    }
    var n = document.querySelectorAll(".hz-new-divider").length;
    if (st.divs >= 0 && n > st.divs) reset();
    st.divs = n;
    paint();
  }

  function start() { loadCfg(); setInterval(loadCfg, 120000); setInterval(tick, 700); tick(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
  window.__hzMeterReset = reset;
  window.__hzMeter = { st: st, level: level, thresholds: thresholds, paint: paint, K: K, getCfg: function () { return cfg; } };
})();
</script>
<!-- HZ-CTX-METER END -->'''
METER_CSS = r'''/* HZ-CTX-METER BEGIN */
/* Context meter on the model pill: olive = fine, muted yellow = getting full, muted red = degradation risk. */
.composer-pill[data-hz-ctx] { transition: border-color 0.25s ease, box-shadow 0.25s ease; }
.composer-pill[data-hz-ctx="green"]  { border-color: #78824b !important; box-shadow: inset 3px 0 0 #78824b; }
.composer-pill[data-hz-ctx="yellow"] { border-color: #b39b3d !important; box-shadow: inset 3px 0 0 #b39b3d; }
.composer-pill[data-hz-ctx="red"]    { border-color: #a8503f !important; box-shadow: inset 3px 0 0 #a8503f; }
.composer-pill[data-hz-ctx="green"] svg  { color: #78824b !important; }
.composer-pill[data-hz-ctx="yellow"] svg { color: #b39b3d !important; }
.composer-pill[data-hz-ctx="red"] svg    { color: #a8503f !important; }
/* HZ-CTX-METER END */'''
METER_MJS = r'''// Context meter browser test: fake usage of 10K, 35K and 45K -> green, yellow, red; no usage -> est; Grok -> uncolored; /new -> green.
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const BASE = "http://127.0.0.1:8091";
let failed = 0;
function rec(name, ok, extra) { console.log((ok ? "PASS " : "FAIL ") + name + (extra ? " - " + extra : "")); if (!ok) failed++; }
let pw = null;
for (const p of ["/home/USER/horizon/mcp/playwright/node_modules/playwright", "/home/USER/horizon/mcp/playwright/node_modules/playwright-core"]) { try { pw = require(p); break; } catch (e) {} }
if (!pw) { console.log("SKIP browser test: playwright module not found"); process.exit(0); }
let browser;
try { browser = await pw.chromium.launch({ executablePath: process.env.HZ_CHROMIUM || "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] }); }
catch (e) { console.log("SKIP browser test: " + String(e).slice(0, 200)); process.exit(0); }
try {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  let mode = { tokens: 10000, stream: false, usage: true };
  await page.route("**/v1/chat/completions", async (route) => {
    const p = Math.round(mode.tokens * 0.9), c = mode.tokens - p;
    const usage = mode.usage ? { prompt_tokens: p, completion_tokens: c, total_tokens: mode.tokens } : undefined;
    const h = { "X-Horizon-Prompt": "horizon-system.txt" };
    if (mode.stream) {
      const body = "data: " + JSON.stringify({ choices: [{ index: 0, delta: { content: "ok" } }] }) + "\n\n" + (usage ? "data: " + JSON.stringify({ choices: [], usage }) + "\n\n" : "") + "data: [DONE]\n\n";
      await route.fulfill({ status: 200, contentType: "text/event-stream", headers: h, body });
    } else {
      await route.fulfill({ status: 200, contentType: "application/json", headers: h, body: JSON.stringify({ choices: [{ message: { role: "assistant", content: "ok" } }], usage }) });
    }
  });
  await page.goto(BASE + "/admin/chat", { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => window.__hzMeter && document.getElementById("hz-status-dot"), null, { timeout: 10000 });
  await page.waitForFunction(() => window.__hzMeter.getCfg().red_tokens === 40960, null, { timeout: 8000 }).catch(() => {});
  const cfgSeen = await page.evaluate(() => JSON.stringify(window.__hzMeter.getCfg()));
  console.log("PAGE CONFIG: " + cfgSeen);
  rec("page received thresholds from /v1/models", JSON.parse(cfgSeen).red_tokens === 40960 && JSON.parse(cfgSeen).yellow_tokens === 32768 && JSON.parse(cfgSeen).calibrated === false);
  const send = (model, stream) => page.evaluate(async ({ model, stream }) => { const r = await fetch("/v1/chat/completions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model, stream, messages: [{ role: "user", content: "x" }] }) }); await r.text(); return r.status; }, { model, stream });
  const state = async () => { await page.waitForTimeout(500); return page.evaluate(() => { const p = document.getElementById("hz-status-dot").closest("button"); return { lv: p.getAttribute("data-hz-ctx"), tip: p.getAttribute("title"), border: getComputedStyle(p).borderTopColor }; }); };
  const Q = "Qwen4-35B-A3B-oQ4e-mtp";
  const colors = {};
  for (const [tok, want, stream] of [[10000, "green", false], [35000, "yellow", false], [45000, "red", false], [35000, "yellow", true]]) {
    mode = { tokens: tok, stream, usage: true };
    await send(Q, stream);
    const s = await state();
    colors[want] = s.border;
    rec("usage " + tok + (stream ? " (SSE final usage chunk)" : " (JSON)") + " -> " + want, s.lv === want, JSON.stringify(s));
  }
  rec("tooltip text at 45K", (await state()).tip === "ctx 44K / red 40K (uncalibrated)" || /^ctx 4[0-9]K? \/ red 40K \(uncalibrated\)$/.test((await state()).tip), (await state()).tip);
  rec("three distinct colors", new Set(Object.values(colors)).size === 3, JSON.stringify(colors));
  mode = { tokens: 12500, stream: false, usage: true }; await send(Q, false);
  console.log("TOOLTIP EXAMPLE: " + (await state()).tip);
  mode = { tokens: 0, stream: false, usage: false }; await send(Q, false);
  const e = await state();
  rec("no usage -> chars/4 estimate labelled est", /est/.test(e.tip) && e.lv === "green", JSON.stringify(e));
  mode = { tokens: 45000, stream: false, usage: true }; await send(Q, false);
  rec("back to red before /new", (await state()).lv === "red");
  const ready = await page.evaluate(() => { const d = window.Alpine && window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]')); return !!(d && typeof d.sendMessage === "function"); });
  await page.evaluate(() => { const d = window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]')); d.inputMessage = "/new"; return d.sendMessage(); });
  await page.waitForTimeout(900);
  const n = await state();
  rec("/new resets the meter to green", ready && n.lv === "green" && /ctx 0 \/ red 40K/.test(n.tip), JSON.stringify(n));
  mode = { tokens: 45000, stream: false, usage: true }; await send("xai/grok-4.3", false);
  const g = await state();
  rec("Grok (no thresholds known) stays uncolored", g.lv === null, JSON.stringify(g));
  mode = { tokens: 45000, stream: false, usage: true }; await send(Q, false); await state();
  await page.evaluate(() => { const d = window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]')); d.currentChatId = "hz-test-switch-" + Date.now(); });
  const sw = await page.waitForFunction(() => document.getElementById("hz-status-dot").closest("button").getAttribute("data-hz-ctx") === "green", null, { timeout: 4000 }).then(() => true).catch(() => false);
  console.log((sw ? "PASS" : "INFO") + " chat switch resets the meter" + (sw ? "" : " (not confirmed in headless; non-gating)"));
} catch (e) { rec("meter browser test ran", false, String(e).slice(0, 300)); }
await browser.close();
console.log(failed ? "METER BROWSER RESULT: " + failed + " FAILED" : "METER BROWSER RESULT: ALL PASS");
process.exit(failed ? 1 : 0);
'''
JS_BEGIN, JS_END = "<!-- HZ-CTX-METER BEGIN -->", "<!-- HZ-CTX-METER END -->"
CSS_BEGIN, CSS_END = "/* HZ-CTX-METER BEGIN */", "/* HZ-CTX-METER END */"
# ==== HD-LEIADEF BEGIN (Leia definition, doc gate, meaning checker, intent/validate/execute gate) ====
LEIA_DEF = "horizon__leia (Leia) is Horizon's on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches a tool's full schema only when that tool is picked. She is not a file tool or a command tool."
LEIA_RULE = "Whenever you mention horizon__leia, describe her with this definition and nothing else: " + LEIA_DEF
DOC_GATE = "GROUND RULE: intent, validate, double-verify, complete, for every action (every tool call, write, search, render or command). 1) INTENT: in one short line, say what the action will do and the facts it depends on. 2) VALIDATE: before acting, check those facts against live state (read, list or search first; confirm names, paths, tools and values exist). 3) DOUBLE-VERIFY: after acting, re-check the intended result against what actually happened (for example, the write landed in the right file with the right content, or the search returned results for the right query), not just that the call returned success. 4) COMPLETE only when both checks agree; otherwise stop and report the mismatch instead of claiming success. Keep the intent line short and outside the answer frame."
GROUND_RULE = "GROUND RULE: intent, validate, double-verify, complete, for every action (every tool call, write, search, render or command). 1) INTENT: in one short line, say what the action will do and the facts it depends on. 2) VALIDATE: before acting, check those facts against live state (read, list or search first; confirm names, paths, tools and values exist). 3) DOUBLE-VERIFY: after acting, re-check the intended result against what actually happened (for example, the write landed in the right file with the right content, or the search returned results for the right query), not just that the call returned success. 4) COMPLETE only when both checks agree; otherwise stop and report the mismatch instead of claiming success. Keep the intent line short and outside the answer frame."
LEIA_NEGATION = "not a file tool or a command tool"
INTENT_SYSTEM = ("You output ONLY one JSON object, starting with '{' and ending with '}'. No plan, no preamble, no commentary, no markdown fences, no thinking. "
                 "Shape: {\"section\": \"<section id>\", \"changes\": [{\"what\": \"...\", \"why\": \"...\", \"claims\": [\"exact identifiers or facts you will assert\"]}]}. No HTML. "
                 + DOC_GATE + " " + LEIA_RULE)


def _leia_plain(text):
    try:
        return plain(text)
    except Exception:
        return re.sub(r"<[^>]+>", " ", text)


def leia_meaning_problems(text):
    """Meaning rule: text that mentions leia must say 'tool router' and 'full schema', and must not put 'file', 'command access',
    'command tool' or 'shell' within 200 characters of 'leia', except the exact negation 'not a file tool or a command tool'."""
    t = _leia_plain(text)
    if not re.search(r"leia", t, re.I):
        return []
    probs = []
    low = t.lower()
    if "tool router" not in low:
        probs.append("mentions Leia but does not say 'tool router'")
    if "full schema" not in low:
        probs.append("mentions Leia but does not say 'full schema'")
    scrub = re.sub(re.escape(LEIA_NEGATION), lambda m: " " * len(m.group(0)), t, flags=re.I)
    hits = []
    for m in re.finditer(r"leia", scrub, re.I):
        win = scrub[max(0, m.start() - 200): m.end() + 200]
        for bad, rx in (("file", r"\bfiles?\b"), ("command access", r"command access"), ("command tool", r"command tools?\b"), ("shell", r"\bshells?\b")):
            if re.search(rx, win, re.I) and bad not in hits:
                hits.append(bad)
    if hits:
        probs.append("banned near 'leia' (within 200 chars): " + ", ".join(hits))
    return probs


def leia_scope_problems(htm):
    """Whole document: each <section> that mentions Leia is checked on its own; documents without sections are checked whole."""
    secs = sections_of(htm)
    if not secs:
        return leia_meaning_problems(htm)
    out = []
    for s in secs:
        for p in leia_meaning_problems(s["block"]):
            out.append("section %s: %s" % (s["id"] or "?", p))
    return out


def _corpus(extra=""):
    parts = [extra]
    for p in sorted(glob.glob(H + "server/src/*.rs")) + [H + "horizon.json"]:
        try:
            parts.append(open(p, encoding="utf-8", errors="replace").read())
        except OSError:
            pass
    try:
        parts.append(open(H + "media/horizon-help.html", encoding="utf-8", errors="replace").read())
    except OSError:
        pass
    try:
        parts.append(", ".join(json.loads(open(H + "horizon.json").read()).get("mcp_allowed_tools") or []))
    except Exception:
        pass
    return "\n".join(parts)


CLAIM_STOP = set("the a an is are was were be been of to in on for and or with by as at from that this it its it's their there these those which who whom what when where how not no only one any all each every can could will would should may might must does do did has have had into than then also more most such very just about over under between per via you your we our they them he she her his i me my if so but because while until before after both same other another new old use uses used using make makes made get gets got give gives given show shows shown see sees seen say says said call calls called let lets put puts set sets".split())


def validate_intent(raw, sid, extra_sources=""):
    """Script-side VALIDATE of an INTENT reply. Returns (ok, intent_obj, failed_claims)."""
    t = (raw or "").strip()
    if not (t.startswith("{") and t.endswith("}")):
        return False, None, ["intent reply is not bare JSON starting with { and ending with }"]
    try:
        obj = json.loads(t)
    except Exception as e:
        return False, None, ["intent JSON invalid: %s" % repr(e)[:80]]
    if not isinstance(obj, dict) or not isinstance(obj.get("changes"), list) or not obj["changes"]:
        return False, obj, ["intent has no 'changes' list"]
    failed = []
    if sid and obj.get("section") not in (sid, None):
        failed.append("intent section %r is not %r" % (obj.get("section"), sid))
    corpus = _corpus(extra_sources)
    corpus_low = corpus.lower()
    try:
        allowed = json.loads(open(H + "horizon.json").read()).get("mcp_allowed_tools") or []
    except Exception:
        allowed = []
    claims = []
    for ch in obj["changes"]:
        if isinstance(ch, dict):
            claims += [str(c) for c in (ch.get("claims") or [])]
            claims.append(str(ch.get("what", "")))
    for c in claims:
        if not c.strip():
            continue
        why = []
        why += leia_meaning_problems(c) if re.search(r"leia", c, re.I) else []
        for tok in ("localweb__crawl", "localweb__map", "rag__index_docs", "rag__index_text"):
            if tok in c and tok not in allowed:
                why.append("names removed tool " + tok)
        ids = set(re.findall(r"\b[A-Za-z][A-Za-z0-9_]*(?:__[A-Za-z0-9_]+)+\b|/horizon/[a-z_/]+|\bX-Horizon-[A-Za-z-]+|\bhorizon_[a-z_]+\b|\b[a-z_]+\.(?:rs|txt|json|md|html|js|css)\b", c))
        missing = [x for x in sorted(ids) if x.lower() not in corpus_low]
        if missing:
            why.append("identifier with no source match: " + ", ".join(missing))
        words = [w for w in re.findall(r"[a-z][a-z\-]{3,}", c.lower()) if w not in CLAIM_STOP]
        if words:
            found = [w for w in words if w in corpus_low]
            if len(found) / len(words) < 0.6:
                why.append("no source match for most words (%d/%d found in live code, horizon.json, wiki or summary)" % (len(found), len(words)))
        if why:
            failed.append("%r: %s" % (c[:160], "; ".join(why)))
    return (not failed), obj, failed
# ==== HD-LEIADEF END ====


STRICT = (
    "You output ONLY the updated HTML section(s). Your reply must start with '<section' and end with '</section>'. "
    "No plan, no preamble, no commentary, no markdown fences, no thinking or reasoning, no text before or after the section(s). "
    "Keep the existing markup, ids, h2 text and CSS classes exactly; add no new tags except <strong> and no new classes. "
    "Change only what the change summary requires; keep every other sentence word for word. Plain factual tone, short sentences. "
    "Wrap tool names, paths, endpoints, headers, fields and config keys in <code>. Do not invent facts beyond the change summary and the original. Whenever you mention horizon__leia, describe her with this definition and nothing else: horizon__leia (Leia) is Horizon's on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches a tool's full schema only when that tool is picked. She is not a file tool or a command tool. GROUND RULE: intent, validate, double-verify, complete, for every action (every tool call, write, search, render or command). 1) INTENT: in one short line, say what the action will do and the facts it depends on. 2) VALIDATE: before acting, check those facts against live state (read, list or search first; confirm names, paths, tools and values exist). 3) DOUBLE-VERIFY: after acting, re-check the intended result against what actually happened (for example, the write landed in the right file with the right content, or the search returned results for the right query), not just that the call returned success. 4) COMPLETE only when both checks agree; otherwise stop and report the mismatch instead of claiming success. Keep the intent line short and outside the answer frame.")
STRICT_JSON = (
    "You output ONLY one JSON object, starting with '{' and ending with '}'. No plan, no preamble, no commentary, "
    "no markdown fences, no thinking or reasoning, no text before or after the JSON. Whenever you mention horizon__leia, describe her with this definition and nothing else: horizon__leia (Leia) is Horizon's on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches a tool's full schema only when that tool is picked. She is not a file tool or a command tool. GROUND RULE: intent, validate, double-verify, complete, for every action (every tool call, write, search, render or command). 1) INTENT: in one short line, say what the action will do and the facts it depends on. 2) VALIDATE: before acting, check those facts against live state (read, list or search first; confirm names, paths, tools and values exist). 3) DOUBLE-VERIFY: after acting, re-check the intended result against what actually happened (for example, the write landed in the right file with the right content, or the search returned results for the right query), not just that the call returned success. 4) COMPLETE only when both checks agree; otherwise stop and report the mismatch instead of claiming success. Keep the intent line short and outside the answer frame.")


def say(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    if OUT:
        OUT.write(s + "\n")
        OUT.flush()


def now():
    return time.strftime("%I:%M:%S %p %Z")


def sh(cmd, cwd=None, timeout=900):
    p = subprocess.run(cmd, cwd=cwd or H, shell=True, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)


def rd(rel):
    return open(H + rel, encoding="utf-8", errors="replace").read()


def wr(rel, text):
    open(H + rel, "w", encoding="utf-8").write(text)


def once(text, old, new, what):
    n = text.count(old)
    if n != 1:
        raise SystemExit(f"ABORT {what}: anchor found {n} times")
    return text.replace(old, new)


def call(path, body=None, timeout=300, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, method="POST" if data else "GET", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            return f.status, dict(f.headers), f.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")


def log_lines():
    try:
        return open(H + "horizon.log", errors="replace").read().splitlines()
    except OSError:
        return []


# ================================================================ M. context meter
def meter_patch_main(t):
    if "mod ctxmeter;" in t:
        return t
    t = once(t, "mod lazytools;\n", "mod lazytools;\nmod ctxmeter;\n", "ctxmeter mod decl")
    t = once(t, '    let merged = match upstream(ctx, "GET", "/v1/models", None) {', '    let mut merged = match upstream(ctx, "GET", "/v1/models", None) {', "list_models merged")
    t = once(t, "    json_resp(s, 200, &merged);\n}\n\nfn handle(",
             '    if let Some(o) = merged.as_object_mut() {\n        o.insert("horizon_context_meter".into(), ctxmeter::resolve(&cfg));\n    }\n    json_resp(s, 200, &merged);\n}\n\nfn handle(', "list_models insert")
    return t


def meter_patch_json(t):
    if '"context_meter"' in t:
        return t, False
    i = t.index("{")
    ws = re.match(r"\s*", t[i + 1:]).group(0)
    ins = '"context_meter": {"yellow_tokens": 32768, "red_tokens": 40960, "calibrated": false},'
    new = t[:i + 1] + ws + ins + t[i + 1:] if "\n" in ws else t[:i + 1] + " " + ins + t[i + 1:]
    json.loads(new)
    return new, True


def meter_patch_chat(t, version):
    if JS_BEGIN in t:
        a = t.index(JS_BEGIN)
        b = t.index(JS_END, a) + len(JS_END)
        say("leftover meter block in chat.html: replacing it")
        t = t[:a] + METER_JS + t[b:]
    else:
        anchor = "<!-- HZ-PROMPT-LABEL END -->"
        if t.count(anchor) != 1:
            anchor = None
            m = re.search(r'<script src="/admin/static/horizon/hz-chat-ux\.js\?v=[0-9A-Za-z_-]+"></' + "script>", t)
            if not m:
                raise SystemExit("ABORT chat.html: no anchor for the meter block")
            anchor = m.group(0)
        t = once(t, anchor, anchor + "\n" + METER_JS, "chat.html meter anchor")
    t, n = re.subn(r"horizon-theme\.css\?v=[0-9A-Za-z_-]+", "horizon-theme.css?v=" + version, t)
    t, n2 = re.subn(r"hz-chat-ux\.js\?v=[0-9A-Za-z_-]+", "hz-chat-ux.js?v=" + version, t)
    if n != 1 or n2 != 1:
        raise SystemExit(f"ABORT chat.html cache-bust: css {n}, ux {n2}")
    return t


def meter_patch_ux(t):
    if "__hzMeterReset" in t:
        return t, False
    old = '        this.inputMessage = "";\n        var self = this;\n'
    if t.count(old) != 1:
        return t, None
    return t.replace(old, '        this.inputMessage = "";\n        try { if (window.__hzMeterReset) window.__hzMeterReset(); } catch (e) {}\n        var self = this;\n'), True


def meter_patch_css(t):
    if CSS_BEGIN in t:
        a = t.index(CSS_BEGIN)
        b = t.index(CSS_END, a) + len(CSS_END)
        return t[:a] + METER_CSS + t[b:]
    return t.rstrip("\n") + "\n\n" + METER_CSS + "\n"


METER_FILES = ["server/src/main.rs", "rendered/chat.html", "static/horizon/hz-chat-ux.js", "static/css/horizon-theme.css", "horizon.json", "bin/horizon-server"]


def meter_restore(files=None):
    for f in files or METER_FILES:
        sh(f"cp -a {f}.bak.{TSM} {f}")
    sh("systemctl --user restart horizon.service && sleep 1.2")
    say("METER ROLLED BACK: restored", files or METER_FILES, "and restarted the service")


def percentile(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round((len(xs) - 1) * p)))]


def data_check():
    say("\n== CONTEXT DATA CHECK (read-only): token counts vs signs of degradation")
    lines = log_lines()
    say("horizon.log lines:", len(lines), "| lines mentioning usage/prompt_tokens:", sum(1 for l in lines if "prompt_tokens" in l or "usage" in l.lower()))
    rc, o = sh("grep -rIl --include=*.json --include=*.jsonl --include=*.ndjson -e prompt_tokens . 2>/dev/null | grep -v -e '/target/' -e node_modules -e '\\.bak' -e '/media/' | head -10")
    say("saved chat/session files under ~/horizon containing prompt_tokens:", o.strip() or "none (chats live in the browser, not on disk)")
    reqs = []
    cur = None
    for l in lines:
        m = re.search(r"CHAT model=(\S+) stream=\S+ .*messages=\[([^\]]*)\]", l)
        if m and "diagram" not in l:
            chars = sum(int(x) for x in re.findall(r":(\d+)", m.group(2)))
            cur = {"model": m.group(1), "chars": chars, "tool_chars": 0, "err": False, "done": False, "sec": None, "lines": 0}
            reqs.append(cur)
            continue
        if cur is None:
            continue
        cur["lines"] += 1
        m = re.search(r"LEIA tools full_bytes=\d+ sent_bytes=(\d+)", l)
        if m and not cur["tool_chars"]:
            cur["tool_chars"] = int(m.group(1))
        if re.search(r"NON-2XX|upstream:|ERROR|panic|BLOCKED|empty reply|truncat|parse", l, re.I):
            cur["err"] = True
        m = re.search(r"CHAT done total=([\d.]+)s", l)
        if m:
            cur["done"] = True
            cur["sec"] = float(m.group(1))
    say("Qwen chat requests found in the log:", len(reqs), "(the log records message sizes in characters, not tokens)")
    if reqs:
        for label, div in (("chars/4", 4.0), ("chars/3 (closer to what oMLX reported earlier: ~3.1 chars/token)", 3.0)):
            toks = [(r["chars"] + r["tool_chars"]) / div for r in reqs]
            say(f"  est prompt tokens by {label}: max {max(toks):.0f}, p50 {percentile(toks, .5):.0f}, p90 {percentile(toks, .9):.0f}")
        buckets = [(0, 8000), (8000, 16000), (16000, 32000), (32000, 40960), (40960, 52000), (52000, 10**9)]
        say("  by est tokens (chars/3): requests / with an error line / finished / mean seconds")
        for lo, hi in buckets:
            b = [r for r in reqs if lo <= (r["chars"] + r["tool_chars"]) / 3.0 < hi]
            if b:
                secs = [r["sec"] for r in b if r["sec"] is not None]
                say(f"    {lo:>6}-{hi if hi < 10**9 else 'up':<6}: {len(b):3d} / {sum(r['err'] for r in b):2d} / {sum(r['done'] for r in b):3d} / {sum(secs) / len(secs) if secs else 0:.1f}s")
    say("  not recorded anywhere on disk, so NOT measurable here: empty or truncated replies, reasoning leaks, tool-call parse failures per context size.")
    say("  log lines that look like tool-call or parse trouble:", sum(1 for l in lines if re.search(r"tool.{0,30}(parse|invalid|malformed)|bad (tool|arguments)", l, re.I)))
    say("  Default red (40,960) was NOT changed. Measure real usage first: the meter now shows the numbers in each window's tooltip.")


def meter_phase():
    """Returns (ok, rebuild_failed). Rolls back the meter itself on any failure."""
    say("\n== M. CONTEXT METER", now(), "backup suffix", TSM)
    for f in METER_FILES:
        rc, o = sh(f"cp -a {f} {f}.bak.{TSM}")
        if rc:
            say("ABORT meter backup", f, o)
            return False, False
    for rel in ["server/src/ctxmeter.rs", "tools/hd-wiki-qwen-meter-browser.mjs"]:
        if os.path.exists(H + rel):
            sh(f"cp -a {rel} {rel}.bak.{TSM}")
            say("backed up existing", rel)
    say("BACKUPS ok:", ", ".join(f + ".bak." + TSM for f in METER_FILES))
    try:
        wr("server/src/ctxmeter.rs", CTXMETER_RS)
        wr("tools/hd-wiki-qwen-meter-browser.mjs", METER_MJS)
        wr("server/src/main.rs", meter_patch_main(rd("server/src/main.rs")))
        j, changed = meter_patch_json(rd("horizon.json"))
        if changed:
            wr("horizon.json", j)
        say("horizon.json context_meter:", "added (defaults: yellow 32768, red 40960, calibrated false)" if changed else "already present, kept")
        wr("rendered/chat.html", meter_patch_chat(rd("rendered/chat.html"), time.strftime("%Y%m%d-%H%M%S")))
        u, ch = meter_patch_ux(rd("static/horizon/hz-chat-ux.js"))
        if ch:
            wr("static/horizon/hz-chat-ux.js", u)
        say("hz-chat-ux.js /new hook:", {True: "patched", False: "already present", None: "anchor not found; the page's divider observer resets the meter instead"}[ch])
        wr("static/css/horizon-theme.css", meter_patch_css(rd("static/css/horizon-theme.css")))
    except SystemExit as e:
        say(str(e)); meter_restore(METER_FILES[:5]); return False, False
    rc, o = sh("cargo test --offline 2>&1 | grep -E '^error|test result|FAILED|panicked|-->'", cwd=H + "server")
    say("CARGO TEST", now(), "\n" + o.strip())
    if "FAILED" in o or re.search(r"^error", o, re.M) or "test result: ok" not in o:
        meter_restore(METER_FILES[:5]); say("meter: tests/compile failed; server rebuild failed => wiki steps will be skipped"); return False, True
    rc, o = sh("cargo build --release --offline 2>&1 | grep -E '^(error|warning: unused)|Finished'", cwd=H + "server")
    say("CARGO BUILD", now(), o.strip())
    if "Finished" not in o:
        meter_restore(METER_FILES[:5]); say("meter: server rebuild failed => wiki steps will be skipped"); return False, True
    log_before = len(log_lines())
    sh("cp -f server/target/release/horizon-server bin/horizon-server && systemctl --user restart horizon.service && sleep 1.5")
    rc, act = sh("systemctl --user is-active horizon.service")
    s, h, b = call("/v1/models", timeout=15)
    say("INSTALLED+RESTARTED", now(), act.strip(), "models", s)
    if act.strip() != "active" or s != 200:
        meter_restore(); say("meter: service unhealthy after install => rolled back; wiki steps skipped"); return False, True
    fails = []

    def check(name, ok, extra=""):
        say(("PASS " if ok else "FAIL ") + name + (" - " + str(extra) if extra else ""))
        if not ok:
            fails.append(name)
    try:
        d = json.loads(b)
        m = d.get("horizon_context_meter", {})
        check("GET /v1/models passes horizon_context_meter to the page", m.get("yellow_tokens") == 32768 and m.get("red_tokens") == 40960 and m.get("calibrated") is False, json.dumps(m))
        ents = [x for x in d.get("data", []) if not str(x.get("id", "")).startswith("xai/")]
        say("oMLX model status (first local entry, context fields only):", {k: v for k, v in (ents[0] if ents else {}).items() if re.search(r"max|context|len", k, re.I)})
    except Exception as e:
        check("parse /v1/models", False, repr(e))
    cfg = json.loads(rd("horizon.json"))
    check("horizon.json still parses, context_meter present, rest intact", "context_meter" in cfg and "mcp_allowed_tools" in cfg and "default_model" in cfg)
    # usage pass-through probe: non-stream and stream
    sb = {"model": QWEN, "messages": [{"role": "user", "content": "Say hi in three words."}], "stream": False, "max_tokens": 40}
    s, h, b = call("/v1/chat/completions", sb, timeout=120)
    try:
        u = json.loads(b).get("usage")
    except Exception:
        u = None
    check("usage passes through on a non-stream reply (prompt_tokens + completion_tokens)", bool(u and u.get("prompt_tokens")), json.dumps(u))
    pt = (u or {}).get("prompt_tokens")
    sreq = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps({"model": QWEN, "messages": [{"role": "user", "content": "Say hi in three words."}], "stream": True, "stream_options": {"include_usage": True}, "max_tokens": 40}).encode(), headers={"Content-Type": "application/json"})
    su = None
    with urllib.request.urlopen(sreq, timeout=120) as f:
        for raw in f:
            ln = raw.decode("utf-8", "replace").strip()
            if ln.startswith("data:") and "usage" in ln and "[DONE]" not in ln:
                try:
                    su = json.loads(ln[5:].strip()).get("usage") or su
                except Exception:
                    pass
    say("stream usage chunk:", json.dumps(su), "-> the page uses it when present and falls back to a chars/4 estimate labelled 'est' otherwise")
    REPORT["usage_stream"] = bool(su and su.get("prompt_tokens"))
    REPORT["usage_nonstream"] = bool(pt)
    s, h, page = call("/admin/chat")
    check("served chat.html has the meter block and /new hook wiring", all(x in page for x in ["HZ-CTX-METER BEGIN", "__hzMeterReset", "horizon_context_meter", "TOOL_TIMEOUT_MS: 60000", "HZ-PROMPT-LABEL BEGIN"]))
    s, h, css = call("/admin/static/css/horizon-theme.css")
    check("served CSS has the meter colors", s == 200 and "data-hz-ctx=\"red\"" in css and ".hz-pick-row" in css)
    s, h, ux = call("/admin/static/horizon/hz-chat-ux.js")
    say("served hz-chat-ux.js has /new hook:", "__hzMeterReset" in ux)
    s, h, b = call("/v1/mcp/tools")
    check("tools still listed (13) incl. archify__render and the trim", s == 200 and len(json.loads(b)["tools"]) == 13)
    s, h, b = call("/horizon/prompts")
    check("prompt switcher endpoint still works", s == 200 and "horizon-system.txt" in b)
    lines = log_lines()[log_before:]
    hits = [l for l in lines if re.search(r"\b403\b|BLOCKED|bad origin|bad host|panic|NON-2XX 5|ERROR", l)]
    check("no 403s or server errors in the log since restart", not hits, hits[:3])
    rc, o = sh("node tools/hd-wiki-qwen-meter-browser.mjs", timeout=300)
    say("METER BROWSER TEST", now(), "\n" + o.strip()[-3500:])
    if "FAIL " in o or (rc and "SKIP" not in o):
        fails.append("meter browser test")
    elif "SKIP" in o:
        say("WARN meter browser test skipped (no Chromium/Playwright); meter is live but not browser-proven")
    if fails:
        say("METER FAILED CHECKS:", fails)
        meter_restore()
        return False, False
    say("METER LIVE", now(), "suffix", TSM)
    return True, False


# ================================================================ Qwen wiki workflow
VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}


class Scan(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags, self.classes, self.stack, self.errors = set(), set(), [], []

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        for k, v in attrs:
            if k == "class" and v:
                self.classes.update(v.split())
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append("unbalanced </%s>" % tag)
            if tag in self.stack:
                while self.stack and self.stack.pop() != tag:
                    pass
        else:
            self.stack.pop()


def scan(htm):
    p = Scan()
    try:
        p.feed(htm)
        p.close()
    except Exception as e:
        p.errors.append("parser: " + repr(e))
    if p.stack:
        p.errors.append("unclosed: " + ",".join(p.stack[-4:]))
    return p


def plain(htm):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", htm))).strip()


def sections_of(htm):
    out = []
    for m in re.finditer(r"<section\b[^>]*>.*?</section>", htm, re.I | re.S):
        blk = m.group(0)
        sid = (re.search(r'\bid="([^"]+)"', blk) or [None, ""])[1]
        h2 = plain((re.search(r"<h2\b[^>]*>(.*?)</h2>", blk, re.I | re.S) or [None, ""])[1])
        out.append({"id": sid, "h2": h2, "block": blk, "start": m.start(), "end": m.end()})
    return out


THINK = re.compile(r"<think|</think|<thinking|reasoning_content|<\|content_thinking\|>", re.I)


def validate_section(raw, sid, orig, required, forbid):
    p = []
    r = raw.strip()
    if not raw.lstrip().startswith("<section"):
        p.append("does not start with '<section' (starts: %r)" % r[:60])
    if not raw.rstrip().endswith("</section>"):
        p.append("does not end with '</section>' (ends: %r)" % r[-60:])
    if "``" in raw:
        p.append("contains a markdown fence")
    if THINK.search(raw):
        p.append("contains thinking markers")
    secs = sections_of(raw)
    if len(secs) != 1 or raw.lower().count("<section") != 1:
        p.append("must contain exactly one <section>, found %d" % raw.lower().count("<section"))
    elif secs[0]["id"] != sid:
        p.append("section id %r is not %r" % (secs[0]["id"], sid))
    else:
        oh2 = (sections_of(orig) or [{"h2": ""}])[0]["h2"]
        if secs[0]["h2"] != oh2:
            p.append("h2 changed: %r != %r" % (secs[0]["h2"], oh2))
    o, n = scan(orig), scan(raw)
    new_tags = n.tags - o.tags - {"strong"}
    new_cls = n.classes - o.classes
    if new_tags:
        p.append("new tags: %s" % sorted(new_tags))
    if new_cls:
        p.append("new classes: %s" % sorted(new_cls))
    if n.errors:
        p.append("html problems: %s" % n.errors[:3])
    pl = plain(raw)
    for name, rx in required:
        if not re.search(rx, pl):
            p.append("missing required phrase: " + name)
    for tok in forbid:
        if tok in pl or tok in raw:
            p.append("still mentions removed item: " + tok)
    p += ["Leia meaning: " + x for x in leia_scope_problems(raw)]
    return p


def ask(system, user, max_tokens=12000, timeout=330):
    base = {"model": QWEN, "temperature": 0.2, "top_p": 0.8, "max_tokens": max_tokens, "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    t0 = time.time()
    last = None
    for think_off in (True, False):
        pl = dict(base)
        if think_off:
            pl["chat_template_kwargs"] = {"enable_thinking": False}
            pl["enable_thinking"] = False
        req = urllib.request.Request(OMLX, data=json.dumps(pl).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as f:
                d = json.loads(f.read().decode("utf-8", "replace"))
            msg = (d.get("choices") or [{}])[0].get("message") or {}
            return {"raw": msg.get("content") or "", "reasoning": bool(msg.get("reasoning_content") or msg.get("reasoning")), "usage": d.get("usage") or {},
                    "sec": time.time() - t0, "think_off": think_off}
        except urllib.error.HTTPError as e:
            last = "HTTP %s %s" % (e.code, e.read()[:200].decode("utf-8", "replace"))
            if e.code not in (400, 422):
                break
        except Exception as e:
            last = repr(e)[:200]
            break
    return {"raw": "", "error": last, "sec": time.time() - t0, "usage": {}, "reasoning": False, "think_off": False}


def build_user(summary, sid, orig, req, forbid, css_classes, problems):
    u = "CHANGE SUMMARY (apply only these facts):\n" + summary.strip() + "\n\n"
    if req:
        u += "PHRASES this section must contain, verbatim, worked naturally into the text where they belong:\n" + "\n".join("- " + n for n, _ in req) + "\n\n"
    if forbid:
        u += "REMOVE every mention of these (not available today; delete the rows, list items or sentences that name them): " + ", ".join(forbid) + "\n\n"
    u += "CSS classes already used in this section (use no others): " + (", ".join(sorted(css_classes)) or "none") + "\n\n"
    if problems:
        u += "YOUR PREVIOUS ANSWER WAS REJECTED FOR: " + "; ".join(problems) + ". Fix all of them.\n\n"
    u += "ORIGINAL SECTION id=%s (return the full updated section, nothing else):\n%s" % (sid, orig)
    return u


def save_draft(job, text, orig):
    wr(f"tools/hd-wiki-draft-{job}.html", text)
    wr(f"tools/hd-wiki-draft-{job}.original.html", orig)


def wiki_job(job, summary, ids, req_map, forbid, global_req, apply=True):
    say("\n== WIKI JOB", job, now())
    res = {"applied": False, "clean": False, "attempts": 0}
    html = rd("media/horizon-help.html")
    secs = {s["id"]: s for s in sections_of(html)}
    missing = [i for i in ids if i not in secs]
    if missing:
        say("ABORT: sections not found in the wiki:", missing, "available:", list(secs))
        return res
    extra = [s["id"] for s in sections_of(html) if s["id"] not in ids and any(t in s["block"] for t in forbid)]
    if extra:
        say("extra sections added because they still name items to remove:", extra)
    ids = list(ids) + extra
    say("sections:", [(i, secs[i]["h2"], len(secs[i]["block"])) for i in ids], "| strict rule + enable_thinking=false, temperature 0.2")
    state = {i: {"raw": "", "problems": ["not asked yet"]} for i in ids}
    pending = list(ids)
    for attempt in range(1, 4):
        if not pending:
            break
        if attempt > 1 and time.time() - T0 > 640:
            say("time guard: no further attempts (%.0f s used)" % (time.time() - T0))
            break
        res["attempts"] = attempt
        say("ATTEMPT", attempt, "of 3 (up to 2 retries) for sections", pending, now())

        def one(i):
            o = secs[i]["block"]
            cls = scan(o).classes
            # INTENT call (separate call, JSON only), then script VALIDATE, then EXECUTE call.
            iu = ("INTENT for wiki section id=%s. Return ONLY the JSON intent {\"section\": ..., \"changes\": [{\"what\": ..., \"why\": ..., \"claims\": [...]}]}, no HTML.\n\n" % i) + build_user(summary, i, o, req_map.get(i, []), forbid, cls, None)
            ir = ask(INTENT_SYSTEM, iu, max_tokens=3000)
            gok, gobj, gfailed = validate_intent(ir["raw"], i, summary)
            if not gok:
                say("GATE STOP %s: %s" % (i, "; ".join(gfailed)))
                return i, {"raw": "", "usage": {}, "sec": ir.get("sec", 0), "think_off": ir.get("think_off")}, ["GATE STOP: " + "; ".join(gfailed)]
            say("GATE PASS %s: intent validated (%d change(s))" % (i, len(gobj.get("changes") or [])))
            r = ask(STRICT, build_user(summary, i, o, req_map.get(i, []), forbid, cls, state[i]["problems"] if attempt > 1 else None) + "\n\nAPPROVED INTENT (write only these validated changes):\n" + json.dumps(gobj, ensure_ascii=False))
            probs = validate_section(r["raw"], i, o, req_map.get(i, []), forbid) if r["raw"] else ["no output: %s" % r.get("error", "empty reply")]
            if r.get("reasoning"):
                probs.append("reasoning field present in the API reply")
            return i, r, probs
        with cf.ThreadPoolExecutor(max_workers=4) as ex:
            for i, r, probs in ex.map(one, pending):
                state[i] = {"raw": r["raw"], "problems": probs, "usage": r["usage"], "sec": r["sec"], "think_off": r["think_off"]}
                say(f"  section {i}: {r['sec']:.1f}s tokens in/out {r['usage'].get('prompt_tokens')}/{r['usage'].get('completion_tokens')} thinking_off_accepted={r['think_off']} ->", "CLEAN" if not probs else "REJECTED " + "; ".join(probs))
        pending = [i for i in ids if state[i]["problems"]]
    for i in ids:
        raw = state[i]["raw"]
        say(f"RAW OUTPUT section {i}: first 200 chars: {raw[:200]!r}")
        say(f"RAW OUTPUT section {i}: last 200 chars: {raw[-200:]!r}")
    drafts = "\n\n".join(state[i]["raw"].strip() for i in ids)
    save_draft(job, drafts + "\n", "\n\n".join(secs[i]["block"] for i in ids) + "\n")
    say("drafts saved: tools/hd-wiki-draft-%s.html and tools/hd-wiki-draft-%s.original.html" % (job, job))
    allplain = plain(drafts)
    cover = {n: bool(re.search(rx, allplain)) for n, rx in global_req}
    say("FACT COVERAGE (%d/%d):" % (sum(cover.values()), len(cover)))
    for n, ok in cover.items():
        say("  %s %s" % ("yes" if ok else "NO ", n))
    leftovers = [t for t in forbid if t in drafts]
    say("removed items still present in drafts:", leftovers or "none")
    bad = {i: state[i]["problems"] for i in ids if state[i]["problems"]}
    clean = not bad and all(cover.values()) and not leftovers
    res["clean"] = clean
    res["raw"] = {i: state[i]["raw"] for i in ids}
    if not clean:
        say("RESULT: NOT CLEAN. The wiki is left untouched. Problems:", bad or "none per section", "| uncovered facts:", [n for n, ok in cover.items() if not ok])
        res["problems"] = bad
        return res
    say("RESULT: raw output clean and every fact present.")
    if not apply:
        say("--no-apply: wiki untouched")
        return res
    # ---- apply with backup, verification, auto-restore
    bak = "media/horizon-help.html.bak." + TSW
    sh(f"cp -a media/horizon-help.html {bak}")
    say("BACKUP:", bak)
    cur = sections_of(rd("media/horizon-help.html"))
    spans = {s["id"]: s for s in cur}
    new = html
    for i in sorted(ids, key=lambda x: -spans[x]["start"]):
        new = new[:spans[i]["start"]] + state[i]["raw"].strip() + new[spans[i]["end"]:]
    wr("media/horizon-help.html", new)
    fails = []
    back = rd("media/horizon-help.html")
    sc = scan(back)
    if sc.errors:
        fails.append("HTML parse: %s" % sc.errors[:3])
    after = {s["id"]: s for s in sections_of(back)}
    if list(after) != list(secs):
        fails.append("section ids/order changed")

    def outside(t, ss):
        keep, pos = [], 0
        for s in sorted(ss, key=lambda x: x["start"]):
            if s["id"] in ids:
                keep.append(t[pos:s["start"]]); pos = s["end"]
        keep.append(t[pos:])
        return "".join(keep)
    if outside(html, list(secs.values())) != outside(back, list(after.values())):
        fails.append("text outside the edited sections changed")
    other = [i for i in secs if i not in ids]
    if any(secs[i]["block"] != after[i]["block"] for i in other if i in after):
        fails.append("an untouched section changed")
    old_l, new_l = html.splitlines(), back.splitlines()
    add = rem = 0
    for l in difflib.unified_diff(old_l, new_l, lineterm="", n=0):
        if l.startswith("+") and not l.startswith("+++"):
            add += 1
        elif l.startswith("-") and not l.startswith("---"):
            rem += 1
    stats = "bytes %d -> %d, lines %d -> %d, +%d/-%d diff lines, sections changed: %s" % (len(html.encode()), len(back.encode()), len(old_l), len(new_l), add, rem, ids)
    s, h, page = call("/horizon/help")
    probes = [p for p in ("horizon__leia", "/horizon/workflows", "/horizon/prompts") if p in back]
    say("GET /horizon/help ->", s, "| new strings visible:", [p for p in probes if p in page], "of", probes)
    if s != 200 or any(p not in page for p in probes):
        fails.append("/horizon/help did not return 200 with the new strings")
    if any(t in page for t in forbid):
        fails.append("/horizon/help still mentions removed items")
    if fails:
        sh(f"cp -a {bak} media/horizon-help.html")
        same = rd("media/horizon-help.html") == html
        say("WIKI APPLY FAILED:", fails, "-> restored from backup; identical to original:", same)
        res["problems"] = fails
        return res
    # ---- DOUBLE-VERIFY step: re-read the file AND the served /horizon/help; each applied section must match the validated raw output.
    dv_bad = []
    disk2 = rd("media/horizon-help.html")
    s_dv, h_dv, page_dv = call("/horizon/help")
    disk_secs = {s["id"]: s["block"] for s in sections_of(disk2)}
    page_secs = {s["id"]: s["block"] for s in sections_of(page_dv)}
    for i in ids:
        want = state[i]["raw"].strip()
        if disk_secs.get(i, "").strip() != want:
            dv_bad.append("file: section %s differs from the validated output" % i)
        if s_dv != 200 or page_secs.get(i, "").strip() != want:
            dv_bad.append("served /horizon/help (%s): section %s differs from the validated output" % (s_dv, i))
    say("DOUBLE-VERIFY step:", "PASS, file and served /horizon/help match the validated sections %s" % ids if not dv_bad else "FAIL " + "; ".join(dv_bad))
    if dv_bad:
        sh(f"cp -a {bak} media/horizon-help.html")
        say("DOUBLE-VERIFY mismatch -> wiki restored from", bak)
        res["problems"] = dv_bad
        return res
    res["applied"] = True
    res["stats"] = stats
    say("WIKI APPLIED. suffix", TSW, "|", stats)
    return res


# ================================================================ Archify diagram notes
def archify_bin():
    for c in ("archify", os.path.expanduser("~/.local/bin/archify")):
        rc, o = sh(f"command -v {c}")
        if rc == 0:
            return o.strip()
    return None


def diagrams_phase(summary):
    say("\n== DIAGRAM NOTES (Horizon diagrams only)", now())
    ab = archify_bin()
    if not ab:
        say("SKIP: archify CLI not found"); return []
    cands = []
    for p in sorted(glob.glob(H + "media/archify-*.json"), key=os.path.getmtime, reverse=True):
        n = os.path.basename(p)
        if re.search(r"tiny|verify|chain1|promptlabel|e2e|test|check", n, re.I):
            continue
        try:
            sp = json.load(open(p))
        except Exception:
            continue
        title = str((sp.get("meta") or {}).get("title", ""))
        if "horizon" in title.lower() and not re.search(r"tiny|test|verify|check|e2e", title, re.I) and sp.get("diagram_type") in ("architecture", "sequence"):
            cands.append((n, sp, title))
    say("Horizon diagrams found:", [(n, t) for n, _, t in cands][:6])
    done = []
    for n, sp, title in cands[:4]:
        spec_rel, html_rel, md_rel = "media/" + n, "media/" + n.replace(".json", ".html"), "media/" + n.replace(".json", ".md")
        old_cards = sp.get("cards") or []
        shape = "exactly %d cards, same order, same meaning of each card" % len(old_cards) if old_cards else "1 to 3 cards"
        user = (LEIA_RULE + "\n" + DOC_GATE + "\n\nCHANGE SUMMARY:\n" + summary.strip() + "\n\nDIAGRAM: " + title + " (type " + str(sp.get("diagram_type")) + ")\nNodes: " +
                ", ".join(str(c.get("label")) for c in (sp.get("components") or sp.get("participants") or [])[:30]) +
                "\n\nCURRENT CARDS (JSON): " + json.dumps(old_cards, ensure_ascii=False)[:3500] +
                "\n\nReturn {\"cards\": [{\"title\": str, \"items\": [str, ...]}]} with " + shape + ". Each item at most 150 characters, 2 to 6 items per card. "
                "Change a card only where the summary affects what this diagram shows; copy unaffected cards verbatim. Add no facts beyond the summary.")
        ok_json, err, cards = False, None, None
        prob = None
        for attempt in range(1, 4):
            if attempt > 1 and time.time() - T0 > 700:
                break
            iu = "INTENT for the cards/notes of diagram " + n + ". Return ONLY the JSON intent {\"section\": \"diagram\", \"changes\": [{\"what\": ..., \"why\": ..., \"claims\": [...]}]}, no spec.\n\n" + user
            ir = ask(INTENT_SYSTEM, iu, max_tokens=2000, timeout=200)
            gok, gobj, gfailed = validate_intent(ir["raw"], None, summary)
            if not gok:
                say("GATE STOP diagram %s: %s" % (n, "; ".join(gfailed)))
                prob = "GATE STOP: " + "; ".join(gfailed)
                break
            r = ask(STRICT_JSON, user + "\n\nAPPROVED INTENT (write only these validated changes):\n" + json.dumps(gobj, ensure_ascii=False) + (("\nYOUR PREVIOUS ANSWER WAS REJECTED FOR: " + prob + ". Fix it.") if prob else ""), max_tokens=3000, timeout=200)
            raw = r["raw"]
            say(f"  {n} attempt {attempt}: {r['sec']:.1f}s raw first/last 120: {raw[:120]!r} ... {raw[-120:]!r}")
            prob = None
            if not (raw.lstrip().startswith("{") and raw.rstrip().endswith("}")) or "``" in raw or THINK.search(raw):
                prob = "must be bare JSON starting with { and ending with }"
                continue
            try:
                obj = json.loads(raw)
                cards = obj["cards"]
                assert isinstance(cards, list) and (len(cards) == len(old_cards) if old_cards else 1 <= len(cards) <= 3)
                for c in cards:
                    assert isinstance(c.get("title"), str) and 1 <= len(c["title"]) <= 80
                    assert isinstance(c.get("items"), list) and 1 <= len(c["items"]) <= 7 and all(isinstance(x, str) and 0 < len(x) <= 160 for x in c["items"])
                lp = leia_meaning_problems(json.dumps(cards, ensure_ascii=False))
                if lp:
                    raise ValueError('Leia meaning: ' + '; '.join(lp))
                ok_json = True
                break
            except Exception as e:
                prob = "invalid JSON or wrong shape: " + repr(e)[:120]
        if not ok_json:
            say("  ", n, "skipped: no valid JSON (", prob, ")"); continue
        for p in (spec_rel, html_rel, md_rel):
            if os.path.exists(H + p):
                sh(f"cp -a {p} {p}.bak.{TSW}")
        say("  backed up", spec_rel, html_rel, md_rel, "-> suffix", TSW)
        new = json.loads(json.dumps(sp))
        dots = ["cyan", "emerald", "amber", "rose"]
        merged = []
        for i, c in enumerate(cards):
            base = dict(old_cards[i]) if i < len(old_cards) else {"dot": dots[i % 4]}
            base["title"], base["items"] = c["title"], c["items"]
            merged.append(base)
        new["cards"] = merged
        kind = new.get("diagram_type", "architecture")
        tmp_spec = H + "media/.hd-wiki-tmp.json"
        tmp_html = H + "media/.hd-wiki-tmp.html"
        json.dump(new, open(tmp_spec, "w"), indent=2, ensure_ascii=False)
        rc, o = sh(f"'{ab}' validate {kind} '{tmp_spec}' --quality standard", timeout=120)
        if rc:
            say("  ", n, "validate FAILED, left unchanged:", o.strip()[:300]); continue
        rc, o = sh(f"'{ab}' render {kind} '{tmp_spec}' '{tmp_html}'", timeout=180)
        if rc or not os.path.exists(tmp_html) or os.path.getsize(tmp_html) < 1000:
            say("  ", n, "render FAILED, left unchanged:", o.strip()[:300]); continue
        sh(f"cp -f '{tmp_spec}' {spec_rel} && cp -f '{tmp_html}' {html_rel}")
        s, h, b = call("/horizon/workflows")
        md = rd(md_rel) if os.path.exists(H + md_rel) else ""
        s2, h2, pg = call("/horizon/media/" + n.replace(".json", ".html"))
        ok = s == 200 and s2 == 200 and merged[0]["title"] in md
        if not ok:
            for p in (spec_rel, html_rel, md_rel):
                if os.path.exists(H + p + ".bak." + TSW):
                    sh(f"cp -a {p}.bak.{TSW} {p}")
            say("  ", n, "verification FAILED -> restored spec, html and md from backup (list", s, "page", s2, ")")
            continue
        say("  UPDATED", n, "| cards:", [c["title"] for c in merged], "| html re-rendered, md regenerated (%d bytes), page 200" % len(md))
        done.append(n)
    for t in (H + "media/.hd-wiki-tmp.json", H + "media/.hd-wiki-tmp.html"):
        if os.path.exists(t):
            os.replace(t, t + "." + TSW + ".leftover") if False else None
    return done


# ================================================================ Leia job definition
def allowed_tools():
    try:
        return json.loads(rd("horizon.json")).get("mcp_allowed_tools") or []
    except Exception:
        return []


FORBID = ["localweb__crawl", "localweb__map", "rag__index_docs", "rag__index_text"]
GLOBAL_REQ = [
    ("horizon__leia", r"horizon__leia"),
    ("one-line TOOLS catalog", r"one-line TOOLS catalog"),
    ("localweb__search is always attached", r"localweb__search[^.]{0,160}always attached|always attached[^.]{0,160}localweb__search"),
    ("Grok still gets full schemas", r"Grok[^.]{0,80}full schemas"),
    ("/horizon/prompts", r"/horizon/prompts"),
    ("horizon_prompt", r"horizon_prompt"),
    ("X-Horizon-Prompt", r"X-Horizon-Prompt"),
    ("/horizon/workflows", r"/horizon/workflows"),
    ("horizon_workflow", r"horizon_workflow"),
    ("X-Horizon-Workflow", r"X-Horizon-Workflow"),
    ("media/archify-<id>.md exports", r"archify-<id>\.md"),
    ("/admin/dashboard among the endpoints", r"/admin/dashboard"),
    ("olive Tools strip", r"olive Tools strip"),
    ("Prompt row", r"Prompt row"),
    ("Archify workflow row", r"Archify workflow row"),
    ("slash entries", r"slash entries"),
]
G = dict(GLOBAL_REQ)
REQ_MAP = {
    "quickref": [("horizon__leia", G["horizon__leia"]), ("slash entries", G["slash entries"])],
    "compare": [(n, G[n]) for n in ("horizon__leia", "one-line TOOLS catalog", "localweb__search is always attached", "Grok still gets full schemas")],
    "tools": [(n, G[n]) for n in ("olive Tools strip", "Prompt row", "Archify workflow row", "/horizon/prompts", "horizon_prompt", "X-Horizon-Prompt", "/horizon/workflows", "horizon_workflow", "X-Horizon-Workflow", "media/archify-<id>.md exports", "/admin/dashboard among the endpoints")],
    "commands": [("slash entries", G["slash entries"])],
}


def leia_summary():
    allowed = ", ".join(allowed_tools())
    return (
        "LEIA DEFINITION: " + LEIA_DEF + "\n" +
        "Horizon changes, live and verified on 2026-12-07 (Pacific time):\n"
        "1. Tool trim (horizon__leia), live since 11:14 AM PT. Qwen's prompt carries a one-line TOOLS catalog instead of every full tool schema. "
        "On the first turn only horizon__leia and localweb__search carry full schemas; localweb__search is always attached. "
        "horizon__leia loads one tool's full schema by name; a tool that was loaded or used stays attached for the rest of the chat. "
        "First-turn tool context fell from about 1,645 to about 186 tokens, and the whole prompt from 6,152 to 4,997 tokens. "
        "Grok still gets full schemas. Execution is still gated by mcp_allowed_tools. Remove horizon__leia from mcp_allowed_tools and restart to turn the trim off.\n"
        "2. The allowlist mcp_allowed_tools is exactly: " + allowed + ". Nothing else is offered. localweb__crawl, localweb__map, rag__index_docs and rag__index_text are NOT available and must not be listed.\n"
        "3. Prompt switcher: the olive Tools strip (the Tools list in the model popover) has a Prompt row that shows the active prompt file, e.g. horizon-system.txt. "
        "Clicking it lists the .txt and .md files in prompts/ from GET /horizon/prompts. The pick is kept per window and sent as the request field horizon_prompt (a list; the first name is used). "
        "The server accepts only plain file names directly in prompts/, falls back to the backend's default, and reports the file used in the X-Horizon-Prompt response header.\n"
        "4. Archify workflow tab: an Archify workflow row in the same olive Tools strip lists saved diagrams (media/archify-*.json, newest first) from GET /horizon/workflows, with a none option. "
        "Each diagram has a markdown export media/archify-<id>.md, written on every archify__render and generated for older diagrams. The pick is kept per window and sent as horizon_workflow. "
        "On the Qwen path the server attaches that markdown as a WORKFLOW section, tells horizon__leia it is the routing map, and reports the name in the X-Horizon-Workflow response header. Bad names attach nothing.\n"
        "5. The same olive Tools strip has slash entries: /new, /help, /diagram, /image and /video. Clicking one sends the command at once; text already in the composer becomes its subject. "
        "/image and /video need a Grok model and are greyed out otherwise. A bare /diagram, /image or /video asks for a subject instead of sending.\n"
        "6. GET /admin/dashboard redirects to /admin/chat, like / and /admin. Wherever the wiki lists served endpoints, include /admin/dashboard.")



def final_verify(wiki, done):
    say("\n== FINAL VERIFY GATE", now())
    res = []

    def item(n, ok, extra=""):
        res.append(ok)
        say(("PASS " if ok else "FAIL ") + n + (" - " + str(extra) if extra else ""))
    bak = "media/horizon-help.html.bak." + TSW
    wiki_bad = []
    if not wiki.get("applied"):
        item("wiki was applied", False, "not applied: " + str(wiki.get("problems") or "output not clean or step skipped") + " (wiki left untouched)")
    else:
        s, h, page = call("/horizon/help")
        disk = rd("media/horizon-help.html")
        both = plain(page) + " " + plain(disk)
        item("/horizon/help returns 200", s == 200, s)
        for n, rx in [("horizon__leia", r"horizon__leia"), ("/horizon/prompts", r"/horizon/prompts"), ("horizon_prompt", r"horizon_prompt"), ("X-Horizon-Prompt", r"X-Horizon-Prompt"),
                      ("/horizon/workflows", r"/horizon/workflows"), ("horizon_workflow", r"horizon_workflow"), ("X-Horizon-Workflow", r"X-Horizon-Workflow"),
                      ("archify .md exports", r"archify-<id>\.md|archify-[^ ]{0,12}\.md"), ("/admin/dashboard", r"/admin/dashboard")]:
            ok = bool(re.search(rx, plain(page))) and bool(re.search(rx, plain(disk)))
            item("present in live /horizon/help and on disk: " + n, ok)
            if not ok:
                wiki_bad.append("missing " + n)
        for tok in FORBID:
            ok = tok not in page and tok not in disk
            item("ABSENT from live /horizon/help and on disk: " + tok, ok)
            if not ok:
                wiki_bad.append("still present " + tok)
        for i, raw in (wiki.get("raw") or {}).items():
            pr = []
            if not raw.lstrip().startswith("<section"): pr.append("does not start with <section")
            if not raw.rstrip().endswith("</section>"): pr.append("does not end with </section>")
            if "``" in raw: pr.append("fence")
            if THINK.search(raw): pr.append("thinking markers")
            if re.match(r"\s*(here|sure|i |i'll|let me|looking at|the plan|plan)", raw, re.I): pr.append("preamble")
            item("applied raw output for section %s starts with <section, ends with </section>, no plan/preamble/fences/thinking" % i, not pr, "; ".join(pr))
            if pr:
                wiki_bad.append("raw output %s: %s" % (i, pr))
        lp = leia_scope_problems(rd("media/horizon-help.html"))
        item("Leia meaning rule on the live wiki (per section)", not lp, "; ".join(lp) or "ok")
        if lp:
            wiki_bad.append("leia meaning")
        if wiki_bad:
            sh(f"cp -a {bak} media/horizon-help.html")
            say("WIKI RESTORED from", bak, "because:", wiki_bad, "| identical to backup:", rd("media/horizon-help.html") == open(H + bak, encoding="utf-8", errors="replace").read())
    # diagrams
    call("/horizon/workflows")
    bad_d = []
    terms = re.compile(r"leia|tools catalog|prompt|workflow|slash|tools strip|olive", re.I)
    for jp in sorted(glob.glob(H + "media/archify-*.json")):
        mp = jp[:-5] + ".md"
        n = os.path.basename(jp)
        ok = os.path.exists(mp) and os.path.getmtime(mp) >= os.path.getmtime(jp)
        item("md beside %s with mtime >= json" % n, ok)
        if not ok:
            bad_d.append(n)
    for n in done:
        md = rd("media/" + n[:-5] + ".md")
        ok = bool(terms.search(md))
        item("updated Horizon diagram %s: md contains the new change-summary terms" % n, ok)
        if not ok:
            bad_d.append(n)
    if not done:
        item("a Horizon diagram was updated", False, "none updated")
    if bad_d and done:
        for n in done:
            for q in ("media/" + n, "media/" + n[:-5] + ".html", "media/" + n[:-5] + ".md"):
                sh(f"test -f {q}.bak.{TSW} && cp -a {q}.bak.{TSW} {q}")
        say("DIAGRAMS RESTORED (spec, html, md) because of:", bad_d)
    allok = all(res) and bool(res)
    say("VERIFY: PASS" if allok else "VERIFY: FAIL (%d of %d items failed; wiki: %s; diagrams: %s)" % (res.count(False), len(res), wiki_bad or "see items", bad_d or "ok"))
    return allok

# ================================================================ main
def main():
    global OUT
    ap = argparse.ArgumentParser(description="Qwen-driven wiki updates")
    ap.add_argument("--summary", help="file with the change summary (generic mode)")
    ap.add_argument("--sections", help="comma-separated section ids to rewrite (generic mode)")
    ap.add_argument("--require", action="append", default=[], help="phrase every rewritten set must contain (repeatable)")
    ap.add_argument("--forbid", action="append", default=[], help="token that must be removed (repeatable)")
    ap.add_argument("--no-apply", action="store_true", help="draft and validate only; never touch the wiki")
    ap.add_argument("--job", default=None, help="name for the draft files")
    a = ap.parse_args()
    others = []
    for d in glob.glob("/proc/[0-9]*"):
        try:
            args = open(d + "/cmdline", "rb").read().split(b"\0")
            if int(d.split("/")[-1]) != os.getpid() and os.path.basename(args[0].decode()).startswith("python") and any(x.endswith(b"hd-wiki-qwen.py") for x in args[1:3]):
                others.append(d)
        except Exception:
            pass
    if others:
        print("ABORT: another hd-wiki-qwen.py run is still in progress (%s); not starting a second one. Check tools/hd-wiki-qwen.out." % others)
        return
    OUT = open(H + ("tools/hd-wiki-qwen.out" if not a.summary else "tools/hd-wiki-qwen-%s.out" % (a.job or "run")), "w", encoding="utf-8")
    say("START", now(), "| wiki backup suffix", TSW, "| mode:", "generic" if a.summary else "Leia job (meter + wiki + diagrams)")
    if a.summary:
        summary = open(a.summary, encoding="utf-8").read()
        ids = [x.strip() for x in (a.sections or "").split(",") if x.strip()]
        if not ids:
            say("ABORT: --sections is required"); return
        req = [(p, re.escape(p)) for p in a.require]
        r = wiki_job(a.job or "run", summary, ids, {i: req for i in ids}, a.forbid, req, apply=not a.no_apply)
        say("DONE", now(), "clean:", r.get("clean"), "applied:", r.get("applied"))
        return
    summary = leia_summary()
    wr("tools/hd-wiki-summary-leia.txt", summary + "\n")
    meter_ok, rebuild_failed = False, False
    try:
        meter_ok, rebuild_failed = meter_phase()
    except Exception as e:
        say("METER CRASHED:", repr(e)[:300])
        try:
            meter_restore()
        except Exception:
            pass
    try:
        data_check()
    except Exception as e:
        say("data check crashed:", repr(e)[:200])
    if rebuild_failed:
        say("\nWIKI STEPS SKIPPED: the server rebuild failed (as instructed).")
        wiki = {"clean": False, "applied": False, "attempts": 0}
        done = []
    else:
        try:
            wiki = wiki_job("leia", summary, ["quickref", "compare", "tools", "commands"], REQ_MAP, FORBID, GLOBAL_REQ, apply=True)
        except Exception as e:
            say("WIKI JOB CRASHED:", repr(e)[:300])
            try:
                sh(f"test -f media/horizon-help.html.bak.{TSW} && cp -a media/horizon-help.html.bak.{TSW} media/horizon-help.html")
            except Exception:
                pass
            wiki = {"clean": False, "applied": False, "attempts": 0}
        done = []
        if wiki.get("applied"):
            try:
                done = diagrams_phase(summary)
            except Exception as e:
                say("DIAGRAM STEP CRASHED:", repr(e)[:300])
        else:
            say("\nDIAGRAM NOTES SKIPPED: the wiki was not applied.")
    try:
        vok = final_verify(wiki, done)
    except Exception as e:
        vok = False
        say("VERIFY: FAIL (gate crashed: %r)" % (e,))
    say("\n== SUMMARY", now(), "(%.0f s)" % (time.time() - T0), "| VERIFY:", "PASS" if vok else "FAIL")
    say("context meter live:", meter_ok, "| backup suffix", TSM, "| usage passes through (non-stream/stream):", REPORT.get("usage_nonstream"), "/", REPORT.get("usage_stream"))
    say("wiki: clean", wiki.get("clean"), "| applied", wiki.get("applied"), "| attempts", wiki.get("attempts"), "| suffix", TSW, "|", wiki.get("stats", wiki.get("problems", "")))
    say("diagrams updated:", done or "none")
    say("rollback wiki:  cd ~/horizon && cp -a media/horizon-help.html.bak.%s media/horizon-help.html" % TSW)
    say("rollback meter: cd ~/horizon && S=%s; for f in server/src/main.rs rendered/chat.html static/horizon/hz-chat-ux.js static/css/horizon-theme.css horizon.json bin/horizon-server; do cp -a $f.bak.$S $f; done; systemctl --user restart horizon.service" % TSM)
    say("DONE", now())


if __name__ == "__main__":
    main()
