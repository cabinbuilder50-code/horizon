import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const BASE = "http://127.0.0.1:8091";
const label = process.argv[2] || "run";
const shot = process.argv[3] || "";
let pw = null;
for (const p of ["/home/USER/horizon/mcp/playwright/node_modules/playwright", "/home/USER/horizon/mcp/playwright/node_modules/playwright-core"]) { try { pw = require(p); break; } catch (e) {} }
if (!pw) { console.log("SKIP browser test: playwright module not found"); process.exit(0); }
let browser;
try { browser = await pw.chromium.launch({ executablePath: process.env.HZ_CHROMIUM || "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] }); }
catch (e) { console.log("SKIP browser test: " + String(e).slice(0, 200)); process.exit(0); }
const errors = [];
let result = "UNKNOWN";
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  page.on("pageerror", (e) => errors.push(String(e).slice(0, 200)));
  page.on("console", (m) => { if (m.type() === "error") errors.push("console: " + m.text().slice(0, 200)); });
  await page.route("**/v1/chat/completions", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ choices: [{ message: { role: "assistant", content: "ok" } }] }) }));
  await page.goto(BASE + "/admin/chat", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2500);
  const FRAME = '<div style="position:relative;width:100%;max-width:none;box-sizing:border-box;margin:0;background:linear-gradient(160deg,#222222 0%,#191919 100%);border-top:1px solid #78824b66;border-bottom:1px solid #78824b66;"><div class="hz-tex"></div><div style="position:relative;z-index:1;padding:12px 14px;font-size:13px;line-height:1.7;color:#c2c2b0;"><span style="color:#78824b;font-weight:700;">&#9656;</span> REPLY<br>' + Array.from({length: 40}, (_, i) => 'Qwen output line ' + (i + 1) + ' covering the conversation area.').join('<br>') + '</div></div>';
  const setup = await page.evaluate((frame) => {
    const ta = document.querySelector('textarea[x-ref="messageInput"]');
    if (!ta || !window.Alpine) return "no alpine/textarea";
    const d = window.Alpine.$data(ta);
    try {
      d.availableModels = [{ id: "Qwen4-35B-A3B-oQ4e-mtp", name: "Qwen4-35B-A3B-oQ4e-mtp" }];
      d.currentModel = "Qwen4-35B-A3B-oQ4e-mtp";
      d.messages.push({ id: "hz-menuz-u", role: "user", content: "menu overlap test" });
      d.messages.push({ id: "hz-menuz-a", role: "assistant", content: frame, model: "Qwen4-35B-A3B-oQ4e-mtp" });
    } catch (e) { return "setup error " + String(e).slice(0, 150); }
    return "ok";
  }, FRAME);
  console.log("SETUP " + setup);
  await page.waitForTimeout(1500);
  const injected = await page.evaluate((frame) => {
    const mc = document.getElementById("messagesContainer");
    const has = mc && mc.querySelector('[style*="z-index:1"], [style*="z-index: 1"]');
    if (!has && mc) { const w = document.createElement("div"); w.id = "hz-menuz-frame"; w.style.cssText = "max-width:56rem;margin:0 auto;padding:0 16px;"; w.innerHTML = frame; mc.insertBefore(w, mc.firstChild); return "dom-injected"; }
    return has ? "rendered" : "no-messages-container";
  }, FRAME);
  console.log("FRAME " + injected);
  await page.waitForTimeout(500);
  await page.evaluate(() => { const b = document.getElementById("hz-status-dot"); const btn = b && b.closest("button"); if (btn) btn.click(); });
  await page.waitForTimeout(1200);
  const res = await page.evaluate(() => {
    const pops = [...document.querySelectorAll(".hz-picker-row .composer-popover")].filter((e) => { const s = getComputedStyle(e); return s.display !== "none" && s.visibility !== "hidden"; });
    const pop = pops[0];
    if (!pop) return { err: "popover not visible" };
    const pr = pop.getBoundingClientRect();
    const frames = [...document.querySelectorAll('#messagesContainer [style*="z-index:1"], #messagesContainer [style*="z-index: 1"]')];
    const pts = [];
    for (const fy of [0.15, 0.35, 0.5, 0.7, 0.9]) for (const fx of [0.2, 0.5, 0.8]) {
      const x = pr.left + pr.width * fx, y = pr.top + pr.height * fy;
      if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) continue;
      const stack = document.elementsFromPoint(x, y);
      const iPop = stack.findIndex((e) => pop.contains(e));
      const iOut = stack.findIndex((e) => !pop.contains(e) && frames.some((f) => f.contains(e)));
      pts.push({ x: Math.round(x), y: Math.round(y), popIdx: iPop, outIdx: iOut, top: (stack[0] ? (stack[0].id ? "#" + stack[0].id : stack[0].tagName.toLowerCase() + "." + String(stack[0].className).split(" ")[0]) : "none"), menuOnTop: iPop >= 0 && (iOut < 0 || iPop < iOut), overlapsOutput: iOut >= 0 });
    }
    const chain = [];
    for (let e = pop; e && e !== document.documentElement; e = e.parentElement) {
      const s = getComputedStyle(e);
      const flags = [];
      if (s.position !== "static") flags.push("pos:" + s.position);
      if (s.zIndex !== "auto") flags.push("z:" + s.zIndex);
      if (s.transform !== "none") flags.push("transform");
      if (s.opacity !== "1") flags.push("opacity:" + s.opacity);
      if (s.order !== "0") flags.push("order:" + s.order);
      if (s.isolation === "isolate") flags.push("isolate");
      chain.push((e.id ? "#" + e.id : e.tagName.toLowerCase() + "." + String(e.className).split(" ").filter(Boolean).slice(0, 3).join(".")) + (flags.length ? " [" + flags.join(" ") + "]" : ""));
    }
    const dock = document.querySelector(".hz-composer-top");
    const ds = dock ? getComputedStyle(dock) : null;
    return { pop: { top: Math.round(pr.top), bottom: Math.round(pr.bottom), left: Math.round(pr.left), right: Math.round(pr.right), z: getComputedStyle(pop).zIndex, position: getComputedStyle(pop).position }, dock: ds && { z: ds.zIndex, order: ds.order, position: ds.position }, frames: frames.length, pts, chain };
  });
  if (shot) { try { await page.screenshot({ path: shot }); console.log("SCREENSHOT " + shot); } catch (e) {} }
  console.log("HITTEST " + label + " " + JSON.stringify(res));
  if (res.err) result = "NOMENU";
  else {
    const overlap = res.pts.filter((p) => p.overlapsOutput);
    const covered = overlap.filter((p) => !p.menuOnTop);
    if (overlap.length === 0) result = "NOOVERLAP";
    else if (covered.length === 0) result = "MENU_ON_TOP";
    else result = "MENU_COVERED(" + covered.length + "/" + overlap.length + " overlap points)";
  }
} catch (e) { console.log("browser test error: " + String(e).slice(0, 300)); result = "ERROR"; }
await browser.close();
console.log("JS_ERRORS " + errors.length + (errors.length ? " " + JSON.stringify(errors.slice(0, 5)) : ""));
console.log("RESULT " + label + ": " + result);
