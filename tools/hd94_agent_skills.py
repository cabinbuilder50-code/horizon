#!/usr/bin/env python3
# HD-94: list the seven Leia skills (plus horizon-console) in agents/horizon and agents/zenith agent.md.
# INTENT -> VALIDATE (live files + index) -> backup -> ACT -> DOUBLE-VERIFY (file + GET /horizon/agents) ; auto-restore on any mismatch.
import os,re,sys,time,shutil,json,urllib.request
os.chdir(os.path.expanduser("~/horizon")); TAG=time.strftime("%Y%m%d-%H%M%S")+"-hd94-agentskills"
def log(*a): print(*a,flush=True)
NEW=['horizon-console','rag-lookup','web-research','safe-file-edit','diagram-builder','page-check','horizon-help-wiki','leia-router-map']
FILES={"horizon":"agents/horizon/agent.md","zenith":"agents/zenith/agent.md"}
log("INTENT: set skills in",", ".join(FILES.values()),"to",NEW,"| tag",TAG)
idx=open("media/leia/skill-index.md",encoding="utf-8").read()
miss=[n for n in NEW if "skills/%s/skill.md"%n not in idx or not os.path.isfile("skills/%s/skill.md"%n)]
if miss: log("STOP: not in index or no file:",miss,"| nothing changed"); sys.exit(1)
def get(p):
    with urllib.request.urlopen("http://127.0.0.1:8091"+p,timeout=20) as r: return json.loads(r.read())
def served(slug):
    d=get("/horizon/agents")
    items=d if isinstance(d,list) else d.get("agents",d.get("bots",[]))
    for a in items:
        if isinstance(a,dict) and a.get("slug")==slug: return a.get("skills")
    return None
before={}; texts={}
for slug,f in FILES.items():
    t=open(f,encoding="utf-8").read(); texts[slug]=t
    fm=t.split("---",2)
    if not t.startswith("---") or len(fm)<3: log("STOP: no frontmatter in",f); sys.exit(1)
    lines=[l for l in fm[1].splitlines() if l.startswith("skills:")]
    if len(lines)!=1: log("STOP: skills line not found exactly once in",f); sys.exit(1)
    before[slug]=lines[0]
    log("VALIDATE",f,"| file:",lines[0],"| served:",served(slug))
for slug,f in FILES.items(): shutil.copy2(f,f+".bak."+TAG)
if any(open(f+".bak."+TAG,encoding="utf-8").read()!=texts[s] for s,f in FILES.items()): log("STOP: backup mismatch"); sys.exit(1)
log("backups:",", ".join(f+".bak."+TAG for f in FILES.values()))
def restore(why):
    for s,f in FILES.items(): shutil.copy2(f+".bak."+TAG,f)
    log("ROLLBACK:",why,"| restored both; served now:",{s:served(s) for s in FILES}); sys.exit(1)
newline="skills: ["+", ".join(NEW)+"]"
for slug,f in FILES.items():
    t=texts[slug]; head,rest=t[3:].split("---",1)
    head2=head.replace(before[slug],newline,1)
    t2="---"+head2+"---"+rest
    open(f,"w",encoding="utf-8").write(t2)
    if open(f,encoding="utf-8").read()!=t2 or t2.replace(newline,before[slug],1)!=t: restore("read-back mismatch in "+f)
    log("edit:",f,"|",before[slug],"->",newline)
time.sleep(1)
ok=True
for slug in FILES:
    s=served(slug)
    log("VERIFY served GET /horizon/agents",slug,"skills:",s)
    if s!=NEW: ok=False
    try:
        d=get("/horizon/agents/"+slug); log("VERIFY GET /horizon/agents/%s skills:"%slug,d.get("skills") if isinstance(d,dict) else "?")
    except Exception as e: log("note: detail fetch failed:",repr(e)[:100])
if not ok: restore("served skills differ from intended")
try:
    urllib.request.urlopen("http://<DESKTOP_LAN_IP>:8091/horizon/agents",timeout=5); log("note: LAN address answered")
except Exception as e: log("note: <DESKTOP_LAN_IP>:8091 does not answer (server binds 127.0.0.1 only):",type(e).__name__)
log("STEP 1 COMPLETE: both bots list",len(NEW),"skills")
#WIKI
# ---------- STEP 2: expand the skills section of the wiki with "What a skill.md file is" (only after step 1 passed) ----------
def post(p,body):
    r=urllib.request.Request("http://127.0.0.1:8091"+p,data=json.dumps(body).encode(),headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(r,timeout=20) as x: return x.status,x.read()
def strs(o):
    if isinstance(o,str): yield o
    elif isinstance(o,dict):
        for v in o.values(): yield from strs(v)
    elif isinstance(o,list):
        for v in o: yield from strs(v)
SEVEN=NEW[1:]; bad=[]
log("INTENT 2: add subsection hd94-skill-files inside section hd82-leia-skills + TOC entry; facts: each skill loads via Leia live")
for n in SEVEN:
    st,b=post("/horizon/leia",{"skill":n}); disk=open("skills/%s/skill.md"%n,encoding="utf-8").read()
    try: ok=any(disk.strip()[:200] in x for x in strs(json.loads(b)))
    except Exception: ok=disk.strip()[:200] in b.decode("utf-8","replace")
    log("VALIDATE Leia",n,st,"matches disk" if ok else "MISMATCH")
    if not ok: bad.append(n)
if bad: log("STOP step 2: Leia mismatch",bad,"| wiki untouched; step 1 stays live"); sys.exit(1)
W="media/horizon-help.html"; w=open(W,encoding="utf-8").read()
if 'id="hd94-skill-files"' in w: log("wiki subsection already present; left as is"); sys.exit(0)
i=w.find('<section id="hd82-leia-skills"')
if w.count('<section id="hd82-leia-skills"')!=1: log("STOP step 2: hd82-leia-skills section not found exactly once"); sys.exit(1)
j=w.find('</section>',i)
toc_old='<li><a href="#hd82-leia-skills">'
if w.count(toc_old)!=1: log("STOP step 2: TOC entry for hd82-leia-skills not found exactly once"); sys.exit(1)
k=w.find('</li>',w.find(toc_old))+5
shutil.copy2(W,W+".bak."+TAG)
if open(W+".bak."+TAG,encoding="utf-8").read()!=w: log("STOP: wiki backup mismatch"); sys.exit(1)
ROWS=[("📚 rag-lookup","Answers from your Second Brain notes and quotes the passages it used. Uses only the three RAG read tools (stats, list collections, query), never the write tools."),
("🔎 web-research","Finds current outside information. Searches first, reads the best 2 or 3 pages, uses the browser tool only if a page won't read, and ends with a sources line."),
("🛠️ safe-file-edit","Careful edits inside <code>~/horizon</code> with the hz tools: status, read, edit (which makes a backup), read back, then checks, and says whether a rebuild or reload is needed."),
("🗺️ diagram-builder","Turns a description into an Archify diagram: writes the spec, checks it, draws it, and retries at most twice."),
("📸 page-check","Read-only visual check of a web page or Horizon screen: screenshot, compare expected with seen (Miasma colours included), pass or fail report. Fixes go to safe-file-edit."),
("📖 horizon-help-wiki","Answers how-Horizon-works questions by reading this wiki, names the section used, and marks anything not in the wiki as unconfirmed."),
("🧭 leia-router-map","Placeholder, not active yet. It only lists the other skills.")]
sub=('<h3 id="hd94-skill-files">What a skill.md file is</h3>'
 '<p>A <code>skills/&lt;name&gt;/skill.md</code> file is a plain markdown definition that tells Qwen when and how to use one capability. Line 1 is the menu entry (<code>emoji name — description</code>) shown in the one-line SKILLS catalog built from <code>media/leia/skill-index.md</code>; the rest is the step-by-step instructions. When a request fits, Qwen calls Leia (<code>horizon__leia {"skill": "&lt;name&gt;"}</code>), Leia returns the file byte for byte, and Qwen follows it.</p>'
 '<p><b>skill.md vs agent.md:</b> a skill is a capability, an agent is a bot. <code>agents/&lt;slug&gt;/agent.md</code> holds the bot\'s name, emoji, backend, model, a <code>skills: [...]</code> list and its system prompt. That list decides which skills appear in the catalog while the bot is selected. As of %s PT, Horizon and Zenith both list horizon-console plus the seven skills below (backups <code>agents/*/agent.md.bak.%s</code>), checked live through <code>GET /horizon/agents</code>.</p>'
 '<table><tr><th>Skill</th><th>What it does</th></tr>%s</table>'
 '<p><b>Testing a skill:</b> <code>curl -s -X POST http://127.0.0.1:8091/horizon/leia -H \'Content-Type: application/json\' -d \'{"skill":"rag-lookup"}\'</code> must return the file as on disk. Then select the Horizon bot and ask something the skill covers, for example "What do my Second Brain notes say about Cage?" for rag-lookup. Test on live port 8091; sandbox skill loading is a known sandbox-only bug.</p>\n'
 )%(time.strftime("%Y-%m-%d %H:%M"),TAG,"".join("<tr><td>%s</td><td>%s</td></tr>"%r for r in ROWS))
tocli='\n<li><a href="#hd94-skill-files">What a skill.md file is</a></li>'
w2=w[:k]+tocli+w[k:j]+sub+w[j:] if k<j else None
if w2 is None: log("STOP: TOC after section?"); sys.exit(1)
open(W,"w",encoding="utf-8").write(w2)
back=open(W,encoding="utf-8").read()
def wrb(why): shutil.copy2(W+".bak."+TAG,W); log("WIKI ROLLBACK:",why,"| wiki restored (agent lists stay live)"); sys.exit(1)
if back!=w2 or back.count('id="hd94-skill-files"')!=1 or back.count('href="#hd94-skill-files"')!=1 or len(back)!=len(w)+len(sub)+len(tocli): wrb("read-back mismatch")
if back.find('id="hd94-skill-files"')>back.find('</section>',back.find('<section id="hd82-leia-skills"')): wrb("subsection landed outside hd82 section")
with urllib.request.urlopen("http://127.0.0.1:8091/horizon/help",timeout=20) as r: st,b=r.status,r.read()
okserve=b'id="hd94-skill-files"' in b and b'href="#hd94-skill-files"' in b
log("VERIFY served /horizon/help",st,"subsection:",b'id="hd94-skill-files"' in b,"TOC entry:",b'href="#hd94-skill-files"' in b)
if not okserve: wrb("served wiki lacks the subsection or TOC entry")
log("WIKI added: h3 + 2 paragraphs + 7-row table + testing paragraph (%d bytes) and 1 TOC entry | backup %s"%(len(sub),W+".bak."+TAG))
log("COMPLETE: agent skill lists + wiki subsection, both verified live")
