// Browser check for the Tools-strip prompt switcher and Archify workflow rows. Two windows against the live server,
// chat API stubbed so no model is called. Proves rows sit in #hz-tools-panel, dropdowns list the server's files,
// picks are per window, and the next request carries them.
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const BASE = "http://127.0.0.1:8091";
let failed = 0;
function rec(name, ok, extra) { console.log((ok ? "PASS " : "FAIL ") + name + (extra ? " - " + extra : "")); if (!ok) failed++; }
let pw = null;
for (const p of ["/home/USER/horizon/mcp/playwright/node_modules/playwright", "/home/USER/horizon/mcp/playwright/node_modules/playwright-core"]) {
  try { pw = require(p); break; } catch (e) {}
}
if (!pw) { console.log("SKIP browser test: playwright module not found"); process.exit(0); }
let browser;
try { browser = await pw.chromium.launch({ executablePath: process.env.HZ_CHROMIUM || "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] }); }
catch (e) { console.log("SKIP browser test: " + String(e).slice(0, 200)); process.exit(0); }

async function openWindow(ctx, seen) {
  const page = await ctx.newPage();
  await page.route("**/v1/chat/completions", async (route) => {
    seen.push(JSON.parse(route.request().postData() || "{}"));
    await route.fulfill({ status: 200, contentType: "application/json", headers: { "X-Horizon-Prompt": "horizon-system.txt", "X-Horizon-Workflow": "none" },
      body: JSON.stringify({ choices: [{ message: { role: "assistant", content: "ok" } }] }) });
  });
  await page.goto(BASE + "/admin/chat", { waitUntil: "domcontentloaded" });
  await page.waitForSelector('#hz-tools-panel [data-hz-pick="prompt"]', { state: "attached", timeout: 8000 });
  return page;
}
const send = (page, m) => page.evaluate(async (m) => (await fetch("/v1/chat/completions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model: m, messages: [{ role: "user", content: "x" }] }) })).status, m);
const clickPick = (page, kind) => page.evaluate((k) => document.querySelector('#hz-tools-panel [data-hz-pick="' + k + '"]').click(), kind);
const items = (page) => page.$$eval(".hz-prompt-menu .hz-pm-item", (els) => els.map((e) => ({ t: e.textContent.trim().replace(/^\u25B8\s*/, ""), v: e.getAttribute("data-value") })));
const pickValue = (page, v) => page.evaluate((v) => [...document.querySelectorAll(".hz-prompt-menu .hz-pm-item")].find((e) => e.getAttribute("data-value") === v).click(), v);

try {
  const ctx = await browser.newContext();
  const seenA = [], seenB = [];
  const A = await openWindow(ctx, seenA);
  const B = await openWindow(ctx, seenB);
  const rows = await A.$$eval("#hz-tools-panel .hz-tools-row", (els) => els.map((e) => e.textContent.replace(/\s+/g, " ").trim()));
  console.log("TOOLS STRIP ROWS: " + JSON.stringify(rows));
  rec("prompt + workflow rows sit inside the olive Tools strip (#hz-tools-panel)", rows.some((r) => r.includes("Prompt \u00B7 horizon-system.txt")) && rows.some((r) => r.includes("Archify workflow \u00B7 none")));
  const pickRows = await A.$$eval("#hz-tools-panel [data-hz-pick]", (els) => els.map((e) => e.textContent.replace(/\s+/g, " ").trim()));
  console.log("OLIVE STRIP ENTRIES (ours, in order): " + JSON.stringify(pickRows));
  const order = pickRows.map((r) => (r.match(/(Prompt|Archify workflow|\/new|\/help|\/diagram|\/image|\/video)/) || [""])[0]);
  rec("order: Prompt, Archify workflow, /new, /help, /diagram, /image (Grok), /video (Grok)", JSON.stringify(order.slice(0, 7)) === JSON.stringify(["Prompt", "Archify workflow", "/new", "/help", "/diagram", "/image", "/video"]) && /\(Grok\)/.test(pickRows[5]) && /\(Grok\)/.test(pickRows[6]), JSON.stringify(pickRows));
  rec("the strip's existing rows are still there", rows.some((r) => /Cage speech/.test(r)), rows.length + " rows");

  await clickPick(A, "prompt");
  await A.waitForSelector(".hz-prompt-menu", { timeout: 5000 });
  const pi = await items(A);
  rec("prompt dropdown lists prompts/", pi.some((x) => x.t.includes("horizon-system.txt")) && pi.some((x) => x.v === "horizon-system.v1-original.txt") && !pi.some((x) => x.t.includes(".bak")), pi.length + " items");
  const border = await A.$eval(".hz-prompt-menu", (e) => { const s = getComputedStyle(e); return s.borderTopWidth + " " + s.borderTopStyle + " " + s.borderRadius; });
  rec("Miasma dropdown (2px solid, square)", border === "2px solid 0px", border);
  await pickValue(A, "horizon-system.v1-original.txt");
  rec("prompt pick stored in window A only", (await A.evaluate(() => sessionStorage.getItem("hz.promptFile:local"))) === "horizon-system.v1-original.txt" && (await B.evaluate(() => sessionStorage.getItem("hz.promptFile:local"))) === null);
  await A.waitForTimeout(300);
  const rowA = await A.$eval('#hz-tools-panel [data-hz-pick="prompt"]', (e) => e.textContent.trim());
  console.log("RENDERED prompt row after pick: " + rowA);
  rec("prompt row shows the picked file", rowA.includes("horizon-system.v1-original.txt"));

  await clickPick(A, "workflow");
  await A.waitForSelector(".hz-prompt-menu", { timeout: 5000 });
  const wi = await items(A);
  console.log("WORKFLOW ITEMS: " + JSON.stringify(wi.slice(0, 4)));
  rec("workflow dropdown has 'none' plus saved diagrams", wi[0] && wi[0].t === "none" && wi.length >= 2, wi.length + " items");
  const wf = wi.find((x) => x.v);
  if (wf) await pickValue(A, wf.v);
  await A.waitForTimeout(300);
  const wrow = await A.$eval('#hz-tools-panel [data-hz-pick="workflow"]', (e) => e.textContent.trim());
  console.log("RENDERED workflow row after pick: " + wrow);

  await send(A, "Qwen4-35B-A3B-oQ4e-mtp");
  const a1 = seenA[seenA.length - 1];
  rec("next message in A carries both picks", JSON.stringify(a1.horizon_prompt) === '["horizon-system.v1-original.txt"]' && wf && JSON.stringify(a1.horizon_workflow) === JSON.stringify([wf.v]), JSON.stringify([a1.horizon_prompt, a1.horizon_workflow]));
  await send(A, "xai/grok-4.7");
  const a2 = seenA[seenA.length - 1];
  rec("Grok request in A does not get the local picks", a2.horizon_prompt === undefined && a2.horizon_workflow === undefined);
  await send(B, "Qwen4-35B-A3B-oQ4e-mtp");
  const b1 = seenB[seenB.length - 1];
  rec("window B is unaffected", b1.horizon_prompt === undefined && b1.horizon_workflow === undefined);
  await clickPick(A, "workflow");
  await A.waitForSelector(".hz-prompt-menu", { timeout: 5000 });
  await pickValue(A, "");
  await send(A, "Qwen4-35B-A3B-oQ4e-mtp");
  rec("picking 'none' stops sending a workflow", seenA[seenA.length - 1].horizon_workflow === undefined);
  // slash entries: click-to-run through the normal send path
  const lastUser = (seen) => { const b = seen[seen.length - 1] || {}; const u = (b.messages || []).filter((x) => x.role === "user").pop(); return u ? (typeof u.content === "string" ? u.content : JSON.stringify(u.content)) : ""; };
  const ready = await A.evaluate(() => { const d = window.Alpine && window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]')); return !!(d && d.currentModel && d.apiKeySet); });
  if (!ready) console.log("WARN composer has no model/API key in the headless page; slash click checks may not send");
  const clickCmd = (cmd) => A.evaluate((c) => [...document.querySelectorAll('#hz-tools-panel [data-hz-pick^="cmd:"]')].find((e) => e.textContent.includes(c)).click(), cmd);
  const setInput = (v) => A.evaluate((v) => { window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]')).inputMessage = v; }, v);
  const getInput = () => A.evaluate(() => window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]')).inputMessage);
  let n0 = seenA.length;
  await clickCmd("/help"); await A.waitForTimeout(1500);
  rec("/help click sends '/help' at once", seenA.length > n0 && lastUser(seenA) === "/help", lastUser(seenA));
  n0 = seenA.length;
  await clickCmd("/diagram"); await A.waitForTimeout(800);
  rec("bare /diagram sends nothing and asks for a subject", seenA.length === n0 && (await getInput()) === "/diagram ", JSON.stringify(await getInput()));
  await setInput("browser to Horizon to Qwen");
  await clickCmd("/diagram"); await A.waitForTimeout(1500);
  rec("/diagram with composer text sends '/diagram <text>' and clears the composer", lastUser(seenA) === "/diagram browser to Horizon to Qwen" && !(await getInput()), lastUser(seenA));
  n0 = seenA.length;
  await clickCmd("/image"); await A.waitForTimeout(500);
  rec("/image greyed for a non-Grok model and does nothing", seenA.length === n0);
  await setInput("");
  n0 = seenA.length;
  await clickCmd("/new"); await A.waitForTimeout(1500);
  const newSent = seenA.length > n0 ? lastUser(seenA) : "(no chat request: handled in the page)";
  console.log("RESULT /new click: " + newSent + "; composer now " + JSON.stringify(await getInput()) + "; dividers " + (await A.$$eval(".hz-new-divider", (e) => e.length)));
} catch (e) { rec("browser test ran", false, String(e).slice(0, 300)); }
await browser.close();
console.log(failed ? "BROWSER RESULT: " + failed + " FAILED" : "BROWSER RESULT: ALL PASS");
process.exit(failed ? 1 : 0);
