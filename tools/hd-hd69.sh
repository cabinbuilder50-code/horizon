#!/usr/bin/env bash
# hd-hd69 READ-ONLY investigation: web-search failures + review of Blake's own changes. No edits, restarts, commits.
set -u
H=$(printenv HZ_HOME || echo /home/USER/horizon)
cd "$H" || exit 2
mkdir -p tools
OUT=$H/tools/hd-hd69.out
exec > >(tee "$OUT") 2>&1
BASE=http://127.0.0.1:8091
red() { sed -E 's/("?(api[_-]?key|token|secret|password|authorization|bearer|auth)"?[[:space:]]*[:=][[:space:]]*"?)[^",[:space:]}]+/\1<REDACTED>/Ig; s/(Bearer )[A-Za-z0-9._~+\/=-]+/\1<REDACTED>/Ig'; }
echo "== hd-69 investigation $(date '+%F %T %Z') =="

echo; echo "===== 1. SERVICE / GIT / BINARY ====="
echo "service: $(systemctl --user is-active horizon 2>&1)"
echo "HEAD:         $(git rev-parse --short HEAD 2>&1)  $(git log -1 --format='%an %ad %s' --date=iso 2>/dev/null)"
# no fetch (read-only): compare local forgejo/main ref
echo "forgejo/main: $(git rev-parse --short forgejo/main 2>&1)"
echo "ahead/behind (HEAD...forgejo/main): $(git rev-list --left-right --count HEAD...forgejo/main 2>&1)"
EXEC=$(systemctl --user show horizon -p ExecStart --value 2>/dev/null | sed -E 's/.*path=([^ ;]+).*/\1/')
BIN=""
for c in "$EXEC" server/target/release/horizon-server server/target/release/horizon target/release/horizon-server target/release/horizon; do [ -n "$c" ] && [ -f "$c" ] && { BIN=$c; break; }; done
echo "ExecStart: $EXEC"
if [ -n "$BIN" ]; then
  echo "binary: $BIN  mtime: $(stat -c %y "$BIN")"
  NEWSRC=$(find server/src server/Cargo.toml Cargo.toml -type f -newer "$BIN" 2>/dev/null | grep -v '\.bak')
  if [ -n "$NEWSRC" ]; then echo "SOURCE NEWER THAN BINARY (not built/live):"; echo "$NEWSRC" | while read -r f; do echo "  $(stat -c %y "$f") $f"; done; else echo "binary is newer than all Rust sources (built)"; fi
else echo "binary not found"; fi

echo; echo "===== 2. CONFIG (redacted) ====="
python3 - <<'PY' 2>&1 | red
import json
c=json.load(open("horizon.json"))
def show(k,v): print(k+":", json.dumps(v, indent=1)[:1500])
for k in ("default_model","mcp_passthrough","mcp_allowed_tools","leia","mcp_relay","mcp_execute_url","upstream"):
    if k in c: show(k,c[k])
b=c.get("backends",{})
for name,bv in b.items():
    if isinstance(bv,dict):
        sel={k:v for k,v in bv.items() if any(s in k.lower() for s in ("leia","tools","model","url","mcp"))}
        show("backends."+name, sel)
print("top-level keys:", sorted(c.keys()))
PY

echo; echo "===== 3. LOG (last ~3 days) ====="
LOG=horizon.log
ls -la $LOG* 2>/dev/null
SINCE=$(date -d '3 days ago' +%F)
echo "since $SINCE"
TL=/tmp/hd69log.$$
cat $LOG $LOG.1 2>/dev/null | awk -v s="$SINCE" 'match($0,/20[0-9][0-9]-[0-9][0-9]-[0-9][0-9]/){ d=substr($0,RSTART,10); if (d>=s) p=1; else p=0 } p' > $TL
echo "recent log lines: $(wc -l < $TL)"
for pat in ' 403' 'LEIA REFUSED' 'refus' 'origin' 'localweb' 'mcp/execute' 'error' 'timeout' 'searxng' 'searx'; do
  echo "count[$pat]: $(grep -ic -- "$pat" $TL)"
done
echo "-- last 40 relevant lines --"
grep -iE ' 403|LEIA REFUSED|refus|origin|localweb|mcp/execute|error|timeout|searx' $TL | tail -n 40 | cut -c1-300 | red
echo "-- localweb__search outcomes --"
grep -i 'localweb' $TL | grep -oE '(status|code|http)[=: ]+[0-9]{3}' | sort | uniq -c
echo "localweb lines total: $(grep -ic localweb $TL)"
echo "localweb lines with fail/error/timeout/403/refused: $(grep -i localweb $TL | grep -icE 'fail|error|timeout| 403|refus| 5[0-9][0-9]')"
echo "-- sample localweb failure lines --"
grep -i localweb $TL | grep -iE 'fail|error|timeout| 403|refus| 5[0-9][0-9]' | tail -n 15 | cut -c1-300 | red
echo "-- tool-call lines by model/backend --"
grep -iE 'tool.?call|tools=' $TL | grep -oiE 'model=[^ ]+|backend=[^ ]+' | sort | uniq -c | head -n 20
echo "-- journal (user unit) errors last 3 days --"
journalctl --user -u horizon --since '3 days ago' --no-pager 2>/dev/null | grep -iE ' 403|refus|origin|localweb|error|timeout|searx|panic' | tail -n 25 | cut -c1-300 | red
rm -f $TL

echo; echo "===== 4. ORIGIN / HOST CHECK IN SOURCE ====="
grep -rnE 'origin|host' server/src --include=*.rs 2>/dev/null | grep -iE '127\.0\.0\.1|localhost|172\.26\.234\.241|allow|refus|forbidden|403|check' | head -n 40 | cut -c1-220
echo "-- allowed origin literals --"
grep -rnoE '(127\.0\.0\.1|localhost|172\.26\.234\.241|\[::1\]):8091' server/src --include=*.rs 2>/dev/null | sort -u | head -n 20
echo "-- refusal logging near origin check --"
grep -rniE 'origin refused|host refused|refused origin|forbidden origin|refus.*origin|origin.*refus' server/src --include=*.rs 2>/dev/null | head -n 10 | cut -c1-220
echo "-- is origin-check code in the binary? --"
if [ -n "$BIN" ]; then for s in 'ORIGIN REFUSED' 'origin refused' '<DESKTOP_LAN_IP>:8091' 'localhost:8091'; do printf '  binary contains "%s": ' "$s"; grep -c -a -- "$s" "$BIN"; done; fi
echo "-- commits touching origin literals --"
git log --oneline -5 -G'172\.26\.234\.241:8091' -- server/src 2>/dev/null

echo; echo "===== 5. RELAY ROUTE + LIVE PROBES ====="
echo "-- routes mentioning mcp/relay/tool/leia/search --"
grep -rnoE '\.route\(\s*"[^"]+"' server/src --include=*.rs 2>/dev/null | grep -iE 'mcp|relay|tool|leia|search' | sort -u | head -n 30
RELAY=$(grep -rhoE '\.route\(\s*"[^"]+"' server/src --include=*.rs 2>/dev/null | sed -E 's/.*"([^"]+)"/\1/' | grep -iE 'mcp' | grep -viE 'catalog|status|leia/' | head -n1)
echo "chosen relay route: ${RELAY:-<none found>}"
for p in /horizon/leia/status /horizon/leia/catalog; do
  echo "-- GET $p --"; curl -s -m 10 -w '\nHTTP %{http_code}\n' "$BASE$p" | cut -c1-2500 | red
done
echo "-- catalog lists localweb__search? --"
curl -s -m 10 "$BASE/horizon/leia/catalog" | grep -o 'localweb__[a-z]*' | sort | uniq -c
PB=/tmp/hd69probe.$$
probe() { local m=$1 p=$2 o=$3 b=${4:-}
  if [ "$m" = POST ]; then code=$(curl -s -m 40 -o $PB -w '%{http_code}' -X POST -H "Origin: $o" -H 'Content-Type: application/json' --data "$b" "$BASE$p")
  else code=$(curl -s -m 20 -o $PB -w '%{http_code}' -H "Origin: $o" "$BASE$p"); fi
  echo "  $m $p Origin=$o -> HTTP $code  body: $(head -c 160 $PB | tr '\n' ' ' | red)"; rm -f $PB
}
BODY_MCP='{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"localweb__search","arguments":{"query":"weather Portland"}}}'
BODY_FLAT='{"tool":"localweb__search","name":"localweb__search","arguments":{"query":"weather Portland"}}'
for o in http://127.0.0.1:8091 http://localhost:8091 http://<DESKTOP_LAN_IP>:8091 http://evil.example:1234; do probe GET /horizon/leia/status "$o"; done
if [ -n "$RELAY" ]; then
  R=${RELAY//\{tool\}/localweb__search}; R=${R//:tool/localweb__search}
  for o in http://127.0.0.1:8091 http://localhost:8091 http://<DESKTOP_LAN_IP>:8091 http://evil.example:1234; do probe POST "$R" "$o" "$BODY_MCP"; done
  echo "-- flat body form --"; probe POST "$R" "http://127.0.0.1:8091" "$BODY_FLAT"
fi

echo; echo "===== 6. STUDIO (ssh studio, read-only) ====="
timeout 90 ssh -o BatchMode=yes -o ConnectTimeout=10 studio 'bash -s' <<'REMOTE' 2>&1 | red
echo "-- ~/.omlx/mcp.json --"; sed -E 's/("(api[_-]?key|token|secret|password|authorization)"[[:space:]]*:[[:space:]]*")[^"]*"/\1<REDACTED>"/Ig' ~/.omlx/mcp.json 2>&1 | head -n 80
echo "-- SearXNG 127.0.0.1:8888 --"; curl -s -m 10 -o /dev/null -w 'GET / -> HTTP %{http_code}\n' http://127.0.0.1:8888/
curl -s -m 10 -o /dev/null -w 'GET /healthz -> HTTP %{http_code}\n' http://127.0.0.1:8888/healthz
curl -s -m 25 -o /tmp/sx.$$ -w 'GET /search?q=weather+Portland&format=json -> HTTP %{http_code}\n' 'http://127.0.0.1:8888/search?q=weather+Portland&format=json'
python3 -c 'import json,sys
try:
  d=json.load(open(sys.argv[1])); print("results:",len(d.get("results",[]))," unresponsive_engines:",d.get("unresponsive_engines"))
except Exception as e: print("not json:",e)' /tmp/sx.$$; rm -f /tmp/sx.$$
echo "-- direct oMLX /v1/mcp/execute localweb__search --"
curl -s -m 40 -o /tmp/mx.$$ -w 'HTTP %{http_code}  time=%{time_total}s\n' -X POST -H 'Content-Type: application/json' --data '{"tool_name":"localweb__search","arguments":{"query":"weather Portland"}}' http://127.0.0.1:8000/v1/mcp/execute
echo "first 200 chars: $(head -c 200 /tmp/mx.$$ | tr '\n' ' ')"; rm -f /tmp/mx.$$
REMOTE

echo; echo "===== 7. PROMPT / TOOL WIRING CLUES ====="
grep -niE 'search|web|leia|localweb' prompts/horizon-system.txt 2>/dev/null | head -n 25 | cut -c1-240
echo "-- exempt logic for localweb__search --"
grep -rnE 'localweb__search' server/src --include=*.rs 2>/dev/null | head -n 15 | cut -c1-220
echo "-- LEIA REFUSED sites --"
grep -rnE 'LEIA REFUSED' server/src --include=*.rs 2>/dev/null | head -n 5 | cut -c1-200
echo "-- mcp_allowed_tools / passthrough sites --"
grep -rnE 'mcp_allowed_tools|mcp_passthrough' server/src --include=*.rs 2>/dev/null | head -n 12 | cut -c1-200
echo "-- Grok tool path --"
grep -rnE 'leia_stable_tools|tool_choice' server/src --include=*.rs 2>/dev/null | head -n 12 | cut -c1-200

echo; echo "===== 8. BLAKE'S CHANGES REVIEW (git) ====="
echo "-- git status --short --"; git status --short 2>&1 | grep -v '\.bak' | head -n 60
echo "(bak files in status: $(git status --short 2>/dev/null | grep -c '\.bak'))"
echo "-- git log since 4528be9 --"
git log --stat --format='%h %an <%ae> %ad%n    %s' --date=iso 4528be9..HEAD 2>&1 | head -n 150
echo "-- uncommitted diff --stat --"; git diff --stat 2>&1 | tail -n 40
echo "-- uncommitted diff (max 400 lines per file) --"
git diff --name-only 2>/dev/null | head -n 15 | while read -r f; do echo "### $f"; git diff -- "$f" | head -n 400 | red; done
echo "-- untracked non-.bak --"
git ls-files --others --exclude-standard 2>/dev/null | grep -v '\.bak' | grep -vE '(^|/)target/' | head -n 60 | while read -r f; do printf '%s  %s  %s\n' "$(stat -c %s "$f")" "$(stat -c %y "$f" | cut -c1-19)" "$f"; done
echo "-- files modified since 2026-12-08 00:20 PT --"
find . -type f -newermt '2026-12-08 00:20' -not -path './.git/*' -not -path '*/target/*' -not -name '.bak*' -not -name '*.bak*' -not -path './tools/hd-hd69.out' 2>/dev/null -printf '%TY-%Tm-%Td %TH:%TM %s %p\n' | sort | tail -n 80

echo; echo "===== 9. CARGO CHECK ====="
export PATH="$HOME/.cargo/bin:$PATH"
if command -v cargo >/dev/null 2>&1; then
  MAN=server/Cargo.toml; [ -f $MAN ] || MAN=Cargo.toml
  BEFORE=$(git status --porcelain 2>/dev/null | md5sum)
  timeout 120 cargo check --offline --manifest-path $MAN --target-dir /tmp/hd69-cargo-target > /tmp/hd69cargo.$$ 2>&1; rc=$?
  echo "cargo check exit: $rc (124 = timed out at 120s)"
  grep -E '^(warning|error)|Finished|could not compile' /tmp/hd69cargo.$$ | head -n 40
  grep -E '^ *-->' /tmp/hd69cargo.$$ | head -n 20
  rm -f /tmp/hd69cargo.$$
  AFTER=$(git status --porcelain 2>/dev/null | md5sum); [ "$BEFORE" = "$AFTER" ] && echo "git status unchanged by cargo check" || echo "WARNING: git status changed after cargo check"
else echo "cargo not found; skipped"; fi
echo; echo "== end hd-69 investigation =="
