#!/usr/bin/env python3
# HD-93 wiki: retire stale /newprompt text, add missing TOC entries and a live-generated storage section.
# Original: retire the stale "New prompt workflow" entries in media/horizon-help.html (agent.md is the bot source since 2026-12-09).
# INTENT -> VALIDATE (anchors live) -> backup -> ACT -> DOUBLE-VERIFY (file + served page); auto-restore on mismatch. Writes only the wiki and its .bak.
import os,re,shutil,sys,time,hashlib,urllib.request
os.chdir(os.path.expanduser("~/horizon"))
W="media/horizon-help.html"; TAG=time.strftime("%Y%m%d-%H%M%S")+"-wiki-newprompt"
def log(*a): print(*a, flush=True)
def sha(s): return hashlib.sha256(s.encode()).hexdigest()[:16]
w=open(W,encoding="utf-8").read()
log("INTENT: retire stale /newprompt prompt-file workflow text in",W,"| sha",sha(w),"| tag",TAG)
has81='id="hd81-newbot-agents"' in w; has79='id="hd79-agents"' in w
log("VALIDATE anchors: hd79-agents",has79,"| hd81-newbot-agents",has81)
link81='<a href="#hd81-newbot-agents">the /newbot questionnaire (HD-81)</a>' if has81 else '<code>/newbot</code>'
link79='<a href="#hd79-agents">bots as agent.md files</a>' if has79 else 'bots as agent.md files'
edits=[]
# 1 TOC
edits.append(("TOC entry",'<li><a href="#newprompt">New prompt workflow</a></li>','<li><a href="#newprompt">New prompt workflow (retired)</a></li>',True))
# 2 quick-reference row
m=re.search(r'<tr><td><code>/newprompt</code></td>.*?</tr>',w,re.S)
if m: edits.append(("quick-ref row",m.group(0),'<tr><td><code>/newbot</code></td><td>Creates a new bot as <code>agents/&lt;slug&gt;/agent.md</code>. The old <code>/newprompt</code> prompt-file wizard is retired.</td><td>Any model</td><td><code>/newbot</code></td></tr>',True))
else: edits.append(("quick-ref row",None,None,True))
# 3 section body (keep the id and the Leia prompt-index paragraph)
m=re.search(r'<section id="newprompt">\s*<h2>New prompt workflow</h2>.*?(?=<p class="top"><a href="#top">)',w,re.S)
new3=('<section id="newprompt">\n<h2>New prompt workflow (retired)</h2>\n'
 '<p>Since 2026-12-09 a bot\'s behaviour lives in <code>agents/&lt;slug&gt;/agent.md</code>, not in a prompt file; see '+link79+'. '
 'To make a bot, use '+link81+'. The old seven-question <code>/newprompt</code> wizard, which wrote <code>prompts/&lt;name&gt;.txt</code> plus picker details in <code>horizon.json</code>, '
 'is no longer how bots are made and has no menu entry; its code (<code>server/src/newprompt.rs</code>) is still on disk. '
 '<code>prompts/horizon-system.txt</code> and <code>prompts/grok-system.txt</code> stay on disk as the default system prompts.</p>\n')
edits.append(("newprompt section",m.group(0) if m else None,new3,True))
# 4 stale limit line in the agents section (optional)
old4='The /newbot wizard still makes prompt-file bots.'
edits.append(("agents limit line",old4 if old4 in w else None,'Since HD-81 the /newbot wizard makes agent.md bots.',False))
bad=[n for n,o,_,req in edits if req and (o is None or w.count(o)!=1)]
if bad: log("STOP: anchors not found exactly once:",bad,"| nothing changed"); sys.exit(1)
shutil.copy2(W,W+".bak."+TAG); 
if open(W+".bak."+TAG,encoding="utf-8").read()!=w: log("STOP: backup mismatch; nothing changed"); sys.exit(1)
log("backup:",W+".bak."+TAG)
w2=w
for n,o,nw,req in edits:
    if o is None: log("skip (not present):",n); continue
    w2=w2.replace(o,nw,1); log("edit:",n,"|",len(o),"->",len(nw),"chars")

# ---------------- storage section, generated from the live tree ----------------
import json,subprocess,html
E=html.escape
H=os.getcwd()
def run(*c):
    try: return subprocess.run(c,capture_output=True,text=True,timeout=20).stdout.strip()
    except Exception: return ""
MEAN={"context_meter":"context meter thresholds on the model pill (yellow, red, context size in tokens); it only colours the pill and trims nothing",
 "mcp_passthrough":"MCP passthrough on or off (/v1/mcp/execute answers 403 when off)",
 "mcp_allowed_tools":"MCP tool allowlist; Leia (horizon__leia) must be on it",
 "default_model":"local chat model id (the Qwen default)",
 "cage_enabled":"Cage speaking replies on the desktop speakers, on or off",
 "mcp_local_servers":"local stdio MCP servers Horizon starts itself (for example Playwright)",
 "backends":"remote backends; backends.xai is Grok",
 "prompt_descriptions":"one-line description per prompt file, for the prompt picker",
 "prompt_body_caps":"per-model cap on prompt body size",
 "prompt_models":"which model each prompt file is meant for"}
try: cfg=json.load(open("horizon.json"))
except Exception as e: cfg=None; log("note: horizon.json unreadable:",repr(e)[:80])
rows=""
if isinstance(cfg,dict):
    for k,v in cfg.items():
        t=type(v).__name__.replace("dict","object").replace("list","list").replace("str","text").replace("bool","on/off")
        sub=""
        if isinstance(v,dict) and k=="backends":
            sub=" Sub-keys: "+", ".join("<code>%s</code>"%E(x) for x in v)
        rows+="<li><code>%s</code> (%s): %s.%s</li>"%(E(k),t,E(MEAN.get(k,"meaning not documented yet")),sub)
DIRDESC={"server":"Rust source (Cargo project); main code in src/main.rs plus modules such as agents.rs, skills.rs, chat handling",
 "bin":"the built server binary horizon-server that the service runs",
 "static":"page assets: CSS (Miasma theme), JS such as horizon/hz-chat-ux.js",
 "rendered":"the chat page HTML (chat.html)",
 "prompts":"prompt files; horizon-system.txt and grok-system.txt are the defaults, read on every request",
 "media":"served documents: this wiki, the Archify diagram page, Leia's indexes under media/leia/",
 "agents":"one folder per bot with its agent.md",
 "skills":"one folder per skill with its skill.md",
 "tools":"promote and check scripts copied from the sandbox, plus their run logs",
 "backups":"backups made by Horizon itself (for example deleted bots under backups/skills/)",
 "forgejo":"local Forgejo customisation files",
 "logs":"log files"}
ignore={".git","target","node_modules"}
drows=""
for d in sorted(os.listdir(H)):
    p=os.path.join(H,d)
    if not os.path.isdir(p) or d in ignore or d.startswith("."): continue
    n=0
    for root,dirs,files in os.walk(p):
        dirs[:]=[x for x in dirs if x not in ignore]; n+=len(files)
    drows+="<li><code>%s/</code> (%d files): %s</li>"%(E(d),n,E(DIRDESC.get(d,"not described yet")))
topfiles=[f for f in sorted(os.listdir(H)) if os.path.isfile(os.path.join(H,f)) and not f.startswith(".") and ".bak." not in f]
tools=os.listdir("tools") if os.path.isdir("tools") else []
npy=len([f for f in tools if f.endswith(".py") or f.endswith(".sh")]); nlog=len([f for f in tools if f.endswith(".log")])
nbak=0
for root,dirs,files in os.walk(H):
    dirs[:]=[x for x in dirs if x not in ignore]; nbak+=len([f for f in files if ".bak." in f])
svc=os.path.expanduser("~/.config/systemd/user/horizon.service"); hassvc=os.path.isfile(svc)
isgit=os.path.isdir(".git")
remotes=run("git","remote") if isgit else ""
tracked_a=len([x for x in run("git","ls-files","agents").splitlines() if x]) if isgit else 0
tracked_s=len([x for x in run("git","ls-files","skills").splitlines() if x]) if isgit else 0
dirty=len([x for x in run("git","status","--porcelain","agents","skills").splitlines() if x]) if isgit else 0
head=run("git","log","-1","--format=%h %ci") if isgit else ""
agents_dirs=sorted(d for d in os.listdir("agents")) if os.path.isdir("agents") else []
skills_dirs=sorted(d for d in os.listdir("skills")) if os.path.isdir("skills") else []
stor=('<section id="hd-storage"><h2>Storage and file layout</h2>'
 '<p>Generated from the live tree on %s PT; counts are what was on disk at that moment.</p>'
 '<h3>horizon.json</h3><p>Top-level keys (names and meanings only; values and key files are never shown):</p><ul>%s</ul>'
 '<h3>Approval cards and promote chains</h3><p>Approval cards are not stored in Horizon: they are Grok Bot cards on Blake\'s screen, one to copy a script onto the Desktop and one to run it. What lands on disk is the script in <code>tools/</code>, its log <code>tools/&lt;job&gt;-&lt;tag&gt;.log</code> (when the script writes one), and a <code>.bak.&lt;tag&gt;</code> copy next to every file it edits, where the tag is <code>YYYYMMDD-HHMMSS-&lt;job&gt;</code>. Each script runs intent, validate, backup, act, double-verify, and restores from its backups on a mismatch. On disk now: %d scripts and %d logs in <code>tools/</code>, and %d <code>.bak.</code> files across the tree.</p>'
 '<h3>Folders in ~/horizon</h3><ul>%s</ul><p>Top-level files: %s.</p>'
 '<p>The server runs as the user service <code>horizon.service</code> (%s) on 127.0.0.1:8091; its log is <code>horizon.log</code>.</p>'
 '<h3>Sandbox and live</h3><p>Changes are built and tested first in a sandbox copy on the Grok Bot computer (<code>/workspace/horizon-dev</code>, port 8092), which cannot reach this Desktop. Proven changes come over as one promote script per job into <code>tools/</code> and run here against the live files. The sandbox is never served to the LAN.</p>'
 '<h3>Git and Forgejo</h3><p>%s</p>'
 '<p>Bots on disk: %s. Skills on disk: %s.</p>'
 '</section>\n')%(time.strftime("%Y-%m-%d %H:%M"),rows or "<li>horizon.json could not be read</li>",npy,nlog,nbak,drows,
   ", ".join("<code>%s</code>"%E(f) for f in topfiles),
   "unit file present" if hassvc else "unit file not found at ~/.config/systemd/user",
   ("~/horizon is a git repo; remotes: %s. Last commit %s. Tracked in git: %d files under <code>agents/</code> and %d under <code>skills/</code>; %d uncommitted changes in those two folders. Forgejo holds the same paths as this tree: <code>agents/&lt;slug&gt;/agent.md</code> and <code>skills/&lt;name&gt;/skill.md</code>."%(E(remotes.replace("\n",", ") or "none"),E(head),tracked_a,tracked_s,dirty)) if isgit else "~/horizon is not a git repo on this machine.",
   ", ".join("<code>%s</code>"%E(x) for x in agents_dirs) or "none", ", ".join("<code>%s</code>"%E(x) for x in skills_dirs) or "none")
if 'id="hd-storage"' in w2: log("storage section already present; left as is")
else:
    if "</main>" not in w2: log("STOP: no </main> anchor; nothing changed"); sys.exit(1)
    w2=w2.replace("</main>",stor+"</main>",1); log("edit: storage section added,",len(stor),"chars")
    log("STORAGE TEXT:",re.sub(r"\s+"," ",re.sub(r"<[^>]+>"," ",stor))[:3500])
# ---------------- TOC entries for sections missing from the contents ----------------
toc_anchor_m=re.search(r'<li><a href="#tbd">[^<]*</a></li>',w2)
if not toc_anchor_m: log("STOP: TOC anchor #tbd not found; nothing changed"); sys.exit(1)
add=""
for sid in ["hd70-skills","hd71-bots","hd72-combo","hd79-agents","hd81-newbot-agents","hd82-leia-skills","hd-storage"]:
    m2=re.search(r'<section id="%s">\s*<h2[^>]*>(.*?)</h2>'%re.escape(sid),w2,re.S)
    if m2 and ('<li><a href="#%s">'%sid) not in w2:
        title=re.sub(r"<[^>]+>","",m2.group(1)).strip()
        add+='\n<li><a href="#%s">%s</a></li>'%(sid,title); log("toc: +",sid,"|",title)
w2=w2.replace(toc_anchor_m.group(0),toc_anchor_m.group(0)+add,1)
TOC_IDS=re.findall(r'href="#(hd[^"]+)"',add)
open(W,"w",encoding="utf-8").write(w2)
back=open(W,encoding="utf-8").read()
checks={"file equals intended":back==w2,
 "retired heading once":back.count("New prompt workflow (retired)</h2>")==1,
 "old wizard row gone":"Seven-question wizard that writes" not in back,
 "old how-to gone":"Send <code>/newprompt</code>, then answer each question" not in back,
 "section id kept":back.count('<section id="newprompt">')==1,
 "leia prompt-index kept":('id="leia-prompt-index"' in w)==('id="leia-prompt-index"' in back),
 "other sections intact":back.count("<section")==w.count("<section")+(0 if 'id="hd-storage"' in w else 1),
 "storage section once":back.count('id="hd-storage"')==1,
 "toc links resolve":all(back.count('href="#%s"'%i)>=1 and back.count('<section id="%s"'%i)==1 for i in TOC_IDS),
 "no secrets":("api_key" not in back.split('id="hd-storage"')[1][:20000].lower().replace("api_key_file","")) if 'id="hd-storage"' in back else True}
log("VERIFY file:",checks)
if not all(checks.values()):
    shutil.copy2(W+".bak."+TAG,W); log("STOP: verify failed; restored from backup, sha",sha(open(W,encoding="utf-8").read())); sys.exit(1)
try:
    b=urllib.request.urlopen("http://127.0.0.1:8091/horizon/help",timeout=20).read().decode("utf-8","replace")
    s1="New prompt workflow (retired)" in b and "hd-storage" in b and all(("#"+i) in b for i in TOC_IDS); s2="Seven-question wizard that writes" not in b
    log("VERIFY served /horizon/help: retired text present",s1,"| old row gone",s2)
    if not (s1 and s2): shutil.copy2(W+".bak."+TAG,W); log("STOP: served page mismatch; restored"); sys.exit(1)
except Exception as e: log("note: could not fetch /horizon/help:",repr(e)[:120])
left=[l.strip()[:140] for l in back.splitlines() if "/newprompt" in l]
log("remaining /newprompt mentions (historical, left as is):",len(left))
for l in left: log("  -",l)
log("COMPLETE | new sha",sha(back))
