// Divider + caption + top-bar layout browser check.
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
