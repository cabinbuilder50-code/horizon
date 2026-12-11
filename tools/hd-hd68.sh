#!/usr/bin/env bash
# hd-68: ONE chain. Restore the ORIGINAL full /help architecture diagram (from the hd67 backups / git before 634d06b) and
# incorporate Leia into it as the gate between the models and the MCP tools (localweb__search exempt); make sure the wiki's
# Code Repository section and the /help card's repository button are present. Backups <file>.bak.<ts>-hd68, verify served
# pages, auto-rollback before the commit, commit --only, push to forgejo with the write-only token (never printed).
set -u
H=$(printenv HZ_HOME || echo /home/USER/horizon)
cd "$H" || exit 2
TS=$(date +%Y%m%d-%H%M%S); SFX="$TS-hd68"
mkdir -p tools
OUT=$H/tools/hd-hd68.out
T=$(mktemp -d)
exec > >(tee "$OUT") 2>&1
BASE=$(printenv HZ_BASE || echo http://127.0.0.1:8091)
SELF=$(readlink -f "$0")
ARCH=media/horizon-help-arch.html; SPEC=media/archify-horizon-help-arch.json; MD=media/archify-horizon-help-arch.md
WIKI=media/horizon-help.html; LINKS=media/help-links.json
echo "== hd-68 $TS =="
echo "HEAD: $(git rev-parse --short HEAD)  backup suffix: .bak.$SFX"
: > $T/restore; : > $T/created
rollback() {
  echo "-- ROLLBACK --"
  while IFS='|' read -r o b; do [ -n "$o" ] && [ -f "$b" ] && cp -a "$b" "$o" && echo "restored $o"; done < $T/restore
  while IFS= read -r f; do [ -n "$f" ] && [ -e "$f" ] && mv -f "$f" "$f.rolledback.$SFX" && echo "moved aside $f (created by this chain)"; done < $T/created
}
fail() { echo "FAIL: $1"; rollback; echo "RESULT: FAILED, rolled back, nothing committed"; exit 1; }
bk() { if [ -f "$1" ]; then cp -a "$1" "$1.bak.$SFX" && echo "$1|$1.bak.$SFX" >> $T/restore && echo "backup $1.bak.$SFX"; else echo "$1" >> $T/created; fi; }

mkdir -p $T/p
ML=$(grep -n "^: <<.HD68_PARTS__.\$" "$SELF" | head -n 1 | cut -d: -f1); tail -n +$((ML+1)) "$SELF" | sed "/^__HD68_PARTS__\$/d" > $T/parts.txt
python3 - $T <<'PYSPLIT' || { echo "parts split failed; abort"; exit 3; }
import sys, re
T = sys.argv[1]; txt = open(T + "/parts.txt").read()
for m in re.finditer(r"^### FILE (\S+)\n(.*?)^### END \1\n", txt, re.S | re.M):
    open("%s/p/%s" % (T, m.group(1)), "w").write(m.group(2))
PYSPLIT
for f in extract.py wiki68.py links68.py best5.json; do [ -s $T/p/$f ] || { echo "part $f missing; abort"; exit 3; }; done
ARCHPY=$(python3 - <<'PYARCH'
import json, os
H = os.environ.get("HZ_HOME") or "/home/USER/horizon"; user = os.path.dirname(H.rstrip("/"))
try: cfg = json.load(open(os.path.join(H, "horizon.json")))
except Exception: cfg = {}
a = cfg.get("archify") or {}
script = a.get("script") or os.path.join(user, ".agents/skills/archify/bin/archify.mjs")
cands = ([a["node"]] if a.get("node") else []) + [os.path.join(user, ".local/share/mise/installs/node/latest/bin/node"), "/usr/bin/node", "/usr/local/bin/node"]
node = next((c for c in cands if os.path.isfile(c)), "node")
print(node, script)
PYARCH
)
ARCH_NODE=${ARCHPY%% *}; ARCH_SCRIPT=${ARCHPY#* }
echo "archify: node=$ARCH_NODE script=$ARCH_SCRIPT (exists: $([ -f "$ARCH_SCRIPT" ] && echo yes || echo no))"
[ -f "$ARCH_SCRIPT" ] || { echo "Archify CLI missing; abort before any edit"; exit 3; }
echo "== 0. investigate (read-only) =="
echo "git log (last 8):"; git log --oneline -n 8 | cat
for f in $ARCH $SPEC $MD $WIKI $LINKS media/horizon-help-arch.json; do echo "  $f: $(git log --format=%h -- "$f" | tr '\n' ' ')"; done
echo "backups on disk:"; ls -la media/ 2>/dev/null | grep -E 'bak|help|links' | awk '{print "  "$5" "$6" "$7" "$8" "$9}'
REMOTE=$(git remote get-url forgejo 2>/dev/null | sed -E 's#(://)[^/@]*@#\1#'); echo "forgejo remote: $REMOTE"
echo "HEAD $(git rev-parse --short HEAD) | forgejo/main $(git rev-parse --short refs/remotes/forgejo/main 2>/dev/null)"

cp -a $SPEC $T/new.json 2>/dev/null || echo '{"components":[],"connections":[]}' > $T/new.json
python3 - $T <<'PYCUR'
import sys
sys.path.insert(0, sys.argv[1] + "/p"); import extract
o = extract.extract(open("media/horizon-help-arch.html", encoding="utf-8", errors="replace").read())
print("current diagram: title=%r nodes=%s" % (o["title"], ", ".join(n["label"] for n in o["nodes"])))
PYCUR

ORIG=""; ORIGSRC=""
for f in $(ls -t media/archify-horizon-help-arch.json.bak.*hd67 media/horizon-help-arch.json.bak.*hd67 2>/dev/null); do
  if python3 -c "import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get('components') else 1)" "$f" 2>/dev/null; then ORIG=$f; ORIGSRC="hd67 backup of spec json: $f"; break; fi
done
if [ -z "$ORIG" ]; then
  REDRAW=$(git log --format=%h --grep='redraw the help architecture diagram' -n 1)
  [ -z "$REDRAW" ] && git cat-file -e 634d06b^{commit} 2>/dev/null && REDRAW=634d06b
  if [ -n "$REDRAW" ]; then
    for f in $SPEC media/horizon-help-arch.json; do
      if git show "$REDRAW^:$f" > $T/orig_git.json 2>/dev/null && python3 -c "import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get('components') else 1)" $T/orig_git.json 2>/dev/null; then ORIG=$T/orig_git.json; ORIGSRC="git $REDRAW^:$f"; break; fi
    done
  fi
fi
if [ -z "$ORIG" ]; then
  for f in $(ls -t $ARCH.bak.*hd67 2>/dev/null); do
    python3 $T/p/recon.py "$f" $T/orig_html.json > $T/recon.txt 2>&1
    if grep -q 'reconstructed' $T/recon.txt && ! grep -q 'reconstructed from html: 0 nodes' $T/recon.txt; then ORIG=$T/orig_html.json; ORIGSRC="rebuilt from html backup $f"; break; fi
  done
fi
[ -n "$ORIG" ] || { ORIG=$T/p/best5.json; ORIGSRC="none found; comparing against best5 itself"; }
echo "ORIGINAL source: $ORIGSRC"
python3 - $ORIG <<'PYO'
import sys, json
d = json.load(open(sys.argv[1]))
print("original spec: title=%r nodes=%s" % ((d.get("meta") or {}).get("title"), ", ".join(c.get("label", c["id"]) for c in d.get("components") or [])))
L = {c["id"]: c.get("label", c["id"]) for c in d.get("components") or []}
print("original edges: %s" % "; ".join("%s->%s%s" % (L.get(e["from"]), L.get(e["to"]), (" (%s)" % e["label"]) if e.get("label") else "") for e in d.get("connections") or []))
print("original cards: %s | boundaries: %s" % (", ".join(c.get("title", "") for c in d.get("cards") or []), ", ".join(b.get("label", "") for b in d.get("boundaries") or [])))
PYO
ORIG_HAS_REPO=$(python3 -c "import json,sys,re; d=json.load(open(sys.argv[1])); print('yes' if any(re.search(r'repositor|forgejo',' '.join([c.get('label',''),c.get('sublabel','')]),re.I) for c in d.get('components') or []) else 'no')" "$ORIG")
echo "original diagram has a repository node: $ORIG_HAS_REPO"
echo "wiki Code Repository section now: $(grep -c 'id="coderepo"' $WIKI)  | help-links.json: $( [ -f $LINKS ] && tr -d '\n ' < $LINKS | cut -c1-300 || echo missing)"

echo "== 1. final merged spec (best5: 9 original nodes incl. Repository + Wiki, plus Leia) =="
cp $T/p/best5.json $T/merged.json
python3 - $T/merged.json <<'PYM'
import json, sys
d = json.load(open(sys.argv[1])); L = {c["id"]: c.get("label", c["id"]) for c in d["components"]}
print("merged nodes (%d): %s" % (len(d["components"]), ", ".join(L.values())))
print("merged edges (%d): %s" % (len(d["connections"]), "; ".join("%s->%s%s" % (L[e["from"]], L[e["to"]], (" (%s)" % e["label"]) if e.get("label") else "") for e in d["connections"])))
PYM
"$ARCH_NODE" "$ARCH_SCRIPT" validate architecture $T/merged.json --quality standard > $T/val.txt 2>&1 || { grep -E '^- ' $T/val.txt | head -5; echo "STOP: best5 does not validate here; nothing changed"; exit 3; }
"$ARCH_NODE" "$ARCH_SCRIPT" render architecture $T/merged.json $T/merged.html > $T/render.txt 2>&1 || { tail -n 5 $T/render.txt; echo "STOP: render failed; nothing changed"; exit 3; }
[ -s $T/merged.html ] || { echo "STOP: render produced no html; nothing changed"; exit 3; }
echo "best5 validated and rendered ($(wc -c < $T/merged.html) bytes)"
python3 - $T <<'PYBAR'
import re, sys, glob, os
T = sys.argv[1]
html = open(T + "/merged.html", encoding="utf-8").read()
srcs = sorted(glob.glob("media/horizon-help-arch.html.bak.*hd67"), key=lambda f: -os.path.getsize(f)) + ["media/horizon-help-arch.html"]
css = nav = None
for s in srcs:
    if not os.path.isfile(s): continue
    old = open(s, encoding="utf-8", errors="replace").read()
    sm = re.search(r'<style[^>]*>(?:(?!</style>).)*hz-back-bar.*?</style>', old, re.S); nm = re.search(r'<nav class="hz-back-bar".*?</nav>', old, re.S)
    if sm and nm: css, nav = sm.group(0), nm.group(0); print("back-to-chat bar copied from", s); break
if not css:
    css = "<style>.hz-back-bar{position:fixed;top:0;left:0;right:0;z-index:1000;display:flex;flex-wrap:wrap;gap:8px;align-items:center;background:#222222;color:#c2c2b0;border-bottom:2px solid #78824b;border-radius:0;padding:8px 12px;font-family:'JetBrains Mono','JetBrainsMono Nerd Font',ui-monospace,monospace;font-size:13px;line-height:1.3;}.hz-back-bar a{color:#c2c2b0;text-decoration:none;border:2px solid #78824b;border-radius:0;padding:4px 10px;background:#222222;}.hz-back-bar a:hover{color:#222222;background:#78824b;}body{padding-top:48px;}</style>"
    nav = '<nav class="hz-back-bar" aria-label="Horizon navigation">\n<a href="/admin/chat">Back to chat</a>\n</nav>'
    print("back-to-chat bar: standard bar added")
if "hz-back-bar" not in html:
    html = html.replace("</head>", css + "\n</head>", 1) if "</head>" in html else css + html
    html, n = re.subn(r"(<body[^>]*>)", lambda mm: mm.group(1) + "\n" + nav, html, count=1)
    if n == 0: html = nav + html
open(T + "/merged.html", "w", encoding="utf-8").write(html)
PYBAR
echo "== 2. backups + install =="
EXTRA=""
for f in media/*.json; do [ "$f" = "$SPEC" ] && continue; case "$f" in *.bak.*) continue;; esac; if grep -q 'horizon-help-arch' "$f" 2>/dev/null; then EXTRA="$EXTRA $f"; fi; done
for f in $ARCH $SPEC $MD $WIKI $LINKS $EXTRA; do bk $f; done
cp -a $T/merged.html $ARCH.hd68tmp && mv -f $ARCH.hd68tmp $ARCH
cp -a $T/merged.json $SPEC.hd68tmp && mv -f $SPEC.hd68tmp $SPEC
for f in $EXTRA; do cp -a $T/merged.json "$f"; done
touch -d '+2 seconds' $SPEC 2>/dev/null
curl -sS -m 20 -o /dev/null $BASE/horizon/workflows
echo "installed merged diagram; extra spec copies updated:${EXTRA:- none}; md export: $(wc -c < $MD 2>/dev/null) bytes, mentions Leia: $(grep -c Leia $MD 2>/dev/null)"

echo "== 3. wiki + /help card repository =="
WB=$(ls -t $WIKI.bak.*hd67 $WIKI.bak.* 2>/dev/null | grep -v "$SFX" | head -n 3)
python3 $T/p/wiki68.py $WIKI $WB || fail "wiki check failed"
REPO_URL=$(echo "$REMOTE" | sed -E 's#\.git$##')
case "$REPO_URL" in http://*|https://*) ;; *) REPO_URL="http://<DESKTOP_LAN_IP>:3300/blake/horizon";; esac
LB=$(ls -t $LINKS.bak.* 2>/dev/null | grep -v "$SFX" | head -n 3)
python3 $T/p/links68.py $LINKS "$REPO_URL" $LB || fail "help-links check failed"

echo "== 4. verify served pages =="
DC=$(curl -sS -m 20 -o $T/arch.html -w '%{http_code}' $BASE/horizon/media/horizon-help-arch.html)
WC=$(curl -sS -m 20 -o $T/wiki.html -w '%{http_code}' $BASE/horizon/help)
HC=$(curl -sS -m 20 -o $T/card.json -w '%{http_code}' -XPOST $BASE/v1/chat/completions -H 'Content-Type: application/json' -d '{"stream":false,"messages":[{"role":"user","content":"/help"}]}')
python3 - $T "$ORIG" $DC $WC $HC <<'PYV' || fail "verification failed"
import sys, json, re
sys.path.insert(0, sys.argv[1] + "/p"); import extract
T, ORIG, DC, WC, HC = sys.argv[1:6]
ok = True
def chk(c, why):
    global ok
    print(("PASS: " if c else "FAIL: ") + why); ok = ok and bool(c)
chk(DC == "200", "GET /horizon/media/horizon-help-arch.html HTTP %s" % DC)
chk(WC == "200", "GET /horizon/help HTTP %s" % WC)
chk(HC == "200", "POST /help card HTTP %s" % HC)
raw = open(T + "/arch.html", encoding="utf-8", errors="replace").read()
served = extract.extract(raw)
slabels = {(n["label"] or "").strip().lower() for n in served["nodes"]}
idmap = {n["id"]: (n["label"] or "").strip().lower() for n in served["nodes"]}
se = {(idmap.get(e["from"], e["from"]), idmap.get(e["to"], e["to"])) for e in served["edges"]}
o = json.load(open(ORIG)); L = {c["id"]: (c.get("label") or c["id"]) for c in o.get("components") or []}
missing = [c.get("label", c["id"]) for c in o.get("components") or [] if (c.get("label") or c["id"]).strip().lower() not in slabels]
chk(not missing, "all %d original nodes served (missing: %s)" % (len(o.get("components") or []), ", ".join(missing) or "none"))
me = ["%s->%s" % (L.get(e["from"]), L.get(e["to"])) for e in o.get("connections") or [] if (L.get(e["from"], "").strip().lower(), L.get(e["to"], "").strip().lower()) not in se]
chk(not me, "all %d original edges served (missing: %s)" % (len(o.get("connections") or []), ", ".join(me) or "none"))
chk("leia" in slabels, "Leia node served")
leia_id = next((n["id"] for n in served["nodes"] if (n["label"] or "").strip().lower() == "leia"), None)
le = ["%s->%s%s" % (idmap.get(e["from"]), idmap.get(e["to"]), (" (%s)" % e["label"]) if e["label"] else "") for e in served["edges"] if leia_id in (e["from"], e["to"])]
print("  Leia edges served: %s" % ("; ".join(le) or "none"))
repo = [n["label"] for n in served["nodes"] if re.search(r"repositor|forgejo", (n["label"] or "") + " " + (n.get("sublabel") or ""), re.I)]
print("  repository node served: %s" % (repo or "none"))
exempt = any("localweb__search" in json.dumps(c) for c in served["cards"])
chk(exempt, "localweb__search exemption shown in a card")
print("  served diagram title: %r" % served["title"])
print("  served diagram nodes (%d): %s" % (len(served["nodes"]), ", ".join(n["label"] for n in served["nodes"])))
print("  served diagram edges (%d): %s" % (len(served["edges"]), "; ".join("%s->%s%s" % (idmap.get(e["from"]), idmap.get(e["to"]), (" (%s)" % e["label"]) if e["label"] else "") for e in served["edges"])))
print("  served diagram cards: %s" % ", ".join(c["title"] for c in served["cards"]))
chk("hz-back-bar" in raw, "Back to chat bar present")
w = open(T + "/wiki.html", encoding="utf-8", errors="replace").read()
chk('id="coderepo"' in w, "wiki Code Repository section served")
chk('id="leia"' in w, "wiki Leia section still served")
try:
    card = json.loads(open(T + "/card.json", encoding="utf-8").read())["choices"][0]["message"]["content"]
except Exception:
    card = ""
btns = re.findall(r'<a href="([^"]+)"[^>]*>([^<]+?) &#8599;</a>', card)
print("  /help card buttons: %s" % ("; ".join("%s -> %s" % (t, h) for h, t in btns) or "none"))
chk(any("repositor" in t.lower() for h, t in btns), "/help card has the repository button")
sys.exit(0 if ok else 1)
PYV
CH=""; for b in $(printenv HZ_CHROME) /usr/bin/chromium /usr/bin/chromium-browser /usr/bin/google-chrome /usr/bin/google-chrome-stable; do [ -n "$b" ] && [ -x "$b" ] && { CH=$b; break; }; done
if [ -n "$CH" ]; then
  rm -f tools/hd68-diagram.png
  timeout 90 "$CH" --headless=new --no-sandbox --disable-gpu --hide-scrollbars --window-size=1600,1250 --virtual-time-budget=8000 --screenshot="$H/tools/hd68-diagram.png" "$BASE/horizon/media/horizon-help-arch.html" > /dev/null 2>&1
  [ -s tools/hd68-diagram.png ] && echo "screenshot: $H/tools/hd68-diagram.png" || echo "screenshot failed"
fi

echo "== 5. commit only our files =="
COMMIT_FILES=""
for f in $ARCH $SPEC $MD $WIKI $LINKS $EXTRA; do
  [ -f "$f" ] || continue
  if git ls-files --error-unmatch -- "$f" >/dev/null 2>&1; then
    git diff --quiet HEAD -- "$f" && continue
    COMMIT_FILES="$COMMIT_FILES $f"
  elif git check-ignore -q -- "$f"; then echo "ignored by .gitignore (stays live, not committed): $f"
  else git add -- "$f" && COMMIT_FILES="$COMMIT_FILES $f" && echo "new file added to git: $f"; fi
done
echo "files to commit:${COMMIT_FILES:- none}"
COMMIT=none
if [ -n "$COMMIT_FILES" ]; then
  git diff --stat HEAD -- $COMMIT_FILES | tail -n 8
  git commit -q --only -m "HD-68: restore the original /help architecture diagram and add Leia as the gate between the models and the MCP tools (localweb__search exempt); keep the repository node; /help repository link and wiki Code Repository section checked" -- $COMMIT_FILES || { echo "git commit failed; changes stay live, uncommitted"; exit 4; }
  COMMIT=$(git log -1 --format='%h'); echo "commit: $(git log -1 --format='%h %s')"
  echo "files in commit:"; git show --stat --format= HEAD | cat
  echo "== 6. push (write-only token file, never printed) =="
  git -c http.extraHeader="Authorization: token $(cat "$H/.secrets/forgejo-push.token")" push forgejo main > $T/push.txt 2>&1; PUSHRC=$?
  sed -E 's/(token|Authorization)[^ ]*/\1<hidden>/Ig' $T/push.txt; echo "push exit: $PUSHRC"
else echo "nothing to commit"; fi
[ "$(git rev-parse HEAD)" = "$(git rev-parse refs/remotes/forgejo/main 2>/dev/null)" ] && PUSHMATCH=yes || PUSHMATCH=no
echo "RESULT: OK. commit=$COMMIT head_equals_forgejo_main=$PUSHMATCH backup_suffix=.bak.$SFX original_source=$ORIGSRC original_had_repository_node=$ORIG_HAS_REPO"
exit 0
: <<'__HD68_PARTS__'
### FILE extract.py

import re, json, html as H
def unesc(s): return H.unescape(s or "")
def attrs(tag):
    return {k: unesc(v) for k, v in re.findall(r'([\w-]+)="([^"]*)"', tag)}
def extract(t):
    b = t[t.find("<body"):] if "<body" in t else t
    out = {"nodes": [], "edges": [], "cards": [], "boundaries": [], "title": ""}
    m = re.search(r'<h1[^>]*>(.*?)</h1>', b, re.S)
    if m: out["title"] = unesc(re.sub(r"<[^>]+>", "", m.group(1))).strip()
    for m in re.finditer(r'<g\b[^>]*\bdata-node-id="([^"]+)"[^>]*>', b):
        a = attrs(m.group(0))
        seg = b[m.end():m.end() + 3000]
        r = re.search(r'<rect x="([-\d.]+)" y="([-\d.]+)" width="([\d.]+)" height="([\d.]+)"', seg)
        n = {"id": a["data-node-id"], "label": a.get("data-node-label", ""), "type": a.get("data-node-kind", ""),
             "sublabel": a.get("data-node-sublabel", ""), "tag": a.get("data-node-tag", "")}
        if r: n["x"], n["y"], n["w"], n["h"] = [float(v) for v in r.groups()]
        out["nodes"].append(n)
    seen = set()
    for m in re.finditer(r'<path\b[^>]*\bdata-edge-from="([^"]+)"[^>]*>', b):
        a = attrs(m.group(0))
        key = a.get("data-edge-key") or (a["data-edge-from"], a["data-edge-to"], a.get("data-edge-label"))
        if key in seen: continue
        seen.add(key)
        cls = a.get("class", "")
        var = "default"
        for v in ("emphasis", "security", "dashed"):
            if "a-" + v in cls.split(): var = v
        out["edges"].append({"id": a.get("data-edge-id", ""), "from": a["data-edge-from"], "to": a["data-edge-to"],
                             "label": a.get("data-edge-label", ""), "variant": var})
    i = b.find('<div class="cards">')
    if i >= 0:
        seg = b[i:]
        for cm in re.finditer(r'<div class="card">(.*?)(?=<div class="card">|$)', seg, re.S):
            c = cm.group(1)
            dot = re.search(r'card-dot (\w+)', c); h3 = re.search(r'<h3[^>]*>(.*?)</h3>', c, re.S)
            items = [unesc(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r'<li[^>]*>(.*?)</li>', c, re.S)]
            if h3:
                out["cards"].append({"dot": dot.group(1) if dot else "cyan", "title": unesc(re.sub(r"<[^>]+>", "", h3.group(1))).strip(), "items": items})
    for m in re.finditer(r'<text\b[^>]*\bdata-boundary-label[^>]*>(.*?)</text>', b, re.S):
        out["boundaries"].append(unesc(re.sub(r"<[^>]+>", "", m.group(1))).strip())
    return out
### END extract.py
### FILE recon.py

#!/usr/bin/env python3
# Rebuild an Archify architecture spec from a rendered Archify HTML (node ids/labels/kinds/sublabels/tags + pixel boxes, edges, cards, title).
# Usage: recon.py IN.html OUT.json
import json, sys, re
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import extract
o = extract.extract(open(sys.argv[1], encoding="utf-8", errors="replace").read())
KINDS = {"frontend", "backend", "database", "cloud", "security", "messagebus", "external"}
comps = []
for n in o["nodes"]:
    c = {"id": n["id"], "type": n["type"] if n["type"] in KINDS else "backend", "label": n["label"] or n["id"]}
    if n.get("sublabel"): c["sublabel"] = n["sublabel"]
    if n.get("tag"): c["tag"] = n["tag"]
    if "x" in n:
        c["pos"] = [n["x"], n["y"]]
        if (n.get("w"), n.get("h")) != (120.0, 60.0): c["size"] = [n["w"], n["h"]]
    comps.append(c)
ids = {c["id"] for c in comps}
conns = []; used = set()
for i, e in enumerate(o["edges"]):
    if e["from"] not in ids or e["to"] not in ids: continue
    eid = e.get("id") or "e%d" % i
    while eid in used: eid += "x"
    used.add(eid)
    c = {"id": eid, "from": e["from"], "to": e["to"]}
    if e.get("label"): c["label"] = e["label"]
    if e.get("variant") and e["variant"] != "default": c["variant"] = e["variant"]
    conns.append(c)
d = {"schema_version": 1, "diagram_type": "architecture", "meta": {"title": o["title"] or "Horizon architecture", "output": "horizon-help-arch.html"},
     "components": comps, "connections": conns}
if o["cards"]: d["cards"] = o["cards"]
json.dump(d, open(sys.argv[2], "w"), indent=1, ensure_ascii=False)
print("reconstructed from html: %d nodes, %d edges, %d cards, title=%r" % (len(comps), len(conns), len(o["cards"]), o["title"]))
### END recon.py
### FILE cands.py

#!/usr/bin/env python3
# HD-68: candidate merged specs. Base = ORIGINAL spec, untouched (every node/edge/card/boundary kept).
# Adds Leia (and its satellites prompt index / auto catalog from the HD-67 picture if missing) in free grid cells,
# plus edges source -> Leia -> tool side, plus the Leia card(s). Writes cand_XX.json files; the caller validates them.
import json, sys, os, copy, re, itertools
orig = json.load(open(sys.argv[1])); new = json.load(open(sys.argv[2])); OUT = sys.argv[3]
os.makedirs(OUT, exist_ok=True)
comps = lambda d: d.setdefault("components", [])
conns = lambda d: d.setdefault("connections", [])
lab = lambda c: (c.get("label") or "") + " " + (c.get("sublabel") or "")
def find(d, pat):
    rx = re.compile(pat, re.I); return [c for c in comps(d) if rx.search(lab(c))]
def uniq(base, ids):
    i = base; n = 2
    while i in ids: i = "%s%d" % (base, n); n += 1
    ids.add(i); return i

uses_grid = all(isinstance(c.get("row"), int) and isinstance(c.get("col"), int) for c in comps(orig))
POSMODE = None
if not uses_grid and all(isinstance(c.get("pos"), list) for c in comps(orig)):
    # free-placement spec (e.g. rebuilt from HTML pixel boxes): map pixel boxes onto virtual grid cells
    def cluster(vals, tol=40):
        out = []
        for v in sorted(vals):
            if not out or v - out[-1] > tol: out.append(v)
        return out
    cx = cluster({c["pos"][0] for c in comps(orig)}); cy = cluster({c["pos"][1] for c in comps(orig)})
    for c in comps(orig):
        c["col"] = min(range(len(cx)), key=lambda i: abs(cx[i] - c["pos"][0]))
        c["row"] = min(range(len(cy)), key=lambda i: abs(cy[i] - c["pos"][1]))
    uses_grid = True
    sx = (cx[1] - cx[0]) if len(cx) > 1 else 160.0
    sy = (cy[1] - cy[0]) if len(cy) > 1 else 104.0
    POSMODE = {"cx": cx, "cy": cy, "sx": sx, "sy": sy}
    print("free placement mapped to grid: col x=%s row y=%s" % (cx, cy))
leia_in_orig = [c for c in find(orig, r"\bleia\b") if not re.search(r"status", lab(c), re.I)]
new_leia = [c for c in find(new, r"\bleia\b") if (c.get("label") or "").strip().lower() == "leia"]
leia_src = new_leia[0] if new_leia else None
sats = []
if leia_src:
    for e in conns(new):
        if leia_src["id"] in (e["from"], e["to"]):
            for x in (e["from"], e["to"]):
                c = next((c for c in comps(new) if c["id"] == x), None)
                if c and x != leia_src["id"] and re.search(r"prompt index|catalog", lab(c), re.I) and c not in sats: sats.append((c, e))
leia_cards = [c for c in (new.get("cards") or []) if re.search(r"leia", json.dumps(c), re.I)]

hz = find(orig, r"horizon server") or find(orig, r"^horizon")
relay = find(orig, r"mcp relay") or find(orig, r"relay")
tools = find(orig, r"mcp tools") or [c for c in find(orig, r"\btools\b") if not re.search(r"relay", lab(c), re.I)]
models = find(orig, r"qwen|grok")
src = hz[0] if hz else (models[0] if models else None)
dst = relay[0] if relay else (tools[0] if tools else None)
print("anchors: source=%s tool-side=%s | grid=%s | Leia already in original=%s" % (src and src["label"], dst and dst["label"], uses_grid, [c["id"] for c in leia_in_orig] or "no"))

def occ_of(d): return {(c["row"], c["col"]) for c in comps(d)}
maxr = max(c["row"] for c in comps(orig)) if uses_grid else 0
maxc = max(c["col"] for c in comps(orig)) if uses_grid else 0

def leia_cells():
    """free cells ordered: between source and tool side first (same rows band), then elsewhere."""
    occ = occ_of(orig); cells = []
    c_lo = min(src["col"], dst["col"]) if (src and dst and uses_grid) else 0
    c_hi = max(src["col"], dst["col"]) if (src and dst and uses_grid) else maxc
    rows_pref = []
    if src and uses_grid:
        rows_pref = [src["row"] - 1, src["row"] + 1, src["row"] - 2, src["row"] + 2]
    for r in range(0, maxr + 2):
        if r not in rows_pref: rows_pref.append(r)
    for r in rows_pref:
        if r < 0: continue
        for c in range(c_lo, c_hi + 1):
            if (r, c) not in occ and (r, c) not in cells: cells.append((r, c))
    for r in range(0, maxr + 2):
        for c in range(0, maxc + 2):
            if (r, c) not in occ and (r, c) not in cells: cells.append((r, c))
    return cells

def sat_cells(d, leia):
    occ = occ_of(d); out = []
    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1), (-2, 0), (2, 0)):
        r, c = leia["row"] + dr, leia["col"] + dc
        if r >= 0 and c >= 0 and (r, c) not in occ: out.append((r, c))
    return out

def add_cards(d, notes):
    have = {c.get("title") for c in d.get("cards") or []}
    for c in leia_cards:
        if c.get("title") not in have:
            d.setdefault("cards", []).append(copy.deepcopy(c)); have.add(c.get("title")); notes.append("card '%s'" % c.get("title"))
    if not any("localweb__search" in json.dumps(c) for c in d.get("cards") or []):
        d.setdefault("cards", []).append({"dot": "cyan", "title": "Leia, the gate", "items": ["Tool calls pass through Leia before the MCP tools", "Exempt: Leia and localweb__search"]})
        notes.append("card 'Leia, the gate'")

def make(leia_cell, with_sats, in_label, out_label, repo_node=False):
    d = copy.deepcopy(orig); notes = []; ids = {c["id"] for c in comps(d)}
    eids = {e.get("id") for e in conns(d)}
    if leia_in_orig:
        leia = leia_in_orig[0]
    else:
        lid = uniq("leia", ids)
        leia = {"id": lid, "type": "security", "label": "Leia", "sublabel": "router and gate", "tag": "gate", "row": leia_cell[0], "col": leia_cell[1]}
        comps(d).append(leia)
        ex = {(e["from"], e["to"]) for e in conns(d)}
        if src and (src["id"], lid) not in ex and in_label is not None:
            conns(d).append({"id": uniq("to-leia", eids), "from": src["id"], "to": lid, "label": in_label, "variant": "emphasis"})
        if dst and (lid, dst["id"]) not in ex and out_label is not None:
            conns(d).append({"id": uniq("leia-out", eids), "from": lid, "to": dst["id"], "label": out_label, "variant": "emphasis"})
    if with_sats:
        for sc, se in sats:
            if any((c.get("label") or "").strip().lower() == (sc.get("label") or "").strip().lower() for c in comps(d) if c is not sc): continue
            cells = sat_cells(d, leia)
            if not cells: continue
            nid = uniq(sc["id"], ids)
            node = {"id": nid, "type": sc.get("type", "database"), "label": sc.get("label"), "sublabel": sc.get("sublabel", ""), "row": cells[0][0], "col": cells[0][1]}
            comps(d).append(node)
            a, b = (nid, leia["id"]) if se["from"] == sc["id"] else (leia["id"], nid)
            conns(d).append({"id": uniq(nid + "-leia", eids), "from": a, "to": b, "label": se.get("label", ""), "variant": se.get("variant", "default")})
            notes.append("+%s" % node["label"])
    if repo_node and not find(d, r"repositor|forgejo"):
        occ = occ_of(d); spot = None
        for r in range(maxr + 1, -1, -1):
            for c in range(0, maxc + 2):
                if (r, c) not in occ: spot = (r, c); break
            if spot: break
        comps(d).append({"id": uniq("repo", ids), "type": "database", "label": "Repository", "sublabel": "Forgejo blake/horizon (LAN)", "row": spot[0], "col": spot[1]})
        notes.append("+Repository node")
    add_cards(d, notes)
    return d, notes

n = 0; index = []
cells = leia_cells() if uses_grid else []
if leia_in_orig: cells = [None]
for with_sats in (True, False):
    for cell in cells[:10]:
        for in_label, out_label in (("loads tools", "loaded only"), ("tool calls", "loaded only"), ("", "")):
          for rn in ((False, True) if not find(orig, r"repositor|forgejo") else (False,)):
              d, notes = make(cell, with_sats, in_label, out_label, repo_node=rn)
              n += 1; p = os.path.join(OUT, "cand_%02d.json" % n)
              json.dump(d, open(p, "w"), indent=1, ensure_ascii=False)
              index.append({"file": p, "leia_cell": cell, "satellites": with_sats, "labels": [in_label, out_label], "notes": notes})
json.dump(index, open(os.path.join(OUT, "index.json"), "w"), indent=1)
if POSMODE:
    for x in index:
        d = json.load(open(x["file"]))
        cx, cy = POSMODE["cx"], POSMODE["cy"]
        for c in comps(d):
            if "pos" not in c:
                col, row = c.get("col", 0), c.get("row", 0)
                px = cx[col] if col < len(cx) else cx[-1] + (col - len(cx) + 1) * POSMODE["sx"]
                py = cy[row] if row < len(cy) else cy[-1] + (row - len(cy) + 1) * POSMODE["sy"]
                c["pos"] = [px, py]
            c.pop("row", None); c.pop("col", None)
        if (d.get("layout") or {}).get("mode") == "grid": d.pop("layout", None)
        json.dump(d, open(x["file"], "w"), indent=1, ensure_ascii=False)
    print("candidates converted back to free placement (pos)")
print("candidates: %d; Leia cells tried (row,col): %s" % (n, cells[:10]))
### END cands.py
### FILE repair.py

#!/usr/bin/env python3
# Validate one candidate with Archify; auto-repair label overlaps using Archify's own "Suggested fix: labelDy" hints. Exit 0 if valid.
import json, sys, subprocess, re, os
spec, node, script = sys.argv[1], sys.argv[2], sys.argv[3]
def validate():
    p = subprocess.run([node, script, "validate", "architecture", spec, "--json", "--quality", "standard"], capture_output=True, text=True, timeout=90)
    t = p.stdout + p.stderr
    try: d = json.loads(t)
    except Exception:
        i = t.find("{"); d = json.loads(t[i:]) if i >= 0 else {}
    diags = d.get("diagnostics") or []
    errs = [x for x in diags if x.get("severity") == "error"]
    return p.returncode, errs, t
d = json.load(open(spec))
for it in range(8):
    rc, errs, t = validate()
    if rc == 0 and not errs:
        print("VALID after %d repair(s)" % it); sys.exit(0)
    fixed = False
    for e in errs:
        msg = e.get("message", "")
        m = re.search(r'Label "([^"]*)" overlaps', msg)
        sug = re.findall(r'labelDy ([+-]\d+)', msg)
        if m and sug:
            lab = m.group(1)
            idx = (e.get("subject") or {}).get("index")
            target = None
            if isinstance(idx, int) and idx < len(d.get("connections") or []) and (d["connections"][idx].get("label") == lab):
                target = d["connections"][idx]
            else:
                cands = [c for c in d.get("connections") or [] if c.get("label") == lab]
                target = cands[0] if cands else None
            if target is not None:
                target["labelDy"] = int(target.get("labelDy", 0)) + int(sug[-1] if len(sug) > 1 else sug[0])
                fixed = True; break
    if not fixed:
        print("INVALID (no auto-repair): " + " | ".join(e.get("message", "").splitlines()[0][:160] for e in errs[:3])); sys.exit(1)
    json.dump(d, open(spec, "w"), indent=1, ensure_ascii=False)
print("INVALID after repairs"); sys.exit(1)
### END repair.py
### FILE pick.py

#!/usr/bin/env python3
# Pick the best VALID candidate: Leia next to the models / between the models and the MCP tools, with labelled Leia edges,
# Leia satellites (prompt index, catalog) kept when they fit, all original nodes/edges kept. Usage: pick.py CANDDIR ORIG.json NEW.json OUT.json NODE SCRIPT
import json, sys, os, subprocess, re, shutil
C, ORIG, NEW, OUT, NODE, SCRIPT = sys.argv[1:7]
index = json.load(open(os.path.join(C, "index.json")))
orig = json.load(open(ORIG)); new = json.load(open(NEW))
lab = lambda c: ((c.get("label") or "") + " " + (c.get("sublabel") or "")).lower()
def repair(spec):
    p = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "repair.py"), spec, NODE, SCRIPT], capture_output=True, text=True, timeout=300)
    return p.returncode == 0, (p.stdout + p.stderr).strip().splitlines()[-1] if (p.stdout + p.stderr).strip() else ""
def key_nodes(d): return {(c.get("label") or c["id"]).strip().lower() for c in d.get("components") or []}
def key_edges(d):
    L = {c["id"]: (c.get("label") or c["id"]).strip().lower() for c in d.get("components") or []}
    return {(L.get(e["from"], e["from"]), L.get(e["to"], e["to"]), (e.get("label") or "").strip().lower()) for e in d.get("connections") or []}
on, oe = key_nodes(orig), key_edges(orig)
models = [c for c in orig["components"] if re.search(r"qwen|grok", lab(c))]
relay = [c for c in orig["components"] if "relay" in lab(c)] or [c for c in orig["components"] if "mcp tools" in lab(c)]
def _cluster(vals, tol=40):
    out = []
    for v in sorted(vals):
        if not out or v - out[-1] > tol: out.append(v)
    return out
CELLS = {}; CX = []; CY = []
if not all(isinstance(c.get("row"), int) for c in orig["components"]):
    pts = [c for c in orig["components"] if isinstance(c.get("pos"), list)]
    CX = _cluster({c["pos"][0] for c in pts}); CY = _cluster({c["pos"][1] for c in pts}); cx, cy = CX, CY
    for c in pts:
        CELLS[c["id"]] = (min(range(len(cy)), key=lambda i: abs(cy[i] - c["pos"][1])), min(range(len(cx)), key=lambda i: abs(cx[i] - c["pos"][0])))
results = []
for x in index:
    ok, msg = repair(x["file"])
    d = json.load(open(x["file"]))
    kept_n = on <= key_nodes(d); kept_e = oe <= key_edges(d)
    leia = [c for c in d["components"] if (c.get("label") or "").strip().lower() == "leia"]
    score = 0; why = []
    if ok and kept_n and kept_e and leia:
        L = leia[0]
        def cell(c):
            if isinstance(c.get("row"), int) and isinstance(c.get("col"), int): return (c["row"], c["col"])
            if isinstance(c.get("pos"), list) and CX:
                def idx(axis, v, step):
                    if v > axis[-1] + 40: return len(axis) - 1 + int(round((v - axis[-1]) / step))
                    if v < axis[0] - 40: return -int(round((axis[0] - v) / step))
                    return min(range(len(axis)), key=lambda i: abs(axis[i] - v))
                sx = (CX[1] - CX[0]) if len(CX) > 1 else 160.0
                sy = (CY[1] - CY[0]) if len(CY) > 1 else 104.0
                return (idx(CY, c["pos"][1], sy), idx(CX, c["pos"][0], sx))
            return (0, 0)
        lr, lc = cell(L)
        hz = [c for c in orig["components"] if "horizon server" in lab(c)]
        hr = cell(hz[0])[0] if hz else None
        if models:
            dm = min(abs(lr - cell(m)[0]) + abs(lc - cell(m)[1]) for m in models)
            score += max(0, 6 - 2 * dm); why.append("grid-dist-to-model %d" % dm)
        if relay:
            dr = min(abs(lr - cell(m)[0]) + abs(lc - cell(m)[1]) for m in relay)
            score += max(0, 3 - dr); why.append("grid-dist-to-relay %d" % dr)
        if hr is not None and lr != hr: score += 2
        sats = sum(1 for c in d["components"] if re.search(r"prompt index|catalog", lab(c)))
        score += 0.5 * sats
        gate_ids = {c["id"] for c in (hz + relay)}
        lab_edges = sum(1 for e in d["connections"] if (e.get("label") or "") and ((e["from"] == L["id"] and e["to"] in gate_ids) or (e["to"] == L["id"] and e["from"] in gate_ids)))
        score += lab_edges
        why.append("sats %d labelled-leia-edges %d" % (sats, lab_edges))
    results.append((score, ok and kept_n and kept_e and bool(leia), x, msg, why))
    print("  %-14s valid=%s keeps-original-nodes=%s keeps-original-edges=%s score=%.1f %s | %s" % (os.path.basename(x["file"]), ok, kept_n, kept_e, score, ",".join(why), msg[:150]))
good = [r for r in results if r[1]]
if not good:
    print("PICK: none valid"); sys.exit(1)
good.sort(key=lambda r: -r[0])
best = good[0]
shutil.copy2(best[2]["file"], OUT)
d = json.load(open(OUT))
print("PICK: %s score=%.1f -> %s" % (os.path.basename(best[2]["file"]), best[0], OUT))
L = {c["id"]: c.get("label") for c in d["components"]}
print("merged nodes (%d): %s" % (len(d["components"]), ", ".join(c.get("label", c["id"]) for c in d["components"])))
print("merged edges (%d): %s" % (len(d["connections"]), "; ".join("%s->%s%s" % (L.get(e["from"]), L.get(e["to"]), (" (%s)" % e["label"]) if e.get("label") else "") for e in d["connections"])))
print("merged cards: %s" % ", ".join(c.get("title", "") for c in d.get("cards") or []))
### END pick.py
### FILE wiki68.py

#!/usr/bin/env python3
# HD-68 wiki check: is the Code Repository section present in media/horizon-help.html (and in the TOC)? Restore it from the hd67 backup if missing.
# Usage: wiki68.py WIKI [BACKUP...]
import re, sys, os
wiki = sys.argv[1]; backups = sys.argv[2:]
t = open(wiki, encoding="utf-8").read()
sec = re.search(r'<section id="coderepo".*?</section>', t, re.S)
toc = re.search(r'<a href="#coderepo"', t)
print("wiki: Code Repository section present=%s, TOC link present=%s" % (bool(sec), bool(toc)))
changed = False
if not sec:
    src = None
    for b in backups:
        if os.path.isfile(b):
            bt = open(b, encoding="utf-8").read()
            m = re.search(r'<section id="coderepo".*?</section>', bt, re.S)
            if m: src = (b, m.group(0)); break
    if not src:
        print("wiki: no backup has the Code Repository section; not adding unverified text"); sys.exit(0)
    block = src[1]
    # insert before the section that followed it in the backup, else before </main> / end
    bt = open(src[0], encoding="utf-8").read()
    after = re.search(re.escape(block) + r'\s*(<section id="([^"]+)")', bt)
    placed = False
    if after:
        anchor = '<section id="%s"' % after.group(2)
        if t.count(anchor) == 1:
            t = t.replace(anchor, block + "\n" + anchor, 1); placed = True
    if not placed:
        for anchor in ("</main>", "</body>"):
            if t.count(anchor) == 1:
                t = t.replace(anchor, block + "\n" + anchor, 1); placed = True; break
    print("wiki: restored Code Repository section from %s (placed=%s)" % (src[0], placed))
    changed = placed
if not toc:
    # restore TOC entry from backup ordering
    for b in backups:
        if os.path.isfile(b):
            bt = open(b, encoding="utf-8").read()
            m = re.search(r'<li><a href="#coderepo">[^<]*</a></li>', bt)
            if m:
                nxt = re.search(re.escape(m.group(0)) + r'\s*<li><a href="#([^"]+)"', bt)
                if nxt and t.count('<li><a href="#%s"' % nxt.group(1)) == 1:
                    t = t.replace('<li><a href="#%s"' % nxt.group(1), m.group(0) + '\n<li><a href="#%s"' % nxt.group(1), 1)
                    changed = True; print("wiki: restored TOC entry for Code Repository from %s" % b); break
if changed:
    open(wiki + ".hd68tmp", "w", encoding="utf-8").write(t); os.replace(wiki + ".hd68tmp", wiki)
    print("wiki: written")
else:
    print("wiki: unchanged")
### END wiki68.py
### FILE links68.py

#!/usr/bin/env python3
# HD-68: check media/help-links.json (the /help card buttons). If the code-repository button is missing, restore it
# (from a backup of the file if one has it, else the verified Forgejo URL passed in). Usage: links68.py LINKS REPO_URL [BACKUPS...]
import json, sys, os
links, repo = sys.argv[1], sys.argv[2]; backups = sys.argv[3:]
def load(p):
    try: return json.load(open(p, encoding="utf-8"))
    except Exception as e: return None
cur = load(links) if os.path.exists(links) else None
def has_repo(d):
    return bool(d) and any("repositor" in (x.get("label") or "").lower() or "3300" in (x.get("href") or "") for x in d.get("links") or [])
print("help-links.json exists=%s; buttons=%s" % (os.path.exists(links), [x.get("label") for x in (cur or {}).get("links") or []]))
if has_repo(cur):
    print("help-links: repository button present; unchanged"); sys.exit(0)
new = None
for b in backups:
    d = load(b)
    if has_repo(d): new = d; print("help-links: using backup %s" % b); break
if new is None:
    base = (cur or {}).get("links") or [
        {"label": "Open reference wiki", "href": "/horizon/help"},
        {"label": "Open architecture diagram", "href": "/horizon/media/horizon-help-arch.html"}]
    new = dict(cur or {}); new["links"] = list(base) + [{"label": "Open code repository", "href": repo}]
open(links + ".hd68tmp", "w", encoding="utf-8").write(json.dumps(new, indent=2) + "\n"); os.replace(links + ".hd68tmp", links)
print("help-links: repository button restored; buttons now=%s" % [x.get("label") for x in new["links"]])
### END links68.py
### FILE best5.json
{
 "schema_version": 1,
 "diagram_type": "architecture",
 "meta": {
  "title": "Horizon architecture",
  "output": "horizon-help-arch.html"
 },
 "layout": {
  "mode": "grid",
  "cols": 6
 },
 "components": [
  {
   "id": "browser",
   "type": "frontend",
   "label": "Chat page",
   "sublabel": "127.0.0.1:8091",
   "row": 1,
   "col": 0
  },
  {
   "id": "horizon",
   "type": "backend",
   "label": "Horizon server",
   "sublabel": "Rust",
   "row": 1,
   "col": 1
  },
  {
   "id": "qwen",
   "type": "cloud",
   "label": "Qwen (Studio)",
   "sublabel": "oMLX",
   "row": 0,
   "col": 2
  },
  {
   "id": "grok",
   "type": "cloud",
   "label": "Grok (xAI)",
   "sublabel": "xAI",
   "row": 2,
   "col": 2
  },
  {
   "id": "relay",
   "type": "backend",
   "label": "MCP relay",
   "sublabel": "/v1/mcp/execute",
   "row": 1,
   "col": 3
  },
  {
   "id": "tools",
   "type": "external",
   "label": "MCP tools",
   "sublabel": "hz__, localweb__",
   "row": 1,
   "col": 4
  },
  {
   "id": "cage",
   "type": "frontend",
   "label": "Cage",
   "sublabel": "speech",
   "row": 2,
   "col": 0
  },
  {
   "id": "repo",
   "type": "database",
   "label": "Repository",
   "sublabel": "Forgejo blake/horizon",
   "row": 2,
   "col": 4
  },
  {
   "id": "wiki",
   "type": "database",
   "label": "Wiki",
   "sublabel": "/horizon/help",
   "row": 0,
   "col": 4
  },
  {
   "id": "leia",
   "type": "security",
   "label": "Leia",
   "sublabel": "router and gate",
   "tag": "gate",
   "row": 0,
   "col": 3
  }
 ],
 "connections": [
  {
   "id": "chat",
   "from": "browser",
   "to": "horizon",
   "label": "chat",
   "variant": "default"
  },
  {
   "id": "hq",
   "from": "horizon",
   "to": "qwen",
   "label": "prompt",
   "variant": "default"
  },
  {
   "id": "hg",
   "from": "horizon",
   "to": "grok",
   "label": "prompt",
   "variant": "default"
  },
  {
   "id": "hr",
   "from": "horizon",
   "to": "relay",
   "label": "tool calls",
   "variant": "default"
  },
  {
   "id": "rt",
   "from": "relay",
   "to": "tools",
   "label": "execute",
   "variant": "default"
  },
  {
   "id": "repo",
   "from": "horizon",
   "to": "repo",
   "label": "git push",
   "variant": "default"
  },
  {
   "id": "to-leia",
   "from": "horizon",
   "to": "leia",
   "label": "loads tools",
   "variant": "emphasis"
  },
  {
   "id": "leia-out",
   "from": "leia",
   "to": "relay",
   "label": "loaded only",
   "variant": "emphasis",
   "labelDy": -54
  }
 ],
 "cards": [
  {
   "dot": "cyan",
   "title": "Repository",
   "items": [
    "Forgejo LAN"
   ]
  },
  {
   "dot": "cyan",
   "title": "Leia, the gate",
   "items": [
    "Models see a one-line catalog, Leia loads one schema",
    "Unloaded tool: 403 and a us= log line",
    "Exempt: Leia and localweb__search",
    "Status row shows last action and us"
   ]
  },
  {
   "dot": "cyan",
   "title": "Qwen vs Grok",
   "items": [
    "Qwen: tools trimmed to Leia plus loaded",
    "Grok: full list, stable all chat",
    "x-grok-conv-id keeps the cache"
   ]
  }
 ]
}
### END best5.json
__HD68_PARTS__
