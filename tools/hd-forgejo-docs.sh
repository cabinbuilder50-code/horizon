#!/usr/bin/env bash
# INTENT: Qwen (via Horizon) writes a clean horizon-docs README, then a LAN-only user-level Forgejo on <DESKTOP_LAN_IP> gets repo blake/horizon-docs with it. VALIDATE: read-only pre-checks + Qwen gate before any write/install. DOUBLE-VERIFY: fetch README back (API + raw), md5 + gate re-check; then wiki link with section-hash/parse/served checks. COMPLETE only if both match.
set -Eeuo pipefail
STEP="init"
trap 'rc=$?; echo "FAILED at step [$STEP] (line $LINENO, exit $rc)" >&2' ERR
umask 022

H="$HOME/horizon"
FJ="$H/forgejo"
RUN="$H/forgejo-run"
SEC="$HOME/.horizon"
IP="<DESKTOP_LAN_IP>"
UNIT_NAME="horizon-forgejo.service"
UNIT="$HOME/.config/systemd/user/$UNIT_NAME"
TS="$(date +%Y%m%d-%H%M%S)"
PRIOR="/tmp/hd-qwen-readme-response.json"
TMPD="$(mktemp -d /tmp/hd-forgejo-docs.XXXXXX)"
chmod 700 "$TMPD"
trap 'rm -rf "$TMPD"' EXIT
BACKUPS=()
step() { STEP="$1"; echo; echo "==== STEP $1  $(date '+%I:%M:%S %p %Z')"; }

# ---------------------------------------------------------------- python helper (temp, removed on exit)
cat > "$TMPD/hd.py" <<'PY'
import base64, hashlib, json, re, sys, time, urllib.request, urllib.error

LABEL_RE = re.compile(r"\[\d+ chars\]")
FRAME_RE = re.compile(r'(EVENT HORIZON|STUDIO\s*//\s*M1|XAI\s*//\s*CLOUD|OPTIONS</span>|class="hz-detail"|class="hz-tex"|linear-gradient\(160deg|#78824b66|HEADLINE IN CAPS)', re.I)
BASE_PROMPT = r'''You are writing the first README.md for Horizon's internal documentation repo, hosted on a LAN-only Forgejo, self-hosted on the Desktop, LAN only instance. Output ONLY the Markdown file: no preamble, no planning notes, no closing remarks.

Facts (use these and nothing else; write "TBD" where a fact is missing):
- Horizon is Blake's local chat console, a Rust server on Desktop Omarchy serving 127.0.0.1:8091, with the chat page at /admin/chat. It talks to Qwen4-35B-A3B on the Mac Studio's oMLX server, and to Grok in the cloud.
- Documentation has three legs:
  1. The wiki, /horizon/help (file `media/horizon-help.html`): the source of truth for what Horizon is and does. It records only what has been proven live.
  2. The Archify diagrams (`media/archify-*.json`, with `.md` exports): pictures of Horizon derived from the wiki. Their markdown exports are the WORKFLOW routing map for Leia.
  3. This repo: version history for the docs, plus what the wiki and diagrams don't hold (TBD; suggest a short list).
- horizon__leia (Leia) is Horizon's on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches a tool's full schema only when that tool is picked. She is not a file tool or a command tool.

Write, for a new reader:
1. A two-sentence "What Horizon is".
2. "The three documentation legs": one short paragraph each, saying where each one lives and what it is for.
3. "What this repo will hold": a suggested folder layout as a code block, with a one-line purpose for each folder.
4. "Rules": the wiki changes only after live testing, diagrams follow the wiki, and nothing in this repo leaves the LAN.

Keep it under 60 lines. Plain words, no marketing tone.'''

LEIA = ("horizon__leia (Leia) is Horizon's on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches a tool's "
        "full schema only when that tool is picked. She is not a file tool or a command tool.")


def first_heading(t):
    for ln in t.splitlines():
        if ln.startswith("# "):
            return ln.rstrip()
    return None


def gate(t):
    probs = []
    s = (t or "").strip()
    if len(s) < 200:
        probs.append("content empty or under 200 chars (%d)" % len(s))
    if LABEL_RE.search(s):
        probs.append("contains [N chars] labels (%d)" % len(LABEL_RE.findall(s)))
    h = first_heading(s)
    if h is None:
        probs.append("no '# ' heading")
    else:
        n = sum(1 for ln in s.splitlines() if ln.rstrip() == h)
        if n > 1:
            probs.append("first heading %r appears %d times" % (h, n))
    seen = {}
    for p in re.split(r"\n\s*\n", s):
        p = re.sub(r"\s+", " ", p).strip()
        if len(p) >= 80:
            seen[p] = seen.get(p, 0) + 1
    rep = [p for p, c in seen.items() if c > 1]
    if rep:
        probs.append("%d paragraph(s) >=80 chars repeat, e.g. %r" % (len(rep), rep[0][:90]))
    return probs


def first_clean_copy(content):
    t = re.sub(r"^\[\d+ chars\] ?", "", content, flags=re.M)
    h = first_heading(t)
    if not h:
        return t.strip()
    i = t.find(h)
    j = t.find("\n" + h, i + len(h))
    return (t[i:j] if j > 0 else t[i:]).strip()


def cmd_inspect_prior(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
        c = ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    except Exception as e:
        print("prior response unreadable: %r" % e)
        return
    h = first_heading(c)
    heads = sum(1 for ln in c.splitlines() if h and ln.rstrip() == h)
    print("prior response: %d chars | [N chars] labels: %d | first heading %r appears %d times (repeated blocks: %d)"
          % (len(c), len(LABEL_RE.findall(c)), h, heads, max(0, heads - 1)))
    clean = first_clean_copy(c)
    print("prior first clean copy: %d chars, gate problems: %s" % (len(clean), gate(clean) or "none"))


def strip_wrappers(c):
    notes = []
    t = c
    if re.search(r"<think\b", t, re.I):
        t = re.sub(r"<think\b.*?</think>", "", t, flags=re.I | re.S)
        notes.append("think block stripped")
    if FRAME_RE.search(t) or re.match(r"\s*<", t):
        lines = t.splitlines()
        k = next((i for i, ln in enumerate(lines) if ln.startswith("# ")), 0)
        body = [ln for ln in lines[k:] if not re.fullmatch(r"\s*<[^>]+>\s*", ln) and not FRAME_RE.search(ln)]
        t = "\n".join(body)
        notes.append("Horizon answer-frame wrapper stripped")
    m = re.fullmatch(r"\s*\x60\x60\x60(?:markdown|md)?\s*\n(.*)\n\x60\x60\x60\s*", t, re.S)
    if m:
        t = m.group(1)
        notes.append("outer markdown fence stripped")
    return t.strip() + "\n", notes


def cmd_qwen(prior_path, raw_out, readme_out):
    try:
        d = json.load(open(prior_path, encoding="utf-8"))
        prior = first_clean_copy(((d.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    except Exception:
        prior = "(prior draft unreadable)"
    prompt = (BASE_PROMPT + "\n\n"
        "A prior draft is below. Deduplicate and clean it, correct it to the facts above, and emit the README exactly once: "
        "Markdown only, no repeated blocks, no '[N chars]' labels, no preamble, no HTML. "
        "Do not call any tools; answer directly with the finished file.\n\n"
        "PRIOR DRAFT:\n" + prior)
    body = {"model": "Qwen4-35B-A3B-oQ4e-mtp", "stream": False, "max_tokens": 2000, "tool_choice": "none", "messages": [{"role": "user", "content": prompt}]}
    t0 = time.time(); status = 0; raw = b""
    try:
        req = urllib.request.Request("http://127.0.0.1:8091/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=300) as f:
            status = f.status; raw = f.read()
    except urllib.error.HTTPError as e:
        status = e.code; raw = e.read()
    except Exception as e:
        raw = ("REQUEST ERROR: %r" % e).encode()
    el = time.time() - t0
    open(raw_out, "wb").write(raw)
    print("qwen: HTTP %s in %.1f s; raw saved to %s" % (status, el, raw_out))
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
        ch = (d.get("choices") or [{}])[0]
        c = (ch.get("message") or {}).get("content") or ""
        fr = ch.get("finish_reason"); usage = d.get("usage") or {}
    except Exception:
        c, fr, usage = "", None, {}
    print("qwen: finish_reason=%s prompt_tokens=%s completion_tokens=%s total_tokens=%s content_chars=%d"
          % (fr, usage.get("prompt_tokens"), usage.get("completion_tokens"), usage.get("total_tokens"), len(c)))
    t, notes = strip_wrappers(c)
    print("qwen: wrappers: %s" % (", ".join(notes) or "none (no frame wrapper present)"))
    probs = gate(t)
    if status != 200:
        probs.insert(0, "HTTP %s" % status)
    if fr == "length":
        probs.append("finish_reason=length (truncated)")
    if fr == "tool_calls":
        tc = (ch.get("message") or {}).get("tool_calls") if isinstance(d, dict) else None
        names = [((x or {}).get("function") or {}).get("name") for x in (tc or [])]
        probs.append("finish_reason=tool_calls (Qwen asked for tools %s instead of answering)" % names)
    if probs:
        print("MISMATCH: Qwen README gate failed: " + "; ".join(probs))
        sys.exit(4)
    open(readme_out, "w", encoding="utf-8").write(t)
    print("qwen: GATE PASS; README %d lines, md5 %s -> %s" % (len(t.splitlines()), hashlib.md5(t.encode()).hexdigest(), readme_out))
    print("QWEN_SUMMARY time=%.1fs prompt_tokens=%s completion_tokens=%s frame_stripped=%s"
          % (el, usage.get("prompt_tokens"), usage.get("completion_tokens"), "yes" if any("frame" in n for n in notes) else "no"))


def cmd_gate(path):
    probs = gate(open(path, encoding="utf-8").read())
    if probs:
        print("; ".join(probs)); sys.exit(4)
    print("gate pass")


def cmd_jget(path, key):
    d = json.load(open(path, encoding="utf-8"))
    for k in key.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    print("" if d is None else (json.dumps(d) if isinstance(d, (dict, list)) else d))


def cmd_payload(readme, message, sha, out):
    p = {"content": base64.b64encode(open(readme, "rb").read()).decode(), "message": message}
    if sha:
        p["sha"] = sha
    json.dump(p, open(out, "w"))


def cmd_decode(path, out):
    d = json.load(open(path, encoding="utf-8"))
    open(out, "wb").write(base64.b64decode((d.get("content") if isinstance(d, dict) else "") or ""))


def _sections(htm):
    out = []
    for m in re.finditer(r"<section\b[^>]*>.*?</section>", htm, re.I | re.S):
        sid = (re.search(r'\bid="([^"]+)"', m.group(0)) or [None, "?"])[1]
        out.append((sid, m.start(), m.end(), m.group(0)))
    return out


def _parse_errors(htm):
    from html.parser import HTMLParser
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
    stack, errs = [], []

    class P(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag not in VOID:
                stack.append(tag)
        def handle_endtag(self, tag):
            if tag in VOID:
                return
            if stack and stack[-1] == tag:
                stack.pop()
            else:
                errs.append("unexpected </%s>" % tag)
                if tag in stack:
                    while stack and stack.pop() != tag:
                        pass
    P().feed(htm)
    return errs + (["unclosed: " + ",".join(stack[-5:])] if stack else [])


def cmd_wikilink(wiki, bak, url):
    import shutil
    before = open(bak, encoding="utf-8").read()
    def fail(msg):
        shutil.copy2(bak, wiki)
        ok = open(wiki, encoding="utf-8").read() == before
        print("MISMATCH: wiki link step: %s -> restored %s (byte-identical: %s)" % (msg, bak, ok))
        sys.exit(6)
    if url in before:
        print("wiki already contains %s -> unchanged" % url)
        return
    secs = {x[0]: x for x in _sections(before)}
    target = "tools" if "tools" in secs else ("compare" if "compare" in secs else None)
    if not target:
        fail("no tools or compare section")
    sid, st, en, blk = secs[target]
    line = ('<p>Docs repo: <a href="%s">%s</a> (<code>blake/horizon-docs</code> on Forgejo; LAN only, sign-in required).</p>\n' % (url, url))
    k = blk.find('<p class="top">')
    if k < 0:
        k = blk.rfind("</section>")
    newblk = blk[:k] + line + blk[k:]
    after = before[:st] + newblk + before[en:]
    open(wiki, "w", encoding="utf-8").write(after)
    reread = open(wiki, encoding="utf-8").read()
    if reread != after:
        fail("re-read differs from written text")
    hb = {x[0]: hashlib.md5(x[3].encode()).hexdigest() for x in _sections(before)}
    ha = {x[0]: hashlib.md5(x[3].encode()).hexdigest() for x in _sections(reread)}
    changed = sorted(k2 for k2 in set(hb) | set(ha) if hb.get(k2) != ha.get(k2))
    print("wiki: line added to section %r: %s" % (target, line.strip()))
    print("wiki: sections changed: %s (of %d)" % (changed, len(hb)))
    if changed != [target]:
        fail("sections changed %s, expected only %s" % (changed, target))
    eb, ea = _parse_errors(before), _parse_errors(reread)
    print("wiki: HTML parse issues before %d, after %d" % (len(eb), len(ea)))
    if len(ea) > len(eb):
        fail("HTML parse got worse: %s" % ea[:3])
    try:
        with urllib.request.urlopen("http://127.0.0.1:8091/horizon/help", timeout=20) as f:
            code, served = f.status, f.read().decode("utf-8", "replace")
    except Exception as e:
        code, served = 0, repr(e)
    print("wiki: GET /horizon/help HTTP %s, contains link: %s, equals disk: %s" % (code, url in served, served == reread))
    if code != 200 or url not in served:
        fail("served /horizon/help missing the link (HTTP %s)" % code)
    print("WIKILINK OK section=%s" % target)


if __name__ == "__main__":
    a = sys.argv[1:]
    {"inspect-prior": lambda: cmd_inspect_prior(a[1]), "qwen": lambda: cmd_qwen(a[1], a[2], a[3]), "gate": lambda: cmd_gate(a[1]),
     "jget": lambda: cmd_jget(a[1], a[2]), "payload": lambda: cmd_payload(a[1], a[2], a[3], a[4]), "decode": lambda: cmd_decode(a[1], a[2]), "wikilink": lambda: cmd_wikilink(a[1], a[2], a[3])}[a[0]]()
PY
PYH() { python3 "$TMPD/hd.py" "$@"; }

port_busy() { [ -n "$(ss -ltnH "sport = :$1" 2>/dev/null)" ]; }

# ================================================================ 1. VALIDATE (read-only)
step "1 VALIDATE (read-only)"
[ "$(id -un)" = "blake" ] || { echo "STOP: must run as blake (is $(id -un))"; exit 3; }
FORGEJO_BIN="$(command -v forgejo || true)"
if [ -n "$FORGEJO_BIN" ]; then echo "forgejo: $FORGEJO_BIN ($(forgejo --version 2>/dev/null | head -1))"; NEED_INSTALL=0
else echo "forgejo: NOT installed -> script will PAUSE after the Qwen gate for Blake to type: sudo pacman -S --needed forgejo"; NEED_INSTALL=1; fi
PKG="$(pacman -Q forgejo 2>/dev/null || echo none)"
UUNITS="$(systemctl --user list-unit-files --no-legend 2>/dev/null | grep -i forgejo | awk '{print $1"("$2")"}' | tr '\n' ' ' || true)"
SUNITS="$(systemctl list-unit-files --no-legend 2>/dev/null | grep -i forgejo | awk '{print $1"("$2")"}' | tr '\n' ' ' || true)"
SACTIVE="$(systemctl is-active forgejo.service 2>/dev/null || true)"
LIST=""
for p in 3000 2222 3300 3301 3302 3303 3304 3305 3306 3307 3308 3309; do l="$(ss -ltnH "sport = :$p" 2>/dev/null | awk '{print $4}' | tr '\n' ' ')"; [ -n "$l" ] && LIST="$LIST :$p=[$l]"; done
DIRS=""
for d in "$H/forgejo" /var/lib/forgejo /etc/forgejo; do [ -e "$d" ] && DIRS="$DIRS $d"; done
SUDO_N="not used (this script never calls sudo)"
PRE=no
{ [ -n "$FORGEJO_BIN" ] || [ "$PKG" != none ] || [ -n "$UUNITS$SUNITS" ] || [ -n "$DIRS" ]; } && PRE=yes
echo "FORGEJO PRE-INSTALLED: $PRE | binary=${FORGEJO_BIN:-none} | pacman=$PKG | user units=${UUNITS:-none} | system units=${SUNITS:-none} (forgejo.service $SACTIVE) | listeners(3000,2222,3300-3309)=${LIST:-none} | dirs=${DIRS:-none} | sudo -n true: $SUDO_N"
U_ACT="$(systemctl --user is-active horizon.service 2>/dev/null || true)"; S_ACT="$(systemctl is-active horizon.service 2>/dev/null || true)"
echo "horizon.service: user=$U_ACT system=$S_ACT"
HCODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:8091/v1/models || true)"
echo "127.0.0.1:8091 /v1/models -> HTTP $HCODE"
[ "$HCODE" = "200" ] || { echo "STOP: Horizon not answering on 127.0.0.1:8091"; exit 3; }
[ "$U_ACT" = "active" ] || [ "$S_ACT" = "active" ] || echo "WARN: horizon.service not reported active (but 8091 answers)"
LASTCHAT="$(grep ' CHAT ' "$H/horizon.log" 2>/dev/null | tail -1 || true)"
echo "last CHAT line: ${LASTCHAT:-<none>}"
case "$LASTCHAT" in *"user:1676]"*) echo "  -> still the README test (user:1676)";; *) echo "  -> newer than the README test (informational)";; esac
if [ -f "$PRIOR" ]; then PYH inspect-prior "$PRIOR"; else echo "prior response $PRIOR: MISSING (Qwen gets no prior draft)"; fi
ip -4 -o addr show | grep -qF " $IP/" || { echo "STOP: $IP is not assigned on this host"; exit 3; }
echo "LAN address $IP present"
REUSE=0
if [ -d "$FJ" ]; then
  if [ "$(systemctl --user is-active "$UNIT_NAME" 2>/dev/null || true)" = "active" ] && [ -f "$FJ/custom/conf/app.ini" ]; then
    REUSE=1; PORT="$(sed -n 's/^HTTP_PORT *= *//p' "$FJ/custom/conf/app.ini" | head -1)"
    echo "$FJ exists with a running $UNIT_NAME -> reuse idempotently (port $PORT)"
  else echo "$FJ exists without a running instance -> will move aside to $FJ.bak.$TS after the Qwen gate"; fi
else echo "$FJ does not exist (fresh install)"; fi
if [ "$REUSE" = 0 ]; then
  PORT=""
  for p in 3300 3301 3302 3303 3304 3305 3306 3307 3308 3309; do if ! port_busy "$p"; then PORT="$p"; break; fi; echo "port $p busy"; done
  [ -n "$PORT" ] || { echo "STOP: ports 3300-3309 all busy"; exit 3; }
fi
echo "chosen port: $PORT"
BASE="http://$IP:$PORT"

# ================================================================ 2. QWEN (before any write; gate fail = nothing created)
step "2 QWEN via Horizon + GATE"
mkdir -p "$RUN"
RAW="$RUN/qwen-raw-$TS.json"; README="$RUN/README-$TS.md"
set +e
PYH qwen "$PRIOR" "$RAW" "$README" | tee "$TMPD/qwen.out"
QRC=${PIPESTATUS[0]}
set -e
if [ "$QRC" != 0 ]; then echo "Qwen gate failed (exit $QRC): nothing installed or created beyond the raw reply $RAW"; exit 4; fi
QSUM="$(grep '^QWEN_SUMMARY' "$TMPD/qwen.out" | sed 's/^QWEN_SUMMARY //' || true)"

# ---------------------------------------------------------------- 2b. PAUSE: Blake installs forgejo himself (script never calls sudo)
if [ "$NEED_INSTALL" = 1 ]; then
  step "2b PAUSE for Blake's sudo (script does not call sudo)"
  WAIT="${HZ_FJ_WAIT:-660}"
  echo "################################################################"
  echo "## BLAKE: open a terminal and type:"
  echo "##     sudo pacman -S --needed forgejo"
  echo "## (Arch package from the official extra repo; enter your password there)"
  echo "## Waiting up to $WAIT s; this script continues on its own once installed."
  echo "################################################################"
  command -v notify-send >/dev/null && notify-send -u critical "Horizon Forgejo" "Type in a terminal: sudo pacman -S --needed forgejo" || true
  T0=$(date +%s)
  until pacman -Q forgejo >/dev/null 2>&1 && command -v forgejo >/dev/null; do
    if [ $(( $(date +%s) - T0 )) -ge "$WAIT" ]; then echo "STOP: forgejo not installed within $WAIT s; nothing else changed. Install it, then re-run this script."; exit 3; fi
    sleep 5
  done
  echo "detected: $(pacman -Q forgejo)"
  FORGEJO_BIN="$(command -v forgejo)"
fi
FJVER="$(forgejo --version 2>/dev/null | head -1)"
echo "forgejo version: $FJVER"
FJ_CLI=(forgejo --config "$FJ/custom/conf/app.ini" --work-path "$FJ")
export FORGEJO_WORK_DIR="$FJ" GITEA_WORK_DIR="$FJ"

# ================================================================ 3. FORGEJO (user level)
step "3 FORGEJO user-level instance"
mkdir -p "$SEC"; chmod 700 "$SEC"
if [ "$REUSE" = 0 ]; then
  if [ -d "$FJ" ]; then mv "$FJ" "$FJ.bak.$TS"; BACKUPS+=("$FJ.bak.$TS"); echo "moved old $FJ -> $FJ.bak.$TS"; fi
  mkdir -p "$FJ/custom/conf" "$FJ/data" "$FJ/repos" "$FJ/log"
  INI="$FJ/custom/conf/app.ini"
  SK="$(forgejo generate secret SECRET_KEY)"; IT="$(forgejo generate secret INTERNAL_TOKEN)"; JW="$(forgejo generate secret JWT_SECRET)"
  ( umask 077; cat > "$INI" <<EOF
APP_NAME = Horizon Forgejo
RUN_USER = blake
RUN_MODE = prod
WORK_PATH = $FJ

[server]
PROTOCOL = http
DOMAIN = $IP
HTTP_ADDR = $IP
HTTP_PORT = $PORT
ROOT_URL = http://$IP:$PORT/
DISABLE_SSH = true
START_SSH_SERVER = false
OFFLINE_MODE = true
LFS_START_SERVER = false
APP_DATA_PATH = $FJ/data

[database]
DB_TYPE = sqlite3
PATH = $FJ/data/forgejo.db

[repository]
ROOT = $FJ/repos

[log]
ROOT_PATH = $FJ/log
MODE = file
LEVEL = Info

[security]
INSTALL_LOCK = true
SECRET_KEY = $SK
INTERNAL_TOKEN = $IT

[oauth2]
JWT_SECRET = $JW

[service]
DISABLE_REGISTRATION = true
REQUIRE_SIGNIN_VIEW = true

[mailer]
ENABLED = false

[picture]
DISABLE_GRAVATAR = true
ENABLE_FEDERATED_AVATAR = false

[cron.update_checker]
ENABLED = false

[federation]
ENABLED = false

[migrations]
ALLOW_LOCALNETWORKS = false

[webhook]
ALLOWED_HOST_LIST = loopback

[session]
PROVIDER = file
EOF
  )
  unset SK IT JW
  chmod 600 "$INI"
  echo "wrote $INI (600, secrets not shown)"
  mkdir -p "$(dirname "$UNIT")"
  if [ -f "$UNIT" ]; then cp -a "$UNIT" "$UNIT.bak.$TS"; BACKUPS+=("$UNIT.bak.$TS"); fi
  cat > "$UNIT" <<EOF
[Unit]
Description=Horizon Forgejo (LAN only, $IP:$PORT)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=$FJ
Environment=FORGEJO_WORK_DIR=$FJ
Environment=GITEA_WORK_DIR=$FJ
Environment=USER=blake
Environment=HOME=$HOME
ExecStart=$FORGEJO_BIN web --config $FJ/custom/conf/app.ini --work-path $FJ
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
  echo "wrote $UNIT"
  systemctl --user daemon-reload
  systemctl --user enable --now "$UNIT_NAME"
fi
echo "waiting for $BASE/api/v1/version ..."
UP=""
for i in $(seq 1 60); do
  c="$(curl -s -o "$TMPD/ver" -w '%{http_code}' --max-time 3 "$BASE/api/v1/version" || true)"
  case "$c" in 200|401|403) UP="$c"; break;; esac
  sleep 1
done
[ -n "$UP" ] || { echo "MISMATCH: Forgejo did not answer on $BASE within 60 s"; systemctl --user status "$UNIT_NAME" --no-pager -l | tail -20 || true; tail -20 "$FJ/log/forgejo.log" 2>/dev/null || true; exit 5; }
echo "Forgejo answering (HTTP $UP after $i s)"
BINDS="$(ss -ltnH "sport = :$PORT" | awk '{print $4}' | sort -u)"
echo "listening sockets on :$PORT: $(echo $BINDS)"
BIND_OK=yes
for b in $BINDS; do [ "$b" = "$IP:$PORT" ] || BIND_OK=no; done
[ -n "$BINDS" ] || BIND_OK=no
echo "bind check (only $IP, not 0.0.0.0/[::]): $BIND_OK"
[ "$BIND_OK" = yes ] || { echo "MISMATCH: Forgejo bound to $(echo $BINDS), expected only $IP:$PORT"; exit 5; }

PASSF="$SEC/forgejo-admin.pass"; TOKF="$SEC/forgejo.token"
if "${FJ_CLI[@]}" admin user list 2>/dev/null | awk 'NR>1{print $2}' | grep -qx blake; then
  echo "admin user blake already exists (reuse; password file: $( [ -f "$PASSF" ] && echo present || echo absent))"
else
  MCP=()
  if "${FJ_CLI[@]}" admin user create --help 2>&1 | grep -q 'must-change-password'; then MCP=(--must-change-password=false); fi
  set +e
  OUT="$("${FJ_CLI[@]}" admin user create --username blake --email user@horizon.lan --admin --random-password "${MCP[@]}" 2>&1)"
  URC=$?
  set -e
  PW="$(printf '%s\n' "$OUT" | sed -n "s/.*generated random password is '\(.*\)'.*/\1/p" | head -1)"
  printf '%s\n' "$OUT" | grep -vi 'password' || true
  if [ "$URC" != 0 ] || [ -z "$PW" ]; then echo "MISMATCH: admin user create failed (exit $URC)"; unset PW OUT; exit 5; fi
  if [ -f "$PASSF" ]; then cp -a "$PASSF" "$PASSF.bak.$TS"; BACKUPS+=("$PASSF.bak.$TS"); fi
  ( umask 077; printf '%s\n' "$PW" > "$PASSF" ); chmod 600 "$PASSF"
  unset PW OUT
  echo "admin user blake created; password saved to $PASSF (600, not shown)"
fi
TOKEN=""
if [ -s "$TOKF" ]; then
  TOKEN="$(cat "$TOKF")"
  c="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: token $TOKEN" "$BASE/api/v1/user" || true)"
  if [ "$c" = 200 ]; then echo "existing token in $TOKF works (reuse)"; else echo "existing token rejected (HTTP $c) -> new token"; cp -a "$TOKF" "$TOKF.bak.$TS"; BACKUPS+=("$TOKF.bak.$TS"); TOKEN=""; fi
fi
if [ -z "$TOKEN" ]; then
  set +e
  TOKEN="$("${FJ_CLI[@]}" admin user generate-access-token --username blake --token-name "horizon-docs-$TS" --scopes write:repository,write:user --raw 2>/dev/null | tail -1)"
  TRC=$?
  set -e
  if [ "$TRC" != 0 ] || [ -z "$TOKEN" ]; then
    set +e
    TOKEN="$("${FJ_CLI[@]}" admin user generate-access-token --username blake --token-name "horizon-docs-$TS-b" --scopes write:repository,write:user 2>/dev/null | sed -n 's/.*successfully created: *//p' | tail -1)"
    set -e
  fi
  [ -n "$TOKEN" ] || { echo "MISMATCH: could not generate access token"; exit 5; }
  ( umask 077; printf '%s\n' "$TOKEN" > "$TOKF" ); chmod 600 "$TOKF"
  echo "access token saved to $TOKF (600, not shown)"
fi
CURLCFG="$TMPD/curl.cfg"
( umask 077; printf 'header = "Authorization: token %s"\nheader = "Content-Type: application/json"\nsilent\nshow-error\nmax-time = 30\n' "$TOKEN" > "$CURLCFG" )
unset TOKEN
api() { local m="$1" p="$2" d="${3:-}"; if [ -n "$d" ]; then curl -K "$CURLCFG" -X "$m" --data-binary "@$d" -o "$TMPD/resp" -w '%{http_code}' "$BASE/api/v1$p"; else curl -K "$CURLCFG" -X "$m" -o "$TMPD/resp" -w '%{http_code}' "$BASE/api/v1$p"; fi; }
c="$(api GET /version)"; APIVER="$(PYH jget "$TMPD/resp" version 2>/dev/null || true)"; echo "API /version (token): HTTP $c version=$APIVER"
c="$(api GET /user)"; [ "$c" = 200 ] || { echo "MISMATCH: token cannot read /user (HTTP $c)"; exit 5; }
echo "token user: $(PYH jget "$TMPD/resp" login)"

# ================================================================ 4. REPO + README
step "4 REPO blake/horizon-docs + README.md"
printf '{"name":"horizon-docs","private":true,"auto_init":false,"description":"Horizon docs: wiki, Archify routing map, code home (LAN only)"}' > "$TMPD/repo.json"
c="$(api POST /user/repos "$TMPD/repo.json")"
case "$c" in 201) echo "repo created";; 409) echo "repo already exists (reuse)";; *) echo "MISMATCH: repo create HTTP $c: $(head -c 300 "$TMPD/resp")"; exit 5;; esac
c="$(api GET /repos/blake/horizon-docs)"; [ "$c" = 200 ] || { echo "MISMATCH: repo not readable (HTTP $c)"; exit 5; }
echo "repo: $(PYH jget "$TMPD/resp" full_name) private=$(PYH jget "$TMPD/resp" private) url=$(PYH jget "$TMPD/resp" html_url)"
MSG="README: three documentation legs (Qwen via Horizon)"
c="$(api GET /repos/blake/horizon-docs/contents/README.md || true)"
# Forgejo answers 200 with [] for an empty repo: only a JSON object with a sha means the file exists
if [ "$c" = 200 ] && python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if isinstance(d,dict) and d.get("sha") else 1)' "$TMPD/resp"; then
  SHA="$(PYH jget "$TMPD/resp" sha)"
  OLD="$RUN/README-old-$TS.md"; PYH decode "$TMPD/resp" "$OLD"; BACKUPS+=("$OLD")
  echo "README.md exists (sha $SHA) -> old content backed up to $OLD; updating with PUT"
  PYH payload "$README" "$MSG" "$SHA" "$TMPD/put.json"
  c="$(api PUT /repos/blake/horizon-docs/contents/README.md "$TMPD/put.json")"
  [ "$c" = 200 ] || { echo "MISMATCH: README PUT HTTP $c: $(head -c 300 "$TMPD/resp")"; exit 5; }
else
  PYH payload "$README" "$MSG" "" "$TMPD/post.json"
  c="$(api POST /repos/blake/horizon-docs/contents/README.md "$TMPD/post.json")"
  [ "$c" = 201 ] || { echo "MISMATCH: README POST HTTP $c: $(head -c 300 "$TMPD/resp")"; exit 5; }
fi
echo "README.md committed: $(PYH jget "$TMPD/resp" commit.sha)"

# ================================================================ 5. DOUBLE-VERIFY
step "5 DOUBLE-VERIFY"
LMD5="$(md5sum "$README" | cut -d' ' -f1)"
c="$(api GET /repos/blake/horizon-docs)"; BR="$(PYH jget "$TMPD/resp" default_branch)"; FULL="$(PYH jget "$TMPD/resp" full_name)"; HTML="$(PYH jget "$TMPD/resp" html_url)"
c1="$(api GET "/repos/blake/horizon-docs/contents/README.md?ref=$BR" || true)"; FPATH="$(PYH jget "$TMPD/resp" path 2>/dev/null || true)"; PYH decode "$TMPD/resp" "$TMPD/fetched.md" 2>/dev/null || : > "$TMPD/fetched.md"
c2="$(curl -K "$CURLCFG" -o "$TMPD/raw.md" -w '%{http_code}' "$BASE/api/v1/repos/blake/horizon-docs/raw/README.md?ref=$BR" || true)"
AMD5="$(md5sum "$TMPD/fetched.md" | cut -d' ' -f1)"; RMD5="$(md5sum "$TMPD/raw.md" | cut -d' ' -f1)"
echo "repo=$FULL branch=$BR path=$FPATH | contents HTTP $c1 md5 $AMD5 | raw HTTP $c2 md5 $RMD5 | local md5 $LMD5"
G1="$(PYH gate "$TMPD/fetched.md" || true)"; G2="$(PYH gate "$TMPD/raw.md" || true)"
echo "gate on fetched (contents): $G1 | gate on fetched (raw): $G2"
OK=yes; WHY=()
[ "$FULL" = "blake/horizon-docs" ] || { OK=no; WHY+=("repo is $FULL"); }
[ -n "$BR" ] || { OK=no; WHY+=("no default branch"); }
[ "$FPATH" = "README.md" ] || { OK=no; WHY+=("path is $FPATH"); }
if [ "$c1" != 200 ] || [ "$AMD5" != "$LMD5" ]; then OK=no; WHY+=("contents md5 $AMD5 != local $LMD5 (HTTP $c1)"); fi
if [ "$c2" != 200 ] || [ "$RMD5" != "$LMD5" ]; then OK=no; WHY+=("raw md5 $RMD5 != local $LMD5 (HTTP $c2)"); fi
[ "$G1" = "gate pass" ] || { OK=no; WHY+=("gate on contents copy: $G1"); }
[ "$G2" = "gate pass" ] || { OK=no; WHY+=("gate on raw copy: $G2"); }

echo
echo "==== SUMMARY"
echo "forgejo version : $FJVER (API $APIVER)"
echo "URL             : $BASE/  (port $PORT, unit $UNIT_NAME, reuse=$REUSE)"
echo "bind check      : $BIND_OK ($(echo $BINDS))"
echo "repo URL        : $HTML  (branch $BR)"
echo "README          : $README  md5 $LMD5  lines $(wc -l < "$README")"
echo "Qwen            : $QSUM"
echo "raw Qwen reply  : $RAW"
echo "secrets         : $PASSF, $TOKF (600, not printed)"
echo "backups         : ${BACKUPS[*]:-none}"
echo "rollback        : systemctl --user disable --now $UNIT_NAME; rm $UNIT; systemctl --user daemon-reload; mv $FJ $FJ.rolledback.\$(date +%Y%m%d-%H%M%S)"
echo "--- README first 15 lines"
head -15 "$README"
echo "---"
if [ "$OK" = yes ]; then
  echo "COMPLETE: README in blake/horizon-docs matches the gated local copy (contents + raw md5 $LMD5)"
  step "6 WIKI repo link (after double-verify)"
  WIKI="$H/media/horizon-help.html"; WBAK="$WIKI.bak.$TS-forgejolink"
  cp -a "$WIKI" "$WBAK"; echo "wiki backup: $WBAK"
  LINK="http://$IP:$PORT/blake/horizon-docs"
  set +e; PYH wikilink "$WIKI" "$WBAK" "$LINK"; WRC=$?; set -e
  if [ "$WRC" != 0 ]; then echo "wiki rollback (already applied): cp -a $WBAK $WIKI"; "$H/tools/hz-postcheck.sh" --change "horizon-docs README + wiki link (hd-forgejo-docs)" --gate fail || true; exit 6; fi
  echo "wiki rollback: cp -a $WBAK $WIKI"
  echo "COMPLETE: step 6 wiki link live at /horizon/help -> $LINK"
  "$H/tools/hz-postcheck.sh" --change "horizon-docs README + wiki link (hd-forgejo-docs)" --gate pass || exit 7
  exit 0
fi
echo "MISMATCH: ${WHY[*]}"
echo "(Forgejo left running)"
"$H/tools/hz-postcheck.sh" --change "horizon-docs README + wiki link (hd-forgejo-docs)" --gate fail || true
exit 5
