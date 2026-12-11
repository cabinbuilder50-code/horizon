#!/usr/bin/env bash
# hz-postcheck.sh - Horizon post-check hook: the FINAL step of any Horizon change script.
# Horizon work order: 1) commit + push to Forgejo blake/horizon  2) Archify diagram re-render (+ follow-up commit/push)  3) Qwen wiki DRAFT (never published; awaits Blake's approval).
# Usage: hz-postcheck.sh --change "<name>" --gate pass|fail [--rollback "<cmd>"] [--paths "<p1> <p2>"] [--dry-run] [--no-archify] [--no-wiki]
#        hz-postcheck.sh --wiki-only --change "<name>"   (only the gated wiki draft)
#        hz-postcheck.sh --remote-head                   (print the remote main hash, nothing else)
# Exit: 0 ok | 2 usage | 3 STOP (validate failed, nothing done) | 4 REFUSED (gate not pass) | 5 push/verify MISMATCH | 6 GUARD refused | 8 Archify step failed after a good push
# Auth: ~/horizon/.secrets/forgejo-push.token (write:repository only) goes to git through GIT_CONFIG_* env for one command at a time:
# never on argv, never in git config, never printed. All output passes a redaction filter. No force push, no reset --hard, no clean.
set -uo pipefail
unset GIT_TRACE GIT_TRACE_CURL GIT_CURL_VERBOSE GIT_TRACE_PACKET GIT_INDEX_FILE
H="$HOME/horizon"
cd "$H" || { echo "STOP: $H missing"; exit 3; }
LOG="$H/tools/hz-postcheck.out"
TOKF="$H/.secrets/forgejo-push.token"
REMOTE="forgejo"; BR="main"
TS="$(date +%Y%m%d-%H%M%S)"
CHANGE=""; GATE=""; RB=""; PATHS=""; DRY=0; NOARCH=0; NOWIKI=0; WIKIONLY=0; RHEAD=0
while [ $# -gt 0 ]; do
  case "$1" in
    --change) CHANGE="${2-}"; shift; [ $# -gt 0 ] && shift;;
    --gate) GATE="${2-}"; shift; [ $# -gt 0 ] && shift;;
    --rollback) RB="${2-}"; shift; [ $# -gt 0 ] && shift;;
    --paths) PATHS="${2-}"; shift; [ $# -gt 0 ] && shift;;
    --dry-run) DRY=1; shift;;
    --no-archify) NOARCH=1; shift;;
    --no-wiki) NOWIKI=1; shift;;
    --wiki-only) WIKIONLY=1; shift;;
    --remote-head) RHEAD=1; shift;;
    -h|--help) sed -n '2,10p' "$0"; exit 0;;
    *) echo "usage error: unknown argument $1"; exit 2;;
  esac
done

gitauth() {
  local tok; tok="$(cat "$TOKF" 2>/dev/null)" || return 97
  [ -n "$tok" ] || return 97
  GIT_TERMINAL_PROMPT=0 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="Authorization: token $tok" git "$@"
}
remote_head() { gitauth ls-remote "$REMOTE" "refs/heads/$BR" 2>/dev/null | awk 'NR==1{print $1}'; }
if [ "$RHEAD" = 1 ]; then remote_head; exit 0; fi

TMPD="$(mktemp -d /tmp/hz-postcheck.XXXXXX)"; chmod 700 "$TMPD"
trap 'rm -rf "$TMPD"' EXIT
PY="$TMPD/hzpc.py"
cat > "$PY" <<'HZ_PY_EOF'
import os, sys, re, json, glob, html, hashlib, shutil, subprocess, tempfile, time, urllib.request, urllib.error
H = os.path.expanduser("~/horizon")
SECPATH = re.compile(r'(^|/)\.secrets(/|$)|\.token$|\.pass$|\.key$|(^|/)horizon\.json$|(^|/)\.env$|\.log$|^forgejo(-run)?/')

def secrets():
    vals = []
    files = glob.glob(os.path.expanduser("~/.horizon/*")) + glob.glob(os.path.join(H, ".secrets/*"))
    for f in files:
        try:
            if os.path.isfile(f) and os.path.getsize(f) < 65536:
                v = open(f, "rb").read().strip()
                cand = [v] + [l.strip() for l in v.splitlines()]
                for c in list(cand):
                    if b"=" in c and len(c.split(b"=", 1)[1].strip()) >= 12:
                        cand.append(c.split(b"=", 1)[1].strip().strip(b'"\''))
                for c in cand:
                    if len(c) >= 12 and c not in vals:
                        vals.append(c)
        except OSError:
            pass
    return vals

def redact():
    vals = sorted({v.decode("utf-8", "replace") for v in secrets()}, key=len, reverse=True)
    auth = re.compile(r'(?i)(authorization:\s*(?:token|basic|bearer)\s+)\S+')
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            break
        s = line.decode("utf-8", "replace")
        for v in vals:
            s = s.replace(v, "[REDACTED]")
        s = auth.sub(r'\1[REDACTED]', s)
        sys.stdout.write(s); sys.stdout.flush()
    return 0

def guard():
    names = [n for n in subprocess.run(["git", "diff", "--cached", "--name-only", "-z"], capture_output=True).stdout.decode("utf-8", "replace").split("\0") if n]
    bad = [n for n in names if SECPATH.search(n)]
    if bad:
        print("GUARD REFUSED: staged path(s) match secret patterns: " + ", ".join(bad[:10])); return 1
    diff = subprocess.run(["git", "diff", "--cached", "--binary", "--no-color", "--no-ext-diff"], capture_output=True).stdout
    hits = sum(1 for v in secrets() if v in diff)
    if re.search(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----', diff):
        hits += 1
    if hits:
        print("GUARD REFUSED: staged content contains %d known secret value(s); values not shown" % hits); return 1
    print("GUARD OK: %d staged path(s), no secret paths, no known secret values in the staged diff" % len(names)); return 0

def check_html(p):
    if not os.path.isfile(p) or os.path.getsize(p) < 10000:
        return False, "missing or under 10 KB"
    t = open(p, encoding="utf-8", errors="replace").read()
    if not t.lstrip().lower().startswith("<!doctype html"):
        return False, "no doctype"
    if "</html>" not in t.lower():
        return False, "no closing html tag"
    if 'content="archify' not in t:
        return False, "no archify generator tag"
    return True, "ok"

def archify(mode, base):
    spec = os.path.join(H, "media/horizon-help-arch.json"); out_html = os.path.join(H, "media/horizon-help-arch.html")
    try:
        cfg = json.load(open(os.path.join(H, "horizon.json")))
    except Exception:
        cfg = {}
    a = cfg.get("archify") if isinstance(cfg.get("archify"), dict) else {}
    user = os.path.expanduser("~")
    script = a.get("script") or os.path.join(user, ".agents/skills/archify/bin/archify.mjs")
    cands = [a.get("node"), os.path.join(user, ".local/share/mise/installs/node/latest/bin/node"), shutil.which("node"), "/usr/bin/node", "/usr/local/bin/node"]
    node = next((c for c in cands if c and os.path.isfile(c)), None)
    missing = []
    if not os.path.isfile(spec): missing.append("spec media/horizon-help-arch.json")
    if not node: missing.append("node")
    if not os.path.isfile(script): missing.append("Archify CLI " + script)
    if missing:
        print("ARCHIFY NEEDS-MANUAL: missing " + ", ".join(missing)); return 11
    try:
        kind = json.load(open(spec)).get("diagram_type", "architecture")
    except Exception as e:
        print("ARCHIFY NEEDS-MANUAL: spec is not valid JSON (%s)" % e); return 11
    changed = False
    if base:
        r = subprocess.run(["git", "diff", "--name-only", base, "HEAD", "--", "media/horizon-help-arch.json"], capture_output=True, text=True)
        changed = bool(r.stdout.strip())
    newer = (not os.path.exists(out_html)) or os.path.getmtime(spec) > os.path.getmtime(out_html)
    need = changed or newer
    print("ARCHIFY: renderer %s via %s; spec changed in pushed range: %s; spec newer than html: %s -> re-render needed: %s" % (script.replace(user, "~"), node.replace(user, "~"), changed, newer, need))
    if mode == "real" and not need:
        print("ARCHIFY UP-TO-DATE: diagram already matches its spec (edit media/horizon-help-arch.json to change the picture)"); return 10
    env = {"PATH": os.path.dirname(node) + ":/usr/bin:/bin", "HOME": user, "ARCHIFY_UPDATE_CHECK_DISABLED": "1"}
    td = tempfile.mkdtemp(prefix="hz-arch-"); out = os.path.join(td, "arch.html")
    try:
        r = subprocess.run([node, script, "validate", kind, spec, "--quality", "standard"], capture_output=True, text=True, timeout=90, env=env, cwd=td)
        if r.returncode != 0:
            print("ARCHIFY FAILED: validate exit %d: %s" % (r.returncode, (r.stdout + r.stderr)[-300:].replace("\n", " "))); return 12
        r = subprocess.run([node, script, "render", kind, spec, out], capture_output=True, text=True, timeout=90, env=env, cwd=td)
        if r.returncode != 0:
            print("ARCHIFY FAILED: render exit %d: %s" % (r.returncode, (r.stdout + r.stderr)[-300:].replace("\n", " "))); return 12
        ok, why = check_html(out)
        if not ok:
            print("ARCHIFY FAILED: rendered file check: " + why); return 12
        size = os.path.getsize(out)
        if mode == "dry":
            print("ARCHIFY DRY: validate OK, rendered the spec to a temp file (%d bytes, valid Archify HTML); media/horizon-help-arch.html not touched; a real run would %s" % (size, "replace it" if need else "leave it (up to date)")); return 0
        bak = out_html + ".bak.%s-autopush" % time.strftime("%Y%m%d-%H%M%S")
        if os.path.exists(out_html):
            shutil.copy2(out_html, bak); print("ARCHIFY backup: " + os.path.relpath(bak, H))
        tmp = os.path.join(H, "media", ".hz-arch-new.bak.tmp")
        shutil.copyfile(out, tmp); os.replace(tmp, out_html)
        ok, why = check_html(out_html)
        if not ok:
            if os.path.exists(bak): shutil.copy2(bak, out_html)
            print("ARCHIFY MISMATCH: installed file failed check (%s); restored backup" % why); return 12
        print("ARCHIFY REPLACED: media/horizon-help-arch.html re-rendered from its spec (%d bytes)" % size); return 0
    except subprocess.TimeoutExpired:
        print("ARCHIFY FAILED: archify timed out"); return 12
    finally:
        shutil.rmtree(td, ignore_errors=True)

def wiki(change):
    URL = "http://127.0.0.1:8091"
    wikip = os.path.join(H, "media/horizon-help.html")
    def req(method, path, body=None, timeout=10):
        data = None if body is None else json.dumps(body).encode()
        r = urllib.request.Request(URL + path, data=data, method=method)
        if data is not None: r.add_header("Content-Type", "application/json")
        r.add_header("Origin", URL)
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp: return resp.status, resp.read()
        except urllib.error.HTTPError as e: return e.code, e.read()
        except Exception as e: return 0, str(e).encode()
    c, _ = req("GET", "/health", timeout=5)
    if c != 200:
        print("WIKI SKIPPED: Horizon /health answered %s, so Qwen is unreachable through Horizon" % c); return 0
    if not os.path.isfile(wikip):
        print("WIKI SKIPPED: media/horizon-help.html missing"); return 0
    orig = open(wikip, "rb").read(); sha0 = hashlib.sha256(orig).hexdigest()
    stat = subprocess.run(["git", "show", "--stat", "--format=%s", "HEAD"], capture_output=True, text=True).stdout[:1500]
    prompt = ("Draft a short addition for Horizon's help wiki (media/horizon-help.html). It is a DRAFT for Blake to review and will not be published automatically.\n"
              "Change that just passed its live checks: %s\nLatest commit summary:\n%s\n"
              "Reply with ONLY one HTML fragment: <section class=\"hz-auto-draft\"><h2>short title</h2><p>2 to 4 plain sentences on what changed and how Blake uses it</p></section>. "
              "No frame, no OPTIONS line, no markdown, no scripts, no links.") % (change, stat)
    body = {"model": "Qwen4-35B-A3B-oQ4e-mtp", "stream": False, "messages": [{"role": "user", "content": prompt}]}
    t0 = time.time()
    c, raw = req("POST", "/v1/chat/completions", body, timeout=240)
    if c != 200:
        print("WIKI SKIPPED: Qwen call through Horizon answered HTTP %s" % c); return 0
    try:
        text = json.loads(raw)["choices"][0]["message"]["content"] or ""
    except Exception:
        print("WIKI SKIPPED: unreadable Qwen reply"); return 0
    m = re.search(r'<section\b.*?</section>', text, re.S | re.I)
    frag = m.group(0) if m else ""
    frag = re.sub(r'<script\b.*?<\/script>', '', frag, flags=re.S | re.I)
    frag = re.sub(r'\son\w+\s*=\s*("[^"]*"|\'[^\']*\')', '', frag)
    if not frag:
        print("WIKI SKIPPED: Qwen reply had no <section> fragment (%d chars)" % len(text)); return 0
    ts = time.strftime("%Y%m%d-%H%M%S")
    ce = html.escape(change)
    banner = ('\n<!-- HZ-AUTO-DRAFT %s: Qwen draft for change "%s". NOT published; awaits Blake approval. -->\n'
              '<div class="hz-auto-draft-box" style="border:2px dashed #c9a227;padding:12px;margin:16px 0;">'
              '<p><strong>DRAFT, not published.</strong> Qwen wrote this for: %s. Blake approves it before it goes into the wiki.</p>\n%s\n</div>\n') % (ts, ce.replace("--", "- -"), ce, frag)
    s = orig.decode("utf-8", "replace"); i = s.lower().rfind("</body>")
    draft = s[:i] + banner + s[i:] if i >= 0 else s + banner
    d = os.path.join(H, "media/drafts"); os.makedirs(d, exist_ok=True)
    out = os.path.join(d, "horizon-help.draft-%s.html" % ts)
    with open(out, "w", encoding="utf-8") as f: f.write(draft)
    if hashlib.sha256(open(wikip, "rb").read()).hexdigest() != sha0:
        print("WIKI MISMATCH: live wiki changed during the draft step"); return 1
    if not os.path.isfile(out) or os.path.getsize(out) <= len(orig):
        print("WIKI MISMATCH: draft file not written correctly"); return 1
    print("WIKI DRAFT: media/drafts/%s (%d bytes, Qwen %.0f s); live media/horizon-help.html unchanged; AWAITS BLAKE'S APPROVAL, not published" % (os.path.basename(out), len(draft.encode()), time.time() - t0))
    return 0

if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "redact": sys.exit(redact())
    if cmd == "guard": sys.exit(guard())
    if cmd == "archify": sys.exit(archify(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ""))
    if cmd == "wiki": sys.exit(wiki(sys.argv[2]))
    sys.exit(2)
HZ_PY_EOF

exec > >(python3 "$PY" redact | tee -a "$LOG") 2>&1
log() { echo "[hz-postcheck $(date '+%H:%M:%S')] $*"; }
[ -n "$CHANGE" ] || CHANGE="unnamed change"
log "==== $TS INTENT: change='$CHANGE' gate=${GATE:-missing} dry-run=$DRY archify=$((1-NOARCH)) wiki=$((1-NOWIKI)) wiki-only=$WIKIONLY"
git rev-parse --git-dir >/dev/null 2>&1 || { log "STOP: $H is not a git repo"; exit 3; }

if [ "$WIKIONLY" = 1 ]; then
  log "STEP wiki (gated draft only)"
  python3 "$PY" wiki "$CHANGE"; W=$?
  log "wiki-only done (exit $W)"; exit $W
fi

CUR="$(git branch --show-current)"
[ "$CUR" = "$BR" ] || { log "STOP: branch is '$CUR', expected $BR; nothing done"; exit 3; }
git remote get-url "$REMOTE" >/dev/null 2>&1 || { log "STOP: no git remote named $REMOTE"; exit 3; }
stage() { if [ -n "$PATHS" ]; then git add -A -- $PATHS; else git add -A; fi; }
staged_list() { git ls-files -s | sha256sum | cut -c1-64; }

if [ "$GATE" != "pass" ]; then
  log "VALIDATE: gate='${GATE:-missing}' is not pass -> rollback path; nothing will be committed or pushed"
  H0="$(git rev-parse HEAD)"; RBRC="none given"
  if [ -n "$RB" ]; then log "running caller rollback"; bash -c "$RB"; RBRC=$?; log "caller rollback exit $RBRC"; fi
  git reset -q
  NST="$(git diff --cached --name-only | wc -l)"
  [ "$NST" = 0 ] || log "MISMATCH: $NST path(s) still staged after unstage"
  [ "$(git rev-parse HEAD)" = "$H0" ] || log "MISMATCH: HEAD moved during rollback path"
  log "REFUSED: gate not pass for '$CHANGE'; index unstaged ($NST staged left), no commit, no push (caller rollback: $RBRC)"
  exit 4
fi

[ -s "$TOKF" ] || { log "STOP: push token file missing ($TOKF)"; exit 3; }
[ "$(stat -c %a "$TOKF")" = 600 ] || { log "STOP: push token file mode is not 600"; exit 3; }
git check-ignore -q "$TOKF" || { log "STOP: push token file is not git-ignored"; exit 3; }
H0="$(git rev-parse HEAD)"; R0="$(remote_head)"
[ -n "$R0" ] || { log "STOP: cannot read $REMOTE/$BR with the push token (auth or network); nothing done"; exit 3; }
log "VALIDATE: gate pass; local HEAD ${H0:0:12}; remote $BR ${R0:0:12}; push token present, 600, ignored"
if [ "$R0" != "$H0" ] && ! git merge-base --is-ancestor "$R0" "$H0" 2>/dev/null; then
  log "STOP: remote $BR has commits that local lacks (or history diverged); no force push; nothing done"; exit 3
fi

push_verify() {
  local want r rc; want="$(git rev-parse HEAD)"
  gitauth push --porcelain "$REMOTE" "HEAD:refs/heads/$BR" 2>&1; rc=$?
  if [ $rc != 0 ]; then log "PUSH FAILED ($1): git exit $rc; local commit ${want:0:12} kept, not rewritten"; return 1; fi
  r="$(remote_head)"
  if [ "$r" != "$want" ]; then log "MISMATCH ($1): remote $BR ${r:0:12} != local ${want:0:12}"; return 1; fi
  log "PUSHED ($1): remote $BR == local HEAD ${want:0:12} (double-verified with ls-remote)"
}

if [ "$DRY" = 1 ]; then
  log "STEP 1 DRY-RUN: stage into a TEMP index (real index untouched), guard, push --dry-run"
  IS0="$(staged_list)"
  IDX="$TMPD/index"; [ -f .git/index ] && cp .git/index "$IDX"
  export GIT_INDEX_FILE="$IDX"
  if ! stage; then unset GIT_INDEX_FILE; log "MISMATCH: git add failed in temp index"; exit 5; fi
  python3 "$PY" guard; G=$?
  N="$(git diff --cached --name-only | wc -l)"
  if [ $G != 0 ]; then unset GIT_INDEX_FILE; log "REFUSED (dry-run): secret guard; nothing pushed"; exit 6; fi
  if [ "$N" = 0 ]; then
    log "NOTHING-TO-COMMIT (dry-run): would push existing HEAD"; REF="$H0"
  else
    TREE="$(git write-tree)"
    REF="$(git commit-tree "$TREE" -p "$H0" -m "horizon: $CHANGE (auto, checks passed $TS) [dry-run]")"
    log "dry-run: $N staged path(s) -> unreferenced commit object ${REF:0:12} (no branch or ref moved)"
  fi
  unset GIT_INDEX_FILE
  gitauth push --dry-run --porcelain "$REMOTE" "$REF:refs/heads/$BR" 2>&1; PRC=$?
  R1="$(remote_head)"; H1="$(git rev-parse HEAD)"; IS1="$(staged_list)"
  OK=yes
  [ $PRC = 0 ] && log "push --dry-run: AUTH OK, exit 0" || { log "MISMATCH: push --dry-run exit $PRC"; OK=no; }
  [ "$R1" = "$R0" ] && log "remote $BR unchanged: ${R1:0:12}" || { log "MISMATCH: remote $BR changed ${R0:0:12} -> ${R1:0:12}"; OK=no; }
  [ "$H1" = "$H0" ] && log "local HEAD unchanged: ${H1:0:12}" || { log "MISMATCH: local HEAD moved"; OK=no; }
  [ "$IS1" = "$IS0" ] && log "real index unchanged" || { log "MISMATCH: real index changed"; OK=no; }
  if [ "$NOARCH" = 1 ]; then log "STEP 2 ARCHIFY skipped (--no-archify)"; else log "STEP 2 ARCHIFY (dry: temp render only)"; python3 "$PY" archify dry "$R0" || log "ARCHIFY dry step exit $? (see line above)"; fi
  if [ "$NOWIKI" = 1 ]; then log "STEP 3 WIKI skipped (--no-wiki)"; else log "STEP 3 WIKI (dry): would ask Qwen for a DRAFT in media/drafts/ after a real push; never overwrites media/horizon-help.html"; fi
  if [ "$OK" = yes ]; then log "DRY-RUN COMPLETE: auth OK, remote $BR unchanged ${R1:0:12}, HEAD unchanged, real index unchanged"; exit 0; fi
  log "DRY-RUN MISMATCH"; exit 5
fi

log "STEP 1 GIT: stage, guard, commit, push"
if ! stage; then git reset -q; log "MISMATCH: git add failed; unstaged"; exit 5; fi
if ! python3 "$PY" guard; then git reset -q; log "REFUSED: secret guard; unstaged, nothing committed or pushed"; exit 6; fi
N="$(git diff --cached --name-only | wc -l)"
if [ "$N" = 0 ]; then
  if [ "$R0" = "$H0" ]; then log "NOTHING-TO-COMMIT: working tree matches HEAD and remote; push, Archify and wiki skipped"; exit 0; fi
  log "NOTHING-TO-COMMIT: local is ahead of remote; pushing existing commits"
else
  git commit -q -m "horizon: $CHANGE (auto, checks passed $TS)" || { git reset -q; log "MISMATCH: commit failed; unstaged"; exit 5; }
  log "committed $(git rev-parse --short HEAD): $N path(s)"
fi
push_verify "change" || exit 5
RC=0
if [ "$NOARCH" = 1 ]; then log "STEP 2 ARCHIFY skipped (--no-archify)"; else
  log "STEP 2 ARCHIFY (after verified push)"
  python3 "$PY" archify real "$R0"; A=$?
  case $A in
    0) git add -- media/horizon-help-arch.html
       if python3 "$PY" guard && git commit -q -m "horizon: Archify diagram re-render after $CHANGE (auto)"; then push_verify "archify" || RC=8
       else git reset -q; log "MISMATCH: Archify follow-up commit refused or failed; unstaged"; RC=8; fi;;
    10) : ;;
    11) log "ARCHIFY NEEDS-MANUAL (see line above); push stands";;
    *) log "ARCHIFY FAILED (exit $A); old diagram kept; push stands"; RC=8;;
  esac
fi
if [ "$NOWIKI" = 1 ]; then log "STEP 3 WIKI skipped (--no-wiki)"; else log "STEP 3 WIKI (gated draft, never published)"; python3 "$PY" wiki "$CHANGE" || log "WIKI step exit $? (draft only; nothing published)"; fi
log "COMPLETE: '$CHANGE' pushed to $REMOTE/$BR $(git rev-parse --short HEAD) (exit $RC)"
exit $RC
