#!/usr/bin/env bash
# INTENT: put ~/horizon under git and push it to a NEW INTERNAL GitHub repo (org members only), secrets excluded.
# GitHub allows internal visibility only for repos owned by an organization in an enterprise account; set HZ_REPO_OWNER=<org>.
# VALIDATE first, DOUBLE-VERIFY after (remote HEAD == local HEAD, no secret paths tracked). Run only after Blake's go on the push.
set -uo pipefail
H="$HOME/horizon"; NAME="${HZ_REPO_NAME:-horizon}"
DESC="Horizon: local LAN chat console (Rust server + oMLX chat page fork) for Blake's inference fabric"
TS=$(date +%Y%m%d-%H%M%S); OUT="$H/tools/hd-github-repo.out"
exec > >(tee -a "$OUT") 2>&1
echo "== hd-github-repo $TS =="
fail(){ echo "STOP: $*"; exit 3; }
# 1 validate
cd "$H" || fail "no ~/horizon"
command -v git >/dev/null || fail "git missing"
command -v gh  >/dev/null || fail "gh (github-cli) missing: install with 'sudo pacman -S github-cli' then 'gh auth login'"
gh auth status >/dev/null 2>&1 || fail "gh not logged in: run 'gh auth login' first"
USER_GH=$(gh api user -q .login) || fail "gh api user failed"
echo "gh account: $USER_GH"
OWNER="${HZ_REPO_OWNER:-$USER_GH}"
if [ "$(gh api "users/$OWNER" -q .type 2>/dev/null)" != "Organization" ]; then fail "internal visibility needs an organization owner (enterprise); $OWNER is not an org. Set HZ_REPO_OWNER=<your org>. Nothing changed."; fi
echo "owner org: $OWNER"
if gh repo view "$OWNER/$NAME" >/dev/null 2>&1; then fail "repo $OWNER/$NAME already exists (set HZ_REPO_NAME to pick another)"; fi
# 2 gitignore (backup if present)
[ -f .gitignore ] && cp -a .gitignore ".gitignore.bak.$TS"
cat > .gitignore <<'GI'
# build output
target/
server/target/
bin/horizon-server
# runtime + secrets
horizon.log
*.log
horizon.json
*.key
*.pass
*.token
.env
# backups and run artifacts
*.bak
*.bak.*
*.out
forgejo/
forgejo-run/
GI
# 3 git init if needed
if [ ! -d .git ]; then git init -b main || fail "git init"; INITED=1; else INITED=0; echo "existing repo kept"; fi
git config user.name  >/dev/null || git config user.name "Blake Aynes"
git config user.email >/dev/null || git config user.email "$USER_GH@users.noreply.github.com"
git add -A
# secret guard: nothing sensitive staged, no key-looking strings
BAD=$(git diff --cached --name-only | grep -E '(^|/)(horizon\.json|.*\.key|.*\.pass|.*\.token|\.env)$|\.bak|horizon\.log|/target/|^bin/horizon-server$' || true)
[ -n "$BAD" ] && { git reset -q; [ $INITED = 1 ] && rm -rf .git; fail "secret/ignored path staged: $BAD"; }
if git diff --cached -z --name-only | xargs -0 -r grep -IlE 'xai-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}' 2>/dev/null | grep -q .; then
  git reset -q; [ $INITED = 1 ] && rm -rf .git; fail "key-looking string found in tracked files (names not printed values)"; fi
echo "files staged: $(git diff --cached --name-only | wc -l)"
git commit -q -m "Initial commit: Horizon $TS" || fail "commit failed"
LOCAL=$(git rev-parse HEAD)
# 4 create + push (the only thing that leaves the LAN)
gh repo create "$OWNER/$NAME" --internal --description "$DESC" --source . --remote origin --push || { echo "MISMATCH: create/push failed; local commit kept, nothing deleted"; exit 5; }
# 5 double-verify
REMOTE=$(git ls-remote origin refs/heads/main | cut -f1)
VIS=$(gh repo view "$OWNER/$NAME" --json visibility -q .visibility)
LEAK=$(gh api "repos/$OWNER/$NAME/git/trees/main?recursive=1" -q '.tree[].path' | grep -E '^horizon\.json$|\.key$|\.pass$|\.token$|horizon\.log$|^bin/horizon-server$' || true)
echo "local $LOCAL remote $REMOTE visibility $VIS"
if [ "$LOCAL" = "$REMOTE" ] && [ "$VIS" = "INTERNAL" ] && [ -z "$LEAK" ]; then
  echo "COMPLETE: https://github.com/$OWNER/$NAME (internal)"; exit 0
else echo "MISMATCH: leak='$LEAK'"; exit 5; fi
