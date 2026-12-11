#!/usr/bin/env bash
# HD-98: sort the uncommitted ~/horizon tree into logical commits, push to Forgejo (LAN), verify clean.
set -u; cd ~/horizon || exit 3
TAG=$(date +%Y%m%d-%H%M%S)-hd98; LOG=tools/hd98-run-$TAG.log; TOKF=.secrets/forgejo-push.token
exec > >(tee -a "$LOG") 2>&1
red(){ sed -E 's/(authorization:[[:space:]]*(token|basic|bearer)[[:space:]]+)[^[:space:]]+/\1***/Ig'; }
ga(){ local tok; tok=$(cat "$TOKF"); GIT_TERMINAL_PROMPT=0 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraHeader GIT_CONFIG_VALUE_0="Authorization: token $tok" git "$@" 2>&1 | red; return ${PIPESTATUS[0]}; }
echo "INTENT: commit uncommitted tree in ~8 logical commits (ignore backups/payloads/pycache), secret-scan each, fast-forward push to forgejo main, verify clean | $TAG"
# VALIDATE
[ -s "$TOKF" ] && [ "$(stat -c %a $TOKF)" = 600 ] && git check-ignore -q "$TOKF" || { echo "STOP: token file check"; exit 3; }
START=$(git rev-parse HEAD); R0=$(ga ls-remote forgejo refs/heads/main | awk '{print $1}')
[ "$START" = "$R0" ] || { echo "STOP: local ${START:0:7} != forgejo ${R0:0:7}"; exit 3; }
[ -z "$(git diff --cached --name-only)" ] || { echo "STOP: index not empty"; exit 3; }
echo "VALIDATE HEAD=forgejo=${START:0:7}, index empty, $(git status --porcelain | wc -l) uncommitted entries"
# BACKUP
mkdir -p backups/hd98-$TAG && cp -p .gitignore backups/hd98-$TAG/gitignore && cmp -s .gitignore backups/hd98-$TAG/gitignore && echo "BACKUP .gitignore byte-equal -> backups/hd98-$TAG/"
abort(){ echo "ROLLBACK: $1"; git reset -q --soft "$START"; git reset -q; cp -p backups/hd98-$TAG/gitignore .gitignore; echo "ROLLBACK done: HEAD $(git rev-parse --short HEAD), working files untouched"; exit 1; }
SECPATH='(^|/)\.secrets(/|$)|\.token$|\.pass$|\.key$|(^|/)horizon\.json$|(^|/)\.env$|\.log$|^forgejo(-run)?/'
scan(){ # staged files: refuse secret paths, the live push token, xAI-style keys, auth headers with values
  local f bad=0
  while IFS= read -r f; do
    [ -z "$f" ] && continue
    if echo "$f" | grep -Eq "$SECPATH"; then echo "  SCAN refused path: $f"; bad=1; continue; fi
    [ -f "$f" ] || continue
    if grep -Fq -f "$TOKF" "$f" 2>/dev/null; then echo "  SCAN push token found in: $f"; bad=1; fi
    if grep -EIq 'xai-[A-Za-z0-9]{20,}|[Aa]uthorization: *(token|[Bb]earer) +[A-Za-z0-9_.-]{20,}' "$f" 2>/dev/null; then echo "  SCAN key-like string in: $f"; bad=1; fi
  done < <(git diff --cached --name-only --diff-filter=AM)
  return $bad
}
N=0; LIST=()
commit(){ local msg="$1"; shift
  git add -A -- "$@" 2>/dev/null
  local n; n=$(git diff --cached --name-only | wc -l); [ "$n" -eq 0 ] && { echo "SKIP (nothing): $msg"; return 0; }
  scan || abort "secret scan failed for: $msg"
  git commit -q -m "$msg" || abort "commit failed: $msg"
  N=$((N+1)); LIST+=("$(git rev-parse --short HEAD) $msg ($n files)"); echo "COMMIT $(git rev-parse --short HEAD) $msg ($n files)"
}
# 1 housekeeping: ignore run artifacts, drop tracked pycache
cat >> .gitignore <<'IG'
# HD-98: run artifacts stay local
backups/
tools/hd*-payload-*/
__pycache__/
*.pyc
IG
git rm -r -q --cached --ignore-unmatch tools/__pycache__ >/dev/null
commit "HD-98: ignore backups, build payloads and pycache; drop tracked pycache; keep .secrets and drafts out" .gitignore tools/__pycache__
commit "HD-70..97: server - agents.rs (agents/<slug>/agent.md), skills/Leia skill mode, /newbot wizard, prompt picker, chat and media routing" server/src
commit "HD-70..86: chat page UI - bot menu, chat list, theme and UX script" rendered/chat.html static/css/horizon-theme.css static/horizon/hz-chat-ux.js
commit "HD-94..97: bot definitions - horizon and zenith agent.md, agents README" agents
commit "HD-70..95: Leia skills - 14 skill.md files and skill index" skills media/leia/skill-index.md
commit "Horizon system prompt update" prompts/horizon-system.txt
commit "HD-71: Archify architecture diagram of the help wiki (md, html, json)" media/archify-horizon-help-arch.md media/horizon-help-arch.html media/horizon-help-arch.json
GI=$(git ls-files 'media/grok-img-*' | wc -l)
commit "HD-97: Studio test image from grok-imagine-image-2.0" media/grok-img-1796903256881-1.jpg
commit "HD-64..98: build, promote, check and autopush scripts plus run notes and screenshots" tools
# anything left?
LEFT=$(git status --porcelain)
if [ -n "$LEFT" ]; then echo "LEFTOVER (not committed, listed only):"; echo "$LEFT" | head -20; fi
[ "$N" -ge 2 ] || abort "fewer than 2 commits made"
# PUSH + DOUBLE-VERIFY
HEAD=$(git rev-parse HEAD)
ga push forgejo main; echo "push rc=$?"
R1=$(ga ls-remote forgejo refs/heads/main | awk '{print $1}')
ga fetch -q forgejo
echo "DOUBLE-VERIFY forgejo main ${R1:0:7} == HEAD ${HEAD:0:7}: $([ "$R1" = "$HEAD" ] && echo yes || echo NO) | ahead/behind: $(git rev-list --left-right --count forgejo/main...HEAD)"
for c in $(git rev-list --reverse "$START"..HEAD); do echo "  $(git branch -r --contains $c | grep -q forgejo/main && echo ON-FORGEJO || echo MISSING) $(git log -1 --format='%h %s' $c)"; done
echo "CLEAN: $( [ -z "$(git status --porcelain)" ] && echo yes || echo "no ($(git status --porcelain | wc -l) entries left)")"
echo "backup: backups/hd98-$TAG/ | log: $LOG"
[ "$R1" = "$HEAD" ] && echo "COMPLETE: $N commits pushed and verified" || echo "MISMATCH: push not verified"
