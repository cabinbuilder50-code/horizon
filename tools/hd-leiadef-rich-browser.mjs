// Rich tools strip browser check + screenshot.
import { createRequire } from "node:module";
import fs from "node:fs";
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
  await page.evaluate(() => {
    const d = window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]'));
    try { d.availableModels = [{ id: "Qwen4-35B-A3B-oQ4e-mtp", name: "Qwen4-35B-A3B-oQ4e-mtp" }]; d.currentModel = "Qwen4-35B-A3B-oQ4e-mtp"; } catch (e) {}
  });
  await page.waitForTimeout(800);
  await page.evaluate(() => document.getElementById("hz-status-dot").closest("button").click());
  await page.waitForTimeout(1200);
  const info = await page.evaluate(() => {
    const rows = [...document.querySelectorAll("#hz-tools-panel [data-hz-pick]")];
    const pop = rows.length ? rows[0].closest(".composer-popover") : null;
    const pr = pop ? pop.getBoundingClientRect() : null;
    return {
      rows: rows.map((r) => ({ key: r.getAttribute("data-hz-pick"), glyph: (r.querySelector(".hz-pick-glyph") || {}).textContent, label: (r.querySelector(".hz-pick-label") || {}).textContent, value: (r.querySelector(".hz-pick-value") || {}).textContent || "", off: r.classList.contains("is-grok-only") })),
      groups: [...document.querySelectorAll("#hz-tools-panel .hz-rich-group")].map((g) => g.textContent),
      dividers: document.querySelectorAll("#hz-tools-panel .hz-rich-divider").length,
      pop: pr && { top: pr.top, left: pr.left, right: pr.right, bottom: pr.bottom, vw: innerWidth, vh: innerHeight },
      vars: (() => { const s = getComputedStyle(document.getElementById("hz-tools-panel")); return ["--hz-omarchy-bg", "--hz-omarchy-fg", "--hz-omarchy-accent", "--hz-omarchy-border", "--hz-omarchy-font"].map((v) => v + "=" + s.getPropertyValue(v).trim()).join(" "); })()
    };
  });
  console.log("ROWS " + JSON.stringify(info.rows));
  console.log("GROUPS " + JSON.stringify(info.groups) + " dividers " + info.dividers);
  console.log("VARS " + info.vars);
  const want = ["\uD83D\uDCD6", "\uD83D\uDDFA", "\u2728", "\u2753", "\uD83D\uDCCA", "\uD83D\uDCF7", "\uD83C\uDFAC"];
  rec("7 rows present", info.rows.length === 7, info.rows.length);
  rec("all 7 rows show their emoji", info.rows.length === 7 && want.every((w, i) => (info.rows[i].glyph || "").startsWith(w)), JSON.stringify(info.rows.map((r) => r.glyph)));
  rec("group labels Context and Commands + one divider", info.groups.includes("Context") && info.groups.includes("Commands") && info.dividers === 1);
  rec("current values right-aligned on Prompt and Archify rows", !!(info.rows[0] && info.rows[0].value) && !!(info.rows[1] && info.rows[1].value), JSON.stringify([info.rows[0] && info.rows[0].value, info.rows[1] && info.rows[1].value]));
  const pop = info.pop;
  rec("popover fits in the viewport", pop && pop.top >= 0 && pop.left >= 0 && pop.right <= pop.vw + 1 && pop.bottom <= pop.vh + 1, JSON.stringify(pop));
  // hover
  const help = page.locator('#hz-tools-panel [data-hz-pick^="cmd:"]', { hasText: "/help" }).first();
  const rest = await help.evaluate((el) => getComputedStyle(el).backgroundColor);
  await help.hover();
  await page.waitForTimeout(300);
  const hov = await help.evaluate((el) => getComputedStyle(el).backgroundColor + " | shadow " + getComputedStyle(el).boxShadow);
  rec("hover computed background differs from rest", hov.split(" | ")[0] !== rest, "rest " + rest + " hover " + hov);
  try { await page.locator(".composer-popover").filter({ has: page.locator("#hz-tools-panel") }).first().screenshot({ path: "/home/USER/horizon/tools/hd-richmenu.png" }); console.log("SCREENSHOT /home/USER/horizon/tools/hd-richmenu.png"); }
  catch (e) { try { await page.screenshot({ path: "/home/USER/horizon/tools/hd-richmenu.png" }); console.log("SCREENSHOT (full page) /home/USER/horizon/tools/hd-richmenu.png"); } catch (e2) { console.log("screenshot failed " + e2); } }
  // prompt row opens list
  await page.evaluate(() => document.querySelector('#hz-tools-panel [data-hz-pick="prompt"]').click());
  await page.waitForTimeout(800);
  const pm = await page.evaluate(() => { const m = document.querySelector(".hz-prompt-menu"); return m ? m.querySelectorAll(".hz-pm-item").length : 0; });
  rec("Prompt row opens its list", pm > 0, "items " + pm);
  await page.keyboard.press("Escape");
  await page.evaluate(() => document.body.click());
  // /help fires
  const n0 = seen.length;
  await page.evaluate(() => { const b = document.getElementById("hz-status-dot").closest("button"); if (!document.querySelector("#hz-tools-panel [data-hz-pick]").offsetParent) b.click(); });
  await page.waitForTimeout(600);
  await page.evaluate(() => [...document.querySelectorAll('#hz-tools-panel [data-hz-pick^="cmd:"]')].find((e) => e.textContent.includes("/help")).click());
  await page.waitForTimeout(1500);
  const b = seen[seen.length - 1] || {};
  const u = (b.messages || []).filter((x) => x.role === "user").pop();
  const txt = u ? (typeof u.content === "string" ? u.content : JSON.stringify(u.content)) : "";
  rec("/help row fires", seen.length > n0 && txt === "/help", txt);
} catch (e) { rec("rich menu browser test ran", false, String(e).slice(0, 300)); }
await browser.close();
console.log(failed ? "RICHMENU BROWSER: " + failed + " FAILED" : "RICHMENU BROWSER: ALL PASS");
process.exit(failed ? 1 : 0);
