#!/usr/bin/env bash
# hd-menuz.sh - Horizon: olive options menu (model/Tools popover) hidden under model output.
# One chain: preflight -> BEFORE headless hit-test -> backup -> CSS fix -> served check -> AFTER headless hit-test
#            -> rollback if AFTER fails -> commit ONLY static/css/horizon-theme.css -> push forgejo main (write-only token, never printed).
# Static CSS only: no restart. No wiki, no Archify. Never git add -A.
set -u
cd "$HOME/horizon" || exit 1
export TZ=America/Los_Angeles
TS=$(date +%Y%m%d-%H%M%S)
CSS=static/css/horizon-theme.css
BAK="$CSS.bak.$TS-menuz"
OUT=tools/hd-menuz.out
mkdir -p tools
exec > >(tee "$OUT") 2>&1
echo "START $(date '+%I:%M:%S %p %Z')  suffix $TS-menuz"

echo "=== PREFLIGHT: hz-postcheck --paths behaviour ==="
PC=tools/hz-postcheck.sh
if [ -f "$PC" ]; then
  grep -n 'stage()\|git commit' "$PC" | cut -c1-200
  echo "NOTE: hz-postcheck commits with its own message and 'git commit' with no pathspec (whole index); its failure paths run 'git reset -q'. => using explicit git add <file> + git commit --only <file>."
else
  echo "hz-postcheck.sh not found"
fi
echo "--- git state before ---"
git log -1 --format='HEAD %h %s'
git status --short | head -40
echo "--- staged before ---"
git diff --cached --name-only | sed 's/^/  staged: /'

echo "=== served CSS link ==="
PAGE=$(curl -s -m 15 http://127.0.0.1:8091/admin/chat)
HREF=$(printf '%s' "$PAGE" | grep -o 'href="[^"]*horizon-theme\.css[^"]*"' | head -1 | sed 's/^href="//;s/"$//')
[ -n "$HREF" ] || HREF=/admin/static/css/horizon-theme.css
echo "css href: $HREF"
printf '%s' "$PAGE" | grep -o 'class="[^"]*hz-composer-top[^"]*"' | head -2

# ---------- browser hit-test ----------
cat > tools/hd-menuz-browser.mjs <<'MJS'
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
MJS


echo "=== BEFORE ==="
node tools/hd-menuz-browser.mjs before "tools/hd-menuz-before-$TS.png"

echo "=== BACKUP ==="
cp -a "$CSS" "$BAK" && echo "backup: ~/horizon/$BAK ($(md5sum "$BAK" | cut -c1-12))" || { echo "ABORT backup failed"; exit 1; }

echo "=== EDIT ==="
if grep -q 'HZ-MENUZ BEGIN' "$CSS"; then
  echo "fix already present; not adding again"
else
  cat >> "$CSS" <<'CSSFIX'

/* HZ-MENUZ BEGIN */
/* Olive options menu (model/Tools popover) opens downward from the top-docked composer.
   The composer flex item (.hz-composer-top, order:-1) gets z-index:1 from the page-wash rule on
   .p-4.bg-surface.flex-shrink-0, the same level as the answer frame's inner layers (z-index:1).
   order:-1 puts the composer first in paint order, so the conversation paints over the popover.
   Lift the composer stacking context above the conversation. Look unchanged. */
.p-4.bg-surface.flex-shrink-0.hz-composer-top {
  position: relative;
  z-index: 100;
}
/* HZ-MENUZ END */
CSSFIX
  echo "fix appended"
fi
echo "--- diff ---"
diff -u "$BAK" "$CSS" | sed -n '1,60p'

restore() { cp -a "$BAK" "$CSS" && echo "ROLLED BACK $CSS from $BAK"; }

echo "=== SERVED CHECK ==="
SERVED=$(curl -s -m 15 "http://127.0.0.1:8091$HREF")
if printf '%s' "$SERVED" | grep -q 'HZ-MENUZ BEGIN' && printf '%s' "$SERVED" | grep -q 'z-index: 100;'; then
  echo "served CSS contains the fix (served md5 $(printf '%s' "$SERVED" | md5sum | cut -c1-12), disk md5 $(md5sum "$CSS" | cut -c1-12))"
  SERVED_OK=1
else
  echo "served CSS does NOT contain the fix"; SERVED_OK=0
fi
if ! python3 -c 'import sys; t=open(sys.argv[1],encoding="utf-8").read(); ok=t.count("{")==t.count("}"); print("brace balance:", ok, t.count("{"), t.count("}")); sys.exit(0 if ok else 1)' "$CSS"; then
  restore; echo "FINAL: CSS broken; rolled back; not committed"; exit 1
fi
if [ "$SERVED_OK" != 1 ]; then restore; echo "FINAL: served check failed; rolled back; not committed"; exit 1; fi

echo "=== AFTER ==="
node tools/hd-menuz-browser.mjs after "tools/hd-menuz-after-$TS.png"
BEFORE=$(grep '^RESULT before:' "$OUT" | tail -1)
AFTER=$(grep '^RESULT after:' "$OUT" | tail -1)
echo "BEFORE => $BEFORE"
echo "AFTER  => $AFTER"

PASS=0
case "$AFTER" in
  *MENU_ON_TOP*) PASS=1;;
esac
if [ "$PASS" != 1 ]; then
  restore
  echo "FINAL: live hit-test did not prove the menu on top; rolled back; NOT committed, NOT pushed"
  echo "rollback: cp -a ~/horizon/$BAK ~/horizon/$CSS"
  exit 1
fi


echo "=== COMMIT (only $CSS) ==="
git diff --cached --name-only > /tmp/hd-menuz-staged-before.txt
git add -- "$CSS" || { echo "git add failed; fix stays live, not committed"; exit 1; }
MSG=$(mktemp)
cat > "$MSG" <<'MSG_EOF'
Fix olive options menu hidden under model output

- Bug: the top-docked composer's stacking context (.p-4.bg-surface.flex-shrink-0.hz-composer-top, position:relative; z-index:1, flex order:-1) trapped the olive model/Tools options menu (.hz-picker-row .composer-popover, position:fixed; z-index:60) at the same level as the answer frame (z-index:1), and order:-1 made the conversation paint later, so Qwen's output covered the menu and its items were unreadable and unclickable. Raised that composer selector to z-index:100 in static/css/horizon-theme.css.
- Note: a Desktop file read was interrupted mid-assembly, which delayed this fix script and its approval card.
MSG_EOF
if git commit -q --only -F "$MSG" -- "$CSS"; then
  echo "committed $(git rev-parse --short HEAD)"
  git show --stat --format='%h %s' HEAD | cat
  echo "--- files in commit ---"
  git show --name-only --format= HEAD | sed 's/^/  /'
else
  echo "commit failed; fix stays live, not pushed"
fi
rm -f "$MSG"
echo "--- staged before / after commit ---"
sed 's/^/  before: /' /tmp/hd-menuz-staged-before.txt
git diff --cached --name-only | sed 's/^/  after:  /'
rm -f /tmp/hd-menuz-staged-before.txt
if [ "$(git show --name-only --format= HEAD)" != "$CSS" ]; then
  echo "PUSH SKIPPED: HEAD commit does not contain exactly $CSS"
  echo "DONE $(date '+%I:%M:%S %p %Z')"; exit 0
fi

echo "=== PUSH forgejo main ==="
TOKF=.secrets/forgejo-push.token
if [ -s "$TOKF" ]; then
  TOK=$(cat "$TOKF")
  REMOTE_BEFORE=$(GIT_TERMINAL_PROMPT=0 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="Authorization: token $TOK" git ls-remote forgejo refs/heads/main 2>/dev/null | awk '{print $1}')
  LOCAL=$(git rev-parse HEAD)
  if [ -n "$REMOTE_BEFORE" ]; then AHEAD=$(git rev-list --count "$REMOTE_BEFORE..HEAD" 2>/dev/null || echo "?"); else AHEAD="?"; fi
  echo "remote main before: ${REMOTE_BEFORE:0:12}  local HEAD: ${LOCAL:0:12}  local commits ahead: $AHEAD"
  if [ "$AHEAD" != "1" ]; then
    echo "PUSH SKIPPED: local is $AHEAD commit(s) ahead of remote; pushing would send other commits too"
  else
    GIT_TERMINAL_PROMPT=0 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="Authorization: token $TOK" git push --porcelain forgejo HEAD:refs/heads/main 2>&1 | sed -E 's/(token )[^ ]+/\1[REDACTED]/g'
    REMOTE_AFTER=$(GIT_TERMINAL_PROMPT=0 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="Authorization: token $TOK" git ls-remote forgejo refs/heads/main 2>/dev/null | awk '{print $1}')
    if [ "$REMOTE_AFTER" = "$LOCAL" ]; then echo "PUSH LANDED: forgejo main = ${REMOTE_AFTER:0:12}"; else echo "PUSH NOT VERIFIED: remote ${REMOTE_AFTER:0:12} local ${LOCAL:0:12}"; fi
  fi
  unset TOK
else
  echo "push token file missing; not pushed"
fi
echo "rollback: cp -a ~/horizon/$BAK ~/horizon/$CSS   (then reload the window; no restart)"
echo "DONE $(date '+%I:%M:%S %p %Z')"

