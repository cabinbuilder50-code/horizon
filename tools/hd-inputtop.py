#!/usr/bin/env python3
"""Move the chat composer (input bar, model pill, olive Tools strip) from the bottom of /admin/chat to the TOP.
CSS flex order (no DOM move) + a marker class on the Input Area; popovers forced to open downward; 'Jump to latest'
button moved below the bar. Backups .bak.<ts>-inputtop of chat.html, hz-chat-ux.js and horizon-theme.css; browser test;
auto-restore on failure. Static files only: no rebuild, no restart. Output: tools/hd-inputtop.out. Never deletes anything."""
import json, os, re, subprocess, sys, time, urllib.request, urllib.error
os.environ["TZ"] = "America/Los_Angeles"
time.tzset()
H = os.environ.get("HD_HOME", "/home/USER/horizon/")
URL = "http://127.0.0.1:8091"
TS = time.strftime("%Y%m%d-%H%M%S") + "-inputtop"
FILES = ["rendered/chat.html", "static/horizon/hz-chat-ux.js", "static/css/horizon-theme.css"]
OUT = None
CSS_BEGIN, CSS_END = "/* HZ-INPUT-TOP BEGIN */", "/* HZ-INPUT-TOP END */"
CSS = r'''/* HZ-INPUT-TOP BEGIN */
/* Composer (Input Area: textarea, send, attachments, model pill, olive Tools strip) sits ABOVE the conversation. */
.hz-composer-top {
  order: -1;
  border-bottom: 2px solid var(--hz-border, #595959);
}
/* 'Jump to latest' used to float above the bar; now it floats just below it. */
.hz-composer-top > .absolute.flex.justify-center {
  top: calc(100% + 0.5rem) !important;
}
/* HZ-INPUT-TOP END */'''
MJS = r'''import { createRequire } from "node:module";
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
'''


def say(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    if OUT:
        OUT.write(s + "\n"); OUT.flush()


def sh(cmd, timeout=300):
    p = subprocess.run(cmd, cwd=H, shell=True, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + p.stderr


def rd(rel):
    return open(H + rel, encoding="utf-8", errors="replace").read()


def wr(rel, t):
    open(H + rel, "w", encoding="utf-8").write(t)


def restore():
    for f in FILES:
        sh(f"cp -a {f}.bak.{TS} {f}")
    say("RESTORED", FILES)


def patch_chat(t, ver):
    if "hz-composer-top" in t:
        say("chat.html already has the marker; keeping it")
    else:
        t, n = re.subn(r'(<!-- Input Area -->\s*<div class="p-4 bg-surface flex-shrink-0 relative)(")', r"\1 hz-composer-top\2", t)
        if n != 1:
            raise SystemExit(f"ABORT chat.html: Input Area anchor found {n} times")
    t, a = re.subn(r"horizon-theme\.css\?v=[0-9A-Za-z_-]+", "horizon-theme.css?v=" + ver, t)
    t, b = re.subn(r"hz-chat-ux\.js\?v=[0-9A-Za-z_-]+", "hz-chat-ux.js?v=" + ver, t)
    if a != 1 or b != 1:
        raise SystemExit(f"ABORT chat.html cache-bust css {a} ux {b}")
    return t


def patch_ux(t):
    if "hz-composer-top" in t:
        return t, "already patched"
    a = "    var openUp = spaceAbove >= Math.min(natural, 8 * rem) || spaceAbove >= spaceBelow;\n"
    b = "      openUp = spaceAbove >= spaceBelow;\n"
    if t.count(a) != 1 or t.count(b) != 1:
        return t, "anchors not found (popovers rely on the existing fit logic, which opens downward when there is no room above)"
    t = t.replace(a, '    var topDock = !!document.querySelector(".hz-composer-top");\n    var openUp = topDock ? false : (spaceAbove >= Math.min(natural, 8 * rem) || spaceAbove >= spaceBelow);\n')
    t = t.replace(b, "      openUp = topDock ? false : spaceAbove >= spaceBelow;\n")
    return t, "patched: popovers always open downward when the composer is docked at the top"


def patch_css(t):
    if CSS_BEGIN in t:
        a = t.index(CSS_BEGIN); b = t.index(CSS_END, a) + len(CSS_END)
        return t[:a] + CSS + t[b:]
    return t.rstrip("\n") + "\n\n" + CSS + "\n"


def main():
    global OUT
    OUT = open(H + "tools/hd-inputtop.out", "w", encoding="utf-8")
    say("START", time.strftime("%I:%M:%S %p %Z"), "suffix", TS)
    for f in FILES:
        rc, o = sh(f"cp -a {f} {f}.bak.{TS}")
        if rc:
            say("ABORT backup", f, o); return
    if os.path.exists(H + "tools/hd-inputtop-browser.mjs"):
        sh(f"cp -a tools/hd-inputtop-browser.mjs tools/hd-inputtop-browser.mjs.bak.{TS}")
    say("BACKUPS ok:", ", ".join(f + ".bak." + TS for f in FILES))
    try:
        wr("tools/hd-inputtop-browser.mjs", MJS)
        wr("rendered/chat.html", patch_chat(rd("rendered/chat.html"), time.strftime("%Y%m%d-%H%M%S")))
        u, note = patch_ux(rd("static/horizon/hz-chat-ux.js"))
        wr("static/horizon/hz-chat-ux.js", u)
        say("hz-chat-ux.js:", note)
        wr("static/css/horizon-theme.css", patch_css(rd("static/css/horizon-theme.css")))
    except SystemExit as e:
        say(str(e)); restore(); say("LAYOUT: FAIL (patch aborted, nothing changed)"); return
    try:
        s = urllib.request.urlopen(URL + "/admin/chat", timeout=15)
        page = s.read().decode("utf-8", "replace")
        ok = s.status == 200 and "hz-composer-top" in page
        m = re.search(r'href="([^"]*horizon-theme\.css[^"]*)"', page)
        href = m.group(1) if m else "/admin/static/css/horizon-theme.css"
        if href.startswith("/"):
            href = URL + href
        s2 = urllib.request.urlopen(href, timeout=15).read().decode()
        ok = ok and ".hz-composer-top" in s2
    except Exception as e:
        ok = False; say("serve check error", repr(e))
    say("served page has the dock marker + css:", ok)
    if not ok:
        restore(); say("LAYOUT: FAIL (served files wrong; restored)"); return
    rc, o = sh("node tools/hd-inputtop-browser.mjs", timeout=300)
    say(o.strip()[-3500:])
    if rc and "SKIP" not in o:
        restore(); say("LAYOUT: FAIL, restored from", TS); return
    if "SKIP" in o:
        say("LAYOUT: not browser-proven (no Chromium/Playwright); change kept, markers verified in the served files")
    say("DONE. rollback: cd ~/horizon && S=%s; for f in %s; do cp -a $f.bak.$S $f; done  (then Ctrl+Shift+R; no restart needed)" % (TS, " ".join(FILES)))


if __name__ == "__main__":
    main()
