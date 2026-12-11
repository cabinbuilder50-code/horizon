#!/usr/bin/env bash
# HD-70 chain 1: read-only survey
cd "$HOME/horizon" || exit 1
sec(){ echo; echo "===== $* ====="; }
sec PROMPTS; ls -la prompts/
for f in prompts/*; do sec "HEAD $f ($(wc -c <"$f") bytes, $(wc -l <"$f") lines)"; head -n 30 "$f"; done
sec "HORIZON.JSON prompt keys"
python3 - <<'PY'
import json
d=json.load(open('horizon.json'))
def walk(o,p=''):
    if isinstance(o,dict):
        for k,v in o.items():
            kp=p+'.'+k if p else k
            if any(s in k.lower() for s in ('key','token','secret','password')): 
                if not isinstance(v,(dict,list)): print(kp,'= <redacted>'); continue
            walk(v,kp)
    elif isinstance(o,list):
        for i,v in enumerate(o): walk(v,f'{p}[{i}]')
    else:
        s=str(o)
        if 'prompt' in p.lower() or 'prompt' in s.lower() or s.endswith('.txt') or s.endswith('.md') or 'system' in p.lower():
            print(p,'=',s[:200])
walk(d)
print('TOPKEYS', list(d.keys()))
PY
sec "PROMPT-INDEX"; cat media/leia/prompt-index.md
ls -la media/leia/
sec "lazytools.rs 1-120"; sed -n '1,120p' server/src/lazytools.rs | cat -n
sec "lazytools.rs 270-520"; sed -n '270,520p' server/src/lazytools.rs | nl -ba -v270
sec "lazytools.rs wc"; wc -l server/src/*.rs
sec "promptindex.rs"; cat -n server/src/promptindex.rs
sec "main.rs 1280-1320"; sed -n '1280,1320p' server/src/main.rs | nl -ba -v1280
sec "main.rs 1500-1630"; sed -n '1500,1630p' server/src/main.rs | nl -ba -v1500
sec "main.rs 1870-1900"; sed -n '1870,1900p' server/src/main.rs | nl -ba -v1870
sec "GREP leia / catalog"; grep -n -E 'leia|catalog_block|inject_catalog|conv_key|LEIA' server/src/*.rs | head -150
sec "GREP prompt filenames"
for f in prompts/*; do b=$(basename "$f"); echo "--- $b"; grep -rn --exclude-dir=target -F "$b" server/src static media horizon.json 2>/dev/null | cut -c1-200 | head -20; done
sec "mod declarations"; grep -n '^mod \|^pub mod ' server/src/main.rs
sec "tests"; grep -n '#\[test\]' server/src/*.rs | wc -l; grep -n 'mod tests' server/src/*.rs
sec "service"; systemctl --user is-active horizon.service; ls -la bin/ ; ls -la server/target/release/horizon-server 2>/dev/null
sec "GIT"; git status --short; git log --oneline -5
sec "cargo"; command -v cargo; ls tools/ | tail -20
