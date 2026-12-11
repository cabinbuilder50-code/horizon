#!/usr/bin/env python3
"""HD-97: activate the parked Studio bot. INTENT -> VALIDATE -> act -> DOUBLE-VERIFY -> COMPLETE."""
import json, os, re, shutil, subprocess, sys, time, urllib.request
from datetime import datetime
ROOT = os.path.expanduser("~/horizon"); os.chdir(ROOT)
TAG = datetime.now().strftime("%Y%m%d-%H%M%S") + "-hd97"
LOC = "http://127.0.0.1:8091"; LAN = "http://<DESKTOP_LAN_IP>:8091"
PEND, LIVE = "agents-pending/studio", "agents/studio"
WIKI = "media/horizon-help.html"; BK = f"backups/hd97-{TAG}"
LOG = open(f"tools/hd97-run-{TAG}.log", "w")
def p(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); LOG.write(s + "\n"); LOG.flush()
def http(method, url, body=None, timeout=15):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp: return resp.status, resp.read()
    except urllib.error.HTTPError as e: return e.code, e.read()
    except Exception as e: return 0, str(e).encode()
def git(*a, timeout=60):
    r = subprocess.run(["git", *a], capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()
def die(msg): p("STOP:", msg); sys.exit(1)
def agents_list(base):
    c, b = http("GET", base + "/horizon/agents")
    if c != 200: return c, {}
    d = json.loads(b); items = d if isinstance(d, list) else d.get("agents", [])
    return c, {a.get("slug"): a for a in items}

p(f"INTENT: move {PEND} -> {LIVE} (unpark Studio, Grok xai, skills diagram-builder+media-gen), verify registration, one Grok image test, wiki note, commit --only, push to Forgejo if behind | tag {TAG}")
# VALIDATE
if not os.path.isfile(f"{PEND}/agent.md"): die(f"{PEND}/agent.md missing")
if os.path.exists(LIVE): die(f"{LIVE} already exists")
for sk in ("media-gen", "diagram-builder"):
    if not os.path.isfile(f"skills/{sk}/skill.md"): die(f"skills/{sk}/skill.md missing")
c, before = agents_list(LOC)
if c != 200: die(f"server {LOC} answered {c}")
if "studio" in before: die("studio already served")
c, _ = http("GET", LOC + "/horizon/agents/studio"); p(f"VALIDATE server 200, bots {sorted(before)}, /horizon/agents/studio={c} (expect 404)")
src = open(f"{PEND}/agent.md").read()
fm = re.match(r"---\n(.*?)\n---\n", src, re.S)
if not fm or "slug: studio" not in fm.group(1) or "skills: [diagram-builder, media-gen]" not in fm.group(1) or "backend: xai" not in fm.group(1): die("frontmatter not as expected")
p("VALIDATE frontmatter: slug studio, backend xai, skills [diagram-builder, media-gen]")
rc, head = git("rev-parse", "HEAD"); rc2, remote_main = git("ls-remote", "forgejo", "refs/heads/main", timeout=20)
remote_sha = remote_main.split()[0] if rc2 == 0 and remote_main else "unknown"
p(f"VALIDATE git HEAD {head[:7]} | forgejo main {remote_sha[:7] if remote_sha!='unknown' else 'unknown ('+remote_main[:80]+')'} | in sync: {head == remote_sha}")
rc, st = git("status", "--porcelain", "--", PEND)
if st: die(f"{PEND} has uncommitted changes: {st}")
# BACKUP
os.makedirs(BK); shutil.copytree(PEND, f"{BK}/agents-pending-studio"); shutil.copy2(WIKI, f"{BK}/horizon-help.html")
assert open(f"{BK}/agents-pending-studio/agent.md").read() == src and open(f"{BK}/horizon-help.html","rb").read() == open(WIKI,"rb").read()
p(f"BACKUP byte-equal -> {BK}/")
def rollback(why):
    p("ROLLBACK:", why)
    if os.path.exists(LIVE): git("mv", LIVE, PEND)
    if not os.path.exists(f"{PEND}/agent.md"): os.makedirs(PEND, exist_ok=True)
    shutil.copy2(f"{BK}/agents-pending-studio/agent.md", f"{PEND}/agent.md")
    shutil.copy2(f"{BK}/horizon-help.html", WIKI)
    git("reset", "-q", "--", PEND, LIVE)
    c, _ = http("GET", LOC + "/horizon/agents/studio"); p(f"ROLLBACK done, /horizon/agents/studio={c} (expect 404)"); sys.exit(1)
# ACT: move + unpark text
rc, out = git("mv", PEND, LIVE)
if rc: rollback(f"git mv failed: {out}")
new = src.replace("description: Images, video and Archify diagrams (parked until media-gen is live)", "description: Images, video and Archify diagrams")
new = re.sub(r"\nPARKED: this file lives in agents-pending/[^\n]*\n", "\n", new, count=1)
open(f"{LIVE}/agent.md", "w").write(new)
if open(f"{LIVE}/agent.md").read() != new: rollback("write read-back mismatch")
p(f"WRITE {LIVE}/agent.md ({len(new)} B), parked line removed: {'PARKED:' not in new}")
# DOUBLE-VERIFY registration
time.sleep(0.5)
c, after = agents_list(LOC)
s = after.get("studio")
if c != 200 or not s: rollback(f"studio not in /horizon/agents (code {c})")
skills = s.get("skills", [])
c2, b2 = http("GET", LOC + "/horizon/agents/studio")
if c2 != 200: rollback(f"/horizon/agents/studio answered {c2}")
d2 = json.loads(b2)
p(f"VERIFY /horizon/agents: {sorted(after)} | studio skills {skills} | /horizon/agents/studio 200 backend={d2.get('backend')} model={d2.get('model')}")
if skills != ["diagram-builder", "media-gen"]: rollback(f"skills mismatch {skills}")
for k in ("horizon", "zenith", "librarian", "scout"):
    if k not in after: rollback(f"{k} disappeared")
cl, lanl = agents_list(LAN); p(f"LAN {LAN}/horizon/agents -> {cl}, lists studio: {'studio' in lanl} (known oddity: LAN :8091 may not be this server)")
# IMAGE TEST (xAI cloud)
t = time.time()
c, b = http("POST", LOC + "/horizon/grok/image", {"prompt": "a small olive-green lighthouse on a charcoal sea, minimal flat style"}, timeout=150)
img_ok = False
try:
    j = json.loads(b)
    if c == 200 and j.get("ok"):
        f = os.path.join("media", j["file"]); sz = os.path.getsize(f) if os.path.isfile(f) else 0
        cu, _ = http("GET", LOC + j["url"])
        img_ok = sz > 0 and cu == 200
        p(f"IMAGE TEST {c} ok in {time.time()-t:.1f}s | file {j['file']} {sz} B on disk | GET {j['url']} {cu} | model {j.get('model')}")
    else: p(f"IMAGE TEST failed: code {c} error {str(j.get('error'))[:200]}")
except Exception as e: p(f"IMAGE TEST failed: code {c} {b[:200]!r} {e}")
# WIKI (only after registration proven)
w = open(WIKI).read()
if 'id="hd97-studio-live"' not in w:
    m = re.search(r'<(h[1-6]|section)[^>]*id="hd96-new-bots"', w); i = w.find('id="hd71-bots"')
    if m and i > 0:
        tag = m.group(1); start = w.rfind("<", 0, i)
        sec = (f'<{tag} id="hd97-studio-live">Studio bot is live (HD-97)</{tag}>\n'
               f'<p>On {datetime.now():%Y-%m-%d %H:%M} the Studio bot (🎨, Grok <code>{d2.get("model")}</code> on the xai backend, skills <code>diagram-builder</code> and <code>media-gen</code>) '
               f'moved from <code>agents-pending/studio/</code> to <code>agents/studio/</code>. Proven live: <code>/horizon/agents</code> lists it and <code>/horizon/agents/studio</code> answers 200. '
               f'Grok image test through <code>/horizon/grok/image</code>: {"passed" if img_ok else "did not pass"}. Images and video are made in xAI\'s cloud.</p>\n')
        if tag != "section": w = w[:start] + sec + w[start:]
        else: w = w[:start] + f'<section id="hd97-studio-live">' + sec.split(">",1)[1].replace(f"</section>", "</h3>",1) + "</section>\n" + w[start:]
        tm = re.search(r'[^\n]*href="#hd96-new-bots"[^\n]*\n', w)
        if tm: w = w[:tm.end()] + tm.group(0).replace("#hd96-new-bots", "#hd97-studio-live").replace(re.sub(r"<[^>]+>", "", tm.group(0)).strip() or "x", "Studio bot is live") + w[tm.end():]
        open(WIKI, "w").write(w)
        cw, bw = http("GET", LOC + "/horizon/help")
        okw = cw == 200 and b'id="hd97-studio-live"' in bw
        p(f"WIKI section hd97-studio-live inserted ({tag}), TOC entry: {bool(tm)} | GET /horizon/help {cw} section served: {okw}")
        if not okw: shutil.copy2(f"{BK}/horizon-help.html", WIKI); p("WIKI restored from backup")
    else: p("WIKI skipped: anchors hd96-new-bots/hd71-bots not found")
else: p("WIKI already has hd97-studio-live")
# GIT commit --only + push
paths = [f"{PEND}/agent.md", f"{LIVE}/agent.md"]
rc, tracked = git("ls-files", "--error-unmatch", WIKI)
if rc == 0: paths.append(WIKI)
rc, out = git("commit", "--only", "-m", "HD-97: Studio bot live (unparked, media-gen present), wiki note", "--", *paths)
p(f"GIT commit --only rc={rc} | {out.splitlines()[0] if out else ''}")
rc, head = git("rev-parse", "HEAD")
rc, out = git("push", "forgejo", "main", timeout=60)
p(f"GIT push forgejo main rc={rc} | {out.splitlines()[-1] if out else ''}")
rc2, rm = git("ls-remote", "forgejo", "refs/heads/main", timeout=20)
rs = rm.split()[0] if rc2 == 0 and rm else "unknown"
p(f"DOUBLE-VERIFY forgejo main {rs[:7]} == HEAD {head[:7]}: {rs == head}")
p(f"backups: {BK}/ | log: tools/hd97-run-{TAG}.log")
p("COMPLETE: Studio live and verified" + ("" if img_ok else " (image test did NOT pass)") + ("" if rs == head else " (Forgejo NOT in sync)"))
