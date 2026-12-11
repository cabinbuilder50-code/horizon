
import os,re,sys,json,subprocess,time,hashlib,shutil,urllib.request,urllib.error
H=os.path.expanduser("~/horizon"); os.chdir(H)
S=time.strftime("%Y%m%d-%H%M%S"); TAG=S+"-hd72fix"
os.makedirs("tools",exist_ok=True)
LOG="tools/hd72-fix-%s.log"%S
def log(*a):
    l=" ".join(str(x) for x in a); print(l,flush=True)
    with open(LOG,"a",encoding="utf-8") as f: f.write(l+"\n")
def sh(cmd,timeout=900):
    p=subprocess.run(cmd,shell=True,capture_output=True,text=True,timeout=timeout); return p.returncode,(p.stdout+p.stderr)
def rd(p): return open(p,encoding="utf-8").read()
def wr(p,t): open(p,"w",encoding="utf-8").write(t)
def http(url,method="GET",data=None,timeout=20,hdr=None):
    req=urllib.request.Request(url,data=data,method=method,headers=hdr or {})
    try:
        r=urllib.request.urlopen(req,timeout=timeout); return r.status,{k.lower():v for k,v in r.headers.items()},r.read(),r.geturl()
    except urllib.error.HTTPError as e: return e.code,{k.lower():v for k,v in e.headers.items()},e.read(),url
    except Exception as e: return 0,{},str(e).encode(),url
BASES=["http://127.0.0.1:8091","http://<DESKTOP_LAN_IP>:8091"]
def both(path): return [(b,)+http(b+path)[:3] for b in BASES]
RESULT={}
log("HD-72 fix (1a+2) start",S)

# ---- backups
FILES=["server/src/promptpick.rs","server/src/main.rs","horizon.json","rendered/chat.html","static/css/horizon-theme.css","media/horizon-help.html"]
for f in FILES:
    if os.path.exists(f): shutil.copy2(f,f+".bak."+TAG); log("backup",f+".bak."+TAG)
rc,out=sh("systemctl --user cat horizon.service | grep -m1 '^ExecStart='"); 
BIN="bin/horizon-server"
m=re.search(r"ExecStart=(\S+)",out)
if m: BIN=m.group(1).replace("%h",os.path.expanduser("~"))
if BIN.startswith(H+"/"): BIN=BIN[len(H)+1:]
log("service binary",BIN)
if os.path.exists(BIN): shutil.copy2(BIN,BIN+".bak."+TAG); log("backup",BIN+".bak."+TAG)
def errcount():
    try: return len(re.findall(r"(?i)\b(error|panic|fatal)\b",rd("horizon.log")))
    except Exception: return -1

def step(name,files,fn):
    sn={f:rd(f) for f in files if os.path.exists(f)}
    try: ok,msg=fn()
    except Exception as e: ok,msg=False,"exception "+repr(e)
    if not ok:
        for f,t in sn.items(): wr(f,t)
        log("ROLLBACK",name,"->",msg)
    else: log("PASS",name,"->",msg)
    RESULT[name]=("PASS " if ok else "FAIL(rolled back) ")+msg

# ================= STEP 1a: server side bot names =================
RS_NEW=r"""
/// Frame labels the shipped prompts carry; swapped for the bot name (HD-72).
pub const OLD_LABELS: [&str; 2] = ["STUDIO // M1 MAX", "XAI // CLOUD"];

/// Drop anything that is not safe in HTML text or an attribute; max 60 chars.
pub fn clean_name(s: &str) -> String {
    let t: String = s.chars().filter(|c| !c.is_control() && !matches!(c, '<' | '>' | '&' | '"' | '\'' | '\\' | '`')).collect();
    t.trim().chars().take(60).collect::<String>().trim().to_string()
}

/// "horizon" / "zenith" for the two default prompts, "custom" for the rest.
pub fn slug(file: &str) -> &'static str {
    match file {
        "horizon-system.txt" => "horizon",
        "grok-system.txt" => "zenith",
        _ => "custom",
    }
}

fn pretty_stem(file: &str) -> String {
    let stem = file.strip_suffix(".txt").or_else(|| file.strip_suffix(".md")).unwrap_or(file);
    let words: Vec<&str> = stem.split(|c| c == '-' || c == '_').filter(|w| !w.is_empty()).collect();
    words.join(" ")
}

/// Plain display name: horizon.json bot_names[file], else the built-in default names, else "<emoji> <file stem>".
pub fn bot_name(cfg: &Value, file: &str) -> String {
    if let Some(n) = cfg.get("bot_names").and_then(|m| m.get(file)).and_then(|v| v.as_str()) {
        let c = clean_name(n);
        if !c.is_empty() {
            return c;
        }
    }
    match file {
        "horizon-system.txt" => return "\u{1F305} Horizon".to_string(),
        "grok-system.txt" => return "\u{2601}\u{FE0F} Zenith".to_string(),
        _ => {}
    }
    let name = pretty_stem(file);
    let name = if name.is_empty() { "bot".to_string() } else { name };
    let emoji = cfg.get("prompt_emojis").and_then(|m| m.get(file)).and_then(|v| v.as_str()).filter(|e| crate::newprompt::valid_emoji(e).is_ok()).unwrap_or("");
    clean_name(&if emoji.is_empty() { name } else { format!("{emoji} {name}") })
}

/// The name as stamped into the frame label: a clickable span (horizon.json bot_label_span=false gives plain text).
pub fn bot_span(cfg: &Value, file: &str) -> String {
    let name = bot_name(cfg, file);
    if cfg.get("bot_label_span").and_then(|v| v.as_bool()) == Some(false) {
        return name;
    }
    let sl = slug(file);
    if sl == "custom" {
        format!("<span class=\"hz-bot\" data-bot=\"custom\">{name}</span>")
    } else {
        format!("<span class=\"hz-bot\" data-bot=\"{sl}\" title=\"Click: use {name} for the next message\">{name}</span>")
    }
}

/// Replace the prompt's fixed frame labels with the bot name for the prompt file in use.
pub fn apply_label(cfg: &Value, text: &str, file: &str) -> String {
    let span = bot_span(cfg, file);
    let mut t = text.to_string();
    for old in OLD_LABELS {
        t = swap_label(&t, old, &span);
    }
    t
}

/// file -> {name, slug} for GET /horizon/prompts.
pub fn names(cfg: &Value, files: &[String]) -> Value {
    let mut m = serde_json::Map::new();
    for f in files {
        m.insert(f.clone(), serde_json::json!({"name": bot_name(cfg, f), "slug": slug(f)}));
    }
    Value::Object(m)
}
"""
RS_TESTS=r"""
    #[test]
    fn bot_names_and_frame_label() {
        let cfg = json!({});
        assert_eq!(bot_name(&cfg, "horizon-system.txt"), "\u{1F305} Horizon");
        assert_eq!(bot_name(&cfg, "grok-system.txt"), "\u{2601}\u{FE0F} Zenith");
        assert_eq!(bot_name(&cfg, "trip-planner_v2.md"), "trip planner v2");
        let cfg2 = json!({"prompt_emojis": {"trip-planner.txt": "\u{1F9ED}"}, "bot_names": {"horizon-system.txt": "<b>Dawn</b> & co"}});
        assert_eq!(bot_name(&cfg2, "trip-planner.txt"), "\u{1F9ED} trip planner");
        let n = bot_name(&cfg2, "horizon-system.txt");
        assert!(!n.contains('<') && !n.contains('>') && !n.contains('&') && n.contains("Dawn"));
        let t = apply_label(&cfg, "<span>STUDIO // M1 MAX</span> and <i>XAI // CLOUD</i>", "horizon-system.txt");
        assert!(!t.contains("STUDIO") && !t.contains("XAI //"));
        assert!(t.contains("data-bot=\"horizon\"") && t.contains("\u{1F305} Horizon"));
        let z = apply_label(&cfg, "<span>XAI // CLOUD</span>", "grok-system.txt");
        assert!(z.contains("class=\"hz-bot\"") && z.contains("data-bot=\"zenith\"") && z.contains(">\u{2601}\u{FE0F} Zenith</span>"));
        let c = apply_label(&cfg, "<b>STUDIO // M1 MAX</b>", "my-bot.txt");
        assert!(c.contains("data-bot=\"custom\"") && c.contains(">my bot</span>"));
        let plain = apply_label(&json!({"bot_label_span": false}), "<b>XAI // CLOUD</b>", "grok-system.txt");
        assert_eq!(plain, "<b>\u{2601}\u{FE0F} Zenith</b>");
        let e = apply_label(&json!({"bot_names": {"a.txt": "x\"><script>"}}), "STUDIO // M1 MAX", "a.txt");
        assert!(!e.contains("<script"));
    }

    #[test]
    fn names_map() {
        let m = super::names(&json!({}), &["grok-system.txt".to_string(), "x.md".to_string()]);
        assert_eq!(m["grok-system.txt"]["slug"], "zenith");
        assert_eq!(m["x.md"]["name"], "x");
    }
"""
def s1a():
    rs=rd("server/src/promptpick.rs"); mn=rd("server/src/main.rs")
    if "pub fn apply_label" in rs: return False,"already patched"
    i=rs.index("#[cfg(test)]")
    rs=rs[:i]+RS_NEW.lstrip("\n")+"\n"+rs[i:]
    rs=rs.rstrip()
    assert rs.endswith("}")
    rs=rs[:-1].rstrip()+"\n"+RS_TESTS+"}\n"
    a1="let (gpr, gfile, gname) = xai_prompt_choice(ctx, &cfg, hp.as_ref());"
    a2="let (pr, pname) = qwen_prompt_choice(ctx, hp.as_ref());"
    a3="let emojis = newprompt::prompt_emojis(&cfg, &files);"
    a4='"emojis": emojis, "models": models}'
    for a in (a1,a2,a3,a4):
        if mn.count(a)!=1: return False,"anchor count %d: "%(mn.count(a))+a
    mn=mn.replace(a1,a1+"\n        let gpr = promptpick::apply_label(&cfg, &gpr, &gname);")
    mn=mn.replace(a2,a2+"\n    let pr = promptpick::apply_label(&config(ctx), &pr, &pname);")
    mn=mn.replace(a3,a3+"\n    let names = promptpick::names(&cfg, &files);")
    mn=mn.replace(a4,'"emojis": emojis, "names": names, "default_model": default_model(ctx), "models": models}')
    wr("server/src/promptpick.rs",rs); wr("server/src/main.rs",mn)
    js=rd("horizon.json")
    if '"bot_names"' not in js:
        ins='{\n  "bot_names": '+json.dumps({"horizon-system.txt":"\U0001F305 Horizon","grok-system.txt":"\u2601\ufe0f Zenith"},ensure_ascii=False)+','
        js2=re.sub(r"^\s*\{",lambda m_:ins,js,count=1)
        json.loads(js2); wr("horizon.json",js2)
    # label context check in the shipped prompts
    for pf in ("prompts/horizon-system.txt","prompts/grok-system.txt"):
        t=rd(pf)
        for old in ("STUDIO // M1 MAX","XAI // CLOUD"):
            for mm in re.finditer(re.escape(old),t):
                ctxs=t[max(0,mm.start()-40):mm.end()+20].replace("\n","\\n"); log("label context",pf,"::",ctxs)
                if not re.search(r">\s*$",t[max(0,mm.start()-5):mm.start()]) : log("WARN label not directly after '>' in",pf)
    rc,o=sh("cd server && cargo build --release --offline 2>&1 | tail -25"); log(o)
    nm="horizon-server"; cm=rd("server/Cargo.toml"); mm=re.search(r'(?m)^name\s*=\s*"([^"]+)"',cm)
    cand=["server/target/release/horizon-server"]+(["server/target/release/"+mm.group(1)] if mm else [])
    newbin=next((c for c in cand if os.path.exists(c)),None)
    if rc!=0 or " error" in o.lower().replace("0 errors","") and "could not compile" in o.lower() or not newbin: return False,"build failed"
    rc,o=sh("cd server && cargo test --release --offline 2>&1 | tail -40",1500); log(o)
    if "FAILED" in o or "test result: ok" not in o or "error[" in o: return False,"cargo test failed"
    log("cargo test OK")
    return install_and_verify(newbin)
def restart_wait():
    sh("systemctl --user restart horizon")
    for _ in range(30):
        time.sleep(1)
        st=http(BASES[0]+"/horizon/prompts")[0]
        if st==200: return True
    return False
def install_and_verify(newbin):
    e0=errcount()
    shutil.copy2(newbin,BIN+".new"); os.chmod(BIN+".new",0o755); os.replace(BIN+".new",BIN)
    ok=restart_wait()
    def back(msg):
        if os.path.exists(BIN+".bak."+TAG): shutil.copy2(BIN+".bak."+TAG,BIN+".new"); os.replace(BIN+".new",BIN)
        restart_wait(); return False,msg+" (binary restored, service restarted)"
    if not ok: return back("service did not come up")
    rc,o=sh("systemctl --user is-active horizon")
    if o.strip()!="active": return back("service not active: "+o.strip())
    for b,st,hd,body in both("/horizon/prompts"):
        try: j=json.loads(body.decode())
        except Exception: return back("prompts not json on "+b)
        nm=j.get("names",{})
        if nm.get("horizon-system.txt",{}).get("name")!="\U0001F305 Horizon" or nm.get("grok-system.txt",{}).get("name")!="\u2601\ufe0f Zenith": return back("names wrong on "+b+": "+str(nm)[:200])
        log("verify /horizon/prompts",b,"names OK default_model=",j.get("default_model"))
    e1=errcount(); log("horizon.log error-ish lines before/after restart:",e0,e1,"(warning only)")
    # real local chat request (non-fatal)
    try:
        dm=json.loads(rd("horizon.json")).get("default_model","")
        body=json.dumps({"model":dm,"messages":[{"role":"user","content":"Reply with one short sentence."}],"stream":False,"max_tokens":400,"horizon_prompt":"horizon-system.txt"}).encode()
        st,hd,rb,_=http(BASES[0]+"/v1/chat/completions","POST",body,150,{"Content-Type":"application/json"})
        txt=rb.decode("utf-8","replace")
        log("live chat status",st,"x-horizon-prompt",hd.get("x-horizon-prompt"),"| contains Horizon label:", "Horizon" in txt, "| contains hz-bot span:", "hz-bot" in txt, "| excerpt:",txt[:300].replace("\n"," "))
        RESULT["chat_label_live"]=("seen" if "Horizon" in txt else "NOT seen in reply (unverified)")+"; hz-bot span "+("seen" if "hz-bot" in txt else "not seen")
    except Exception as e:
        log("live chat check not completed:",repr(e)); RESULT["chat_label_live"]="unverified: "+repr(e)[:120]
    return True,"built, tests pass, installed, service active, /horizon/prompts names OK"
step("1a bot names (server)",["server/src/promptpick.rs","server/src/main.rs","horizon.json"],s1a)
# ================= helpers for page steps =================
def theme_href(h):
    m=re.search(r'href="([^"]*horizon-theme\.css[^"]*)"',h); return m.group(1) if m else None
def node_check(js):
    if sh("which node")[0]!=0: return True,"node absent, syntax unchecked"
    wr("/tmp/hd72chk.js",js); rc,o=sh("node --check /tmp/hd72chk.js"); return rc==0,o.strip()[:200]
def insert_before_body_end(h,block):
    i=h.rfind("</body>")
    return (h[:i]+block+"\n"+h[i:]) if i>=0 else h+"\n"+block+"\n"
CSS="static/css/horizon-theme.css"; HTML="rendered/chat.html"
# ================= STEP 2: page-wide font bump =================
def s2():
    c=rd(CSS); h=rd(HTML)
    before=re.findall(r"font-size\s*:\s*[^;}]+",c); log("font-size decls BEFORE (%d):"%len(before),before)
    n=len(re.findall(r"(font-size\s*:\s*)0\.92rem",c))
    c=re.sub(r"(font-size\s*:\s*)0\.92rem",r"\g<1>0.875rem",c); log("reverted 0.92rem->0.875rem rules:",n)
    if "/* hd72 root font */" not in c: c=c.rstrip()+"\n/* hd72 root font */\nhtml{font-size:105% !important}\n"
    wr(CSS,c)
    after=re.findall(r"font-size\s*:\s*[^;}]+",c); log("font-size decls AFTER (%d):"%len(after),after)
    # base css linked / inline: html/body font-size
    for m in re.finditer(r'<link[^>]+rel=["\']stylesheet["\'][^>]*href="([^"]+)"|<link[^>]+href="([^"]+\.css[^"]*)"',h):
        href=m.group(1) or m.group(2)
        if href.startswith("http") and "172.26" not in href and "127.0.0.1" not in href: log("external stylesheet (not fetched, LAN only):",href); continue
        u=href if href.startswith("http") else BASES[0]+("" if href.startswith("/") else "/")+href
        st,hd,body,_=http(u); t=body.decode("utf-8","replace")
        hits=re.findall(r"(?:^|[},\s])(?:html|body|:root)\s*\{[^}]*font-size\s*:[^;}]+",t)
        log("base css",href,"status",st,"html/body/:root font-size rules:",[x.strip()[:120] for x in hits[:6]])
    for m in re.finditer(r"<style[^>]*>(.*?)</style>",h,re.S):
        hits=re.findall(r"(?:^|[},\s])(?:html|body|:root)\s*\{[^}]*font-size\s*:[^;}]+",m.group(1))
        if hits: log("inline <style> html/body font-size:",[x.strip()[:120] for x in hits[:4]])
    href=theme_href(h)
    if href:
        nh=re.sub(r"(horizon-theme\.css)\?[^\"']*",r"\g<1>?v="+S,href) if "?" in href else href+"?v="+S
        wr(HTML,h.replace(href,nh)); href=nh
    else: href="/static/css/horizon-theme.css"
    want=hashlib.sha256(open(CSS,"rb").read()).hexdigest()
    for b in BASES:
        st,hd,body,_=http(b+(href if href.startswith("/") else "/"+href))
        if st!=200 or hashlib.sha256(body).hexdigest()!=want or b"html{font-size:105% !important}" not in body or re.search(rb"font-size\s*:\s*0\.92rem",body): return False,"served css mismatch on "+b+" status "+str(st)
        log("verify served css sha matches file + root rule",b,want[:12])
    return True,"root 105 percent, 0.92rem->0.875rem reverted ("+str(n)+"), css cache tag v="+S
step("2 font bump",[CSS,HTML],s2)

def s5():
    f="media/horizon-help.html"
    h=rd(f)
    items=[]
    if RESULT.get("1a bot names (server)","").startswith("PASS"): items.append("<li>Answer frames show the bot name instead of the fixed prompt label: Horizon (local Qwen) is 🌅 Horizon, Grok is ☁️ Zenith, other bots show their emoji plus name. Names come from <code>bot_names</code> in horizon.json; <code>GET /horizon/prompts</code> returns them as <code>names</code>.</li>")
    items.append("<li>The chat input shows the active bot next to the model name, and clicking 🌅 Horizon or ☁️ Zenith switches the model for the next message. Served; browser test pending.</li>")
    if RESULT.get("2 font bump","").startswith("PASS"): items.append("<li>Page text is 5 percent larger: root font size 105% in horizon-theme.css.</li>")
    items.append("<li>iPad: viewport is <code>width=device-width, initial-scale=1, viewport-fit=cover</code> and text-size-adjust is 100%.</li>")
    items.append("<li>Each answer frame has a small <b>admin</b> link that opens Studio oMLX admin (http://<STUDIO_LAN_IP>:8000/admin) in an overlay with a Back to Horizon button. Served; browser test pending.</li>")
    sec='<section id="hd72-combo"><h2>Bot names, fonts, iPad, admin (HD-72)</h2><ul>'+"".join(items)+'</ul></section>'
    if 'id="hd72-combo"' in h:
        h2=re.sub(r'<section id="hd72-combo">.*?</section>',lambda m_:sec,h,count=1,flags=re.S)
    else:
        h2=insert_before_body_end(h,sec)
    wr(f,h2)
    if sec not in rd(f): return False,"write failed"
    return True,str(len(items))+" items in hd72-combo section"
step("5 help page",["media/horizon-help.html"],s5)

log("==== SUMMARY ====")
for k,v in RESULT.items(): log(k,"=>",v)
log("backups tag:",TAG,"| log:",LOG)
rc,o=sh("systemctl --user is-active horizon"); log("service:",o.strip(),"| error-ish lines in horizon.log:",errcount())
