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
  await page.waitForSelector('#hz-tools-panel [data-hz-pick="prompt"]', { state: "attached", timeout: 10000 });
  await page.waitForTimeout(800);
  const geo = await page.evaluate(() => {
    const ta = document.querySelector('textarea[x-ref="messageInput"]').getBoundingClientRect();
    const dock = document.querySelector(".hz-composer-top");
    const msgs = document.getElementById("messagesContainer").getBoundingClientRect();
    const d = dock ? dock.getBoundingClientRect() : null;
    return { ta: [ta.top, ta.bottom], dock: d && [d.top, d.bottom], msgs: [msgs.top, msgs.bottom, msgs.height], vh: innerHeight };
  });
  console.log("GEOMETRY " + JSON.stringify(geo));
  rec("composer has the top-dock marker", !!geo.dock);
  rec("composer bounding top < message list top", geo.dock && geo.dock[0] < geo.msgs[0] && geo.ta[0] < geo.msgs[0], JSON.stringify(geo));
  rec("composer sits at the very top of the content area", geo.dock && geo.dock[0] < 5);
  rec("message list fills the rest of the window (newest messages stay visible below the bar)", geo.msgs[2] > 250 && Math.abs(geo.msgs[1] - geo.vh) < 4, JSON.stringify(geo.msgs));
  const data = (fn, arg) => page.evaluate(fn, arg);
  await data(() => { const d = window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]')); d.inputMessage = "hello top bar"; return d.sendMessage(); });
  await page.waitForTimeout(1500);
  const lastUser = () => { const b = seen[seen.length - 1] || {}; const u = (b.messages || []).filter((x) => x.role === "user").pop(); return u ? (typeof u.content === "string" ? u.content : JSON.stringify(u.content)) : ""; };
  rec("send still works", lastUser() === "hello top bar", lastUser());
  const n0 = seen.length;
  await data(() => [...document.querySelectorAll('#hz-tools-panel [data-hz-pick^="cmd:"]')].find((e) => e.textContent.includes("/help")).click());
  await page.waitForTimeout(1500);
  rec("/help slash row still fires", seen.length > n0 && lastUser() === "/help", lastUser());
  const rows = await page.$$eval("#hz-tools-panel [data-hz-pick]", (els) => els.map((e) => e.textContent.replace(/\s+/g, " ").trim()));
  console.log("STRIP " + JSON.stringify(rows));
  rec("prompt switcher and Archify workflow rows still present", rows.some((r) => /Prompt/.test(r)) && rows.some((r) => /Archify workflow/.test(r)));
  // popover direction: force the model pill visible and open it
  const setup = await data(() => {
    const d = window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]'));
    try { d.availableModels = [{ id: "Qwen4-35B-A3B-oQ4e-mtp", name: "Qwen4-35B-A3B-oQ4e-mtp" }]; d.currentModel = "Qwen4-35B-A3B-oQ4e-mtp"; } catch (e) { return false; }
    return true;
  });
  await page.waitForTimeout(600);
  const pillBox = await data(() => { const b = document.getElementById("hz-status-dot").closest("button"); const r = b.getBoundingClientRect(); return { w: r.width, h: r.height, bottom: r.bottom, top: r.top }; });
  if (setup && pillBox.w > 0) {
    await data(() => document.getElementById("hz-status-dot").closest("button").click());
    await page.waitForTimeout(900);
    const pop = await data(() => { const p = [...document.querySelectorAll(".hz-picker-row .composer-popover")].find((e) => getComputedStyle(e).display !== "none"); if (!p) return null; const r = p.getBoundingClientRect(); const pb = document.getElementById("hz-status-dot").closest("button").getBoundingClientRect(); return { top: r.top, bottom: r.bottom, pillBottom: pb.bottom, vh: innerHeight }; });
    console.log("POPOVER " + JSON.stringify(pop));
    rec("model/Tools popover opens DOWNWARD and is not cut off", pop && pop.top >= pop.pillBottom - 1 && pop.top >= 0 && pop.bottom <= pop.vh + 1, JSON.stringify(pop));
  } else {
    console.log("INFO popover direction not testable in headless (model pill hidden); non-gating");
  }
} catch (e) { rec("input-top browser test ran", false, String(e).slice(0, 300)); }
await browser.close();
console.log(failed ? "LAYOUT: FAIL (" + failed + " failed)" : "LAYOUT: PASS");
process.exit(failed ? 1 : 0);
