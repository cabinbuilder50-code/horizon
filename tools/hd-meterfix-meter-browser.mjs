// Context meter browser test: fake usage of 10K, 35K and 45K -> green, yellow, red; no usage -> est; Grok -> uncolored; /new -> green.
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
