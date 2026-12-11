#!/usr/bin/env bash
# hd-67: ONE chain. (1) backends.xai.leia_stable_tools=false, proven with at most 4 real Grok requests in one conversation; (2) xAI usage
# (input, cached, output, cost_in_usd_ticks) logged on every Grok response; (3) the /help architecture diagram redrawn with Leia; (4) one
# "Leia" overview section in the wiki. Backups <file>.bak.<ts>-hd67, test gate, auto-rollback before the commit, commit --only, push with the
# write-only token (never printed). Stays inside ~/horizon and horizon.service. No sudo. Never prints keys.
set -u
H=$(printenv HZ_HOME || echo /home/USER/horizon)
cd "$H" || exit 2
export HZ_HOME="$H"
TS=$(date +%Y%m%d-%H%M%S)
SFX="$TS-hd67"
mkdir -p tools
OUT=$H/tools/hd-hd67.out
T=$(mktemp -d)
exec > >(tee "$OUT") 2>&1
BASE=$(printenv HZ_BASE || echo http://127.0.0.1:8091)
SELF=$(readlink -f "$0")
CODE_FILES="server/src/main.rs server/src/lazytools.rs server/src/grok.rs server/src/xresp.rs media/horizon-help.html horizon.json"
BIN=bin/horizon-server
RESTARTED=0
GROK_OK=no
GROK_WHY="not run"
DIAGRAM=not-run
SHOT=none
echo "== hd-67 $TS =="
echo "service: $(systemctl --user is-active horizon.service)  HEAD: $(git rev-parse --short HEAD)  backup suffix: .bak.$SFX"

health() { curl -s -m 5 -o /dev/null -w '%{http_code}' $BASE/health; }
wait_up() { i=0; while [ $i -lt 30 ]; do [ "$(health)" = "200" ] && return 0; sleep 1; i=$((i+1)); done; return 1; }
pj() { python3 -c 'import sys,json;d=json.load(sys.stdin);print(eval(sys.argv[1]))' "$1"; }
newlog() { tail -n +$((LOGMARK+1)) horizon.log; }

# Cleanup fix kept from hd-64: only paths listed in $T/created are ever removed; files restored come only from this chain's own backups.
: > $T/created
: > $T/restore
cleanup_tests() {
  while IFS= read -r f; do [ -n "$f" ] && [ -e "$f" ] && rm -f -- "$f" && echo "cleanup: removed $f (created by this chain)"; done < $T/created
}
rollback() {
  echo "-- ROLLBACK --"
  for f in $CODE_FILES; do
    if [ -f "$f.bak.$SFX" ]; then cp -a "$f.bak.$SFX" "$f" && echo "restored $f"; fi
  done
  while IFS='|' read -r o b; do [ -n "$o" ] && [ -f "$b" ] && cp -a "$b" "$o" && echo "restored $o"; done < $T/restore
  if [ -f "$BIN.bak.$SFX" ]; then cp -a "$BIN.bak.$SFX" "$BIN.rb" && mv -f "$BIN.rb" "$BIN" && echo "restored $BIN"; fi
  cleanup_tests
  if [ "$RESTARTED" = "1" ]; then
    systemctl --user restart horizon.service; wait_up && echo "service back up after rollback (health 200)" || echo "WARNING: service not healthy after rollback"
  fi
}
fail() { echo "FAIL: $1"; rollback; echo "RESULT: FAILED, rolled back, nothing committed"; exit 1; }
ok() { echo "PASS: $1"; }

[ "$(systemctl --user is-active horizon.service)" = "active" ] || { echo "service not active; abort before any edit"; exit 3; }
echo "== 0. preconditions (read-only) =="
command -v cargo >/dev/null || { echo "cargo missing; abort"; exit 3; }
for f in $CODE_FILES $BIN; do [ -f "$f" ] || { echo "missing $f; abort"; exit 3; }; done
mkdir -p $T/p
sed '1,/^__HD67_PARTS__$/d' "$SELF" > $T/parts.txt
python3 - $T <<'PYSPLIT' || { echo "parts split failed; abort"; exit 3; }
import sys, re
T = sys.argv[1]; txt = open(T + "/parts.txt").read()
for m in re.finditer(r"^### FILE (\S+)\n(.*?)^### END \1\n", txt, re.S | re.M):
    open("%s/p/%s" % (T, m.group(1)), "w").write(m.group(2))
    print("part %s: %d bytes" % (m.group(1), len(m.group(2))))
PYSPLIT
for f in patch67.py g67.py mkspec.py diag67.py wiki67.py; do [ -s $T/p/$f ] || { echo "part $f missing; abort"; exit 3; }; done
python3 -c "import json;d=json.load(open('horizon.json'));x=(d.get('backends') or {}).get('xai') or {};print('horizon__leia in mcp_allowed_tools:', 'horizon__leia' in (d.get('mcp_allowed_tools') or []), '| leia_stable_tools now:', x.get('leia_stable_tools','(absent = true)'), '| server_tools:', x.get('server_tools'))"
echo "git status of the files this chain touches:"; git status --short -- server/src/main.rs server/src/lazytools.rs server/src/grok.rs server/src/xresp.rs media/horizon-help.html media/horizon-help-arch.html | head -n 8
echo "old diagram mentions Leia: $(grep -c 'Leia' media/horizon-help-arch.html 2>/dev/null)  (0 = Blake is right, Leia is missing from it)"
echo "wiki /help source has a Leia section: $(grep -c 'id="leia"' media/horizon-help.html)"
echo "repo: tracked media files about the diagram: $(git ls-files media | grep -c 'help-arch\|archify')"
for f in media/horizon-help-arch.html media/archify-horizon-help-arch.json media/archify-horizon-help-arch.md; do if git check-ignore -q -- "$f"; then echo "  $f is ignored by .gitignore"; else echo "  $f is not ignored"; fi; done

echo "== 1. backups =="
for f in $CODE_FILES $BIN; do cp -a "$f" "$f.bak.$SFX" && echo "backup $f.bak.$SFX"; done

echo "== 2. Rust edits (anchored, each must match exactly once) =="
python3 $T/p/patch67.py "$H" || fail "patch67.py anchors did not match (the sources differ from the build base)"
ok "main.rs lazytools.rs grok.rs xresp.rs patched"

echo "== 3. cargo build --release + cargo test =="
( cd server && cargo build --release > $T/build.txt 2>&1 ); BRC=$?
tail -n 3 $T/build.txt
[ $BRC -eq 0 ] || fail "cargo build"
( cd server && cargo test --release > $T/test.txt 2>&1 ); RC=$?
grep -E "^test result|FAILED|panicked" $T/test.txt | head -n 6
[ $RC -eq 0 ] || fail "cargo test"
grep -E "usage_cached_and_cost|with_leia_adds" $T/test.txt | head -n 3
ok "cargo test passed: $(grep -E '^test result' $T/test.txt | head -n 1)"

echo "== 4. install binary + restart =="
cp server/target/release/horizon-server $BIN.new && chmod 755 $BIN.new && mv -f $BIN.new $BIN || fail "install binary"
RESTARTED=1
systemctl --user restart horizon.service
wait_up || fail "service not healthy after restart"
echo "service: $(systemctl --user is-active horizon.service) health: $(health)"
sleep 2
LOG0=$(wc -l < horizon.log); LOGMARK=$LOG0

echo "== 5. regression, live (Leia router unchanged) =="
curl -sS -m 30 $BASE/v1/mcp/tools > $T/tools.json || fail "GET /v1/mcp/tools"
python3 - $T <<'PYPICK' > $T/pick.txt
import json,re,sys
d=json.load(open(sys.argv[1]+"/tools.json")); names=[t["name"] for t in d.get("tools",[])]
c=[n for n in names if n!="localweb__search" and not n.startswith("horizon__")]
s=[n for n in c if re.search(r"(git_status|status|list|version|info)",n) and not re.search(r"(write|delete|remove|push|commit|create|kill|restart|edit|set_|add|rag)",n)]
print((s or c or ["none"])[0], len(names))
PYPICK
read X NT < $T/pick.txt
echo "allowed tools: $NT; regression tool X=$X"
ROUTER_ON=$(python3 -c "import json;d=json.load(open('horizon.json'));print('yes' if 'horizon__leia' in (d.get('mcp_allowed_tools') or []) else 'no')")
if [ "$ROUTER_ON" = "yes" ] && [ "$X" != "none" ]; then
  EC=$(curl -sS -m 20 -o $T/r1.json -w '%{http_code}' -XPOST $BASE/v1/mcp/execute -H 'Content-Type: application/json' -d "{\"tool_name\":\"$X\",\"arguments\":{}}")
  [ "$EC" = "403" ] && grep -q "horizon__leia" $T/r1.json || fail "(R1) an unloaded tool was not refused"
  LC=$(curl -sS -m 30 -o $T/r2.json -w '%{http_code}' -XPOST $BASE/v1/mcp/execute -H 'Content-Type: application/json' -d "{\"tool_name\":\"horizon__leia\",\"arguments\":{\"name\":\"$X\"}}")
  [ "$LC" = "200" ] && grep -q "Loaded $X" $T/r2.json || fail "(R2) Leia did not load $X"
  AC=$(curl -sS -m 60 -o $T/r4.json -w '%{http_code}' -XPOST $BASE/v1/mcp/execute -H 'Content-Type: application/json' -d '{"tool_name":"localweb__search","arguments":{"query":"horizon"}}')
  [ "$AC" != "403" ] || fail "(R3) localweb__search was refused"
  ok "(R) refusal 403 -> Leia load -> localweb__search exempt: unchanged ($(newlog | grep 'LEIA REFUSED' | tail -n 1 | sed -E 's/.* us=([0-9]+).*/refusal us=\1/'), $(newlog | grep "LEIA ok name=$X" | tail -n 1 | sed -E 's/.* us=([0-9]+).*/load us=\1/'))"
else echo "NOTE: router inactive or no tool; regression of the router skipped"; fi
QC=$(curl -sS -m 150 -o $T/q1.out -w '%{http_code}' -XPOST $BASE/v1/chat/completions -H 'Content-Type: application/json' -d '{"messages":[{"role":"user","content":"Reply with the single word ok."}],"max_tokens":8,"stream":false}')
echo "Qwen path chat -> HTTP $QC"; [ "$QC" = "200" ] || fail "(R) Qwen chat did not return 200"
STABLE_NOW=$(python3 -c "import json;d=json.load(open('horizon.json'));print(((d.get('backends') or {}).get('xai') or {}).get('leia_stable_tools',True))")
echo "leia_stable_tools before the Grok test: $STABLE_NOW"
LOGMARK=$(wc -l < horizon.log)
export SFX

echo "== 6. Grok test: backends.xai.leia_stable_tools=false, at most 4 Grok requests, one conversation =="
HZ_HOME="$H" HZ_BASE="$BASE" G67_JSON=$T/g67.json python3 $T/p/g67.py > $T/g67.out 2>&1; GRC=$?
sed -E 's/((xai|sk)-)[A-Za-z0-9_-]{8,}/\1<hidden>/g' $T/g67.out
echo "-- horizon.log lines for those requests (keys are never logged) --"
newlog | grep -E "LEIA grok tools|GROK usage|XRESP|CHAT remote=grok|LEIA ok|LEIA REFUSED|NON-2XX" | sed -E 's/^\[[0-9]+\] //; s/((xai|sk)-)[A-Za-z0-9_-]{8,}/\1<hidden>/g' | cut -c1-230
if [ $GRC -eq 0 ]; then
  GROK_OK=yes; GROK_WHY="proven"
  python3 - <<'PYCHK' || fail "horizon.json is not valid after the setting change"
import json, os
d = json.load(open("horizon.json")); b = json.load(open("horizon.json.bak.%s" % os.environ["SFX"]))
x = (d.get("backends") or {}).get("xai") or {}
assert x.get("leia_stable_tools") is False, "leia_stable_tools is not false"
x2 = dict(x); x2.pop("leia_stable_tools")
bx = dict(((b.get("backends") or {}).get("xai")) or {}); bx.pop("leia_stable_tools", None)
assert x2 == bx, "other xai settings changed"
d2 = json.loads(json.dumps(d)); d2.setdefault("backends", {})["xai"] = {}; b2 = json.loads(json.dumps(b)); b2.setdefault("backends", {})["xai"] = {}
assert d2 == b2, "other horizon.json keys changed"
print("horizon.json: only backends.xai.leia_stable_tools changed (now false)")
PYCHK
  ok "(G) Grok called horizon__leia, then the loaded tool ran (HTTP 200), follow-up ok, tools array byte-identical, usage logged on every response"
else
  GROK_WHY=$(python3 -c "import json;print(json.load(open('$T/g67.json'))['why'][:300])" 2>/dev/null || echo "driver error")
  echo "GROK TEST FAILED: $GROK_WHY"
  cp -a "horizon.json.bak.$SFX" horizon.json && echo "rolled back horizon.json (leia_stable_tools back to $STABLE_NOW)"
  systemctl --user restart horizon.service; wait_up || fail "service not healthy after restoring horizon.json"
  echo "(the rest of the chain continues: code, usage logging, diagram, wiki)"
fi
LOGMARK=$(wc -l < horizon.log)

echo "== 7. redraw the /help architecture diagram with Leia =="
read ARCH_NODE ARCH_SCRIPT < <(python3 - <<'PYARCH'
import json, os
H = os.environ.get("HZ_HOME") or "/home/USER/horizon"; user = os.path.dirname(H.rstrip("/"))
try: cfg = json.load(open(os.path.join(H, "horizon.json")))
except Exception: cfg = {}
a = cfg.get("archify") or {}
script = a.get("script") or os.path.join(user, ".agents/skills/archify/bin/archify.mjs")
cands = ([a["node"]] if a.get("node") else []) + [os.path.join(user, ".local/share/mise/installs/node/latest/bin/node"), "/usr/bin/node", "/usr/local/bin/node"]
node = next((c for c in cands if os.path.isfile(c)), "node")
print(node, script)
PYARCH
)
echo "archify: node=$ARCH_NODE script=$ARCH_SCRIPT (exists: $([ -f "$ARCH_SCRIPT" ] && echo yes || echo no))"
mkdir -p $T/specs
python3 $T/p/mkspec.py $T/specs $GROK_OK || fail "mkspec.py"
if [ -f "$ARCH_SCRIPT" ]; then
  HZ_HOME="$H" ARCH_NODE="$ARCH_NODE" ARCH_SCRIPT="$ARCH_SCRIPT" SPECDIR=$T/specs RESTORE=$T/restore CREATED=$T/created python3 $T/p/diag67.py; DRC=$?
else DRC=9; echo "the Archify CLI is not there"; fi
if [ $DRC -eq 0 ]; then
  DIAGRAM=ok
  DC=$(curl -sS -m 20 -o $T/arch.html -w '%{http_code}' $BASE/horizon/media/horizon-help-arch.html)
  NL=$(grep -o 'Leia' $T/arch.html | wc -l)
  echo "GET /horizon/media/horizon-help-arch.html -> HTTP $DC, 'Leia' appears $NL times, size $(wc -c < $T/arch.html) bytes"
  { [ "$DC" = "200" ] && [ "$NL" -ge 5 ]; } || { DIAGRAM=served-wrong; echo "WARNING: the new diagram is not served as expected"; }
  HC=$(curl -sS -m 20 -o $T/helpw.html -w '%{http_code}' $BASE/horizon/help)
  echo "GET /horizon/help -> HTTP $HC, links to the diagram: $(grep -c 'horizon-help-arch.html' $T/helpw.html)"
  curl -sS -m 20 -o /dev/null $BASE/horizon/workflows
  if [ -f media/archify-horizon-help-arch.md ]; then echo "md export media/archify-horizon-help-arch.md: $(wc -c < media/archify-horizon-help-arch.md) bytes, mentions Leia: $(grep -c 'Leia' media/archify-horizon-help-arch.md)"; else echo "md export was not generated by /horizon/workflows"; DIAGRAM=no-md; fi
  CH=""; for b in $(printenv HZ_CHROME) /usr/bin/chromium /usr/bin/chromium-browser /usr/bin/google-chrome /usr/bin/google-chrome-stable; do [ -n "$b" ] && [ -x "$b" ] && { CH=$b; break; }; done
  if [ -n "$CH" ]; then
    rm -f tools/hd67-diagram.png
    timeout 90 "$CH" --headless=new --no-sandbox --disable-gpu --hide-scrollbars --window-size=1600,1250 --virtual-time-budget=8000 --screenshot="$H/tools/hd67-diagram.png" "$BASE/horizon/media/horizon-help-arch.html" > $T/shot.txt 2>&1
    if [ -s tools/hd67-diagram.png ]; then SHOT="$H/tools/hd67-diagram.png"; echo "screenshot: $SHOT ($(wc -c < tools/hd67-diagram.png) bytes, browser $CH)"; else echo "screenshot failed: $(tail -n 2 $T/shot.txt | cut -c1-160)"; fi
  else echo "no headless browser found for the screenshot"; fi
else
  DIAGRAM=failed; echo "NOTE: the diagram was not redrawn (exit $DRC); the old diagram stays; reported in the summary"
fi

echo "== 8. wiki: one Leia section =="
USL=$(python3 - <<'PYUS'
import re, os
H = os.environ.get("HZ_HOME") or "/home/USER/horizon"
try: t = open(os.path.join(H, "tools/hd-hd64.out"), errors="replace").read()
except Exception: t = ""
m = re.findall(r"^us: (.*)$", t, re.M)
print(m[-1].replace("_", " ") if m else "")
PYUS
)
HZ_HOME="$H" G67=$T/g67.json GROK_OK=$GROK_OK GROK_WHY="$GROK_WHY" US_LINE="$USL" python3 $T/p/wiki67.py || fail "wiki edit"
WC=$(curl -sS -m 15 -o $T/help.html -w '%{http_code}' $BASE/horizon/help)
echo "GET /horizon/help -> HTTP $WC; Leia section served: $(grep -c 'id="leia"' $T/help.html), TOC entry: $(grep -c 'href="#leia"' $T/help.html)"
{ [ "$WC" = "200" ] && [ "$(grep -c 'id="leia"' $T/help.html)" -ge 1 ]; } || fail "the Leia wiki section is not served"
ok "wiki section live at /horizon/help"

echo "== 9. log check =="
VC=$(curl -s -m 5 -o /dev/null -w '%{http_code}' $BASE/horizon/version); echo "GET /horizon/version -> HTTP $VC"
[ "$VC" = "200" ] || fail "/horizon/version not 200"
tail -n +$((LOG0+1)) horizon.log > $T/newlog.txt
grep -E "panic|ERROR|upstream:|NON-2XX 5" $T/newlog.txt > $T/errs.txt
echo "new error lines since restart (panic, ERROR, upstream:, HTTP 5xx): $(wc -l < $T/errs.txt)"
head -n 5 $T/errs.txt | cut -c1-200
[ ! -s $T/errs.txt ] || fail "horizon.log has new errors"
ok "no new errors in horizon.log"

echo "== 10. commit only our files =="
COMMIT_FILES=""
for f in server/src/main.rs server/src/lazytools.rs server/src/grok.rs server/src/xresp.rs media/horizon-help.html media/horizon-help-arch.html media/archify-horizon-help-arch.json media/archify-horizon-help-arch.md; do
  [ -f "$f" ] || continue
  if git ls-files --error-unmatch -- "$f" >/dev/null 2>&1; then COMMIT_FILES="$COMMIT_FILES $f"
  elif git check-ignore -q -- "$f"; then echo "ignored by .gitignore (stays live, not committed): $f"
  else git add -- "$f" && COMMIT_FILES="$COMMIT_FILES $f" && echo "new file added to git: $f"; fi
done
git diff --stat HEAD -- $COMMIT_FILES | tail -n 12
git commit --only -m "Leia: Grok gets the full stable tool list (leia_stable_tools=false) with a routing note; log xAI usage (input, cached, output, cost) per Grok response; redraw the help architecture diagram with Leia, refresh its archify md export; wiki Leia overview" -- $COMMIT_FILES || { echo "git commit failed; changes stay live, uncommitted"; exit 4; }
COMMIT=$(git log -1 --format='%h')
echo "commit: $(git log -1 --format='%h %ci %s')"
echo "files in commit:"; git show --stat --format= HEAD | cat

echo "== 11. push (write-only token file, never printed) =="
git -c http.extraHeader="Authorization: token $(cat "$H/.secrets/forgejo-push.token")" push forgejo main > $T/push.txt 2>&1
PUSHRC=$?
sed -E 's/(token|Authorization)[^ ]*/\1<hidden>/Ig' $T/push.txt
echo "push exit: $PUSHRC"
echo "local HEAD: $(git rev-parse --short HEAD)  forgejo/main: $(git rev-parse --short refs/remotes/forgejo/main)"
[ "$(git rev-parse HEAD)" = "$(git rev-parse refs/remotes/forgejo/main)" ] && PUSHMATCH=yes || PUSHMATCH=no
echo "== SUMMARY =="
python3 - <<PYSUM
import json
try:
    g = json.load(open("$T/g67.json"))
    print("Grok requests: %d | verdict: %s" % (g.get("n", 0), g.get("why")))
    for r in g.get("requests", []):
        print("  %-18s HTTP %s input=%s cached=%s output=%s cost_ticks=%s first_token=%s tools=%sB fnv=%s" % (r["label"], r["status"], r.get("input"), r.get("cached"), r.get("output"), r.get("cost_ticks"), ("%.2fs" % r["ttft"]) if r.get("ttft") is not None else "n/a", r.get("tools_bytes"), r.get("tools_fnv")))
    print("Leia executions (status, us): %s" % [(e["tool"], e["status"], e["us"]) for e in g.get("executions", [])])
except Exception as e:
    print("no Grok summary (%s)" % e)
PYSUM
echo "RESULT: OK. commit=$COMMIT push_exit=$PUSHRC head_equals_forgejo_main=$PUSHMATCH backup_suffix=.bak.$SFX grok_setting_proven=$GROK_OK leia_stable_tools_now=$(python3 -c "import json;d=json.load(open('horizon.json'));print(((d.get('backends') or {}).get('xai') or {}).get('leia_stable_tools','(absent = true)'))") diagram=$DIAGRAM screenshot=$SHOT"
exit 0
__HD67_PARTS__
### FILE patch67.py
#!/usr/bin/env python3
# HD-67 Rust patches. Usage: patch67.py <repo root>. Every anchor must match exactly once, otherwise nothing is written and the exit code is 1.
import sys, os
root = sys.argv[1]
def rd(p): return open(os.path.join(root, p), encoding="utf-8").read()
def wr(p, t): open(os.path.join(root, p), "w", encoding="utf-8").write(t)
def sub(t, a, b, what):
    n = t.count(a)
    if n != 1: sys.exit("anchor for %s matched %d times (need exactly 1)" % (what, n))
    return t.replace(a, b)

# ---------------- lazytools.rs ----------------
p = "server/src/lazytools.rs"; t = rd(p)
t = sub(t, '''    body["tools"] = Value::Array(kept);
    Some((full, sent))
}
''', '''    body["tools"] = Value::Array(kept);
    Some((full, sent))
}

/// Grok path with backends.xai.leia_stable_tools=false (HD-67): the page's full tool list is sent unchanged, with horizon__leia put
/// first when the page did not send her. Deterministic (names sorted), so the array stays byte-identical for a whole conversation.
/// Reason: with the trimmed array Grok loaded tools through Leia but never called them by name (it only emits calls to tools in the array).
pub fn with_leia(body: &mut Value) -> bool {
    let Some(tools) = body.get("tools").and_then(|t| t.as_array()).cloned() else { return false };
    if tools.is_empty() || tools.iter().any(|t| fname(t) == Some(LEIA)) {
        return false;
    }
    let mut names: Vec<String> = tools.iter().filter_map(|t| fname(t).map(String::from)).collect();
    names.sort();
    names.dedup();
    let mut all = vec![leia_def(&names)];
    all.extend(tools);
    body["tools"] = Value::Array(all);
    true
}

/// Appended to the Grok system text when the full tool list is sent: the relay refuses unloaded tools, so tell the model up front.
pub const ROUTE_NOTE: &str = "\\n\\nTool routing: before you first call any tool other than horizon__leia and localweb__search, call horizon__leia with that tool's exact name. The relay refuses tools that were not loaded through her. When she confirms the load, call the tool by name on your next step.";

/// Short stable hash of a string (16 hex digits), for log lines that prove two tool arrays were byte-identical.
pub fn fnv_hex(s: &str) -> String {
    format!("{:016x}", fnv1a(s))
}
''', "lazytools with_leia")
t += '''
#[cfg(test)]
mod hd67_tests {
    use super::*;

    fn tool(n: &str) -> Value {
        json!({"type": "function", "function": {"name": n, "description": "d", "parameters": {"type": "object"}}})
    }

    #[test]
    fn with_leia_adds_her_once_and_is_stable_across_turns() {
        let page = Value::Array(vec![tool("hz__list"), tool("localweb__search"), tool("hz__git_status")]);
        let mk = |msgs: Value| {
            let mut b = json!({"messages": msgs, "tools": page.clone()});
            assert!(with_leia(&mut b));
            serde_json::to_string(&b["tools"]).unwrap()
        };
        let a = mk(json!([{"role": "user", "content": "hi"}]));
        let b = mk(json!([{"role": "user", "content": "hi"}, {"role": "assistant", "content": "x"}, {"role": "user", "content": "more"}]));
        assert_eq!(a, b);
        assert_eq!(fnv_hex(&a), fnv_hex(&b));
        let v: Value = serde_json::from_str(&a).unwrap();
        let names: Vec<&str> = v.as_array().unwrap().iter().filter_map(|t| fname(t)).collect();
        assert_eq!(names, vec![LEIA, "hz__list", "localweb__search", "hz__git_status"]);
        assert_eq!(v[0]["function"]["parameters"]["properties"]["name"]["enum"].as_array().unwrap().len(), 3);
        // already there: untouched
        let mut c = json!({"tools": [leia_def(&["a".to_string()]), tool("hz__list")]});
        let before = c["tools"].to_string();
        assert!(!with_leia(&mut c));
        assert_eq!(before, c["tools"].to_string());
        assert!(!with_leia(&mut json!({"messages": []})));
        assert!(ROUTE_NOTE.contains("horizon__leia") && ROUTE_NOTE.starts_with("\\n\\n"));
    }
}
'''
wr(p, t)

# ---------------- grok.rs ----------------
p = "server/src/grok.rs"; t = rd(p)
t = sub(t, '''fn curl_config(url: &str, key: &str, body_path: &Path, hdr_path: &Path) -> String {
    let conv = CONV_ID.with''', '''/// The conversation id set for this request thread (empty when none), for log lines.
pub fn conv_id() -> String {
    CONV_ID.with(|c| c.borrow().clone())
}

fn curl_config(url: &str, key: &str, body_path: &Path, hdr_path: &Path) -> String {
    let conv = CONV_ID.with''', "grok conv_id getter")
wr(p, t)

# ---------------- xresp.rs ----------------
p = "server/src/xresp.rs"; t = rd(p)
t = sub(t, '''    let chat = json!({
        "id": r.get("id").cloned().unwrap_or(json!("xresp")),
        "object": "chat.completion",
        "created": r.get("created_at").cloned().unwrap_or(json!(0)),
        "model": model,
        "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
        "usage": {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct},
    });''', '''    let mut usage = json!({"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct});
    if let Some(c) = cached_tokens(&u) {
        usage["prompt_tokens_details"] = json!({"cached_tokens": c});
    }
    if let Some(t) = u.get("cost_in_usd_ticks").filter(|v| v.is_number()) {
        usage["cost_in_usd_ticks"] = t.clone();
    }
    let chat = json!({
        "id": r.get("id").cloned().unwrap_or(json!("xresp")),
        "object": "chat.completion",
        "created": r.get("created_at").cloned().unwrap_or(json!(0)),
        "model": model,
        "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
        "usage": usage,
    });''', "xresp usage build")
t = sub(t, '''/// Synthesize a chat.completion.chunk stream from a finished chat.completion''', '''/// Cached prompt tokens from an xAI usage object, whichever spelling it uses (HD-67):
/// input_tokens_details.cached_tokens, prompt_tokens_details.cached_tokens or cached_prompt_text_tokens.
pub fn cached_tokens(u: &Value) -> Option<u64> {
    for p in ["/input_tokens_details/cached_tokens", "/prompt_tokens_details/cached_tokens", "/cached_prompt_text_tokens", "/input_tokens_details/cached_prompt_text_tokens", "/prompt_tokens_details/cached_prompt_text_tokens"] {
        if let Some(n) = u.pointer(p).and_then(|v| v.as_u64()) {
            return Some(n);
        }
    }
    None
}

/// One log line body for a Grok response: input, cached, output and cost_in_usd_ticks ("n/a" when xAI did not report it).
/// chat_usage is the translated chat usage; raw is xAI's own usage object (its key names are listed when cached is missing, so the log shows what xAI does send).
pub fn usage_line(chat_usage: &Value, raw: &Value) -> String {
    let n = |p: &str| chat_usage.pointer(p).map(|v| v.to_string()).unwrap_or_else(|| "n/a".to_string());
    let mut s = format!(
        "input={} cached={} output={} cost_in_usd_ticks={}",
        n("/prompt_tokens"),
        n("/prompt_tokens_details/cached_tokens"),
        n("/completion_tokens"),
        n("/cost_in_usd_ticks")
    );
    if chat_usage.pointer("/prompt_tokens_details/cached_tokens").is_none() {
        let keys: Vec<String> = raw.as_object().map(|o| o.keys().cloned().collect()).unwrap_or_default();
        s.push_str(&format!(" raw_usage_keys={}", keys.join(",")));
    }
    s
}

/// Synthesize a chat.completion.chunk stream from a finished chat.completion''', "xresp helpers")
t = sub(t, '''    #[test]
    fn response_translation() {''', '''    #[test]
    fn usage_cached_and_cost_are_carried_over() {
        for (raw, want) in [
            (json!({"input_tokens": 100, "output_tokens": 5, "input_tokens_details": {"cached_tokens": 64}, "cost_in_usd_ticks": 4200}), Some(64)),
            (json!({"input_tokens": 100, "output_tokens": 5, "prompt_tokens_details": {"cached_tokens": 32}}), Some(32)),
            (json!({"input_tokens": 100, "output_tokens": 5, "cached_prompt_text_tokens": 16}), Some(16)),
            (json!({"input_tokens": 100, "output_tokens": 5}), None),
        ] {
            let r = json!({"id": "r", "usage": raw, "output": [{"type": "message", "content": [{"type": "output_text", "text": "hi"}]}]});
            let (c, _) = from_responses(&r, "grok-4.7");
            assert_eq!(c["usage"]["prompt_tokens"], 100);
            assert_eq!(c["usage"]["total_tokens"], 105);
            assert_eq!(c["usage"]["prompt_tokens_details"]["cached_tokens"].as_u64(), want);
            let line = usage_line(&c["usage"], &r["usage"]);
            match want {
                Some(w) => assert!(line.starts_with(&format!("input=100 cached={w} output=5 cost_in_usd_ticks=")) && !line.contains("raw_usage_keys")),
                None => assert!(line.contains("cached=n/a") && line.contains("raw_usage_keys=input_tokens,output_tokens"), "{line}"),
            }
        }
        let r = json!({"id": "r", "usage": {"input_tokens": 1, "output_tokens": 1, "cost_in_usd_ticks": 4200}, "output": []});
        let (c, _) = from_responses(&r, "grok-4.7");
        assert_eq!(c["usage"]["cost_in_usd_ticks"], 4200);
        assert!(usage_line(&c["usage"], &r["usage"]).contains("cost_in_usd_ticks=4200"));
        assert!(chat_to_sse(&c).contains("cost_in_usd_ticks"));
    }

    #[test]
    fn response_translation() {''', "xresp tests")
wr(p, t)

# ---------------- main.rs ----------------
p = "server/src/main.rs"; t = rd(p)
t = sub(t, '''        if let Some((full, sent)) = lazytools::trim_stable(out) {
            log(&format!("LEIA grok tools stable full_bytes={full} sent_bytes={sent} auto_lines={} conv={conv} us={}", srcs.iter().filter(|x| x.1 == "auto").count(), t0.elapsed().as_micros()));
        }
    }
    conv
}''', '''        if let Some((full, sent)) = lazytools::trim_stable(out) {
            log(&format!("LEIA grok tools stable full_bytes={full} sent_bytes={sent} auto_lines={} conv={conv} us={}", srcs.iter().filter(|x| x.1 == "auto").count(), t0.elapsed().as_micros()));
        }
    } else if !stable && has_tools && mcp::local_permitted(lazytools::LEIA, mcp_narrow(ctx).as_deref()) {
        // HD-67: the trimmed array made Grok load tools through Leia and then never call them, so Grok gets the page's full tool list.
        // Still byte-stable for the whole chat (Leia first, then the page's own order), and a routing note in the system text.
        lazytools::with_leia(out);
        lazytools::inject_catalog(out, lazytools::ROUTE_NOTE);
        let tj = out["tools"].to_string();
        log(&format!("LEIA grok tools full-stable bytes={} fnv={} conv={conv} us={}", tj.len(), lazytools::fnv_hex(&tj), t0.elapsed().as_micros()));
    }
    conv
}''', "main leia_shape_grok")
t = sub(t, '''    let out = grok::prepare_remote_with(out, &grok::xai_default_model(cfg));
    log(&format!(
        "CHAT remote=grok model={}''', '''    let mut out = grok::prepare_remote_with(out, &grok::xai_default_model(cfg));
    if stream && out.get("stream_options").is_none() {
        // plain chat.completions stream: ask xAI for the usage chunk (the /v1/responses path always returns usage)
        out["stream_options"] = json!({"include_usage": true});
    }
    log(&format!(
        "CHAT remote=grok model={}''', "main stream_options")
t = sub(t, '''    log(&format!("XRESP ok {:.1}s {summary}", t0.elapsed().as_secs_f32()));
''', '''    log(&format!("XRESP ok {:.1}s {summary}", t0.elapsed().as_secs_f32()));
    log(&format!("GROK usage {} model={} conv={}", xresp::usage_line(&chat_v["usage"], &v["usage"]), out["model"].as_str().unwrap_or("?"), grok::conv_id()));
''', "main usage log")
wr(p, t)
print("patched: lazytools.rs grok.rs xresp.rs main.rs")
### END patch67.py
### FILE g67.py
#!/usr/bin/env python3
# hd-67 Grok driver: backends.xai.leia_stable_tools=false, at most 4 Grok requests in ONE conversation through Horizon's normal chat route.
# Never prints keys. Exit 0 = proven, 1 = failed (the shell then restores horizon.json). Writes $G67_JSON with the numbers.
import json, os, re, sys, time, subprocess, datetime, urllib.request, urllib.error
H = os.environ.get("HZ_HOME", "/home/USER/horizon"); BASE = os.environ.get("HZ_BASE", "http://127.0.0.1:8091")
OUTJ = os.environ.get("G67_JSON", "/tmp/g67.json"); MAXREQ = 4
REC = []; N = [0]
def scrub(s): return re.sub(r"((?:xai|sk)-)[A-Za-z0-9_\-]{8,}", r"\1<hidden>", s or "")
def req(method, path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp: return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e: return e.code, e.read().decode("utf-8", "replace")
    except Exception as e: return 0, "ERR " + str(e)
def loglines():
    try: return open(os.path.join(H, "horizon.log"), errors="replace").read().splitlines()
    except Exception: return []
def us_of(l):
    m = re.search(r" us=(\d+)", l or ""); return int(m.group(1)) if m else None
def finish(ok, why, extra=None):
    d = {"ok": ok, "why": why, "requests": REC, "n": N[0]}
    if extra: d.update(extra)
    json.dump(d, open(OUTJ, "w"), indent=1, default=str)
    print("G67 RESULT: %s (%s)" % ("PASS" if ok else "FAIL", why)); sys.exit(0 if ok else 1)

print("== hd-67 Grok test %s ==" % datetime.datetime.now().strftime("%F %T %Z"))
cfgp = os.path.join(H, "horizon.json"); cfg = json.load(open(cfgp)); xcfg = (cfg.get("backends", {}) or {}).get("xai", {}) or {}
print("leia_stable_tools before: %r (absent means true) | horizon__leia in mcp_allowed_tools: %s" % (xcfg.get("leia_stable_tools"), "horizon__leia" in (cfg.get("mcp_allowed_tools") or [])))
st, tx = req("GET", "/v1/models"); ids = []
try: ids = [m.get("id", "") for m in json.loads(tx).get("data", [])]
except Exception: pass
xai = [i for i in ids if i.startswith("xai/")]; dm = xcfg.get("default_model", "")
model = ("xai/" + dm) if ("xai/" + dm) in xai else (xai[0] if xai else None)
print("Grok model ids offered: %s | backends.xai.default_model=%r -> using %r" % (xai, dm, model))
if not model: finish(False, "no xai/ model offered by /v1/models; no Grok request was sent")
st, tx = req("GET", "/v1/mcp/tools"); listing = json.loads(tx); names = [t["name"] for t in listing.get("tools", [])]
tools = [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""), "parameters": t.get("parameters") or t.get("inputSchema") or {"type": "object"}}} for t in listing.get("tools", [])]
X = "hz__list" if "hz__list" in names else next((n for n in names if re.search(r"(git_status|status|list|version|info)", n) and not re.search(r"(write|delete|remove|push|commit|create|kill|restart|edit|set_|add|rag)", n) and not n.startswith("horizon__") and n != "localweb__search"), None)
print("allowed tools: %d; read-only test tool X=%r" % (len(names), X))
if not X: finish(False, "no harmless read-only tool; no Grok request was sent")
SAFE = {"horizon__leia", X}

# ---- 1. set the setting (text edit, rest of the file untouched) ----
raw = open(cfgp).read(); new = None
if re.search(r'"leia_stable_tools"\s*:\s*(true|false)', raw): new = re.sub(r'("leia_stable_tools"\s*:\s*)(true|false)', r"\1false", raw, count=1)
else:
    m = re.search(r'"xai"\s*:\s*\{', raw)
    if m:
        empty = raw[m.end():].lstrip().startswith("}")
        new = raw[:m.end()] + ' "leia_stable_tools": false' + ("" if empty else ",") + raw[m.end():]
    elif re.search(r'"backends"\s*:\s*\{', raw):
        m = re.search(r'"backends"\s*:\s*\{', raw); empty = raw[m.end():].lstrip().startswith("}")
        new = raw[:m.end()] + ' "xai": {"leia_stable_tools": false}' + ("" if empty else ",") + raw[m.end():]
    else:
        i = raw.rstrip().rfind("}"); pre = raw[:i].rstrip(); new = pre + (",", "")[pre.endswith("{")] + ' "backends": {"xai": {"leia_stable_tools": false}}\n}\n'
try: json.loads(new)
except Exception: finish(False, "could not edit horizon.json safely (left untouched)")
open(cfgp + ".tmp", "w").write(new); os.replace(cfgp + ".tmp", cfgp)
print("set backends.xai.leia_stable_tools=false in horizon.json")
def preview(msgs):
    s, t = req("POST", "/horizon/preview/grok", {"model": model, "messages": msgs, "tools": tools})
    try: return json.loads(t)
    except Exception: return None
pv = preview([{"role": "user", "content": "x"}])
if not pv or len(pv.get("tool_names", [])) <= 2:
    print("setting not live yet (preview shows %s tools); restarting horizon.service" % (len(pv["tool_names"]) if pv else "?"))
    subprocess.run(["systemctl", "--user", "restart", "horizon.service"])
    for _ in range(30):
        if req("GET", "/health")[0] == 200: break
        time.sleep(1)
    pv = preview([{"role": "user", "content": "x"}])
print("preview (no network): Grok request now carries %d tools: %s%s" % (len(pv["tool_names"]) if pv else 0, (pv or {}).get("tool_names", [])[:4], " ..." if pv and len(pv["tool_names"]) > 4 else ""))
if not pv or len(pv["tool_names"]) <= 2 or "Tool routing:" not in (pv.get("system") or ""): finish(False, "full tool list / routing note not live after setting the flag")

# ---- 2. one Grok request, streamed as the UI does ----
def chat(label, messages):
    if N[0] >= MAXREQ: print("[%s] SKIPPED: the %d-request Grok budget is used" % (label, MAXREQ)); return None
    N[0] += 1; n0 = len(loglines())
    body = {"model": model, "messages": messages, "tools": tools, "stream": True, "stream_options": {"include_usage": True}, "max_tokens": 1500}
    r = urllib.request.Request(BASE + "/v1/chat/completions", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    t0 = time.time(); o = {"label": label, "n": N[0], "status": None, "ttft": None, "total": None, "content": "", "calls": [], "usage": None, "error": None, "finish": None}
    try:
        resp = urllib.request.urlopen(r, timeout=220); o["status"] = resp.status
        if "event-stream" in resp.headers.get("Content-Type", ""):
            acc = {}
            for rawl in resp:
                line = rawl.decode("utf-8", "replace").strip()
                if not line.startswith("data:"): continue
                p = line[5:].strip()
                if p == "[DONE]": break
                try: ch = json.loads(p)
                except Exception: continue
                if ch.get("error"): o["error"] = scrub(json.dumps(ch["error"])[:900])
                if ch.get("usage"): o["usage"] = ch["usage"]
                for c in ch.get("choices", []) or []:
                    d = c.get("delta", {}) or {}
                    if d.get("content"):
                        if o["ttft"] is None: o["ttft"] = time.time() - t0
                        o["content"] += d["content"]
                    for tcd in d.get("tool_calls", []) or []:
                        if o["ttft"] is None: o["ttft"] = time.time() - t0
                        i = tcd.get("index", 0); a = acc.setdefault(i, {"id": "", "name": "", "args": ""})
                        if tcd.get("id"): a["id"] = tcd["id"]
                        f = tcd.get("function", {}) or {}
                        if f.get("name"): a["name"] += f["name"]
                        if f.get("arguments"): a["args"] += f["arguments"]
                    if c.get("finish_reason"): o["finish"] = c["finish_reason"]
            o["calls"] = [acc[k] for k in sorted(acc)]
        else: o["error"] = scrub(resp.read().decode("utf-8", "replace")[:900])
    except urllib.error.HTTPError as e:
        o["status"] = e.code; o["error"] = scrub(e.read().decode("utf-8", "replace")[:900])
    except Exception as e: o["error"] = "client error: " + str(e)
    o["total"] = time.time() - t0
    nl = loglines()[n0:]
    g = [l for l in nl if "LEIA grok tools full-stable" in l]; gu = [l for l in nl if "GROK usage" in l]; xr = [l for l in nl if re.search(r"XRESP", l)]
    o["tools_bytes"] = re.search(r"bytes=(\d+)", g[-1]).group(1) if g else None
    o["tools_fnv"] = re.search(r"fnv=(\w+)", g[-1]).group(1) if g else None
    o["conv"] = re.search(r"conv=(\S+)", g[-1]).group(1) if g else None
    o["shape_us"] = us_of(g[-1]) if g else None
    o["usage_log"] = scrub(re.sub(r"^\[\d+\] ", "", gu[-1])) if gu else None
    o["xresp_log"] = [scrub(re.sub(r"^\[\d+\] ", "", l))[:240] for l in xr][-2:]
    u = o["usage"] or {}; det = u.get("prompt_tokens_details") or {}
    o["input"] = u.get("prompt_tokens"); o["cached"] = det.get("cached_tokens"); o["output"] = u.get("completion_tokens"); o["cost_ticks"] = u.get("cost_in_usd_ticks")
    if o["input"] is None and o["usage_log"]:
        mm = re.search(r"input=(\d+) cached=(\w+) output=(\d+) cost_in_usd_ticks=(\w+)", o["usage_log"])
        if mm:
            o["input"] = int(mm.group(1)); o["cached"] = int(mm.group(2)) if mm.group(2).isdigit() else None; o["output"] = int(mm.group(3)); o["cost_ticks"] = int(mm.group(4)) if mm.group(4).isdigit() else None; o["usage_from_log"] = True
    REC.append(o)
    print("[%s] req#%d HTTP %s | first token %s s | total %.2f s | input=%s cached=%s output=%s cost_ticks=%s | finish=%s" % (label, o["n"], o["status"], ("%.2f" % o["ttft"]) if o["ttft"] is not None else "n/a", o["total"], o["input"], o["cached"], o["output"], o["cost_ticks"] if o["cost_ticks"] is not None else "not reported", o["finish"]))
    print("    log: GROK usage line: %s" % o["usage_log"]); print("    tools array: %s bytes fnv=%s conv=%s shaping us=%s" % (o["tools_bytes"], o["tools_fnv"], o["conv"], o["shape_us"]))
    for l in o["xresp_log"]: print("    log: %s" % l)
    if o["content"]: print("    text: %s" % o["content"].strip().replace("\n", " ")[:240])
    for c in o["calls"]: print("    tool call: %s %s" % (c["name"], c["args"][:140]))
    if o["error"]: print("    ERROR TEXT: %s" % o["error"][:700])
    return o
def tool_text(d):
    if isinstance(d.get("error"), (str, dict)): return "Error: %s" % (d["error"] if isinstance(d["error"], str) else json.dumps(d["error"]))
    if "result" in d:
        res = d["result"]
        if isinstance(res, dict) and isinstance(res.get("content"), list): return "\n".join(c.get("text", "") for c in res["content"] if isinstance(c, dict))
        return json.dumps(res)
    return d["content"] if isinstance(d.get("content"), str) else json.dumps(d)
EXE = []
def run_tool(c):
    name = c["name"]
    try: args = json.loads(c["args"] or "{}")
    except Exception: args = {}
    if name not in SAFE: return "This tool is not available in this test run.", None
    n0 = len(loglines()); st, tx = req("POST", "/v1/mcp/execute", {"tool_name": name, "arguments": args}, timeout=90)
    try: txt = tool_text(json.loads(tx))
    except Exception: txt = tx
    lg = [l for l in loglines()[n0:] if re.search(r"LEIA ok|LEIA REFUSED", l)]
    us = us_of(lg[-1]) if lg else None
    EXE.append({"tool": name, "status": st, "us": us, "log": scrub(re.sub(r"^\[\d+\] ", "", lg[-1]))[:200] if lg else None})
    print("    executed %s %s -> HTTP %s%s: %s" % (name, c["args"][:70], st, (" (Leia log us=%s)" % us) if us is not None else "", scrub(txt).replace("\n", " ")[:170]))
    return txt[:3000], st
# ---- 3. the conversation ----
conv = [{"role": "user", "content": "Use the %s tool to list the files in the horizon folder, then answer in ONE short line with roughly how many entries it shows." % X}]
sm = {"leia": False, "x_status": None, "x_called": False, "final": False, "bad": None}
for rnd in range(3):
    o = chat("turn1 r%d" % (rnd + 1), conv)
    if o is None: break
    if o["status"] != 200 or o["error"]: sm["bad"] = "HTTP %s %s" % (o["status"], (o["error"] or "")[:300]); break
    if not o["calls"]: sm["final"] = True; conv.append({"role": "assistant", "content": o["content"]}); break
    conv.append({"role": "assistant", "content": o["content"] or None, "tool_calls": [{"id": c["id"] or "call_%d" % i, "type": "function", "function": {"name": c["name"], "arguments": c["args"] or "{}"}} for i, c in enumerate(o["calls"])]})
    for i, c in enumerate(o["calls"]):
        txt, st = run_tool(c)
        if c["name"] == "horizon__leia": sm["leia"] = True
        if c["name"] == X: sm["x_called"] = True; sm["x_status"] = st
        conv.append({"role": "tool", "tool_call_id": c["id"] or "call_%d" % i, "content": txt})
print("turn 1 summary: %s" % json.dumps(sm))
fu = None
if sm["final"]:
    conv.append({"role": "user", "content": "Thanks. Reply with just the word ok."})
    fu = chat("turn2 follow-up", conv)
# ---- 4. verdict ----
rows = [r for r in REC]
print("\n-- per request --")
for r in rows: print("  %-18s HTTP %s input=%s cached=%s output=%s cost_ticks=%s first_token=%s tools=%sB fnv=%s" % (r["label"], r["status"], r["input"], r["cached"], r["output"], r["cost_ticks"], ("%.2fs" % r["ttft"]) if r["ttft"] is not None else "n/a", r["tools_bytes"], r["tools_fnv"]))
fnvs = set(r["tools_fnv"] for r in rows if r["tools_fnv"]); convs = set(r["conv"] for r in rows if r["conv"]); sizes = set(r["tools_bytes"] for r in rows if r["tools_bytes"])
ident = len(fnvs) == 1 and len(rows) >= 2 and all(r["tools_fnv"] for r in rows)
print("tools array byte-identical on all %d requests (same size and hash): %s (%s bytes, fnv %s); one conv id: %s %s" % (len(rows), ident, sorted(sizes), sorted(fnvs), len(convs) == 1, sorted(convs)))
later = [r["cached"] for r in rows[1:]]; print("cached tokens on requests 2+: %s (request 1: %s)" % (later, rows[0]["cached"] if rows else None))
usage_logged = sum(1 for r in rows if r["usage_log"] and "input=" in r["usage_log"])
print("GROK usage log lines found for %d of %d requests" % (usage_logged, len(rows)))
leia_ex = [e for e in EXE if e["tool"] == "horizon__leia"]; x_ex = [e for e in EXE if e["tool"] == X]
print("Leia executions (us): %s | %s executions: %s" % ([(e["status"], e["us"]) for e in leia_ex], X, [e["status"] for e in x_ex]))
why = []
if sm["bad"]: why.append("xAI/Horizon error: " + sm["bad"])
if not sm["leia"]: why.append("Grok did not call horizon__leia")
if not sm["x_called"]: why.append("Grok loaded the tool through Leia but never called %s" % X)
elif sm["x_status"] != 200: why.append("%s ran with HTTP %s, not 200" % (X, sm["x_status"]))
if not sm["final"]: why.append("no final answer within the request cap")
if fu is None or fu.get("status") != 200 or fu.get("error"): why.append("the follow-up request did not complete (budget or error)")
if not ident: why.append("tools array not identical across requests")
if len(convs) != 1: why.append("conv id not stable")
if usage_logged != len(rows): why.append("usage log line missing on some request")
print("Grok requests made: %d of %d" % (N[0], MAXREQ))
finish(not why, "; ".join(why) or "Grok called horizon__leia, then %s ran with HTTP 200, follow-up ok, tools array byte-identical" % X, {"X": X, "executions": EXE, "identical": ident, "cached_later": later})
### END g67.py
### FILE mkspec.py
#!/usr/bin/env python3
# Builds the three candidate specs for the redrawn help diagram (simple grid schema, as /diagram uses). Usage: mkspec.py OUTDIR
import json, sys, os
out = sys.argv[1]
GROK_OK = (sys.argv[2] if len(sys.argv) > 2 else "yes") == "yes"
def C(i, t, l, s, r, c, tag=None):
    d = {"id": i, "type": t, "label": l, "sublabel": s, "row": r, "col": c}
    if tag: d["tag"] = tag
    return d
def K(i, a, b, l, v="default"):
    return {"id": i, "from": a, "to": b, "label": l, "variant": v}
full_c = [
    C("presets", "frontend", "Model presets", "6 servers + port probe", 1, 0, "new"),
    C("status", "frontend", "Leia status", "last action and us", 0, 1, "new"),
    C("browser", "frontend", "Chat page", "127.0.0.1:8091", 1, 1),
    C("cage", "frontend", "Cage toggle", "off stops speech", 2, 1, "new"),
    C("horizon", "backend", "Horizon server", "Rust, tool loop", 1, 2),
    C("qwen", "cloud", "Qwen (Studio)", "trimmed tools", 0, 2),
    C("grok", "cloud", "Grok (xAI)", "full stable tool list" if GROK_OK else "stable tool list", 2, 2),
    C("leia", "security", "Leia", "router and gate", 1, 3, "gate"),
    C("index", "database", "Prompt index", "leia/prompt-index.md", 0, 3),
    C("catalog", "database", "Auto catalog", "one line per tool", 2, 3),
    C("relay", "backend", "MCP relay", "/v1/mcp/execute", 1, 4),
    C("refusal", "security", "Refusal 403", "tool not loaded", 0, 4),
    C("allow", "security", "Allowlist", "mcp_allowed_tools", 2, 4),
    C("tools", "external", "MCP tools", "hz__, localweb__, archify", 1, 5),
]
full_k = [
    K("presets-link", "browser", "presets", "Add new model", "dashed"),
    K("status-link", "browser", "status", "polls status", "dashed"),
    K("cage-link", "browser", "cage", "toggle", "dashed"),
    K("chat", "browser", "horizon", "chat", "emphasis"),
    K("to-qwen", "horizon", "qwen", "Leia + loaded", "default"),
    K("to-grok", "horizon", "grok", "full list" if GROK_OK else "stable list", "default"),
    K("to-leia", "horizon", "leia", "tool calls", "emphasis"),
    K("index-leia", "index", "leia", "prompts", "default"),
    K("catalog-leia", "catalog", "leia", "tool lines", "default"),
    K("leia-relay", "leia", "relay", "loaded only", "emphasis"),
    K("relay-refusal", "relay", "refusal", "else 403", "security"),
    K("relay-allow", "relay", "allow", "allowlist", "security"),
    K("relay-tools", "relay", "tools", "execute", "default"),
]
cards = [
    {"dot": "cyan", "title": "Leia, the gate", "items": ["Models see a one-line catalog, Leia loads one schema", "Unloaded tool: 403 and a us= log line", "Exempt: Leia and localweb__search", "Status row shows last action and us"]},
    {"dot": "cyan", "title": "Qwen vs Grok", "items": ["Qwen: tools trimmed to Leia plus loaded", ("Grok: full list, stable all chat" if GROK_OK else "Grok: stable list (full list not proven)"), "x-grok-conv-id keeps the cache"]},
    {"dot": "cyan", "title": "Cage and presets", "items": ["Cage off stops speech already playing", "Presets: Ollama, LM Studio, llama.cpp", "oMLX/MLX, vLLM, custom OpenAI"]},
]
def spec(title, comps, conns, cols, cards_):
    d = {"schema_version": 1, "diagram_type": "architecture", "meta": {"title": title, "output": "horizon-help-arch.html", "quality_profile": "standard"},
         "layout": {"mode": "grid", "cols": cols, "gapX": 160, "gapY": 90}, "components": comps, "connections": conns}
    if cards_: d["cards"] = cards_
    return d
T = "Horizon architecture: Leia gates every tool call"
A = spec(T, full_c, full_k, 6, cards)
B = spec(T, full_c, full_k, 6, [])
mid_ids = {"browser", "horizon", "qwen", "grok", "leia", "index", "catalog", "relay", "refusal", "allow", "tools"}
mc = [dict(c) for c in full_c if c["id"] in mid_ids]
for c in mc: c["col"] -= 1
mk = [k for k in full_k if k["from"] in mid_ids and k["to"] in mid_ids]
Cc = spec(T, mc, mk, 5, [])
mn = {"browser", "horizon", "leia", "relay", "tools"}
nc = [dict(c) for c in full_c if c["id"] in mn]
for c in nc: c["col"] -= 1; c["row"] = 0
nk = [k for k in full_k if k["from"] in mn and k["to"] in mn]
D = spec(T, nc, nk, 5, [])
for n, s in (("A", A), ("B", B), ("C", Cc), ("D", D)):
    json.dump(s, open(os.path.join(out, "spec_%s.json" % n), "w"), indent=2)
print("wrote specs A (full+cards) B (full) C (no satellites) D (core chain)")
### END mkspec.py
### FILE diag67.py
#!/usr/bin/env python3
# hd-67: redraw the /help architecture diagram with Leia. Env: HZ_HOME, ARCH_NODE, ARCH_SCRIPT, SFX, SPECDIR (mkspec.py output), RESTORE (file: "orig|backup" lines), CREATED (file: paths).
import os, re, sys, json, glob, shutil, subprocess, tempfile
H = os.environ["HZ_HOME"]; media = os.path.join(H, "media"); SFX = os.environ["SFX"]; SPEC = os.environ["SPECDIR"]
NODE = os.environ["ARCH_NODE"]; SCRIPT = os.environ["ARCH_SCRIPT"]
user = os.path.dirname(H.rstrip("/"))
def run(args):
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": os.environ.get("ARCH_HOME", user), "NO_COLOR": "1", "ARCHIFY_UPDATE_CHECK_DISABLED": "1"}
    p = subprocess.run([NODE, SCRIPT] + args, cwd=H, env=env, capture_output=True, text=True, timeout=90)
    return p.returncode, (p.stdout + "\n" + p.stderr).strip()
def note_restore(orig):
    if os.path.exists(orig):
        bak = orig + ".bak." + SFX; shutil.copy2(orig, bak); open(os.environ["RESTORE"], "a").write("%s|%s\n" % (orig, bak)); print("backup %s" % bak)
    else: open(os.environ["CREATED"], "a").write(orig + "\n")
old_html = os.path.join(media, "horizon-help-arch.html")
old = open(old_html, encoding="utf-8", errors="replace").read() if os.path.exists(old_html) else ""
print("current help diagram: %s (%d bytes)" % (old_html, len(old)))
# find the spec the current diagram was made from (read-only look)
found = []
for f in [os.path.join(media, "horizon-help-arch.json")] + sorted(glob.glob(os.path.join(media, "*.json"))) + sorted(glob.glob(os.path.join(H, "tools", "*.json"))):
    try:
        if os.path.isfile(f) and os.path.getsize(f) < 600000:
            t = open(f, encoding="utf-8", errors="replace").read()
            if f.endswith("horizon-help-arch.json") or "horizon-help-arch" in t:
                if f not in found: found.append(f)
    except Exception: pass
oldlabels = re.findall(r'"label"\s*:\s*"([^"]{1,40})"', "\n".join(open(f, errors="replace").read() for f in found if os.path.isfile(f))) if found else []
print("existing spec file(s) for the help diagram: %s" % (found or "none found (the diagram html is the only copy)"))
if oldlabels: print("old diagram labels (%d): %s" % (len(oldlabels), ", ".join(oldlabels[:30])))
if old:
    m = re.findall(r'<title>([^<]*)</title>', old); print("old diagram title: %s | mentions Leia: %s" % (m[:1], "Leia" in old))
# try candidates in order: richest first; the first that Archify validates and renders wins
tmp = tempfile.mkdtemp(prefix="hd67-diag-")
chosen = None
for L in "ABCD":
    sp = os.path.join(SPEC, "spec_%s.json" % L); hp = os.path.join(tmp, "out_%s.html" % L)
    rc, out = run(["validate", "architecture", sp, "--quality", "standard"])
    print("validate spec %s -> %s: %s" % (L, "ok" if rc == 0 else "FAILED", out.splitlines()[-1][:200] if out else ""))
    if rc != 0:
        for l in out.splitlines()[:6]: print("    " + l[:200])
        continue
    rc, out = run(["render", "architecture", sp, hp])
    ok = rc == 0 and os.path.exists(hp) and os.path.getsize(hp) > 1000
    print("render spec %s -> %s (%s bytes)" % (L, "ok" if ok else "FAILED " + out[:200], os.path.getsize(hp) if os.path.exists(hp) else 0))
    if ok: chosen = (L, sp, hp); break
if not chosen: print("DIAG_FAIL: no candidate validated and rendered; the existing diagram is untouched"); sys.exit(1)
L, sp, hp = chosen
html = open(hp, encoding="utf-8").read()
# the help pages carry a fixed "Back to chat" bar: keep the old one if the old file has it, else add the standard one
sm = re.search(r'<style[^>]*>(?:(?!</style>).)*hz-back-bar.*?</style>', old, re.S); nm = re.search(r'<nav class="hz-back-bar".*?</nav>', old, re.S)
STD_CSS = "<style>.hz-back-bar{position:fixed;top:0;left:0;right:0;z-index:1000;display:flex;flex-wrap:wrap;gap:8px;align-items:center;background:#222222;color:#c2c2b0;border-bottom:2px solid #78824b;border-radius:0;padding:8px 12px;font-family:'JetBrains Mono','JetBrainsMono Nerd Font',ui-monospace,monospace;font-size:13px;line-height:1.3;}.hz-back-bar a{color:#c2c2b0;text-decoration:none;border:2px solid #78824b;border-radius:0;padding:4px 10px;background:#222222;}.hz-back-bar a:hover{color:#222222;background:#78824b;}body{padding-top:48px;}</style>"
STD_NAV = '<nav class="hz-back-bar" aria-label="Horizon navigation">\n<a href="/admin/chat">Back to chat</a>\n</nav>'
css = sm.group(0) if sm else STD_CSS; nav = nm.group(0) if nm else STD_NAV
print("back-to-chat bar: %s" % ("copied from the old diagram" if (sm and nm) else "standard bar added"))
if "hz-back-bar" not in html:
    html = html.replace("</head>", css + "\n</head>", 1) if "</head>" in html else css + html
    html, n = re.subn(r"(<body[^>]*>)", lambda mm: mm.group(1) + "\n" + nav, html, count=1)
    if n == 0: html = nav + html
specjson = open(sp).read()
targets = [os.path.join(media, "archify-horizon-help-arch.json")]
for f in found:
    if f.endswith(".json") and os.path.dirname(f) == media and f not in targets and os.path.basename(f) != "horizon-help-arch.html": targets.append(f)
for f in [old_html] + targets: note_restore(f)
md = os.path.join(media, "archify-horizon-help-arch.md")
note_restore(md)
for f, data in [(old_html, html)] + [(t, specjson) for t in targets]:
    open(f + ".hd67tmp", "w", encoding="utf-8").write(data); os.replace(f + ".hd67tmp", f)
print("DIAG_OK candidate=%s wrote: %s and %s" % (L, old_html, ", ".join(targets)))
print("components: %d, connections: %d" % (len(json.loads(specjson)["components"]), len(json.loads(specjson)["connections"])))
### END diag67.py
### FILE wiki67.py
#!/usr/bin/env python3
# hd-67: ONE "Leia" overview section in media/horizon-help.html, proven facts only. Env: HZ_HOME, G67 (json from the Grok test), GROK_OK (yes/no), plus the numbers below.
import os, re, sys, json, datetime, html as H_
P = os.path.join(os.environ["HZ_HOME"], "media", "horizon-help.html"); E = os.environ
t = open(P, encoding="utf-8").read()
if 'id="leia"' in t: sys.exit("a Leia section already exists; not adding a second one")
g = {}
try: g = json.load(open(E["G67"]))
except Exception: pass
rows = g.get("requests", [])
def fmt(r): return "request %d: input %s, cached %s, output %s" % (r["n"], r.get("input"), r.get("cached"), r.get("output"))
day = datetime.date.today().isoformat()
us = E.get("US_LINE", "")
grok_ok = E.get("GROK_OK") == "yes"
items = []
items.append("<li><b>What she is.</b> <code>horizon__leia</code> is Horizon's on-demand tool router. The model sees one catalog line per tool; Leia loads one tool's full schema only when it is picked. She is not a file tool or a command tool.</li>")
items.append("<li><b>Prompt index (commit 9ca747c).</b> Leia can also enrich a prompt from the prompt index (<code>media/leia/prompt-index.md</code>), described per prompt in <code>horizon.json</code> <code>prompt_descriptions</code>.</li>")
items.append("<li><b>Status and timing (commit ebed086).</b> Every Leia action logs <code>us=&lt;microseconds&gt;</code>; <code>GET /horizon/leia/status</code> returns the last action and its time, and the olive status pane shows a Leia row next to the Studio row.</li>")
items.append("<li><b>Mandatory router, trim and catalog (commit 1ba74a8).</b> <code>/v1/mcp/execute</code> refuses (HTTP 403) a tool that was not loaded through Leia in the conversation, after the unchanged <code>mcp_allowed_tools</code> check; Leia and <code>localweb__search</code> are exempt. Each refusal logs <code>LEIA REFUSED name=... us=</code>. Qwen gets a trimmed tool list (Leia, the always-on tool and what was loaded) plus catalog lines in the system text; catalog lines are generated from the MCP tool descriptions, and the TOOLS section of <code>horizon-system.txt</code> overrides them (<code>GET /horizon/leia/catalog</code>). " + (("Measured live (microseconds): " + H_.escape(us) + ".") if us else "") + "</li>")
if grok_ok:
    g1 = "; ".join(fmt(r) for r in rows)
    items.append("<li><b>Grok finding (" + day + ").</b> With the stable <em>trimmed</em> tools array, Grok loaded tools through Leia but never called the loaded tool itself, because it only emits calls to tools in the array. So Grok now gets the page's <em>full</em> tool list (Leia first), byte-identical on every turn, with a routing note in the system text: <code>backends.xai.leia_stable_tools</code> is <code>false</code>. Proven live in four Grok requests in one conversation: Grok called <code>horizon__leia</code>, then <code>" + H_.escape(str(g.get("X"))) + "</code> ran through the relay with HTTP 200, a follow-up completed, and the tools array hash was identical on every request (same <code>x-grok-conv-id</code>). Usage (" + H_.escape(g1) + ") is logged per Grok response as <code>GROK usage input=... cached=... output=... cost_in_usd_ticks=...</code>.</li>")
else:
    items.append("<li><b>Grok finding (" + day + ").</b> With the stable <em>trimmed</em> tools array, Grok loaded tools through Leia but never called the loaded tool itself. The fix tried in HD-67 (<code>backends.xai.leia_stable_tools=false</code>, the full stable tool list) did <b>not</b> pass its live test (" + H_.escape(E.get("GROK_WHY", "see the run output")) + "), so the setting was put back to its previous value. Per-response Grok usage is still logged as <code>GROK usage input=... cached=... output=... cost_in_usd_ticks=...</code>.</li>")
items.append("<li><b>Cage speech toggle.</b> The Cage cut (toggling off stops speech already playing) was confirmed live by Blake at 11:13 PM PT on " + day + ".</li>")
sec = '<section id="leia">\n<h2>Leia</h2>\n<h3>What it is and what is proven</h3>\n<ul>' + "".join(items) + '</ul>\n<h3>Where to look</h3>\n<ul><li><code>server/src/lazytools.rs</code>, <code>promptindex.rs</code>, <code>leiastat.rs</code>, <code>main.rs</code> (<code>leia_gate</code>, <code>leia_shape_grok</code>)</li><li><code>/horizon/leia/status</code>, <code>/horizon/leia/catalog</code>, <code>horizon.log</code> lines starting <code>LEIA</code> and <code>GROK usage</code></li><li>The redrawn architecture diagram: <a href="/horizon/media/horizon-help-arch.html">Architecture diagram</a></li></ul>\n<p class="top"><a href="#top">&uarr; back to top</a></p>\n</section>\n\n'
a = t.count('<section id="archify">')
if a != 1: sys.exit("anchor <section id=archify> matched %d times" % a)
t = t.replace('<section id="archify">', sec + '<section id="archify">', 1)
toc = '<li><a href="#archify">Archify integration</a></li>'
if t.count(toc) == 1: t = t.replace(toc, '<li><a href="#leia">Leia</a></li>\n' + toc, 1)
else: print("note: table-of-contents anchor not found; section added without a TOC entry")
open(P, "w", encoding="utf-8").write(t)
print("wiki: Leia section added (grok_ok=%s)" % grok_ok)
### END wiki67.py
