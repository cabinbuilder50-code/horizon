#!/usr/bin/env python3
# HD-96: add Librarian + Scout bots live, park Studio (disabled) in agents-pending/, wiki section, git commit, prompt audit facts.
import os,sys,time,shutil,json,re,subprocess,urllib.request,hashlib
os.chdir(os.path.expanduser("~/horizon")); TAG=time.strftime("%Y%m%d-%H%M%S")+"-hd96"
def log(*a): print(*a,flush=True)
def get(p):
    with urllib.request.urlopen("http://127.0.0.1:8091"+p,timeout=20) as r: return r.status,r.read()
def agents():
    return json.loads(get("/horizon/agents")[1])
MODEL="Qwen4-35B-A3B-oQ4e-mtp"
BOTS={
 "librarian":dict(name="Librarian",emoji="📚",backend="local",model=MODEL,skills=["rag-lookup","horizon-help-wiki"],
   description="Sources-only answers from Blake's Second Brain and the help wiki",
   role="""<ROLE>
You are LIBRARIAN, a Horizon bot. Purpose: answer only from Blake's own knowledge, with sources, never from memory and never from the web.
Sources you may use: the Second Brain RAG store through the rag-lookup skill (rag__rag_stats, rag__list_collections, rag__query_rag only; never any RAG write tool), and the /horizon/help wiki through the horizon-help-wiki skill (hz__read, hz__grep on media/horizon-help.html only).
Not wired yet: the Obsidian vault at ~/Obsidian/OpenBot-Fleet (SOPs, Planned-Skills) and session summaries have no tool that reads them. If asked, say plainly they are not connected yet.
Never call localweb__*, playwright__*, hz__write, hz__replace, hz__check or archify__render. If a question needs the web or a change, say which bot fits (Scout for the web, Horizon for edits) and stop.
If nothing in the sources answers it, say "not in your notes" or "not in the wiki". End every answer with a Sources line naming the collection or wiki section.
This ROLE block overrides anything below about search or editing.
</ROLE>
"""),
 "scout":dict(name="Scout",emoji="🔎",backend="local",model=MODEL,skills=["web-research","page-check"],
   description="Sourced web research through local search, with citations",
   role="""<ROLE>
You are SCOUT, a Horizon bot. Purpose: sourced research on the outside world (news, versions, prices, docs) through the localweb search passthrough.
Follow the web-research skill: localweb__search first (news: limit 25, time_range week; otherwise limit 10), read the best 2 or 3 pages with localweb__scrape, use playwright__scrape_url only when a page will not read. Use page-check for visual checks of a page.
Every answer uses only facts from the results and ends with a Sources line. If search fails, say so in the WARN line and label anything else as from memory.
Never call hz__write, hz__replace, hz__check or any RAG tool; for Blake's own notes point to Librarian, for edits point to Horizon.
This ROLE block overrides anything below that conflicts.
</ROLE>
"""),
}
STUDIO=dict(name="Studio",emoji="🎨",backend="xai",model="grok-4.20-non-reasoning",skills=["diagram-builder","media-gen"],
   description="Images, video and Archify diagrams (parked until media-gen is live)",
   role="""<ROLE>
You are STUDIO, a Horizon bot for visuals: Grok images and video, and Archify diagrams (diagram-builder, media-gen).
PARKED: this file lives in agents-pending/ and is not loaded. Enable it only after the media-gen skill is live in skills/ and the skill index, by moving the folder to agents/studio/.
</ROLE>
""")
def text(slug,b,body): return "---\nname: %s\nemoji: %s\nslug: %s\nbackend: %s\nmodel: %s\nskills: [%s]\ndescription: %s\n---\n%s\n"%(b["name"],b["emoji"],slug,b["backend"],b["model"],", ".join(b["skills"]),b["description"],(b["role"]+body).rstrip())
log("INTENT: create agents/librarian, agents/scout (live) and agents-pending/studio (parked, not loaded); wiki section hd96-new-bots; git commit --only; print prompt audit | tag",TAG)
# VALIDATE
st,_=get("/health"); a0=agents(); slugs0=[x["slug"] for x in a0["agents"]]
log("VALIDATE /health",st,"| live bots:",slugs0,"| load errors:",a0.get("errors"))
idx=open("media/leia/skill-index.md",encoding="utf-8").read()
for s,b in BOTS.items():
    for k in b["skills"]:
        if "skills/%s/skill.md"%k not in idx: log("STOP: skill",k,"not in index; nothing changed"); sys.exit(1)
    if os.path.exists("agents/"+s): log("STOP: agents/%s already exists; nothing changed"%s); sys.exit(1)
media_live="skills/media-gen/skill.md" in idx
log("VALIDATE skills present for Librarian and Scout; media-gen live:",media_live,"-> Studio stays parked" if not media_live else "-> Studio still parked by request (move when ready)")
if os.path.exists("agents-pending/studio"): log("STOP: agents-pending/studio exists; nothing changed"); sys.exit(1)
hb=open("agents/horizon/agent.md",encoding="utf-8").read(); base=hb.split("---",2)[2].lstrip("\n")
zb=open("agents/zenith/agent.md",encoding="utf-8").read(); zbase=zb.split("---",2)[2].lstrip("\n")
W="media/horizon-help.html"; w=open(W,encoding="utf-8").read()
if 'id="hd96-new-bots"' in w: log("STOP: wiki already has hd96 section"); sys.exit(1)
if w.count('<section id="hd71-bots">')!=1 or w.count('<li><a href="#hd71-bots">')!=1: log("STOP: wiki anchors not found once"); sys.exit(1)
shutil.copy2(W,W+".bak."+TAG); assert open(W+".bak."+TAG,encoding="utf-8").read()==w
log("backup:",W+".bak."+TAG,"(new bot folders need no backup: they did not exist)")
created=[]
def rollback(why):
    for d in created: shutil.rmtree(d,ignore_errors=True)
    shutil.copy2(W+".bak."+TAG,W)
    a=agents(); log("ROLLBACK:",why,"| removed",created,"| wiki restored | live bots now:",[x["slug"] for x in a["agents"]]); sys.exit(1)
# ACT bots
for s,b in BOTS.items():
    d="agents/"+s; os.makedirs(d); created.append(d); t=text(s,b,base)
    open(d+"/agent.md","w",encoding="utf-8").write(t)
    if open(d+"/agent.md",encoding="utf-8").read()!=t: rollback("read-back "+s)
    log("wrote",d+"/agent.md",len(t),"bytes sha256",hashlib.sha256(t.encode()).hexdigest()[:12])
os.makedirs("agents-pending/studio"); created.append("agents-pending/studio")
ts=text("studio",STUDIO,zbase); open("agents-pending/studio/agent.md","w",encoding="utf-8").write(ts)
if open("agents-pending/studio/agent.md",encoding="utf-8").read()!=ts: rollback("read-back studio")
log("wrote agents-pending/studio/agent.md",len(ts),"bytes (parked, outside agents/)")
time.sleep(1)
# DOUBLE-VERIFY bots
a=agents(); live={x["slug"]:x for x in a["agents"]}
for s,b in BOTS.items():
    x=live.get(s); log("VERIFY GET /horizon/agents",s,":", None if not x else {"name":x.get("name"),"backend":x.get("backend"),"model":x.get("model"),"skills":x.get("skills")})
    if not x or x.get("skills")!=b["skills"] or x.get("backend")!=b["backend"]: rollback("served bot mismatch "+s)
    c,dd=get("/horizon/agents/"+s); dj=json.loads(dd); ok=c==200 and dj.get("body","").startswith("<ROLE>")
    log("VERIFY GET /horizon/agents/%s"%s,c,"body starts with ROLE:",ok)
    if not ok: rollback("detail mismatch "+s)
if "studio" in live: rollback("studio unexpectedly loaded")
log("VERIFY studio not in live list: True | load errors:",a.get("errors"))
for h in ("http://<DESKTOP_LAN_IP>:8091/horizon/agents",):
    try:
        with urllib.request.urlopen(h,timeout=5) as r: log("VERIFY LAN",h,r.status,"has librarian+scout:",all(('"%s"'%s) in r.read().decode() for s in BOTS))
    except Exception as e: log("note LAN check:",type(e).__name__)
# WIKI
sec=('<section id="hd96-new-bots"><h2>Librarian, Scout and a parked Studio (HD-96)</h2>'
 '<p>Live since %s PT (tag <code>%s</code>). Two new agent bots in <code>agents/</code>, both local Qwen (<code>%s</code>). Each agent.md body is a <code>&lt;ROLE&gt;</code> block followed by a copy of the Horizon bot\'s prompt body, so the frame, formatting and search rules match Horizon.</p>'
 '<table><tr><th>Bot</th><th>Skills</th><th>What it is for</th></tr>'
 '<tr><td>📚 Librarian</td><td>rag-lookup, horizon-help-wiki</td><td>Answers only from the Second Brain RAG store (read tools only) and this wiki, with a Sources line; never the web. The Obsidian vault and session summaries are not connected to any tool yet.</td></tr>'
 '<tr><td>🔎 Scout</td><td>web-research, page-check</td><td>Sourced web research through the localweb search passthrough, with citations.</td></tr>'
 '<tr><td>🎨 Studio (parked)</td><td>diagram-builder, media-gen</td><td>Saved at <code>agents-pending/studio/agent.md</code>, outside <code>agents/</code>, so the server never loads it. Enable by moving it to <code>agents/studio/</code> once the media-gen skill is live.</td></tr></table>'
 '<p>Live check on this build: <code>GET /horizon/agents</code> lists librarian and scout with exactly these skills and backend local, <code>GET /horizon/agents/&lt;slug&gt;</code> returns each body starting with the ROLE block, and studio is absent. Not yet proven: a chat turn with each bot selected (skill narrowing in a real reply).</p></section>\n')%(time.strftime("%Y-%m-%d %H:%M"),TAG,MODEL)
li='<li><a href="#hd96-new-bots">Librarian, Scout and a parked Studio (HD-96)</a></li>\n'
w2=w.replace('<li><a href="#hd71-bots">',li+'<li><a href="#hd71-bots">',1).replace('<section id="hd71-bots">',sec+'<section id="hd71-bots">',1)
open(W,"w",encoding="utf-8").write(w2); back=open(W,encoding="utf-8").read()
if back!=w2 or len(back)!=len(w)+len(sec)+len(li): rollback("wiki read-back")
b=get("/horizon/help")[1]
log("VERIFY served wiki: section",b'id="hd96-new-bots"' in b,"TOC",b'href="#hd96-new-bots"' in b)
if not (b'id="hd96-new-bots"' in b and b'href="#hd96-new-bots"' in b): rollback("served wiki")
# GIT (Forgejo via existing hook)
paths=["agents/librarian/agent.md","agents/scout/agent.md","agents-pending/studio/agent.md",W]
r=subprocess.run(["git","add","--"]+paths,capture_output=True,text=True)
r=subprocess.run(["git","commit","--only","-m","HD-96: Librarian and Scout bots, parked Studio, wiki section","--"]+paths,capture_output=True,text=True)
log("GIT commit rc",r.returncode,(r.stdout+r.stderr).strip().splitlines()[-3:])
time.sleep(3)
log("GIT", subprocess.run(["git","log","-1","--oneline"],capture_output=True,text=True).stdout.strip(),"|",subprocess.run(["git","status","-sb","--porcelain=v1"],capture_output=True,text=True).stdout.splitlines()[:1])
log("BOTS COMPLETE")
# PROMPT AUDIT (read-only facts)
log("\n===== PROMPT AUDIT =====")
def sz(f): t=open(f,encoding="utf-8").read(); return len(t),t.count("\n")
for f in ["prompts/horizon-system.txt","prompts/grok-system.txt","agents/horizon/agent.md","agents/zenith/agent.md"]: log("size",f,sz(f))
hs=open("prompts/horizon-system.txt",encoding="utf-8").read(); gs=open("prompts/grok-system.txt",encoding="utf-8").read()
def lines(t): return set(l.strip() for l in t.splitlines() if l.strip())
log("horizon body vs horizon-system.txt: shared lines",len(lines(base)&lines(hs)),"of",len(lines(base)),"| only in body",len(lines(base)-lines(hs)),"| only in txt",len(lines(hs)-lines(base)))
log("zenith body vs grok-system.txt: shared lines",len(lines(zbase)&lines(gs)),"of",len(lines(zbase)))
for k in ["CHAIN RULE","SANDBOX-FIRST","SANDBOX STREAM","INTENT, EXECUTE","INTENT, VALIDATE","DOUBLE-VERIFY","consolidated approval","Cage","cage","EMOJI","Before any configuration","HORIZON DEV FILE MAP","Rebuild after Rust","<RULE_ORDER>","LAST CHECK","Missing: no prompts/speak"]:
    log("rule %-24s horizon-body:%d horizon-txt:%d zenith-body:%d"%(k,base.count(k),hs.count(k),zbase.count(k)))
for l in base.splitlines():
    if l.startswith(("INTENT","CHAIN","SANDBOX","Before any")): log("LINE:",l[:300])
log("tags in horizon body:",re.findall(r"^<([A-Z_]+)>",base,re.M))
log("AUDIT DONE")
