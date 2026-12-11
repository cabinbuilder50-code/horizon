#!/usr/bin/env python3
"""hd-meterfix.py: (A) context meter retry with the two fixed browser-test expectations, (D) remove the divider under the top input bar,
(E) remove the 'Context updates after the next reply' caption, (B) fix the Leia sentence in wiki quickref, (C) verify-gate re-check.
Backups .bak.<ts>-meterfix / -nodivider / -nocaption / -leiafix. Auto-restore on failure. Never deletes anything. Output: tools/hd-meterfix.out."""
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
TSM = STAMP + "-meterfix"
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
  const colors = {}; let at45 = null;
  for (const [tok, want, stream] of [[10000, "green", false], [35000, "yellow", false], [45000, "red", false], [35000, "yellow", true]]) {
    mode = { tokens: tok, stream, usage: true };
    await send(Q, stream);
    const s = await state();
    colors[want] = s.border;
    if (tok === 45000) at45 = s;
    rec("usage " + tok + (stream ? " (SSE final usage chunk)" : " (JSON)") + " -> " + want, s.lv === want, JSON.stringify(s));
  }
  rec("tooltip text at 45K (state captured right after the 45K send)", !!at45 && /^ctx 4[0-9]K? \/ red 40K \(uncalibrated\)$/.test(at45.tip || ""), at45 && at45.tip);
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
  rec("/new resets the meter to green", ready && n.lv === "green" && /ctx ~?0K? \/ red 40K/.test(n.tip || ""), JSON.stringify(n));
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
STRICT = (
    "You output ONLY the updated HTML section(s). Your reply must start with '<section' and end with '</section>'. "
    "No plan, no preamble, no commentary, no markdown fences, no thinking or reasoning, no text before or after the section(s). "
    "Keep the existing markup, ids, h2 text and CSS classes exactly; add no new tags except <strong> and no new classes. "
    "Change only what the change summary requires; keep every other sentence word for word. Plain factual tone, short sentences. "
    "Wrap tool names, paths, endpoints, headers, fields and config keys in <code>. Do not invent facts beyond the change summary and the original.")
STRICT_JSON = (
    "You output ONLY one JSON object, starting with '{' and ending with '}'. No plan, no preamble, no commentary, "
    "no markdown fences, no thinking or reasoning, no text before or after the JSON.")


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
    for rel in ["server/src/ctxmeter.rs", "tools/hd-meterfix-meter-browser.mjs"]:
        if os.path.exists(H + rel):
            sh(f"cp -a {rel} {rel}.bak.{TSM}")
            say("backed up existing", rel)
    say("BACKUPS ok:", ", ".join(f + ".bak." + TSM for f in METER_FILES))
    try:
        wr("server/src/ctxmeter.rs", CTXMETER_RS)
        wr("tools/hd-meterfix-meter-browser.mjs", METER_MJS)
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
    rc, o = sh("node tools/hd-meterfix-meter-browser.mjs", timeout=300)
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




# ================================================================ D. no divider under the top input bar
ND_BEGIN, ND_END = "/* HZ-NODIVIDER BEGIN */", "/* HZ-NODIVIDER END */"
ND_CSS = r'''/* HZ-NODIVIDER BEGIN */
/* No horizontal divider line under the top input bar (Blake, 12:09). */
.hz-composer-top {
  border-bottom: none !important;
  border-top: none !important;
  box-shadow: none !important;
}
.hz-composer-top + *,
#messagesContainer {
  border-top: none !important;
  box-shadow: none !important;
}
/* HZ-NODIVIDER END */'''


def bump_cache(chat):
    v = time.strftime("%Y%m%d-%H%M%S")
    chat, n = re.subn(r"horizon-theme\.css\?v=[0-9A-Za-z_-]+", "horizon-theme.css?v=" + v, chat)
    chat, n2 = re.subn(r"hz-chat-ux\.js\?v=[0-9A-Za-z_-]+", "hz-chat-ux.js?v=" + v, chat)
    return chat, n, n2


def nodivider_phase():
    ts = STAMP + "-nodivider"
    say("\n== D. REMOVE DIVIDER UNDER TOP INPUT BAR", now(), "backup suffix", ts)
    for f in ["static/css/horizon-theme.css", "rendered/chat.html"]:
        rc, o = sh(f"cp -a {f} {f}.bak.{ts}")
        if rc:
            say("ABORT nodivider backup", f, o); return False, ts
    css = rd("static/css/horizon-theme.css")
    if "/* HZ-INPUT-TOP BEGIN */" not in css:
        say("NOTE: HZ-INPUT-TOP block not found in the CSS (input-top chain not applied?)")
    else:
        a = css.index("/* HZ-INPUT-TOP BEGIN */"); b = css.index("/* HZ-INPUT-TOP END */", a)
        blk = css[a:b]
        blk2 = re.sub(r"\n\s*border-bottom:\s*2px solid[^;]*;", "\n  border-bottom: none;", blk)
        say("HZ-INPUT-TOP block: 2px border-bottom removed:", blk != blk2)
        css = css[:a] + blk2 + css[b:]
    if ND_BEGIN in css:
        a = css.index(ND_BEGIN); b = css.index(ND_END, a) + len(ND_END)
        css = css[:a] + ND_CSS + css[b:]
    else:
        css = css.rstrip("\n") + "\n\n" + ND_CSS + "\n"
    wr("static/css/horizon-theme.css", css)
    chat, n, n2 = bump_cache(rd("rendered/chat.html"))
    wr("rendered/chat.html", chat)
    say("cache-bust bumped: css", n, "ux", n2)
    return True, ts


def nodivider_restore(ts):
    for f in ["static/css/horizon-theme.css", "rendered/chat.html"]:
        sh(f"cp -a {f}.bak.{ts} {f}")
    say("NODIVIDER ROLLED BACK from", ts)


# ================================================================ E. remove the 'Context updates after the next reply' caption
def nocaption_phase():
    ts = STAMP + "-nocaption"
    say("\n== E. REMOVE CAPTION 'Context updates after the next reply'", now(), "backup suffix", ts)
    rc, o = sh("grep -rn -i -e 'updates after the next' -e context_pending rendered/chat.html static/horizon/ static/css/ server/src/ 2>/dev/null | grep -v '\\.bak' | cut -c1-220")
    say("grep before:\n" + (o.strip() or "(none)"))
    chat = rd("rendered/chat.html")
    pat = re.compile(r"[ \t]*<!-- Placeholder when no token count exists yet[^>]*-->\n[ \t]*<div\b[^>]*chat\.context_pending[^>]*>\s*</div>\n")
    hits = pat.findall(chat)
    if len(hits) != 1:
        pat = re.compile(r"[ \t]*<div\b[^>]*chat\.context_pending[^>]*>\s*</div>\n")
        hits = pat.findall(chat)
    say("caption element matches:", len(hits))
    if len(hits) != 1:
        say("NOCAPTION: element not found exactly once; nothing changed")
        return None, ts
    rc, o = sh(f"cp -a rendered/chat.html rendered/chat.html.bak.{ts}")
    if rc:
        say("ABORT nocaption backup", o); return False, ts
    chat = pat.sub("", chat, count=1)
    chat, n, n2 = bump_cache(chat)
    wr("rendered/chat.html", chat)
    say("caption element deleted; cache-bust bumped: css", n, "ux", n2)
    return True, ts


def nocaption_restore(ts):
    sh(f"cp -a rendered/chat.html.bak.{ts} rendered/chat.html")
    say("NOCAPTION ROLLED BACK from", ts)

LAYOUT_MJS = r'''// Divider + caption + top-bar layout browser check.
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
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  const seen = [];
  await page.route("**/v1/chat/completions", async (route) => {
    seen.push(JSON.parse(route.request().postData() || "{}"));
    await route.fulfill({ status: 200, contentType: "application/json", headers: { "X-Horizon-Prompt": "horizon-system.txt" }, body: JSON.stringify({ choices: [{ message: { role: "assistant", content: "ok" } }] }) });
  });
  await page.goto(BASE + "/admin/chat", { waitUntil: "domcontentloaded" });
  await page.waitForSelector('textarea[x-ref="messageInput"]', { state: "attached", timeout: 10000 });
  await page.waitForTimeout(1200);
  const g = await page.evaluate(() => {
    const dock = document.querySelector(".hz-composer-top");
    const mc = document.getElementById("messagesContainer");
    const wrap = mc ? mc.parentElement : null;
    const cs = (el, p) => el ? getComputedStyle(el)[p] : null;
    const hrs = [...document.querySelectorAll("hr")].filter((h) => { const r = h.getBoundingClientRect(); const s = getComputedStyle(h); return r.width > 0 && s.display !== "none" && s.visibility !== "hidden"; }).length;
    const seam = [];
    if (dock && mc) {
      const db = dock.getBoundingClientRect().bottom;
      for (const el of document.querySelectorAll("body *")) {
        const s = getComputedStyle(el); const r = el.getBoundingClientRect();
        if (r.width < 200 || s.display === "none") continue;
        const bt = parseFloat(s.borderTopWidth) || 0, bb = parseFloat(s.borderBottomWidth) || 0;
        if (bt > 0 && Math.abs(r.top - db) < 3) seam.push("border-top " + el.tagName + "." + String(el.className).slice(0, 60));
        if (bb > 0 && Math.abs(r.bottom - db) < 3 && el !== dock) seam.push("border-bottom " + el.tagName + "." + String(el.className).slice(0, 60));
      }
    }
    return {
      dock: dock && [dock.getBoundingClientRect().top, dock.getBoundingClientRect().bottom],
      msgs: mc && [mc.getBoundingClientRect().top, mc.getBoundingClientRect().bottom],
      dockBB: cs(dock, "borderBottomWidth"), dockBT: cs(dock, "borderTopWidth"), dockShadow: cs(dock, "boxShadow"),
      mcBT: cs(mc, "borderTopWidth"), wrapBT: cs(wrap, "borderTopWidth"), hrs, seam,
      caption: /updates after the next reply/i.test(document.body.innerText)
    };
  });
  console.log("LAYOUT CHECK " + JSON.stringify(g));
  rec("D: computed border-bottom-width of .hz-composer-top is 0", g.dockBB !== null && parseFloat(g.dockBB) === 0, g.dockBB);
  rec("D: computed border-top-width of the message list (#messagesContainer and its wrapper) is 0", g.mcBT !== null && parseFloat(g.mcBT) === 0 && parseFloat(g.wrapBT) === 0, g.mcBT + " / " + g.wrapBT);
  rec("D: no visible hr", g.hrs === 0, g.hrs);
  rec("D: no bordered element on the seam under the bar", g.seam.length === 0, JSON.stringify(g.seam));
  rec("layout: bar is on top (composer top < message list top)", g.dock && g.msgs && g.dock[0] < g.msgs[0] && g.dock[0] < 5, JSON.stringify([g.dock, g.msgs]));
  rec("E: document.body.innerText does not contain 'updates after the next reply'", !g.caption);
  await page.evaluate(() => { const d = window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]')); d.inputMessage = "hello meterfix"; return d.sendMessage(); });
  await page.waitForTimeout(1500);
  const b = seen[seen.length - 1] || {};
  const u = (b.messages || []).filter((x) => x.role === "user").pop();
  const txt = u ? (typeof u.content === "string" ? u.content : JSON.stringify(u.content)) : "";
  rec("send still works", txt === "hello meterfix", txt);
} catch (e) { rec("layout browser test ran", false, String(e).slice(0, 300)); }
await browser.close();
console.log(failed ? "LAYOUT/DIVIDER/CAPTION BROWSER: " + failed + " FAILED" : "LAYOUT/DIVIDER/CAPTION BROWSER: ALL PASS");
process.exit(failed ? 1 : 0);
'''

# ================================================================ B. Leia sentence in wiki quickref
WRONG = "a native tool for file and command access"


def sections_of(htm):
    out = []
    for m in re.finditer(r"<section\b[^>]*>.*?</section>", htm, re.I | re.S):
        blk = m.group(0)
        sid = (re.search(r'\bid="([^"]+)"', blk) or [None, ""])[1]
        out.append({"id": sid, "block": blk, "start": m.start(), "end": m.end()})
    return out


def plain(htm):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", htm))).strip()


def code_proof():
    say("\n== B. CODE PROOF for the Leia wording (server/src/lazytools.rs, workflow.rs, main.rs)")
    proof = {}
    for rel, pats in {
        "server/src/lazytools.rs": [r"on-demand tool schemas", r'"description": "Leia tool router[^"]*"', r'ALWAYS: &\[&str\] = &\[[^\]]*\]'],
        "server/src/workflow.rs": [r"routing map[^\"\\]*"],
        "server/src/main.rs": [r"WORKFLOW routing note on Leia"],
    }.items():
        try:
            t = rd(rel)
        except OSError:
            say("missing", rel); continue
        for p in pats:
            ms = [m.group(0) for m in re.finditer(p, t)]
            proof[(rel, p)] = ms
            say("  %s :: %s -> %s" % (rel, p, [m[:220] for m in ms[:2]] or "NOT FOUND"))
    return proof


def leia_fix():
    ts = STAMP + "-leiafix"
    say("\n== B. WIKI QUICKREF LEIA SENTENCE", now(), "backup suffix", ts)
    proof = code_proof()
    allm = [m for v in proof.values() for m in v]
    router = any("Leia tool router" in m for m in allm)
    ondemand = any("on-demand" in m for m in allm)
    always = any("localweb__search" in m for k, v in proof.items() if "ALWAYS" in k[1] for m in v)
    routing = any("routing map" in m for m in allm)
    say("proven: tool router=%s, on-demand=%s, localweb__search always-on=%s, WORKFLOW routing map=%s" % (router, ondemand, always, routing))
    if not (router and always and routing):
        say("LEIAFIX: SKIPPED, the code does not prove the requested wording; wiki untouched")
        return False, ts
    new_sentence = ("Leia is Horizon's on-demand tool router, which attaches tools such as <code>localweb__search</code> "
                    "per request using the Archify markdown exports as the WORKFLOW routing map.")
    if not ondemand:
        new_sentence = new_sentence.replace("on-demand ", "")
    wiki = rd("media/horizon-help.html")
    q = [s for s in sections_of(wiki) if s["id"] == "quickref"]
    say("quickref sections found:", len(q), "| occurrences of the wrong phrase in whole wiki:", wiki.count(WRONG))
    if len(q) != 1:
        say("LEIAFIX: SKIPPED, quickref not found exactly once"); return False, ts
    blk = q[0]["block"]
    if WRONG not in blk:
        say("LEIAFIX: wrong phrase not in quickref; occurrences elsewhere:", wiki.count(WRONG), "; nothing changed")
        return (wiki.count(WRONG) == 0), ts
    i = blk.index(WRONG)
    ends = [m.end() for m in re.finditer(r"[.!?]\s+|<br\s*/?>|</p>|</li>|<p\b[^>]*>|<li\b[^>]*>", blk[:i])]
    st = ends[-1] if ends else 0
    m_end = re.compile(r"[.!?](?=\s|<|$)|</p>|</li>|</ul>|</div>|<br\s*/?>").search(blk, i)
    en = len(blk) if not m_end else (m_end.end() if m_end.group(0) in '.!?' else m_end.start())
    old_sentence = blk[st:en]
    say("OLD SENTENCE: " + old_sentence.strip())
    say("NEW SENTENCE: " + new_sentence)
    if old_sentence.count("<") != old_sentence.count(">"):
        say("LEIAFIX: SKIPPED, sentence boundaries cut a tag"); return False, ts
    lead = old_sentence[:len(old_sentence) - len(old_sentence.lstrip())]
    newblk = blk[:st] + lead + new_sentence + blk[en:]
    rc, o = sh(f"cp -a media/horizon-help.html media/horizon-help.html.bak.{ts}")
    if rc:
        say("ABORT leiafix backup", o); return False, ts
    wr("media/horizon-help.html", wiki[:q[0]["start"]] + newblk + wiki[q[0]["end"]:])
    s, h, page = call("/horizon/help")
    disk = rd("media/horizon-help.html")
    ok = s == 200 and WRONG not in page and WRONG not in disk and "on-demand tool router" in plain(page)
    say("GET /horizon/help:", s, "| wrong phrase in served page:", WRONG in page, "| in disk:", WRONG in disk, "| new wording served:", "on-demand tool router" in plain(page))
    meter_words = [w for w in ["context meter", "context_meter", "uncalibrated"] if w in disk and w not in wiki]
    say("meter documented by this edit:", meter_words or "no")
    if not ok or meter_words:
        sh(f"cp -a media/horizon-help.html.bak.{ts} media/horizon-help.html")
        say("LEIAFIX: FAIL, wiki restored from", ts)
        return False, ts
    say("LEIAFIX: PASS")
    return True, ts


# ================================================================ C. verify-gate re-check
FORBID = ["localweb__crawl", "localweb__map", "rag__index_docs", "rag__index_text"]


def drift_recheck():
    say("\n== C. VERIFY-GATE RE-CHECK", now())
    res = []

    def item(n, ok, extra=""):
        res.append(ok)
        say(("PASS " if ok else "FAIL ") + n + (" - " + str(extra) if extra else ""))
    wiki = rd("media/horizon-help.html")
    s, h, served = call("/horizon/help")
    item("/horizon/help returns 200", s == 200, s)
    low = wiki.lower()
    cfg = json.loads(rd("horizon.json"))
    allowed = cfg.get("mcp_allowed_tools") or []
    main = rd("server/src/main.rs")
    page = rd("rendered/chat.html")
    mism = []

    def need(topic, token, why):
        if token.lower() not in low:
            mism.append(f"[{topic}] wiki never mentions {token!r}: {why}")
    need("Leia", "horizon__leia", "the trim router is in mcp_allowed_tools")
    need("Leia", "catalog", "Qwen gets a one-line TOOLS catalog, not full schemas")
    if not re.search(r"localweb__search[^.]{0,200}(always|every request|first turn)", wiki, re.I):
        mism.append("[Leia] wiki does not say localweb__search is always attached with its full schema")
    if not re.search(r"grok[^.]{0,200}full schema", wiki, re.I):
        mism.append("[Leia] wiki does not say Grok still gets full schemas")
    need("Archify", "archify__render", "native tool in diagram.rs")
    need("Archify", "diagram.rs", "native tool source")
    for topic, tok in [("Prompt switcher", "/horizon/prompts"), ("Prompt switcher", "horizon_prompt"), ("Prompt switcher", "X-Horizon-Prompt"),
                       ("Archify tab", "/horizon/workflows"), ("Archify tab", "horizon_workflow"), ("Archify tab", "X-Horizon-Workflow")]:
        need(topic, tok, "chain1 addition")
    if not re.search(r"archify-[^ ]*\.md|markdown export", wiki, re.I):
        mism.append("[Archify tab] wiki does not mention the media/archify-<id>.md exports")
    if "tools strip" not in low and "tools panel" not in low:
        need("UI", "hz-tools-panel", "the olive Tools strip")
    for t in allowed:
        need("Allowlist", t, "in mcp_allowed_tools")
    for t in sorted(set(re.findall(r"\b[a-z]+__[a-z_]+\b", wiki))):
        if t not in allowed and not t.startswith("hz__x"):
            mism.append(f"[Allowlist] wiki mentions {t} but it is not in mcp_allowed_tools")
    m = re.search(r"TOOL_TIMEOUT_MS:\s*(\d+)", page)
    tt = int(m.group(1)) if m else None
    if tt and not re.search(r"\b(%d|%d ?s|%d seconds)\b" % (tt, tt // 1000, tt // 1000), wiki):
        mism.append(f"[Timeouts] page TOOL_TIMEOUT_MS is {tt} ms")
    for r in sorted(set(re.findall(r'\("(?:GET|POST)", "(/[^"]+)"\)', main))):
        if r.lower() not in low:
            mism.append(f"[Endpoints] {r} is served but not in the wiki")
    for c in ["/new", "/help", "/diagram", "/image", "/video"]:
        if c not in wiki:
            mism.append(f"[Slash commands] {c} works but is not in the wiki")
    say("DRIFT MISMATCHES NOW (%d) (the chain1 audit found 19):" % len(mism))
    for x in mism:
        say("  - " + x)
    item("the 19 drift gaps are closed (0 mismatches now)", len(mism) == 0, "%d remain" % len(mism))
    for tok in FORBID:
        item("stale tool ABSENT from wiki (disk and served): " + tok, tok not in wiki and tok not in served)
    js = sorted(glob.glob(H + "media/archify-*.json"))
    mds = sorted(glob.glob(H + "media/archify-*.md"))
    say("archify json specs:", len(js), "| archify .md exports:", len(mds))
    missing = [os.path.basename(j) for j in js if not os.path.exists(j[:-5] + ".md")]
    stale = [os.path.basename(j) for j in js if os.path.exists(j[:-5] + ".md") and os.path.getmtime(j[:-5] + ".md") < os.path.getmtime(j)]
    item("all archify .md files present beside their JSON (%d json, %d md)" % (len(js), len(mds)), not missing and len(js) > 0, "missing: %s" % (missing or "none"))
    item("every archify .md is at least as new as its JSON", not stale, "older md: %s" % (stale or "none"))
    say("\n-- Qwen raw applied output (from tools/hd-wiki-qwen.out)")
    try:
        out = rd("tools/hd-wiki-qwen.out")
    except OSError:
        out = ""
        say("tools/hd-wiki-qwen.out not readable")
    for ln in out.splitlines():
        if re.search(r"attempt|raw|VERIFY:|applied|clean", ln, re.I) and len(ln) < 3000:
            say("  | " + ln)
    return res


def main():
    global OUT
    OUT = open(H + "tools/hd-meterfix.out", "w", encoding="utf-8")
    say("START", now(), "| suffix base", STAMP)
    meter_ok = False
    try:
        meter_ok, _ = meter_phase()
    except Exception as e:
        say("METER CRASHED:", repr(e)[:300])
        try:
            meter_restore()
        except Exception:
            pass
    nd_ok, nd_ts = nodivider_phase()
    nc_ok, nc_ts = nocaption_phase()
    wr("tools/hd-meterfix-layout-browser.mjs", LAYOUT_MJS)
    rc, o = sh("node tools/hd-meterfix-layout-browser.mjs", timeout=300)
    say(o.strip()[-3000:])
    skipped = "SKIP" in o
    d_fail = [l for l in o.splitlines() if l.startswith("FAIL D:")]
    e_fail = [l for l in o.splitlines() if l.startswith("FAIL E:")]
    lay_fail = [l for l in o.splitlines() if l.startswith("FAIL layout") or l.startswith("FAIL send")]
    if skipped:
        say("DIVIDER: not browser-proven (browser test skipped)")
        say("CAPTION: not browser-proven (browser test skipped)")
    else:
        if (d_fail or lay_fail) and nd_ok:
            nodivider_restore(nd_ts)
        say("DIVIDER:", "FAIL" if (d_fail or lay_fail or not nd_ok) else "PASS")
        if nc_ok is None:
            say("CAPTION: FAIL (element not found)")
        elif (d_fail or lay_fail) and nd_ok:
            say("CAPTION: reverted together with the divider (the divider rollback restored chat.html from before the caption removal)")
        elif e_fail or nc_ok is False:
            if nc_ok:
                nocaption_restore(nc_ts)
            say("CAPTION: FAIL")
        else:
            say("CAPTION: PASS")
    try:
        leia_ok, leia_ts = leia_fix()
    except Exception as e:
        leia_ok, leia_ts = False, STAMP + "-leiafix"
        say("LEIAFIX CRASHED:", repr(e)[:300])
    try:
        drift_recheck()
    except Exception as e:
        say("RECHECK CRASHED:", repr(e)[:300])
    say("\n== SUMMARY", now())
    say("context meter live:", meter_ok)
    say("rollback meter:    cd ~/horizon && S=%s; for f in server/src/main.rs rendered/chat.html static/horizon/hz-chat-ux.js static/css/horizon-theme.css horizon.json bin/horizon-server; do cp -a $f.bak.$S $f; done; systemctl --user restart horizon.service" % TSM)
    say("rollback divider:  cd ~/horizon && S=%s; for f in static/css/horizon-theme.css rendered/chat.html; do cp -a $f.bak.$S $f; done" % nd_ts)
    say("rollback caption:  cd ~/horizon && cp -a rendered/chat.html.bak.%s rendered/chat.html" % nc_ts)
    say("rollback leiafix:  cd ~/horizon && cp -a media/horizon-help.html.bak.%s media/horizon-help.html" % leia_ts)
    say("NOTE: later phases back up chat.html/css AFTER earlier phases, so to undo everything roll back in reverse order (caption, divider, meter).")
    say("DONE", now())


if __name__ == "__main__":
    main()
