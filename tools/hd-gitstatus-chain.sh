#!/usr/bin/env bash
# hd-gitstatus-chain: add hz__git_status (shared hz tool), prove it, update /help wiki, commit only our files, push.
# Backups: <file>.bak.<ts>-gitstatus. Auto-rollback on any failure before the commit. Never prints tokens.
set -u
H=/home/USER/horizon
cd "$H" || exit 2
TS=$(date +%Y%m%d-%H%M%S)
OUT=$H/tools/hd-gitstatus-chain.out
T=$(mktemp -d)
exec > >(tee "$OUT") 2>&1
CODE_FILES="tools/hz-dev-mcp.py horizon.json prompts/horizon-system.txt prompts/grok-system.txt static/horizon/hz-chat-ux.js"
ROADMAP=media/add-model-roadmap.html
ROADMAP_NEW=0
WIKI=media/horizon-help.html
CHAT=rendered/chat.html
FORGEJO_URL=http://<DESKTOP_LAN_IP>:3300/blake/horizon
RESTARTED=0
echo "== hd-gitstatus-chain $TS =="
echo "service: $(systemctl --user is-active horizon.service)  HEAD: $(git rev-parse --short HEAD)"

health() { curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:8091/health; }
wait_up() { i=0; while [ $i -lt 30 ]; do [ "$(health)" = "200" ] && return 0; sleep 1; i=$((i+1)); done; return 1; }

rollback() {
  echo "-- ROLLBACK --"
  for f in $CODE_FILES $WIKI; do
    if [ -f "$f.bak.$TS-gitstatus" ]; then cp -a "$f.bak.$TS-gitstatus" "$f" && echo "restored $f"; fi
  done
  if [ "$ROADMAP_NEW" = "1" ]; then rm -f $ROADMAP && echo "removed $ROADMAP"; fi
  python3 - <<'PYRB'
p = "/home/USER/horizon/rendered/chat.html"
new = '<a href="http://<DESKTOP_LAN_IP>:3300/blake/horizon" target="_blank" rel="noopener"'
old = '<a :href="updateAvailable && releaseUrl ? releaseUrl : \'https://github.com/jundot/omlx\'" target="_blank"'
t = open(p, encoding="utf-8").read()
if t.count(new) == 1:
    t = t.replace(new, old, 1)
    t = t.replace("hz-chat-ux.js?v=20261207-addmodel", "hz-chat-ux.js?v=20261207-123244")
    open(p, "w", encoding="utf-8").write(t); print("reverted our chat.html edits (other edits kept)")
PYRB
  if [ "$RESTARTED" = "1" ]; then
    systemctl --user restart horizon.service; wait_up && echo "service back up after rollback (health 200)" || echo "WARNING: service not healthy after rollback"
  fi
}
fail() { echo "FAIL: $1"; rollback; echo "RESULT: FAILED, rolled back, wiki untouched, nothing committed"; exit 1; }

[ "$(systemctl --user is-active horizon.service)" = "active" ] || { echo "service not active; abort before any edit"; exit 3; }
for f in $CODE_FILES; do [ -f "$f" ] || { echo "missing $f; abort"; exit 3; }; done

echo "== 1. backups =="
for f in $CODE_FILES $CHAT; do cp -a "$f" "$f.bak.$TS-gitstatus" && echo "backup $f.bak.$TS-gitstatus"; done
FC=$(curl -s -m 8 -o /dev/null -w '%{http_code}' http://<DESKTOP_LAN_IP>:3300/api/healthz); echo "Forgejo on :3300 /api/healthz -> HTTP $FC"
[ "$FC" = "200" ] || { echo "Forgejo does not answer on 3300; abort before edits"; for f in $CODE_FILES $CHAT; do rm -f "$f.bak.$TS-gitstatus"; done; exit 3; }
echo "Forgejo repo page (unauthenticated, private repo may redirect/404) -> HTTP $(curl -s -m 8 -o /dev/null -w '%{http_code}' $FORGEJO_URL)"

echo "== 2. edits (tool, allow-list, prompt catalogs) =="
python3 - <<'PYEOF' || fail "edit step"
import json, sys
R = "/home/USER/horizon/"
def rd(p): return open(R + p, encoding="utf-8").read()
def wr(p, t): open(R + p, "w", encoding="utf-8").write(t)

# --- tools/hz-dev-mcp.py ---
t = rd("tools/hz-dev-mcp.py")
assert "t_git_status" not in t, "already patched"
func = '''GIT_ENV = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_PAGER="cat", LC_ALL="C")
GIT_HIDE = (".secrets", "grok.key", ".horizon")


def _git(*args):
    p = subprocess.run(["git", "--no-pager", *args], cwd=ROOT, capture_output=True, text=True, timeout=10, env=GIT_ENV)
    return p.returncode, p.stdout.strip("\\n"), p.stderr.strip()


def _git_lines(text, cap):
    lines = [l for l in text.splitlines() if not any(h in l for h in GIT_HIDE)]
    more = len(lines) - cap
    lines = lines[:cap]
    if more > 0:
        lines.append(f"... {more} more")
    return lines


def t_git_status(a):
    """Read-only. Fixed git argv only: status, diff, rev-parse, log, rev-list on local refs. No fetch, no network, no writes."""
    try:
        out = []
        rc, branch, _ = _git("rev-parse", "--abbrev-ref", "HEAD")
        out.append(f"BRANCH: {branch if rc == 0 else '?'}")
        rc, st, er = _git("status", "--short")
        sl = _git_lines(st, 60) if rc == 0 else [f"error: {er[:120]}"]
        out.append(f"STATUS (git status --short): {'clean' if not sl else str(len(sl)) + ' lines'}")
        out += ["  " + l for l in sl]
        rc, nm, er = _git("diff", "--name-only")
        nl = _git_lines(nm, 40) if rc == 0 else [f"error: {er[:120]}"]
        out.append(f"DIFF NAMES (git diff --name-only): {'none' if not nl else str(len(nl))}")
        out += ["  " + l for l in nl]
        rc, ds, er = _git("diff", "--stat")
        out.append("DIFF STAT: " + ((ds.splitlines() or ["no unstaged changes"])[-1] if rc == 0 else f"error: {er[:120]}"))
        rc, lg, er = _git("log", "-1", "--format=%h %ci %s")
        out.append("LAST COMMIT: " + (lg if rc == 0 else f"error: {er[:120]}"))
        rc, ab, er = _git("rev-list", "--left-right", "--count", "HEAD...refs/remotes/forgejo/main")
        if rc == 0 and len(ab.split()) == 2:
            x, y = ab.split()
            out.append(f"FORGEJO main (local refs, no fetch): ahead {x}, behind {y}")
        else:
            out.append("FORGEJO main: ref refs/remotes/forgejo/main not found locally (no fetch done)")
        text = "\\n".join(out)
    except subprocess.TimeoutExpired:
        return "git timed out after 10s"
    except FileNotFoundError:
        return "git not found on PATH"
    if len(text.encode("utf-8")) > 4000:
        text = text.encode("utf-8")[:3950].decode("utf-8", "ignore") + "\\n... truncated at ~4 KB"
    return text


'''
a1 = "def S(props, req):"
assert t.count(a1) == 1
t = t.replace(a1, func + a1, 1)
a2 = "     S({}, []), t_status),\n]"
assert t.count(a2) == 1
entry = '     S({}, []), t_status),\n    ("git_status", "Read-only git state of ~/horizon: git status --short, changed file names, diff summary, last commit, and ahead/behind vs forgejo/main (local refs only, no fetch, no network). Takes no arguments. Output is capped near 4 KB.",\n     S({}, []), t_git_status),\n]'
t = t.replace(a2, entry, 1)
wr("tools/hz-dev-mcp.py", t)

# --- horizon.json (allow-list, text insert keeps formatting) ---
j = rd("horizon.json")
assert '"hz__git_status"' not in j
b = '    "hz__status",\n'
assert j.count(b) == 1
j = j.replace(b, b + '    "hz__git_status",\n', 1)
json.loads(j)
wr("horizon.json", j)

# --- prompts ---
p = rd("prompts/horizon-system.txt")
c = "hz__status: service state, /health and recent log lines.\n"
assert p.count(c) == 1
p = p.replace(c, c + "hz__git_status: read-only git state of ~/horizon (changed and untracked files, diff summary, last commit, ahead/behind forgejo/main; no fetch).\n", 1)
l = "hz__check, hz__status)"
if p.count(l) == 1:
    p = p.replace(l, "hz__check, hz__status, hz__git_status)", 1)
else:
    print("note: horizon-system.txt list phrase count", p.count(l), "(left as is)")
wr("prompts/horizon-system.txt", p)

g = rd("prompts/grok-system.txt")
assert g.count(l) == 1, "grok list phrase count %d" % g.count(l)
g = g.replace(l, "hz__check, hz__status, hz__git_status)", 1)
wr("prompts/grok-system.txt", g)
c = rd("rendered/chat.html")
oldh = '<a :href="updateAvailable && releaseUrl ? releaseUrl : \'https://github.com/jundot/omlx\'" target="_blank"'
assert c.count(oldh) == 1, "version link anchor count %d" % c.count(oldh)
c = c.replace(oldh, '<a href="http://<DESKTOP_LAN_IP>:3300/blake/horizon" target="_blank" rel="noopener"', 1)
vold = "hz-chat-ux.js?v=20261207-123244"
assert c.count(vold) == 1, "hz-chat-ux.js script tag count %d" % c.count(vold)
c = c.replace(vold, "hz-chat-ux.js?v=20261207-addmodel", 1)
wr("rendered/chat.html", c)
u = rd("static/horizon/hz-chat-ux.js")
assert "addmodel" not in u
ua = '    { id: "temporary", label: "Temporary chat"'
assert u.count(ua) == 1, "temporary anchor %d" % u.count(ua)
entry = """    { id: "addmodel", label: "Add new model", icon: "plus", show: function () { return true; }, run: function () { var a = document.createElement("a"); a.href = "/horizon/media/add-model-roadmap.html"; a.target = "_blank"; a.rel = "noopener"; a.style.display = "none"; document.body.appendChild(a); a.click(); a.remove(); } },
"""
u = u.replace(ua, entry + ua, 1)
ia = "  var ICONS = {\n"
assert u.count(ia) == 1, "ICONS anchor %d" % u.count(ia)
icon = """    plus: '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"></path><path d="M12 5v14"></path></svg>',
"""
u = u.replace(ia, ia + icon, 1)
wr("static/horizon/hz-chat-ux.js", u)
print("edits ok")
PYEOF
python3 -m py_compile tools/hz-dev-mcp.py || fail "py_compile"
rm -rf tools/__pycache__ 2>/dev/null
if [ -e $ROADMAP ]; then cp -a $ROADMAP $ROADMAP.bak.$TS-gitstatus; else ROADMAP_NEW=1; fi
cat > $ROADMAP <<'HTMLEOF'
<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ROADMAP: Add a model (plan, not yet proven live)</title>
<style>
html{background:#191919}
body{margin:0;padding:28px 18px 60px;color:#c2c2b0;font-family:'JetBrainsMono Nerd Font',ui-monospace,Menlo,monospace;font-size:13px;line-height:1.55}
main{max-width:760px;margin:0 auto}
.tag{display:inline-block;padding:2px 8px;border:1px solid #c9a554;color:#c9a554;letter-spacing:.14em;font-size:11px}
h1{font-size:18px;margin:14px 0 4px;color:#c2c2b0;letter-spacing:.04em}
.sub{color:#8a8f6a;margin:0 0 18px}
.warn{border-left:2px solid #c9a554;background:#191919cc;padding:8px 12px;margin:14px 0;color:#c9a554}
.step{border-left:2px solid #78824b;background:#1f1f1c;padding:10px 14px;margin:14px 0}
.step h2{margin:0 0 6px;font-size:13px;color:#78824b;letter-spacing:.12em;text-transform:uppercase}
code,pre{font-family:inherit;background:#191919;color:#c2c2b0;border:1px solid #2e2e28}
code{padding:0 4px}
pre{padding:8px 10px;white-space:pre-wrap;word-break:break-word;margin:8px 0;border-left:2px solid #78824b}
a{color:#78824b}
a:hover{color:#c2c2b0}
.btn{display:inline-block;padding:5px 12px;border:1px solid #78824b;text-decoration:none;margin:4px 8px 4px 0}
.muted{color:#8a8f6a}
b{color:#c2c2b0}
</style></head><body><main>
<span class="tag">ROADMAP &middot; A PLAN, NOT PROVEN LIVE</span>
<h1>Add a model to Horizon</h1>
<p class="sub">Five steps. Nothing here is automated yet, and Horizon has no add-model button that writes settings.</p>
<div class="warn">This page is a roadmap. It is deliberately not in the /horizon/help wiki, which records only what has been proven live. Horizon never writes oMLX settings: the oMLX bot owns them.</div>

<div class="step"><h2>1. Pick the model</h2>
On the Studio, oMLX loads and manages the local models, so a local model is chosen and loaded in the oMLX admin, not in Horizon. For a cloud model, choose the id from that provider's model list.
<div><a class="btn" href="http://<STUDIO_LAN_IP>:8000/admin" target="_blank" rel="noopener">Open Studio oMLX admin (new tab)</a></div></div>

<div class="step"><h2>2. Set its endpoint</h2>
Local: Horizon sends every model id that does not start with <code>xai/</code> to one upstream, Studio oMLX at <code>http://<STUDIO_LAN_IP>:8000/v1</code> (set by <code>HORIZON_UPSTREAM</code>, default <code><STUDIO_LAN_IP>:8000</code>). A second local endpoint is not built yet.<br>
Cloud: the only cloud backend today is <code>backends.xai</code> in <code>horizon.json</code> (<code>base_url</code> <code>https://api.x.ai/v1</code>, key read from a key file; never paste a key into the chat). Other cloud backends are not built yet.</div>

<div class="step"><h2>3. Test the connection</h2>
The model's id should appear in the endpoint's model list:
<pre>curl -s http://<STUDIO_LAN_IP>:8000/v1/models
curl -s http://127.0.0.1:8091/v1/models</pre>
The first is Studio oMLX itself, the second is what Horizon offers in the model menu. If the first needs a key, check it in the oMLX admin. Stop here if the id is missing.</div>

<div class="step"><h2>4. Register it in horizon.json</h2>
Back up first, then edit <code>~/horizon/horizon.json</code>. Horizon re-reads it on every request, so no restart is needed for these keys.
<pre>cp -a ~/horizon/horizon.json ~/horizon/horizon.json.bak.$(date +%Y%m%d-%H%M%S)</pre>
<b>Cloud model:</b> add its id to <code>backends.xai.models</code>.<br>
<b>Default:</b> <code>default_model</code> (local) or <code>backends.xai.default_model</code>.<br>
<b>Size limits:</b> <code>prompt_body_caps</code> per backend: <code>context_tokens</code>, <code>fraction</code>, <code>max_tokens</code> (for Qwen today 65536, 0.10, 6553).<br>
<b>Context meter:</b> <code>context_meter</code> <code>yellow_tokens</code>, <code>red_tokens</code> and <code>calibrated</code> (today 32768, 40960, uncalibrated). Set these from the new model's real context size, about half and about two thirds of it.</div>

<div class="step"><h2>5. Verify it responds</h2>
Pick the model in the chat, send a short message such as "say hi", then check the log:
<pre>tail -n 40 ~/horizon/horizon.log | grep -E "CHAT model=|upstream|502"</pre>
Look for a <code>CHAT model=&lt;id&gt;</code> line and no upstream error. If it fails, restore the backup from step 4.</div>

<p class="muted">Back to <a href="/admin/chat">Horizon chat</a></p>
</main></body></html>
HTMLEOF
echo "wrote $ROADMAP ($(wc -c < $ROADMAP) bytes)"
python3 -c "import json;json.load(open('horizon.json'))" || fail "horizon.json invalid"

echo "== 3. direct per-call test of the tool (same stdio path Horizon spawns) =="
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"git_status","arguments":{}}}' | python3 tools/hz-dev-mcp.py > $T/direct.json 2> $T/direct.err
python3 - $T/direct.json <<'PYEOF' || fail "direct tool test"
import json, sys
for line in open(sys.argv[1]):
    m = json.loads(line)
    if m.get("id") == 2:
        r = m["result"]
        assert not r["isError"], r
        txt = r["content"][0]["text"]
        assert "LAST COMMIT:" in txt and "FORGEJO main" in txt, txt[:300]
        print("direct ok, bytes:", len(txt.encode()))
        sys.exit(0)
sys.exit(1)
PYEOF

echo "== 4. restart: Horizon caches the local tool list after the first listing, so a restart is required to offer the new tool =="
systemctl --user restart horizon.service; RESTARTED=1
wait_up || fail "service not healthy after restart"
echo "service: $(systemctl --user is-active horizon.service) health: $(health)"

echo "== 5. live tests on 127.0.0.1:8091 =="
curl -sS -m 30 http://127.0.0.1:8091/v1/mcp/tools -o $T/tools.json || fail "GET /v1/mcp/tools"
python3 - $T/tools.json <<'PYEOF' || fail "tool not offered in /v1/mcp/tools"
import json, sys
v = json.load(open(sys.argv[1]))
hz = [t for t in v["tools"] if t["name"].startswith("hz__")]
print("offered hz__ tools:", ", ".join(sorted(t["name"] for t in hz)))
g = [t for t in v["tools"] if t["name"] == "hz__git_status"]
assert g, "hz__git_status missing from offered list"
t = g[0]
print("hz__git_status allowed:", t.get("horizon_allowed"), "| has parameters:", "parameters" in t, "| has inputSchema:", "inputSchema" in t)
assert t.get("horizon_allowed") is True
PYEOF
curl -sS -m 40 -X POST -H 'Content-Type: application/json' -d '{"tool_name":"hz__git_status","arguments":{}}' http://127.0.0.1:8091/v1/mcp/execute -o $T/exec.json || fail "POST execute hz__git_status"
python3 - $T/exec.json <<'PYEOF' || fail "execute result"
import json, sys
v = json.load(open(sys.argv[1]))
r = v["result"]
assert not r.get("isError"), r
txt = r["content"][0]["text"]
assert "LAST COMMIT:" in txt
print("execute ok, bytes:", len(txt.encode()), "(<= 4096:", len(txt.encode()) <= 4096, ")")
print("--- first lines ---")
print("\n".join(txt.splitlines()[:14]))
PYEOF
echo "-- Qwen path: Leia load + gate --"
curl -sS -m 30 -X POST -H 'Content-Type: application/json' -d '{"tool_name":"horizon__leia","arguments":{"name":"hz__git_status"}}' http://127.0.0.1:8091/v1/mcp/execute -o $T/leia.json || fail "Leia call"
python3 - $T/leia.json <<'PYEOF' || fail "Leia did not load hz__git_status"
import json, sys
r = json.load(open(sys.argv[1]))["result"]
txt = r["content"][0]["text"]
assert not r.get("isError") and txt.startswith("Loaded hz__git_status"), txt[:200]
print("Leia (Qwen router):", txt.splitlines()[0])
PYEOF
echo "Qwen prompt catalog lines naming it: $(grep -c 'hz__git_status: read-only git state' prompts/horizon-system.txt)"
echo "Grok prompt lines naming it: $(grep -c 'hz__git_status' prompts/grok-system.txt)"
echo "-- Grok path: structure checks (no real Grok call) --"
python3 - <<'PYEOF' || fail "backend path check"
import re
src = open("/home/USER/horizon/server/src/main.rs", encoding="utf-8").read().split("\n")
trim = [i + 1 for i, l in enumerate(src) if "lazytools::trim(" in l]
grok_ret = [i + 1 for i, l in enumerate(src) if "return grok_chat(" in l]
print("lazytools::trim (Qwen-only trimming) at main.rs line(s)", trim, "; Grok branch returns at line(s)", grok_ret)
assert trim and grok_ret and min(trim) > max(grok_ret), "Leia trim is not confined to the local path"
print("Grok branch returns before Leia trim: Grok receives the full allowed tool list, which now includes hz__git_status")
for f in ("grok.rs", "xresp.rs", "chat.rs"):
    s = open("/home/USER/horizon/server/src/" + f, encoding="utf-8").read()
    print(f, "references mcp_allowed_tools/mcp_narrow:", len(re.findall(r"mcp_allowed_tools|mcp_narrow", s)))
PYEOF
echo "-- chat page tool source (read-only grep) --"
grep -n 'mcp/tools' rendered/chat.html | cut -c1-160 | head -4
echo "-- version link: served page --"
curl -sS -m 20 http://127.0.0.1:8091/admin/chat -o $T/chat.html || fail "GET /admin/chat"
echo "served page bytes: $(wc -c < $T/chat.html)"
echo "Forgejo href occurrences: $(grep -c 'href="http://<DESKTOP_LAN_IP>:3300/blake/horizon"' $T/chat.html)"
echo "github.com/jundot/omlx occurrences: $(grep -c 'github.com/jundot/omlx' $T/chat.html)"
[ "$(grep -c 'href="http://<DESKTOP_LAN_IP>:3300/blake/horizon"' $T/chat.html)" -ge 1 ] || fail "served page lacks the Forgejo version link"
[ "$(grep -c 'github.com/jundot/omlx' $T/chat.html)" = "0" ] || fail "served page still links oMLX GitHub"
grep -n -B1 -A6 'href="http://<DESKTOP_LAN_IP>:3300/blake/horizon"' $T/chat.html | cut -c1-140 | head -12
echo "-- Add new model item + roadmap page --"
RC=$(curl -sS -m 15 -o $T/road.html -w '%{http_code}' http://127.0.0.1:8091/horizon/media/add-model-roadmap.html); echo "GET /horizon/media/add-model-roadmap.html -> HTTP $RC, ROADMAP label lines: $(grep -c 'ROADMAP' $T/road.html)"
[ "$RC" = "200" ] && [ "$(grep -c 'A PLAN, NOT PROVEN LIVE' $T/road.html)" -ge 1 ] || fail "roadmap page not served"
curl -sS -m 15 http://127.0.0.1:8091/admin/static/horizon/hz-chat-ux.js -o $T/ux.js || fail "GET hz-chat-ux.js"
echo "served hz-chat-ux.js: Add new model item lines: $(grep -c 'Add new model' $T/ux.js), roadmap link lines: $(grep -c '/horizon/media/add-model-roadmap.html' $T/ux.js)"
[ "$(grep -c 'Add new model' $T/ux.js)" -ge 1 ] && [ "$(grep -c '/horizon/media/add-model-roadmap.html' $T/ux.js)" -ge 1 ] || fail "served JS lacks the menu item"
echo "served /admin/chat loads hz-chat-ux.js with the new version tag: $(grep -c 'hz-chat-ux.js?v=20261207-addmodel' $T/chat.html)"
echo "-- headless browser (best effort, not a rollback trigger) --"
cat > $T/pw.mjs <<'PWEOF'
import { createRequire } from "node:module";
const req = createRequire("/home/USER/horizon/mcp/playwright/");
let pw; try { pw = req("playwright-core"); } catch (e) { try { pw = req("playwright"); } catch (e2) { console.log("BROWSER SKIP: no playwright module"); process.exit(0); } }
const b = await pw.chromium.launch({ executablePath: "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] });
const ctx = await b.newContext();
const page = await ctx.newPage();
await page.goto("http://127.0.0.1:8091/admin/chat", { waitUntil: "domcontentloaded", timeout: 20000 });
await page.waitForSelector("#hz-tools-panel", { state: "attached", timeout: 15000 });
await page.waitForTimeout(2500);
const item = page.locator('#hz-tools-panel [data-hz-tool="addmodel"]');
console.log("menu item in DOM:", await item.count(), "| text:", (await item.first().innerText().catch(() => "?")).trim());
const pill = page.locator("#hz-tools-panel").locator("xpath=ancestor::*[contains(@class,'composer-menu')][1]").locator("button").first();
try { await pill.click({ timeout: 4000 }); await page.waitForTimeout(600); } catch (e) { console.log("could not open the menu by click:", String(e.message).split("
")[0]); }
console.log("menu item visible after opening:", await item.first().isVisible().catch(() => false));
const popup = ctx.waitForEvent("page", { timeout: 8000 }).catch(() => null);
await item.first().evaluate((el) => el.click());
const pg = await popup;
if (pg) { await pg.waitForLoadState("domcontentloaded").catch(() => {}); console.log("click opened:", pg.url(), "| title:", await pg.title()); } else console.log("click opened no new tab");
await b.close();
PWEOF
NODE=/home/USER/.local/share/mise/installs/node/26.14.0/bin/node; [ -x "$NODE" ] || NODE=node
timeout 90 $NODE $T/pw.mjs 2>&1 | cut -c1-220 | head -12
echo "-- log evidence --"
tail -n 400 horizon.log | grep -E 'hz__git_status|hz-dev-mcp\] git_status' | tail -n 4

echo "== 6. wiki (/horizon/help source) =="
WIKI_OK=0
cp -a $WIKI $WIKI.bak.$TS-gitstatus && echo "backup $WIKI.bak.$TS-gitstatus"
python3 - <<'PYEOF' && WIKI_OK=1
import sys
P = "/home/USER/horizon/media/horizon-help.html"
t = open(P, encoding="utf-8").read()
def once(t, old, new):
    n = t.count(old)
    if n != 1:
        print("wiki anchor count", n, "for:", old[:70]); sys.exit(1)
    return t.replace(old, new, 1)
assert "hz__git_status" not in t
row_end = "<td><code>ask the model to run hz__check after a Rust edit</code></td></tr>\n"
t = once(t, row_end, row_end + "<tr><td><code>hz__git_status</code></td><td>Read-only git state of <code>~/horizon</code>: changed and untracked files, diff summary, last commit and ahead/behind vs <code>forgejo/main</code>. Local refs only: no fetch, no network, no writes. Takes no arguments; output capped near 4 KB.</td><td>Any model (Qwen or Grok), via tools</td><td><code>ask the model: what is the repo status?</code></td></tr>\n")
s_end = "Both Qwen and Grok can be offered these tools.</p>\n"
t = once(t, s_end, s_end + "<p><code>hz__git_status</code> (added 2026-12-07) lets any selected model see the repo state without a shell. It runs fixed read-only git commands in <code>~/horizon</code> (<code>git status --short</code>, <code>git diff --name-only</code>, the diff summary line, the last commit, and the ahead/behind count against the local <code>forgejo/main</code> ref). It never fetches, never touches the network, never writes, and never reads <code>.secrets/</code>. It is allowed in <code>mcp_allowed_tools</code> and named in both prompts, so Qwen (through Leia) and Grok (full list) are offered it.</p>\n")
t = once(t, "The seven tools:", "The seven file and service tools (plus <code>hz__git_status</code>, described above):")
k = t.index("Qwen now receives a one-line TOOLS catalog")
e = t.index("</li></ul>", k)
note = "</li><li>Intent-execute rule (changed 2026-12-07, 8:02 PM PT): for every action the model states one short intent line, executes, and reports what the tool returned. There is no validation round, and it never repeats a call or re-reads a file already read this turn. It lives in the GROUND RULE of <code>prompts/horizon-docs-rules.txt</code> and in the INTENT, EXECUTE line of <code>prompts/horizon-system.txt</code> and <code>prompts/grok-system.txt</code>. It replaces the earlier intent, validate, double-verify rule."
t = t[:e] + note + t[e:]
old = "The GROUND RULE (intent, validate, double-verify, complete)"
if t.count(old) == 1:
    t = t.replace(old, "The GROUND RULE (intent, execute, report; changed 2026-12-07 at 8:02 PM PT, it was intent, validate, double-verify, complete)", 1)
else:
    print("note: stale ground-rule phrase count", t.count(old))
open(P, "w", encoding="utf-8").write(t)
print("wiki edits ok")
PYEOF
if [ "$WIKI_OK" = "1" ]; then
  n=$(curl -sS -m 10 http://127.0.0.1:8091/help 2>/dev/null | grep -c 'hz__git_status'); echo "served /help mentions hz__git_status on $n line(s) (0 means a cached or different route; the file itself is updated)"
else
  cp -a $WIKI.bak.$TS-gitstatus $WIKI; echo "wiki edit failed, wiki restored untouched; continuing without it"
fi

echo "== 7. commit only our files =="
FILES="tools/hz-dev-mcp.py horizon.json prompts/horizon-system.txt prompts/grok-system.txt prompts/horizon-docs-rules.txt $CHAT static/horizon/hz-chat-ux.js $ROADMAP"
[ "$WIKI_OK" = "1" ] && FILES="$FILES $WIKI"
ADD=""
for f in $FILES; do
  if git check-ignore -q -- "$f"; then echo "skip (git-ignored): $f"; else ADD="$ADD $f"; fi
done
echo "committing:$ADD"
echo "(other uncommitted files such as main.rs / mediactx.rs are NOT included)"
git diff --stat -- $ADD | tail -n 9
echo "NOTE: rendered/chat.html commit includes any other uncommitted edits already in that file; its diff stat: $(git diff --shortstat -- $CHAT)"
if [ -e .git/index.lock ]; then echo "COMMIT SKIPPED: .git/index.lock exists (another chain is committing). Code changes stay live and uncommitted."; echo "RESULT: live OK, not committed"; exit 4; fi
git add -- $ADD || { echo "git add failed; changes stay live, uncommitted"; exit 4; }
git commit --only -m "Add shared hz__git_status tool for all models; document it and the intent-execute rule in /horizon/help" -- $ADD || { echo "git commit failed; changes stay live, uncommitted"; exit 4; }
echo "commit: $(git log -1 --format='%h %ci %s')"
echo "files in commit:"; git show --stat --format= HEAD | cat

echo "== 8. push (write-only token file, never printed) =="
git -c http.extraHeader="Authorization: token $(cat "$H/.secrets/forgejo-push.token")" push forgejo main > $T/push.txt 2>&1
PUSHRC=$?
sed -E 's/(token|Authorization)[^ ]*/\1<hidden>/Ig' $T/push.txt
echo "push exit: $PUSHRC"
echo "local HEAD: $(git rev-parse --short HEAD)  forgejo/main: $(git rev-parse --short refs/remotes/forgejo/main)"
echo "RESULT: done"
