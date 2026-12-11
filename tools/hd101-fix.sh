#!/usr/bin/env bash
# HD-101: Benchmark must load horizon__benchmark through Leia ALONE, then call it; retry once on "not loaded". Docs only, no rebuild.
set -u; cd ~/horizon || exit 1
TS=$(date +%Y%m%d-%H%M%S); F1=agents/benchmark/agent.md; F2=skills/benchmark-runner/skill.md
echo "=== HD-101 INTENT: Leia load order rule for Benchmark (docs only). TS=$TS"
for f in $F1 $F2; do [ -f "$f" ] || { echo "FAIL missing $f"; exit 1; }; done
if grep -q "HD-101 LEIA ORDER" $F1; then echo "already installed"; else
for f in $F1 $F2; do cp -p "$f" "$f.bak.$TS-hd101"; echo "backup $f.bak.$TS-hd101"; done
for f in $F1 $F2; do cat >> "$f" <<'R'

## HD-101 LEIA ORDER (mandatory)
- Step 1, on its own: call horizon__leia {"name": "horizon__benchmark"} as the ONLY tool call in that turn. Never put horizon__benchmark in the same batch as the Leia call; parallel calls run before Leia finishes and get refused.
- Step 2, after Leia's result comes back: call horizon__benchmark {"target": "list"} (or the single bot).
- If horizon__benchmark is refused with "not loaded through horizon__leia", do Step 1 again, then retry once. Do not give up after one refusal.
- A Leia "not loaded" refusal is NOT the agents endpoint failing. Never report it as "HTTP 403 on /horizon/agents"; never try hz__list, localweb__scrape or HTTP fetches instead.
R
done; fi
grep -c "HD-101 LEIA ORDER" $F1 $F2
echo "=== VERIFY (no model call)"
H='-H Content-Type:application/json -H Origin:http://127.0.0.1:8091'
L=$(curl -s $H -d '{"name":"horizon__leia","arguments":{"name":"horizon__benchmark"}}' http://127.0.0.1:8091/v1/mcp/execute -w ' HTTP%{http_code}')
echo "leia load: ${L: -7}"
R=$(curl -s $H -d '{"name":"horizon__benchmark","arguments":{"target":"list"}}' http://127.0.0.1:8091/v1/mcp/execute -w ' HTTP%{http_code}')
echo "roster: ${R: -7}"; echo "$R" | grep -oE '"slug": ?"[a-z0-9_-]+"' | tr '\n' ' '; echo
echo "$R" | grep -q '"slug"' && echo "PASS roster returned" || { echo "FAIL roster"; echo "$R" | cut -c1-300; }
git -c user.name=blake commit --only -m "HD-101: Benchmark loads horizon__benchmark through Leia alone, retries once" -- $F1 $F2 >/dev/null && echo "PASS commit $(git rev-parse --short HEAD)"
git -c credential.helper= -c credential.helper='!f() { echo username=blake; echo "password=$(cat ~/horizon/.secrets/forgejo-push.token)"; }; f' push forgejo main >/dev/null 2>&1 && echo "PASS push"
echo "local=$(git rev-parse --short HEAD) remote=$(git ls-remote forgejo main | cut -c1-7)"
