#!/usr/bin/env bash
# hd-pickernew.sh - add "Create new prompt" to the prompt picker dropdown (rendered/chat.html only),
# check (read-only) that the /newprompt wizard writes the GROUND RULE, live-verify, commit only chat.html, push.
set -uo pipefail
H="$HOME/horizon"; cd "$H" || { echo "STOP: ~/horizon missing"; exit 3; }
TS="$(date +%Y%m%d-%H%M%S)"
TOKF="$H/.secrets/forgejo-push.token"
CH=rendered/chat.html
echo "==== $TS start"
redact() { python3 -c '
import sys
try: tok=open(sys.argv[1],"rb").read().strip()
except Exception: tok=b""
d=sys.stdin.buffer.read()
if tok: d=d.replace(tok,b"<redacted>")
sys.stdout.buffer.write(d)
' "$TOKF"; }
gitauth() { local tok rc; tok="$(cat "$TOKF" 2>/dev/null)"; [ -n "$tok" ] || return 97
  GIT_TERMINAL_PROMPT=0 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="Authorization: token $tok" git "$@" 2>&1 | redact; rc=${PIPESTATUS[0]}; return $rc; }
remote_main() { gitauth ls-remote forgejo refs/heads/main | awk 'NR==1{print $1}'; }

echo "== pre-state"; git log --oneline -3; git status --short
echo "pre-staged paths: $(git diff --cached --name-only | wc -l)"

echo "== ground-rule check (read-only)"
echo "docs-rules GROUND RULE lines:"; grep -n '^[[:space:]]*GROUND RULE:' prompts/horizon-docs-rules.txt | cut -c1-260
echo "newprompt.rs house_rules/assemble:"; grep -n -E 'fn house_rules|starts_with\("GROUND RULE:"\)|fn assemble|HOUSE_RULES\>' server/src/newprompt.rs | cut -c1-200
echo "newprompt.rs const GROUND (tests):"; grep -n 'const GROUND' server/src/newprompt.rs | cut -c1-200
GR_OK=no
NG="$(grep -c '^[[:space:]]*GROUND RULE:' prompts/horizon-docs-rules.txt)"
if [ "$NG" = 1 ] && grep -q 'starts_with("GROUND RULE:")' server/src/newprompt.rs && grep -q '{ground}' server/src/newprompt.rs; then GR_OK=yes; fi
echo "GROUND RULE included by wizard (source check): $GR_OK"

echo "== safety gate info (no Rust change planned)"
stat -c '%y %n' bin/horizon-server server/src/main.rs server/src/newprompt.rs | cut -c1-19,36-

CB="$CH.bak.$TS-pickernew"
cp -p "$CH" "$CB" && echo "backup: $CB" || { echo "STOP: backup failed"; exit 3; }

python3 - "$CH" <<'PY'
import sys
p=sys.argv[1]; t=open(p,encoding="utf-8").read()
assert "Create new prompt" not in t, "already present"
anchor='    var n = document.createElement("div"); n.className = "hz-pm-note"; n.textContent = "This window only. Applies from your next message."; menu.appendChild(n);\n'
assert t.count(anchor)==1, "anchor count %d"%t.count(anchor)
fn_anchor='  function buildMenu(anchor, headText, items, current, onPick) {\n'
assert t.count(fn_anchor)==1, "buildMenu anchor"
fn='''  /* HZ-PICKER-NEW BEGIN: "Create new prompt" at the bottom of the prompt picker; sends /newprompt through the normal send path. */
  function startNewPrompt() {
    var d = chatScope(), ta = document.querySelector('textarea[x-ref="messageInput"]');
    if (!d || !ta || typeof d.sendMessage !== "function") { toast("Composer not ready"); return; }
    if (d.isCurrentChatStreaming && d.isCurrentChatStreaming()) { toast("Wait for the current reply to finish"); return; }
    if (String(d.inputMessage || "").trim()) { toast("Composer has unsent text: send or clear it, then choose Create new prompt again (nothing was sent)."); return; }
    d.inputMessage = "/newprompt";
    Promise.resolve(d.sendMessage()).catch(function () {});
  }
  /* HZ-PICKER-NEW END */
'''
t=t.replace(fn_anchor, fn+fn_anchor)
item='''    if (headText.indexOf("PROMPT FILE") === 0) {
      var cn = document.createElement("button");
      cn.type = "button";
      cn.className = "hz-pm-item hz-pm-create";
      cn.setAttribute("data-hz-create-prompt", "1");
      cn.setAttribute("title", "Start the /newprompt wizard: answer a few questions and save a new prompt file");
      cn.textContent = "  + Create new prompt";
      cn.addEventListener("click", function (ev) { ev.preventDefault(); ev.stopPropagation(); closeMenu(); startNewPrompt(); });
      menu.insertBefore(cn, n);
    }
'''
t=t.replace(anchor, anchor+item)
open(p,"w",encoding="utf-8").write(t)
print("chat.html edited")
PY
if [ $? != 0 ]; then echo "EDIT FAILED; restoring"; cp -p "$CB" "$CH"; exit 3; fi

python3 - "$CH" <<'PY' > /tmp/hz-pickernew-check.js
import sys
t=open(sys.argv[1],encoding="utf-8").read()
i=t.index("HZ-PICKER-NEW BEGIN")
s=t.rfind("<script",0,i); s=t.index(">",s)+1; e=t.index("<\/script>",i)
sys.stdout.write(t[s:e])
PY
NODE="$HOME/.local/share/mise/installs/node/latest/bin/node"; [ -x "$NODE" ] || NODE="$(command -v node || true)"
JS_OK=yes
if [ -n "$NODE" ] && [ -x "$NODE" ]; then "$NODE" --check /tmp/hz-pickernew-check.js && echo "JS syntax: OK" || { echo "JS syntax: FAIL"; JS_OK=no; }; else echo "JS syntax: node not found, skipped"; fi
rm -f /tmp/hz-pickernew-check.js

OK=yes; [ "$JS_OK" = yes ] || OK=no
PB="$(mktemp)"; CODE="$(curl -s -o "$PB" -w '%{http_code}' http://127.0.0.1:8091/admin/chat)"
N="$(grep -c 'Create new prompt' "$PB")"
echo "served /admin/chat HTTP $CODE; 'Create new prompt' occurrences: $N"
[ "$CODE" = 200 ] && [ "$N" -ge 1 ] || OK=no
rm -f "$PB"

echo "== headless browser test"
BT="$(mktemp --suffix=.mjs)"
cat > "$BT" <<'MJS'
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const BASE = "http://127.0.0.1:8091";
let pw = null;
for (const p of ["/home/USER/horizon/mcp/playwright/node_modules/playwright", "/home/USER/horizon/mcp/playwright/node_modules/playwright-core"]) { try { pw = require(p); break; } catch (e) {} }
if (!pw) { console.log("BROWSER SKIP: playwright module not found"); process.exit(3); }
let browser;
try { browser = await pw.chromium.launch({ executablePath: process.env.HZ_CHROMIUM || "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] }); }
catch (e) { console.log("BROWSER SKIP: " + String(e).slice(0, 200)); process.exit(3); }
let rc = 1;
try {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e).slice(0, 160)));
  await page.goto(BASE + "/admin/chat", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3000);
  await page.click(".composer-pill", { timeout: 8000 });
  await page.waitForTimeout(800);
  const row = page.locator('#hz-tools-panel [data-hz-pick="prompt"]').first();
  await row.click({ timeout: 8000 });
  await page.waitForTimeout(1200);
  const menu = await page.evaluate(() => {
    const m = document.querySelector(".hz-prompt-menu");
    if (!m) return { open: false };
    const kids = [...m.children].map((k) => (k.className + "").split(" ")[0] + ":" + (k.textContent || "").trim().slice(0, 40));
    return { open: true, head: (m.querySelector(".hz-pm-head") || {}).textContent, kids };
  });
  console.log("MENU " + JSON.stringify(menu));
  const item = page.locator('.hz-prompt-menu [data-hz-create-prompt="1"]');
  const cnt = await item.count();
  console.log("CREATE ITEM count " + cnt);
  if (cnt < 1) throw new Error("Create new prompt item not in menu");
  await item.first().click({ timeout: 8000 });
  let found = false, txt = "";
  for (let i = 0; i < 30; i++) {
    await page.waitForTimeout(500);
    txt = await page.evaluate(() => { const mc = document.getElementById("messagesContainer") || document.body; return mc.innerText || ""; });
    if (/New prompt\s*\u00B7\s*question 1 of/.test(txt) && /Name:/.test(txt)) { found = true; break; }
  }
  const menuGone = await page.evaluate(() => !document.querySelector(".hz-prompt-menu"));
  const composer = await page.evaluate(() => { const ta = document.querySelector('textarea[x-ref="messageInput"]'); return ta ? ta.value : "(no textarea)"; });
  const line = (txt.split("\n").filter((l) => /New prompt|Name:/.test(l)).slice(0, 4)).join(" | ");
  console.log("WIZARD found=" + found + " menuClosed=" + menuGone + " composerAfter=" + JSON.stringify(composer) + " text: " + line.slice(0, 300));
  if (errors.length) console.log("PAGE ERRORS: " + errors.slice(0, 3).join(" || "));
  rc = found ? 0 : 1;
} catch (e) { console.log("BROWSER ERROR: " + String(e).slice(0, 300)); rc = 1; }
await browser.close();
process.exit(rc);
MJS
if [ -n "$NODE" ] && [ -x "$NODE" ]; then "$NODE" "$BT"; BRC=$?; else BRC=3; fi
rm -f "$BT"
echo "browser test exit $BRC (0 wizard started, 1 failed, 3 skipped)"
[ "$BRC" = 0 ] || OK=no

if [ "$OK" != yes ]; then
  cp -p "$CB" "$CH"
  echo "ROLLBACK: restored $CH from $CB; nothing committed, nothing pushed."
  git status --short -- "$CH"
  exit 4
fi
echo "verification PASSED"
git diff --stat -- "$CH"

git add -- "$CH"
git commit -q --only -m "Prompt picker: add a 'Create new prompt' item at the bottom of the PROMPT FILE dropdown; clicking it closes the menu and sends /newprompt through the normal send path to start the wizard" -- "$CH" || { echo "commit failed"; git reset -q -- "$CH"; exit 5; }
CM="$(git rev-parse --short HEAD)"; echo "committed $CM: $(git show --stat --format= HEAD | tr '\n' ' ')"
gitauth push forgejo main; PRC=$?
gitauth fetch forgejo >/dev/null
RM="$(remote_main)"; LH="$(git rev-parse HEAD)"
echo "push exit $PRC; HEAD ${LH:0:7}; remote main ${RM:0:7}; left-right $(git rev-list --left-right --count HEAD...forgejo/main)"
echo "== end status"; git status --short
