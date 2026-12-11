#!/usr/bin/env bash
# HD-102: Benchmark locals only (no Grok/xai bots). Docs + chip filter. NO build, NO restart (archivist sweep keeps running).
set -u; cd ~/horizon || exit 1
TS=$(date +%Y%m%d-%H%M%S); A=agents/benchmark/agent.md; S=skills/benchmark-runner/skill.md; M=skills/leia-router-map/skill.md; C=static/horizon/bench-chip.js
echo "=== HD-102 INTENT: Grok bots out of Benchmark scope (docs + chip); no restart. TS=$TS"
PID0=$(systemctl --user show horizon.service -p MainPID --value); echo "horizon PID before: $PID0"
for f in $A $S $M $C; do [ -f "$f" ] || { echo "FAIL missing $f"; exit 1; }; done
grep -q 'a.slug !== "benchmark"' $C || { echo "FAIL chip hook text not found (nothing changed)"; exit 1; }
if grep -q "HD-102 LOCALS ONLY" $A; then echo "docs already installed"; else
for f in $A $S $M $C; do cp -p "$f" "$f.bak.$TS-hd102"; echo "backup $f.bak.$TS-hd102"; done
for f in $A $S; do cat >> "$f" <<'R'

## HD-102 LOCALS ONLY (Blake, 2026-12-10, overrides every Grok/xai line above)
- Benchmark sweeps LOCAL bots only. Grok (backend xai) bots such as studio and zenith are out of scope: never sweep them, never ask Blake for Grok spend, never pass confirm_spend.
- From horizon__benchmark {"target": "list"}, keep only bots with "backend": "local". "benchmark all" loops those only.
- "benchmark <name>" for a Grok bot: reply that Grok bots are out of Benchmark's scope and show the local list. Do not run it, not even a dry run.
- The GROK VERSION COMPARISON section and "compare grok versions" trigger are retired.
R
done
printf '%s\n' "- HD-102: benchmark-runner is LOCALS ONLY (backend local). Grok/xai bots are out of scope; \"compare grok versions\" is retired." >> $M
sed -i 's/a\.slug !== "benchmark")/a.slug !== "benchmark" \&\& a.backend !== "xai")/' $C
sed -i 's/excluding benchmark\. Hidden/excluding benchmark and Grok (xai) bots (HD-102 locals only). Hidden/' $C
fi
echo "=== VERIFY"
grep -c "HD-102 LOCALS ONLY" $A $S; grep -c "HD-102" $M
grep -q 'a.backend !== "xai"' $C && echo "PASS chip file filters xai" || echo "FAIL chip file"
curl -s http://127.0.0.1:8091/static/horizon/bench-chip.js | grep -q 'a.backend !== "xai"' && echo "PASS served chip filters xai" || echo "NOTE served chip path differs or cached; checking page"
curl -s http://127.0.0.1:8091/ | grep -oE 'src="[^"]*bench-chip\.js[^"]*"' | head -1
H='-H Content-Type:application/json -H Origin:http://127.0.0.1:8091'
curl -s $H -d '{"tool_name":"horizon__leia","arguments":{"name":"horizon__benchmark"}}' http://127.0.0.1:8091/v1/mcp/execute -o /dev/null -w 'leia HTTP%{http_code}\n'
curl -s $H -d '{"tool_name":"horizon__benchmark","arguments":{"target":"list"}}' http://127.0.0.1:8091/v1/mcp/execute > /tmp/hd102-roster.json
python3 - <<'P'
import json,re
t=open('/tmp/hd102-roster.json').read()
def find(o):
    if isinstance(o,dict):
        if 'bots' in o and isinstance(o['bots'],list): return o['bots']
        for v in o.values():
            r=find(v)
            if r is not None: return r
    if isinstance(o,list):
        for v in o:
            r=find(v)
            if r is not None: return r
    if isinstance(o,str) and '"bots"' in o:
        try: return find(json.loads(o))
        except Exception: pass
    return None
b=find(json.loads(t)) or []
loc=[x['slug'] for x in b if x.get('backend')=='local']; xai=[x['slug'] for x in b if x.get('backend')=='xai']
print("roster all:", [x['slug'] for x in b]); print("locals-only target list:", loc, "count", len(loc)); print("excluded grok:", xai)
P
PID1=$(systemctl --user show horizon.service -p MainPID --value); echo "horizon PID after: $PID1"; [ "$PID0" = "$PID1" ] && echo "PASS no restart" || echo "FAIL PID changed"
echo "archivist run lines:"; grep -E "BENCH (start|run|done).*archivist" horizon.log | tail -3 | cut -c1-200
git -c user.name=blake commit --only -m "HD-102: Benchmark locals only (Grok bots out of scope), chip filters xai" -- $A $S $M $C >/dev/null && echo "PASS commit $(git rev-parse --short HEAD)"
CH='!f() { echo username=blake; echo "password=$(cat ~/horizon/.secrets/forgejo-push.token)"; }; f'
git -c credential.helper= -c credential.helper="$CH" push forgejo main >/dev/null 2>&1 && echo "PASS push"
echo "local=$(git rev-parse --short HEAD) remote=$(git -c credential.helper= -c credential.helper="$CH" ls-remote forgejo main | cut -c1-7)"
