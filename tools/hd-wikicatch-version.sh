#!/usr/bin/env bash
# hd-wikicatch-version.sh - ONE chain:
#  (A) wiki + Archify spec catch-up: backup, edit, verify, commit ONLY the two files, push with the write-only token
#  (B) Horizon auto-version 0.2.0 behind a source-vs-binary safety gate
#  (C) tools/hz-postcheck.sh: optional --bump minor|patch flag (syntax-checked only)
set -uo pipefail
H="$HOME/horizon"; cd "$H" || { echo "STOP: ~/horizon missing"; exit 3; }
TS="$(date +%Y%m%d-%H%M%S)"
TOKF="$H/.secrets/forgejo-push.token"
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
health_ok() { local i c; for i in 1 2 3 4 5 6 7 8 9 10 11 12; do c="$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8091/health)"; [ "$c" = 200 ] && return 0; sleep 1; done; return 1; }

echo "== pre-state"
git log --oneline -3
git status --short
echo "pre-staged paths: $(git diff --cached --name-only | wc -l)"
ARCHHTML_SHA0="$(sha256sum media/horizon-help-arch.html | cut -c1-16)"

################################################################
# PART A: wiki + Archify spec
################################################################
W=media/horizon-help.html; S=media/horizon-help-arch.json
WB="$W.bak.$TS-wikicatch"; SB="$S.bak.$TS-wikicatch"
cp -p "$W" "$WB" && cp -p "$S" "$SB" && echo "A backups: $WB $SB" || { echo "A STOP: backup failed"; exit 3; }
H2_BEFORE="$(grep -c '<h2' "$WB")"; HX_BEFORE="$(grep -c -E '<h[1-4][ >]' "$WB")"; SEC_BEFORE="$(grep -c '<section' "$WB")"

python3 - "$W" <<'PY'
import sys
p=sys.argv[1]; t=open(p,encoding="utf-8").read()
a1="Sampling and profiles, Temporary chat, Clear all chats."
assert t.count(a1)==1, "anchor1 count %d"%t.count(a1)
t=t.replace(a1,"Sampling and profiles, Add new model, Temporary chat, Clear all chats.")
a2='<p>Docs repo: <a href="http://<DESKTOP_LAN_IP>:3300/blake/horizon-docs">'
assert t.count(a2)==1, "anchor2 count %d"%t.count(a2)
add=(
'<p><b>Add new model (menu item, added 2026-12-07, commit a97b955):</b> a row with a plus icon in the olive Tools strip at the bottom of the model popover (the olive options menu). It sits between <em>Sampling and profiles</em> and <em>Temporary chat</em> and is always shown. Clicking it opens <code>/horizon/media/add-model-roadmap.html</code> in a new browser tab. The page it opens is a roadmap (a plan, not built yet), so its contents are not documented here.</p>\n'
'<p><b>Olive options menu overlay fix (commit 883de23):</b> the olive options menu (the model/Tools popover) opens downward from the top-docked composer and was rendering underneath the model output. A <code>/* HZ-MENUZ */</code> block appended to <code>static/css/horizon-theme.css</code> gives the composer bar (<code>.p-4.bg-surface.flex-shrink-0.hz-composer-top</code>) <code>position: relative</code> and <code>z-index: 100</code>, which lifts the composer above the conversation so the menu floats above the answer. The look is unchanged; a page reload picks it up.</p>\n'
)
t=t.replace(a2, add+a2)
open(p,"w",encoding="utf-8").write(t)
print("A wiki edited")
PY
[ $? = 0 ] || { echo "A FAIL: wiki edit; restoring"; cp -p "$WB" "$W"; cp -p "$SB" "$S"; exit 3; }

python3 - "$S" <<'PY'
import sys, json
p=sys.argv[1]; d=json.loads(open(p,encoding="utf-8").read())
ids={c["id"] for c in d["components"]}
used={(c.get("row"),c.get("col")) for c in d["components"]}
new=[
 {"id":"optmenu","type":"frontend","label":"Olive options menu","sublabel":"model popover + Tools strip","row":3,"col":1},
 {"id":"addmodel","type":"frontend","label":"Add new model","sublabel":"item in the Tools strip","row":3,"col":2},
 {"id":"roadmap","type":"database","label":"Roadmap page","sublabel":"add-model plan (planned)","tag":"planned","row":3,"col":3},
]
for c in new:
    assert c["id"] not in ids, "id clash "+c["id"]
    assert (c["row"],c["col"]) not in used, "cell clash"
    used.add((c["row"],c["col"]))
d["components"].extend(new)
for c in d["components"]:
    if c["id"]=="hzdev":
        c["sublabel"]="hz__ file tools, hz__git_status"
cids={c.get("id") for c in d["connections"]}
edges=[
 {"id":"optmenu-to-addmodel","from":"optmenu","to":"addmodel","label":"lists","variant":"default"},
 {"id":"addmodel-to-roadmap","from":"addmodel","to":"roadmap","label":"opens (planned)","variant":"dashed"},
]
for e in edges:
    assert e["id"] not in cids
d["connections"].extend(edges)
for card in d.get("cards",[]):
    if card.get("title")=="Reading this map" and not any("planned" in i for i in card["items"]):
        card["items"].append("planned: roadmap page, not built yet")
open(p,"w",encoding="utf-8").write(json.dumps(d,indent=2,ensure_ascii=False)+"\n")
print("A spec edited")
PY
[ $? = 0 ] || { echo "A FAIL: spec edit; restoring"; cp -p "$WB" "$W"; cp -p "$SB" "$S"; exit 3; }

A_OK=yes
python3 -c 'import json,sys; json.load(open(sys.argv[1])); print("A JSON parses: yes")' "$S" || A_OK=no
NODE="$HOME/.local/share/mise/installs/node/latest/bin/node"; [ -x "$NODE" ] || NODE="$(command -v node || true)"
ARCH="$HOME/.agents/skills/archify/bin/archify.mjs"
if [ -n "$NODE" ] && [ -x "$NODE" ] && [ -f "$ARCH" ]; then
  KIND="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("diagram_type","architecture"))' "$S")"
  TD="$(mktemp -d)"
  ( cd "$TD" && ARCHIFY_UPDATE_CHECK_DISABLED=1 "$NODE" "$ARCH" validate "$KIND" "$H/$S" --quality standard ) >"$TD/v.out" 2>&1; VRC=$?
  if [ $VRC = 0 ]; then echo "A Archify validate ($KIND): PASS"; else echo "A Archify validate ($KIND): FAIL exit $VRC"; tail -5 "$TD/v.out" | cut -c1-300; A_OK=no; fi
  rm -rf "$TD"
else echo "A Archify validate: not available"; fi

TMPH="$(mktemp)"
CODE="$(curl -s -o "$TMPH" -w '%{http_code}' http://127.0.0.1:8091/horizon/help)"
echo "A live /horizon/help HTTP $CODE"
[ "$CODE" = 200 ] || A_OK=no
for m in "Add new model" "HZ-MENUZ" "hz__git_status" "Intent-execute rule"; do
  n="$(grep -c -F "$m" "$TMPH")"; echo "A marker '$m': $n"; [ "$n" -ge 1 ] || A_OK=no
done
rm -f "$TMPH"
H2_AFTER="$(grep -c '<h2' "$W")"; HX_AFTER="$(grep -c -E '<h[1-4][ >]' "$W")"; SEC_AFTER="$(grep -c '<section' "$W")"
echo "A headings h2 $H2_BEFORE -> $H2_AFTER; h1-h4 $HX_BEFORE -> $HX_AFTER; sections $SEC_BEFORE -> $SEC_AFTER"
[ "$H2_AFTER" -ge "$H2_BEFORE" ] && [ "$HX_AFTER" -ge "$HX_BEFORE" ] && [ "$SEC_AFTER" -ge "$SEC_BEFORE" ] || A_OK=no
ARCHHTML_SHA1="$(sha256sum media/horizon-help-arch.html | cut -c1-16)"
[ "$ARCHHTML_SHA0" = "$ARCHHTML_SHA1" ] && echo "A diagram HTML untouched" || { echo "A diagram HTML CHANGED"; A_OK=no; }
[ "$S" -nt media/horizon-help-arch.html ] && echo "A spec is newer than diagram HTML (next hz-postcheck run would re-render)" || echo "A spec not newer than diagram HTML"
echo "A diff stat:"; git diff --stat -- "$W" "$S"

if [ "$A_OK" != yes ]; then
  cp -p "$WB" "$W"; cp -p "$SB" "$S"
  echo "A ROLLBACK: restored $W and $S from backups; nothing committed. Stopping."
  exit 4
fi
echo "A verification PASSED"

git add -- "$W" "$S"
git commit -q --only -m "Wiki catch-up: document the Add new model menu item (opens the roadmap plan page) and the olive options menu overlay fix (HZ-MENUZ); add the options menu, Add new model and planned roadmap page to the Archify spec" -- "$W" "$S" || { echo "A commit failed"; git reset -q -- "$W" "$S"; exit 5; }
A_COMMIT="$(git rev-parse --short HEAD)"; echo "A committed $A_COMMIT: $(git show --stat --format= HEAD | tr '\n' ' ')"
gitauth push forgejo main; PRC=$?
gitauth fetch forgejo >/dev/null; FRC=$?
RM="$(remote_main)"; LH="$(git rev-parse HEAD)"
echo "A push exit $PRC, fetch exit $FRC; HEAD ${LH:0:7}; remote main ${RM:0:7}; left-right $(git rev-list --left-right --count HEAD...forgejo/main)"
if [ -z "$RM" ] || [ "$RM" != "$LH" ]; then echo "A PUSH NOT VERIFIED; stopping before version work"; exit 5; fi
echo "A pushed and in sync"

################################################################
# PART C (hook edit first, so it can join the version commit)
################################################################
PC=tools/hz-postcheck.sh
PCB="$PC.bak.$TS-version"
cp -p "$PC" "$PCB" && echo "C backup: $PCB"
python3 - "$PC" <<'PY'
import sys
p=sys.argv[1]; t=open(p,encoding="utf-8").read()
def rep(old,new):
    global t
    assert t.count(old)==1, "anchor count %d: %r"%(t.count(old),old[:70])
    t=t.replace(old,new)
rep('#        hz-postcheck.sh --remote-head                   (print the remote main hash, nothing else)\n',
    '#        hz-postcheck.sh --remote-head                   (print the remote main hash, nothing else)\n'
    '#   --bump minor|patch   OPTIONAL version bump (never automatic). After the pass gate and before the commit: bump server/Cargo.toml\n'
    '#                        (minor: X.Y+1.0, patch: X.Y.Z+1), rebuild + reinstall bin/horizon-server + restart horizon.service only if the\n'
    '#                        version changed (health-checked, binary rolled back on failure), put the version in the commit message, and\n'
    '#                        after the verified push create the annotated tag vX.Y.Z and push it. Refused if server sources are newer than\n'
    '#                        bin/horizon-server (untested edits would go live) or if the tag already exists. Dry-run only reports the plan.\n')
rep('WIKIONLY=0; RHEAD=0\n','WIKIONLY=0; RHEAD=0; BUMP=""\n')
rep('    --remote-head) RHEAD=1; shift;;\n',
    '    --remote-head) RHEAD=1; shift;;\n'
    '    --bump) BUMP="${2-}"; shift; [ $# -gt 0 ] && shift;;\n'
    '    --bump=*) BUMP="${1#--bump=}"; shift;;\n')
helpers = r'''
# ---- optional version bump (--bump minor|patch) ----
CARGO_TOML="$H/server/Cargo.toml"
cargo_ver() { awk '/^\[package\]/{p=1;next} /^\[/{p=0} p && /^version[[:space:]]*=/{gsub(/"/,"",$3); print $3; exit}' "$CARGO_TOML"; }
set_cargo_ver() { awk -v v="$1" '/^\[package\]/{p=1} /^\[/ && !/^\[package\]/{p=0} p && /^version[[:space:]]*=/ && !d {sub(/"[^"]*"/, "\"" v "\""); d=1} {print}' "$CARGO_TOML" > "$CARGO_TOML.hzbump.tmp" && mv "$CARGO_TOML.hzbump.tmp" "$CARGO_TOML"; }
next_ver() { local v="$1" k="$2" M m q; IFS=. read -r M m q <<< "$v"; q="${q%%[-+]*}"
  [[ "$M" =~ ^[0-9]+$ && "$m" =~ ^[0-9]+$ && "$q" =~ ^[0-9]+$ ]] || return 1
  if [ "$k" = minor ]; then echo "$M.$((m+1)).0"; else echo "$M.$m.$((q+1))"; fi; }
src_newer_than_bin() { local b f; b="$(stat -c %Y "$H/bin/horizon-server" 2>/dev/null || echo 0)"
  for f in "$H"/server/src/*.rs "$H/server/Cargo.toml" "$H/server/Cargo.lock"; do [ -f "$f" ] || continue
    [ "$(stat -c %Y "$f")" -gt "$b" ] && { echo "${f#$H/}"; return 0; }; done; return 1; }
hz_health_ok() { local i c; for i in 1 2 3 4 5 6 7 8 9 10 11 12; do c="$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8091/health)"; [ "$c" = 200 ] && return 0; sleep 1; done; return 1; }
BUMP_DONE=0; BUMP_NEW=""; BUMP_BINBAK=""; VER_SUFFIX=""
bump_undo() {
  [ -f "$CARGO_TOML.bak.$TS-bump" ] && cp -p "$CARGO_TOML.bak.$TS-bump" "$CARGO_TOML"
  [ -f "$H/server/Cargo.lock.bak.$TS-bump" ] && cp -p "$H/server/Cargo.lock.bak.$TS-bump" "$H/server/Cargo.lock"
  return 0; }
bump_prepare() {  # after the pass gate, before the commit
  local old newer rtag cargo
  old="$(cargo_ver)"; BUMP_NEW="$(next_ver "$old" "$BUMP")" || { log "STOP: --bump: cannot parse server/Cargo.toml version '$old'"; return 3; }
  log "BUMP: --bump $BUMP requested; server/Cargo.toml $old -> $BUMP_NEW (tag v$BUMP_NEW)"
  if newer="$(src_newer_than_bin)"; then log "STOP: --bump refused: $newer is newer than bin/horizon-server (untested source would go live with the rebuild); nothing bumped"; return 3; fi
  rtag="$(gitauth ls-remote --tags forgejo "refs/tags/v$BUMP_NEW" | awk 'NR==1{print $1}')"
  if git rev-parse -q --verify "refs/tags/v$BUMP_NEW" >/dev/null || [ -n "$rtag" ]; then log "STOP: --bump refused: tag v$BUMP_NEW already exists; nothing bumped"; return 3; fi
  if [ "$DRY" = 1 ]; then log "BUMP DRY: would bump to $BUMP_NEW, rebuild/install/restart (rollback on failure), commit with [version v$BUMP_NEW], then tag and push v$BUMP_NEW after the verified push"; return 0; fi
  cp -p "$CARGO_TOML" "$CARGO_TOML.bak.$TS-bump"; [ -f "$H/server/Cargo.lock" ] && cp -p "$H/server/Cargo.lock" "$H/server/Cargo.lock.bak.$TS-bump"
  BUMP_BINBAK="$H/bin/horizon-server.bak.$TS-bump"; cp -p "$H/bin/horizon-server" "$BUMP_BINBAK"
  set_cargo_ver "$BUMP_NEW"; [ "$(cargo_ver)" = "$BUMP_NEW" ] || { bump_undo; log "STOP: --bump: Cargo.toml edit failed; restored"; return 3; }
  cargo="$(command -v cargo || echo "$HOME/.cargo/bin/cargo")"
  if ! (cd "$H/server" && "$cargo" build --release --offline) > "$TMPD/build.log" 2>&1; then bump_undo; log "STOP: --bump: cargo build failed; Cargo.toml restored, binary untouched"; tail -5 "$TMPD/build.log"; return 3; fi
  if ! { cp "$H/server/target/release/horizon-server" "$H/bin/.horizon-server.hzbump" && chmod 755 "$H/bin/.horizon-server.hzbump" && mv "$H/bin/.horizon-server.hzbump" "$H/bin/horizon-server"; }; then bump_undo; log "STOP: --bump: install failed; restored"; return 3; fi
  systemctl --user restart horizon.service
  if hz_health_ok; then log "BUMP: rebuilt, installed, restarted; /health 200 (binary backup $BUMP_BINBAK)"; BUMP_DONE=1; VER_SUFFIX=" [version v$BUMP_NEW]"
  else
    cp -p "$BUMP_BINBAK" "$H/bin/horizon-server"; systemctl --user restart horizon.service; bump_undo
    log "STOP: --bump: /health failed after restart; old binary and Cargo.toml restored"; return 3
  fi
}
bump_tag() {  # after the verified push
  [ "$BUMP_DONE" = 1 ] || return 0
  if git tag -a "v$BUMP_NEW" -m "Horizon v$BUMP_NEW" && gitauth push forgejo "refs/tags/v$BUMP_NEW"; then
    local r; r="$(gitauth ls-remote --tags forgejo "refs/tags/v$BUMP_NEW" | awk 'NR==1{print $1}')"
    [ -n "$r" ] && log "TAG PUSHED: v$BUMP_NEW is on $REMOTE" || log "TAG MISMATCH: v$BUMP_NEW not seen on $REMOTE"
  else log "TAG FAILED: v$BUMP_NEW"; fi
  return 0; }
'''
rep('\nexec > >(python3 "$PY" redact | tee -a "$LOG") 2>&1\n', helpers + '\nexec > >(python3 "$PY" redact | tee -a "$LOG") 2>&1\n')
rep('if [ "$GATE" != "pass" ]; then\n',
    'case "$BUMP" in ""|minor|patch) ;; *) log "usage error: --bump takes minor or patch"; exit 2;; esac\n\nif [ "$GATE" != "pass" ]; then\n')
rep('  log "STEP 1 DRY-RUN: stage into a TEMP index (real index untouched), guard, push --dry-run"\n',
    '  log "STEP 1 DRY-RUN: stage into a TEMP index (real index untouched), guard, push --dry-run"\n  if [ -n "$BUMP" ]; then bump_prepare || exit 3; fi\n')
rep('log "STEP 1 GIT: stage, guard, commit, push"\n',
    'if [ -n "$BUMP" ]; then bump_prepare || exit 3; fi\n\nlog "STEP 1 GIT: stage, guard, commit, push"\n')
rep('  git commit -q -m "horizon: $CHANGE (auto, checks passed $TS)" ||',
    '  git commit -q -m "horizon: $CHANGE (auto, checks passed $TS)$VER_SUFFIX" ||')
rep('push_verify "change" || exit 5\n', 'push_verify "change" || exit 5\nbump_tag\n')
open(p,"w",encoding="utf-8").write(t)
print("C hook edited: --bump added")
PY
HOOK_EDIT=$?
if [ $HOOK_EDIT = 0 ]; then
  if bash -n "$PC"; then echo "C bash -n: OK"; else echo "C bash -n FAILED; restoring hook"; cp -p "$PCB" "$PC"; HOOK_EDIT=1; fi
else echo "C hook edit failed (anchor); restoring hook"; cp -p "$PCB" "$PC"; fi
if [ $HOOK_EDIT = 0 ]; then git diff --no-index --stat "$PCB" "$PC" | tail -1; fi

################################################################
# PART B: safety gate, then version 0.2.0
################################################################
BIN=bin/horizon-server
BM="$(stat -c %Y $BIN)"; M1="$(stat -c %Y server/src/main.rs)"; M2="$(stat -c %Y server/src/mediactx.rs)"
echo "B mtimes: bin $(stat -c %y $BIN | cut -c1-19) | main.rs $(stat -c %y server/src/main.rs | cut -c1-19) | mediactx.rs $(stat -c %y server/src/mediactx.rs | cut -c1-19)"
echo "B newest build input: $(for f in server/src/*.rs server/Cargo.toml server/Cargo.lock; do [ -f "$f" ] && stat -c '%Y %y %n' "$f"; done | sort -n | tail -1 | cut -c12-)"
GATE=pass
if [ "$M1" -gt "$BM" ] || [ "$M2" -gt "$BM" ]; then GATE=fail; fi
echo "B SAFETY GATE: $GATE (a source newer than the binary => fail => no build)"

if [ "$GATE" = fail ]; then
  echo "B SKIPPED version steps 2-5 (endpoint, sidebar, build, restart, version commit, tag): source newer than binary."
  echo "C hook --bump edit left uncommitted (hook edit status exit $HOOK_EDIT)."
  echo "==== summary: wiki commit $A_COMMIT; version skipped by gate"
  git status --short
  exit 0
fi

CT=server/Cargo.toml; CL=server/Cargo.lock; CH=rendered/chat.html; MR=server/src/main.rs
for f in $CT $CL $CH $MR $BIN; do cp -p "$f" "$f.bak.$TS-version" || { echo "B STOP: backup failed $f"; exit 3; }; done
echo "B backups made (.bak.$TS-version): Cargo.toml, Cargo.lock, chat.html, main.rs, bin/horizon-server"
restore_sources() { for f in $CT $CL $MR $CH; do cp -p "$f.bak.$TS-version" "$f"; done; }

python3 - "$CT" <<'PY'
import sys,re
p=sys.argv[1]; t=open(p).read()
m=re.search(r'(\[package\][^\[]*?\nversion\s*=\s*")([^"]+)(")', t, re.S)
assert m, "no package version"
print("B Cargo.toml version before:", m.group(2))
t=t[:m.start(2)]+"0.2.0"+t[m.end(2):]
open(p,"w").write(t)
PY
[ $? = 0 ] || { echo "B FAIL cargo edit; restoring"; restore_sources; exit 3; }

python3 - "$MR" "$CH" <<'PY'
import sys
mr,ch=sys.argv[1],sys.argv[2]
t=open(mr,encoding="utf-8").read()
old='        ("GET", "/admin/chat") => serve_file(&mut s, &ctx.home, "rendered/chat.html"),\n'
assert t.count(old)==1, "chat route anchor %d"%t.count(old)
t=t.replace(old,'        ("GET", "/admin/chat") => serve_chat(ctx, &mut s),\n')
old2='        ("GET", "/horizon/help") => serve_help(ctx, &mut s),\n'
assert t.count(old2)==1, "help route anchor"
t=t.replace(old2, old2+'        ("GET", "/horizon/version") => serve_version(&mut s),\n')
anchor='fn serve_file(s: &mut TcpStream, root: &Path, rel: &str) {'
assert t.count(anchor)==1, "serve_file anchor"
fns='''/// Horizon version: server/Cargo.toml [package] version, compiled in. Single source of truth.
const HZ_VERSION: &str = env!("CARGO_PKG_VERSION");

/// GET /horizon/version -> {"name":"horizon","version":"X.Y.Z"}
fn serve_version(s: &mut TcpStream) {
    let body = format!("{{\\"name\\":\\"horizon\\",\\"version\\":\\"{HZ_VERSION}\\"}}\\n");
    respond(s, 200, "application/json; charset=utf-8", body.as_bytes())
}

/// Chat page, read from disk on every request; every {{HZ_VERSION}} placeholder becomes the compiled-in version.
fn serve_chat(ctx: &Ctx, s: &mut TcpStream) {
    let p = ctx.home.join("rendered").join("chat.html");
    match fs::read_to_string(&p) {
        Ok(t) => {
            let t = t.replace("{{HZ_VERSION}}", HZ_VERSION);
            respond(s, 200, "text/html; charset=utf-8", t.as_bytes())
        }
        Err(_) => respond(s, 404, "text/plain", b"not found"),
    }
}

'''
t=t.replace(anchor, fns+anchor)
open(mr,"w",encoding="utf-8").write(t)

c=open(ch,encoding="utf-8").read()
lines=c.split("\n")
idx=[i for i,l in enumerate(lines) if l.strip()=="v0.8.5"]
assert len(idx)==1, "sidebar v0.8.5 lines %d"%len(idx)
i=idx[0]; ind=lines[i][:len(lines[i])-len(lines[i].lstrip())]
lines[i]=ind+"Horizon v{{HZ_VERSION}}"
j=i
while "</a>" not in lines[j]: j+=1
aind=lines[j][:len(lines[j])-len(lines[j].lstrip())]
lines.insert(j+1, aind+'<span class="text-caption leading-none" style="color: var(--text-muted); opacity:0.8;">based on oMLX 0.8.5</span>')
open(ch,"w",encoding="utf-8").write("\n".join(lines))
print("B main.rs and chat.html edited")
PY
if [ $? != 0 ]; then echo "B FAIL source edits; restoring"; restore_sources; exit 3; fi

CARGO="$(command -v cargo || echo $HOME/.cargo/bin/cargo)"
BLOG="$(mktemp)"
(cd server && "$CARGO" build --release --offline) > "$BLOG" 2>&1; BRC=$?
if [ $BRC != 0 ]; then
  echo "B BUILD FAILED exit $BRC"; grep -E '^error' -A6 "$BLOG" | head -30
  restore_sources; echo "B sources restored; binary and running service untouched"; rm -f "$BLOG"; exit 6
fi
echo "B build OK (warnings: $(grep -c '^warning' "$BLOG"))"; rm -f "$BLOG"
cp server/target/release/horizon-server bin/.horizon-server.new && chmod 755 bin/.horizon-server.new && mv bin/.horizon-server.new $BIN || { echo "B install failed; restoring"; restore_sources; exit 6; }
systemctl --user restart horizon.service

B_OK=yes
health_ok && echo "B /health 200" || { echo "B /health FAIL"; B_OK=no; }
VB="$(mktemp)"; VC="$(curl -s -o "$VB" -w '%{http_code}' http://127.0.0.1:8091/horizon/version)"
echo "B /horizon/version HTTP $VC body: $(tr -d '\n' < "$VB")"
[ "$VC" = 200 ] && grep -q '"version":"0.2.0"' "$VB" || B_OK=no
rm -f "$VB"
CB="$(mktemp)"; CC="$(curl -s -o "$CB" -w '%{http_code}' http://127.0.0.1:8091/admin/chat)"
echo "B /admin/chat HTTP $CC"
[ "$CC" = 200 ] || B_OK=no
echo "B sidebar lines:"; grep -n -E 'Horizon v|based on oMLX|HZ_VERSION' "$CB" | sed 's/^[[:space:]]*//' | cut -c1-200
grep -q 'Horizon v0.2.0' "$CB" || { echo "B sidebar missing Horizon v0.2.0"; B_OK=no; }
grep -q 'based on oMLX 0.8.5' "$CB" || { echo "B sidebar missing oMLX attribution"; B_OK=no; }
grep -q '{{HZ_VERSION}}' "$CB" && { echo "B placeholder NOT replaced"; B_OK=no; }
grep -B12 'Horizon v0.2.0' "$CB" | grep -q 'href="http://<DESKTOP_LAN_IP>:3300/blake/horizon"' && echo "B Forgejo link still on the version" || echo "B Forgejo link check: not found right above version"
rm -f "$CB"
HC="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8091/horizon/help)"; echo "B /horizon/help HTTP $HC"; [ "$HC" = 200 ] || B_OK=no

if [ "$B_OK" != yes ]; then
  echo "B VERIFY FAILED: rolling back binary and sources"
  cp -p "$BIN.bak.$TS-version" $BIN; systemctl --user restart horizon.service
  restore_sources
  health_ok && echo "B old binary restored, /health 200" || echo "B old binary restored, /health NOT 200"
  exit 7
fi
echo "B live verification PASSED"

VFILES="$CT $CH $MR"
git diff --quiet -- $CL || VFILES="$VFILES $CL"
[ $HOOK_EDIT = 0 ] && VFILES="$VFILES $PC"
echo "B commit files: $VFILES"
git add -- $VFILES
git commit -q --only -m "Horizon v0.2.0: server/Cargo.toml is the version source of truth; GET /horizon/version returns it and the sidebar shows 'Horizon v0.2.0' with 'based on oMLX 0.8.5', keeping the Forgejo link. server/src/main.rs also carries earlier uncommitted /help-links edits, which the safety gate showed were already live (binary newer than source). Adds optional --bump minor|patch to tools/hz-postcheck.sh." -- $VFILES || { echo "B commit failed (live version stays running)"; git reset -q -- $VFILES; exit 5; }
B_COMMIT="$(git rev-parse --short HEAD)"; echo "B committed $B_COMMIT: $(git show --stat --format= HEAD | tr '\n' ' ')"
if git rev-parse -q --verify refs/tags/v0.2.0 >/dev/null; then echo "B tag v0.2.0 already exists locally; not recreating"; else git tag -a v0.2.0 -m "Horizon v0.2.0" && echo "B annotated tag v0.2.0 created"; fi
gitauth push forgejo main; PRC=$?
gitauth push forgejo refs/tags/v0.2.0; TRC=$?
gitauth fetch forgejo >/dev/null
RM="$(remote_main)"; LH="$(git rev-parse HEAD)"
RT="$(gitauth ls-remote --tags forgejo 'refs/tags/v0.2.0*' | awk '{print substr($1,1,7)" "$2}' | tr '\n' ' ')"
echo "B push exit $PRC; tag push exit $TRC; HEAD ${LH:0:7}; remote main ${RM:0:7}; left-right $(git rev-list --left-right --count HEAD...forgejo/main)"
echo "B remote tag refs: ${RT:-none}; local tag object $(git rev-parse v0.2.0 | cut -c1-7); local tag commit $(git rev-list -n 1 v0.2.0 | cut -c1-7)"
echo "==== summary: wiki commit $A_COMMIT; version commit $B_COMMIT; gate $GATE"
git status --short
