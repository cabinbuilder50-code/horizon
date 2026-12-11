#!/usr/bin/env bash
# HD-101 (task HD-96): READ-ONLY audit for Pinecone / RAG / embedding API keys on the Desktop and the Studio.
# Prints only: source, file path, variable name, value length, set|empty|ref. Never prints values, never cats files, writes nothing.
# Usage: bash ~/horizon/tools/hd101_key_audit.sh
set -u
export LC_ALL=C
echo "INTENT: read-only key audit (Pinecone, *_API_KEY, OpenAI/Cohere/Voyage embedding keys): names + lengths only, no values, no writes | $(date +%Y%m%d-%H%M%S)-hd101"
SCAN=$(cat <<'AWK'
function emit(v,val,  st){ st=(val=="")?"empty":((substr(val,1,1)=="$")?"ref":"set"); printf "%s|%s|%s|%d|%s\n", src, path, v, length(val), st }
{ orig=$0; low=tolower($0)
  while (match(low, /(pinecone[a-z0-9_]*|[a-z0-9_]*api[_-]?key[a-z0-9_]*|openai[a-z0-9_]*key[a-z0-9_]*|cohere[a-z0-9_]*key[a-z0-9_]*|voyage[a-z0-9_]*key[a-z0-9_]*)["']?[ \t]*[:=][ \t]*/)) {
    seg=substr(orig,RSTART,RLENGTH); rest=substr(orig,RSTART+RLENGTH)
    name=seg; sub(/["']?[ \t]*[:=][ \t]*$/,"",name)
    q=substr(rest,1,1)
    if (q=="\"" || q=="'") { r2=substr(rest,2); e=index(r2,q); val=(e>0)?substr(r2,1,e-1):r2 }
    else { val=rest; sub(/[ \t,;#}\]].*$/,"",val) }
    emit(name,val)
    low=substr(low,RSTART+RLENGTH); orig=rest
  }
}
AWK
)
scanf(){ [ -r "$2" ] && [ -f "$2" ] && awk -v src="$1" -v path="$2" "$SCAN" "$2" 2>/dev/null; }
scans(){ awk -v src="$1" -v path="$2" "$SCAN" 2>/dev/null; }
ROWS=""; add(){ [ -n "$1" ] && ROWS="$ROWS$1"$'\n'; }
REFS=""

echo "== DESKTOP =="
PID=$(systemctl --user show -p MainPID --value horizon.service 2>/dev/null)
echo "horizon.service MainPID=${PID:-?}; unit Environment names: $(systemctl --user show -p Environment --value horizon.service 2>/dev/null | tr ' ' '\n' | sed 's/=.*//' | tr '\n' ' ')"
if [ -n "${PID:-}" ] && [ "$PID" != 0 ] && [ -r /proc/$PID/environ ]; then add "$(tr '\0' '\n' < /proc/$PID/environ | scans proc "/proc/$PID/environ (horizon.service)")"; fi
add "$(systemctl --user show-environment 2>/dev/null | scans userenv "systemctl --user show-environment")"
add "$(bash -lc env 2>/dev/null | scans shell "login shell env (bash -l)")"
for f in "$HOME/horizon/horizon.json" "$HOME"/horizon/horizon.json.bak* ; do [ -f "$f" ] && add "$(scanf cfg "$f")"; done
echo "~/horizon/.secrets names only:"; ls -la "$HOME/horizon/.secrets" 2>/dev/null | awk 'NR>1 && $NF!="." && $NF!=".." {print "  " $1 " " $5 "B " $NF}'
while IFS= read -r f; do add "$(scanf cfg "$f")"; done < <(find "$HOME/horizon" "$HOME/.config" -maxdepth 5 \( -path '*/node_modules' -o -path '*/.venv*' -o -path "$HOME/horizon/data" -o -path '*/.git' -o -path '*/target' -o -path "$HOME/horizon/backups" \) -prune -o -type f \( -iname '*mcp*.json*' -o -iname '*mcp*.y*ml*' -o -iname '*mcp*.toml*' -o -name '.env' -o -name '.env.*' -o -name '*.env' -o -name '*.env.bak*' -o -iname 'settings*.json' \) -size -2M -print 2>/dev/null)
REFS="$REFS$(grep -rIlis --exclude-dir=node_modules --exclude-dir='.venv*' --exclude-dir=data --exclude-dir=.git --exclude-dir=target --exclude-dir=backups pinecone "$HOME/horizon/horizon.json" "$HOME/horizon/mcp" "$HOME/horizon/tools" "$HOME/.config" 2>/dev/null | grep -viE 'hd10[01]|\.log$' | head -20 | sed 's/^/DESKTOP|/')"$'\n'

echo "== STUDIO (read-only over ssh studio) =="
REMOTE=$(cat <<'REMOTE'
export LC_ALL=C
SCAN=$(printf '%s' "@@B64@@" | (base64 -D 2>/dev/null || base64 -d))
scanf(){ [ -r "$2" ] && [ -f "$2" ] && awk -v src="$1" -v path="$2" "$SCAN" "$2" 2>/dev/null; }
for f in $(find "$HOME/.omlx" -maxdepth 3 -type f \( -name '*.json' -o -name '*.y*ml' -o -name '*.toml' -o -name '.env' -o -name '*.env' -o -name '*.conf' \) -size -2M 2>/dev/null); do scanf omlxcfg "$f"; done
for v in PINECONE_API_KEY PINECONE_ENVIRONMENT PINECONE_INDEX PINECONE_HOST OPENAI_API_KEY COHERE_API_KEY VOYAGE_API_KEY EMBEDDING_API_KEY OMLX_API_KEY; do x=$(launchctl getenv $v 2>/dev/null); [ -n "$x" ] && printf 'launchctl|launchctl getenv|%s|%d|set\n' "$v" "${#x}"; done
for f in "$HOME/.zshrc" "$HOME/.zprofile" "$HOME/.zshenv" "$HOME/.bashrc" "$HOME/.bash_profile" "$HOME/.profile" "$HOME"/.zshrc.* "$HOME"/.bashrc.*; do [ -f "$f" ] && scanf rc "$f"; done
for p in $(pgrep -f -i 'omlx' 2>/dev/null | head -5) $(pgrep -f -i 'rag.*\.py|rag_server|chroma' 2>/dev/null | head -5); do ps eww -o command= -p "$p" 2>/dev/null | tr ' ' '\n' | awk -v src=proc -v path="ps eww pid $p ($(ps -o comm= -p $p 2>/dev/null | sed 's|.*/||'))" "$SCAN"; done
DIRS="/Volumes/StudioModels/RAG $HOME/rag-venv"
for d in $(grep -hoE '"/[^"]*[Rr][Aa][Gg][^"]*"' "$HOME"/.omlx/mcp*.json 2>/dev/null | tr -d '"' | sort -u); do [ -d "$d" ] && DIRS="$DIRS $d" || DIRS="$DIRS $(dirname "$d")"; done
for d in $(echo $DIRS | tr ' ' '\n' | sort -u); do
  for f in $(find "$d" -maxdepth 2 -type f \( -name '.env' -o -name '*.env' -o -name '.env.*' -o -name '*.json' -o -name '*.y*ml' -o -name '*.toml' -o -name '*.ini' -o -name '*.cfg' \) -not -path '*/chroma*' -not -path '*site-packages*' -size -2M 2>/dev/null); do scanf ragcfg "$f"; done
  echo "RAGDIR|$d"
done
grep -rIlis --include='*.json' --include='*.y*ml' --include='*.toml' --include='.env' --include='*.py' --include='*.env' pinecone "$HOME/.omlx" $DIRS 2>/dev/null | grep -v site-packages | head -20 | sed 's/^/REF|STUDIO|/'
for d in $DIRS; do grep -rIlis --include='*.py' -E 'load_dotenv|PINECONE_API_KEY' "$d" 2>/dev/null | grep -v site-packages | head -5 | sed 's/^/LOADS|/'; done
REMOTE
)
SCAN_B64=$(printf '%s' "$SCAN" | base64 | tr -d '\n')
REMOTE="${REMOTE/@@B64@@/$SCAN_B64}"
SERR=$(mktemp 2>/dev/null || echo /dev/null)
SOUT=$(printf '%s\n' "$REMOTE" | ssh -o BatchMode=yes -o ConnectTimeout=15 studio 'bash -s' 2>"$SERR"); echo "ssh studio rc=$? ; stderr (first line, no values): $(head -c 200 "$SERR" 2>/dev/null | head -1)"; [ "$SERR" != /dev/null ] && rm -f "$SERR"
add "$(printf '%s\n' "$SOUT" | grep -vE '^(RAGDIR|REF|LOADS)\|' | grep -v '^$' | sed 's/^/S:/')"
echo "Studio RAG dirs scanned: $(printf '%s\n' "$SOUT" | awk -F'|' '$1=="RAGDIR"{printf "%s ", $2}')"
LOADS=$(printf '%s\n' "$SOUT" | awk -F'|' '$1=="LOADS"{print $2}')
echo "Studio RAG code that loads .env or reads PINECONE_API_KEY: ${LOADS:-none found}"
REFS="$REFS$(printf '%s\n' "$SOUT" | awk -F'|' '$1=="REF"{print $2 "|" $3}')"

echo "== FINDINGS (no values) =="
PROCVARS=$(printf '%s' "$ROWS" | awk -F'|' '$1=="proc"||$1=="S:proc"{print toupper($3)}' | sort -u | tr '\n' ' ')
printf '%s' "$ROWS" | awk -F'|' -v pv=" $PROCVARS " -v loads="$LOADS" 'NF>=5 {
  src=$1; host=(src ~ /^S:/)?"STUDIO":"DESKTOP"; sub(/^S:/,"",src); v=$3; V=toupper(v)
  if (src=="proc") cls="ACTIVE (running process env)"
  else if ($2 ~ /\.bak|\.old|\.orig|\.prev|backup|~$|\.rolledback|\.done/) cls="LEFTOVER (backup/old file)"
  else if (index(pv, " " V " ")>0) cls="ACTIVE (also in a running process env)"
  else if (src=="omlxcfg" && $2 ~ /mcp[^\/]*\.json$|settings[^\/]*\.json$/) cls="ACTIVE (config oMLX / its MCP servers load)"
  else if (src=="ragcfg" && loads!="") cls="ACTIVE? (RAG dir file; RAG code loads .env or the key)"
  else if (src=="cfg" && $2 ~ /horizon\.json$/) cls="ACTIVE (horizon.json, read live)"
  else cls="LEFTOVER (unreferenced by a running process or loaded config)"
  if ($5=="empty") cls=cls " [empty]"
  printf "%-8s %-9s %-60s %-28s len=%-4s %-5s %s\n", host, src, $2, v, $4, $5, cls; n++ }
  END { if (!n) print "none: no Pinecone or embedding/API key variables found in the scanned places" }' | sort -u
echo "== PINECONE REFERENCES (file names only) =="
P=$(printf '%s\n' "$REFS" | grep -v '^$' | sort -u); echo "${P:-none}"
echo "horizon.json mentions pinecone: $(grep -qi pinecone "$HOME/horizon/horizon.json" 2>/dev/null && echo YES || echo no)"
echo "COMPLETE (read-only; nothing written)"
