
import os,re,sys,json,subprocess,time,hashlib,shutil,urllib.request,urllib.error
H=os.path.expanduser("~/horizon"); os.chdir(H)
S=time.strftime("%Y%m%d-%H%M%S"); TAG=S+"-hd72combo"
os.makedirs("tools",exist_ok=True)
LOG="tools/hd72-botname-%s.log"%S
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
log("HD-72 combo patch start",S)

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
        let m = names(&json!({}), &["grok-system.txt".to_string(), "x.md".to_string()]);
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
        if mn.count(a)<1: return False,"anchor missing: "+a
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

# ================= STEP 1b: page bot name (input span + click-to-switch) =================
JS_BOT=r"""<script id="hz-botname">
(function(){
  var NAMES={},MODELS={},DEFS={local:"horizon-system.txt",xai:"grok-system.txt"},DM="",LAST={},READY=false,NAMEMAP={},pending=[],timer=null;
  function nz(s){return (s||"").replace(/\uFE0F/g,"").replace(/\s+/g," ").trim();}
  function isXai(m){return /^xai\//i.test(m||"")||/grok/i.test(m||"");}
  function modelEl(){return document.querySelector('[x-text*="currentModel"]');}
  function data(){try{var e=modelEl();return (window.Alpine&&e)?window.Alpine.$data(e):null;}catch(x){return null;}}
  function curModel(){var d=data();if(d&&typeof d.currentModel==="string")return d.currentModel;var e=modelEl();return e?(e.textContent||""):"";}
  function backend(){return isXai(curModel())?"xai":"local";}
  function okFor(f,b){if(!NAMES[f])return false;var mm=MODELS[f];if(mm)return (mm==="grok")===(b==="xai");return f===DEFS[b];}
  function selectedFile(){
    var b=backend(),d=data(),i,k,ks;
    if(d){try{ks=Object.keys(d);for(i=0;i<ks.length;i++){var v=d[ks[i]];if(typeof v==="string"&&/prompt/i.test(ks[i])&&okFor(v,b))return v;}}catch(e){}}
    try{for(i=0;i<localStorage.length;i++){k=localStorage.key(i);if(!/prompt/i.test(k))continue;var raw=localStorage.getItem(k),c=[raw],j=null;try{j=JSON.parse(raw);}catch(e){}
      if(typeof j==="string")c.push(j);else if(j&&typeof j==="object"){c.push(j[b]);c.push(j.selected);c.push(j.file);}
      for(var n=0;n<c.length;n++){if(typeof c[n]==="string"&&okFor(c[n],b))return c[n];}}}catch(e){}
    if(LAST[b]&&okFor(LAST[b],b))return LAST[b];
    return DEFS[b];
  }
  function update(){
    if(!READY)return;var m=modelEl();if(!m||!m.parentNode)return;
    var sp=document.getElementById("hz-botname-in");
    if(!sp){sp=document.createElement("span");sp.id="hz-botname-in";sp.className="hz-bot hz-bot-in";m.parentNode.insertBefore(sp,m.nextSibling);}
    var f=selectedFile(),info=NAMES[f]||{name:f,slug:"custom"};
    if(sp.textContent!==info.name)sp.textContent=info.name;
    sp.setAttribute("data-bot",info.slug);
    sp.title=info.slug==="custom"?"Active bot":"Click to use "+info.name+" for the next message";
  }
  function modelIds(){
    var ids=[],i,j,s=document.querySelectorAll("select");
    for(i=0;i<s.length;i++)for(j=0;j<s[i].options.length;j++)ids.push(s[i].options[j].value);
    var d=data();if(d&&d.availableModels&&d.availableModels.length){for(i=0;i<d.availableModels.length;i++){var a=d.availableModels[i];ids.push(typeof a==="string"?a:(a&&a.id));}}
    return ids.filter(function(x){return typeof x==="string"&&x;});
  }
  function setModel(slug){
    var ids=modelIds(),want=(slug==="zenith"),id=null,i;
    if(want){for(i=0;i<ids.length;i++){if(/^xai\//i.test(ids[i])){id=ids[i];break;}}if(!id){for(i=0;i<ids.length;i++){if(/grok/i.test(ids[i])){id=ids[i];break;}}}}
    else{if(ids.indexOf(DM)>=0||!ids.length)id=DM;else{for(i=0;i<ids.length;i++){if(!isXai(ids[i])){id=ids[i];break;}}}}
    if(!id)return;
    var done=false,sels=document.querySelectorAll("select");
    for(i=0;i<sels.length&&!done;i++){for(var j=0;j<sels[i].options.length;j++){if(sels[i].options[j].value===id){sels[i].value=id;sels[i].dispatchEvent(new Event("input",{bubbles:true}));sels[i].dispatchEvent(new Event("change",{bubbles:true}));done=true;break;}}}
    if(!done){var d=data();if(d){var fn=["setModel","selectModel","pickModel","chooseModel"];for(i=0;i<fn.length;i++){if(typeof d[fn[i]]==="function"){d[fn[i]](id);done=true;break;}}if(!done){d.currentModel=id;done=true;}}}
    setTimeout(update,50);setTimeout(update,500);
  }
  function decorate(root){
    if(!root||root.nodeType!==1||!root.querySelectorAll)return;
    var all=root.querySelectorAll("span,b,strong,div,i,em,small,a,p"),i;
    for(i=0;i<all.length;i++){var el=all[i];if(el.children.length||el.classList.contains("hz-bot"))continue;
      var sl=NAMEMAP[nz(el.textContent)];if(sl){el.classList.add("hz-bot");el.setAttribute("data-bot",sl);el.title="Click to use this bot for the next message";}}
  }
  function flush(){timer=null;var p=pending.splice(0,200),i;for(i=0;i<p.length;i++)decorate(p[i]);document.dispatchEvent(new CustomEvent("hz-labels"));}
  function observe(){
    new MutationObserver(function(ms){for(var i=0;i<ms.length;i++){var a=ms[i].addedNodes;for(var j=0;j<a.length;j++){if(a[j].nodeType===1)pending.push(a[j]);}}
      if(pending.length&&!timer)timer=setTimeout(flush,300);}).observe(document.body,{childList:true,subtree:true});
    decorate(document.body);document.dispatchEvent(new CustomEvent("hz-labels"));
  }
  document.addEventListener("click",function(ev){
    var t=ev.target,el=t&&t.closest?t.closest(".hz-bot"):null,sl=el?el.getAttribute("data-bot"):null;
    if(!el&&t&&t.nodeType===1&&!t.children.length){sl=NAMEMAP[nz(t.textContent)]||null;}
    if(sl==="horizon"||sl==="zenith"){ev.preventDefault();ev.stopPropagation();setModel(sl);}
  },true);
  var of=window.fetch;
  if(of){window.fetch=function(){var a=arguments,p=of.apply(this,a);try{var u=(typeof a[0]==="string")?a[0]:((a[0]&&a[0].url)||"");
    if(u.indexOf("/v1/chat/completions")>=0){p.then(function(r){try{var h=r.headers.get("X-Horizon-Prompt");if(h){LAST[isXai(curModel())?"xai":"local"]=h;update();}}catch(e){}});}}catch(e){}return p;};}
  function init(){
    of=window.fetch&&of;
    fetch("/horizon/prompts").then(function(r){return r.json();}).then(function(j){
      var n=j.names||{};NAMES=n;MODELS=j.models||{};DM=j.default_model||"";if(j.defaults){DEFS=j.defaults;}
      NAMEMAP={};for(var f in n){if(n[f].slug!=="custom")NAMEMAP[nz(n[f].name)]=n[f].slug;}
      NAMEMAP[nz("\u{1F305} Horizon")]="horizon";NAMEMAP[nz("\u2601\uFE0F Zenith")]="zenith";
      READY=true;update();setInterval(update,1000);observe();
    }).catch(function(){});
  }
  if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",init);else init();
})();
<\/script>"""
CSS_BOT="""
/* hd72 bot names */
.hz-bot[data-bot="horizon"],.hz-bot[data-bot="zenith"]{cursor:pointer}
.hz-bot[data-bot="horizon"]:hover,.hz-bot[data-bot="zenith"]:hover{text-decoration:underline}
.hz-bot-in{margin-left:.5em;padding:0 .5em;border:1px solid #78824b;border-radius:999px;color:#78824b;font-size:.85em;white-space:nowrap}
"""
def s1b():
    h=rd(HTML)
    if 'id="hz-botname"' in h: return False,"already present"
    js=JS_BOT.replace("\\u{1F305}","\\uD83C\\uDF05")
    okj,msg=node_check(js.replace("<script id=\"hz-botname\">","").replace("<\/script>",""))
    if not okj: return False,"JS syntax: "+msg
    wr(HTML,insert_before_body_end(h,js))
    c=rd(CSS); 
    if "/* hd72 bot names */" not in c: wr(CSS,c.rstrip()+"\n"+CSS_BOT)
    for b,st,hd,body in both("/"):
        t=body.decode("utf-8","replace")
        if 'id="hz-botname"' not in t or 'addEventListener("click"' not in t or "hz-bot-in" not in t: return False,"served page lacks handler on "+b+" status "+str(st)
        log("verify served page has hz-botname handler",b,st)
    css=http(BASES[0]+(theme_href(rd(HTML)) or "/static/css/horizon-theme.css"))
    if b"hd72 bot names" not in css[2]: return False,"served css lacks bot-name css"
    return True,"input span + click handler injected ("+msg+")"
step("1b bot name in input window + click-to-switch",[HTML,CSS],s1b)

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
        if st!=200 or hashlib.sha256(body).hexdigest()!=want or b"html{font-size:105% !important}" not in body or b"0.92rem" in body: return False,"served css mismatch on "+b+" status "+str(st)
        log("verify served css sha matches file + root rule",b,want[:12])
    return True,"root 105%, 0.92rem->0.875rem reverted (%d), css cache tag v=%s"%(n,S)
step("2 font bump",[CSS,HTML],s2)

# ================= STEP 3: iPad scaling =================
VP='<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
def s3():
    h=rd(HTML)
    m=re.search(r'<meta[^>]+name=["\']viewport["\'][^>]*>',h)
    log("viewport meta BEFORE:",m.group(0) if m else "(none)")
    if m: h=h.replace(m.group(0),VP,1)
    else:
        hm=re.search(r"<head[^>]*>",h)
        if not hm: return False,"no <head>"
        h=h[:hm.end()]+"\n"+VP+h[hm.end():]
    wr(HTML,h)
    c=rd(CSS)
    if "-webkit-text-size-adjust" not in c: wr(CSS,c.rstrip()+"\n/* hd72 ipad */\nhtml{-webkit-text-size-adjust:100%;text-size-adjust:100%}\n")
    for i,l in enumerate(h.split("\n")):
        if re.search(r"isMobile|matchMedia|innerWidth|@media|min-width:\s*\d|max-width:\s*\d{3,4}px",l): log("breakpoint line %d: %s"%(i+1,l.strip()[:150]))
    want=hashlib.sha256(open(CSS,"rb").read()).hexdigest()
    href=theme_href(h) or "/static/css/horizon-theme.css"
    for b in BASES:
        st,hd,body,_=http(b+"/"); t=body.decode("utf-8","replace")
        if VP not in t or re.search(r'name="viewport"[^>]*maximum-scale',t): return False,"served page viewport wrong on "+b
        st2,_,cb,_=http(b+(href if href.startswith("/") else "/"+href))
        if hashlib.sha256(cb).hexdigest()!=want or b"text-size-adjust" not in cb: return False,"served css lacks text-size-adjust on "+b
        log("verify served viewport meta + text-size-adjust",b)
    return True,"viewport set, text-size-adjust added; breakpoint lines logged only (no layout change)"
step("3 iPad scaling",[CSS,HTML],s3)

# ================= STEP 4: admin link =================
ADMIN_HOST="http://<STUDIO_LAN_IP>:8000"
JS_ADMIN=r"""<script id="hz-admin">
(function(){
  var URL_="__ADMIN_URL__",MODE="__ADMIN_MODE__",ov=null;
  function openOv(){
    if(!ov){ov=document.createElement("div");ov.id="hz-admin-ov";
      var bar=document.createElement("div");bar.className="bar";var bt=document.createElement("button");bt.type="button";bt.textContent="\u2190 Back to Horizon";bt.onclick=function(){ov.classList.remove("on");};
      bar.appendChild(bt);var fr=document.createElement("iframe");fr.src=URL_;ov.appendChild(bar);ov.appendChild(fr);document.body.appendChild(ov);}
    ov.classList.add("on");
  }
  function add(){
    var l=document.querySelectorAll(".hz-bot"),i;
    for(i=0;i<l.length;i++){var el=l[i];if(el.id==="hz-botname-in"||el.classList.contains("hz-bot-in"))continue;
      var n=el.nextSibling;if(n&&n.nodeType===1&&n.classList.contains("hz-admin"))continue;
      var a=document.createElement("a");a.className="hz-admin";a.textContent="admin";a.href=URL_;a.title="Open Studio oMLX admin";
      if(MODE!=="overlay"){a.target="_blank";a.rel="noopener";}
      el.parentNode.insertBefore(a,el.nextSibling);}
  }
  document.addEventListener("click",function(ev){var t=ev.target;if(MODE==="overlay"&&t&&t.classList&&t.classList.contains("hz-admin")){ev.preventDefault();ev.stopPropagation();openOv();}},true);
  document.addEventListener("hz-labels",add);
})();
<\/script>"""
CSS_ADMIN="""
/* hd72 admin link */
.hz-admin{margin-left:.6em;font-size:.8em;color:#c2c2b0 !important;border:1px solid #78824b;border-radius:4px;padding:0 .4em;text-decoration:none;cursor:pointer}
.hz-admin:hover{background:#78824b;color:#222222 !important}
#hz-admin-ov{position:fixed;top:0;right:0;bottom:0;left:0;z-index:2147483000;background:#222222;display:none;flex-direction:column}
#hz-admin-ov.on{display:flex}
#hz-admin-ov .bar{padding:.5em .75em;background:#222222;border-bottom:1px solid #78824b}
#hz-admin-ov button{background:#78824b;color:#222222;border:0;border-radius:6px;padding:.5em 1em;font-weight:600;cursor:pointer}
#hz-admin-ov iframe{flex:1;border:0;width:100%;background:#fff}
"""
ADMIN={}
def s4():
    pick=None
    for p in ("/admin","/admin/","/"):
        st,hd,body,fu=http(ADMIN_HOST+p,timeout=10)
        log("admin probe",p,"status",st,"final",fu,"ctype",hd.get("content-type"),"xfo",hd.get("x-frame-options"),"csp",(hd.get("content-security-policy") or "")[:160])
        if st==200 and "html" in (hd.get("content-type") or "") and not pick: pick=(p,fu,hd)
    if not pick: return False,"no admin UI found at "+ADMIN_HOST
    p,fu,hd=pick
    csp=(hd.get("content-security-policy") or "").lower()
    frameable= not hd.get("x-frame-options") and "frame-ancestors" not in csp
    mode="overlay" if frameable else "tab"
    url=ADMIN_HOST+p
    ADMIN.update(url=url,mode=mode,why=("no X-Frame-Options / frame-ancestors" if frameable else "blocked: xfo=%s csp=%s"%(hd.get("x-frame-options"),csp[:80])))
    log("admin choice:",ADMIN)
    h=rd(HTML)
    if 'id="hz-admin"' in h: return False,"already present"
    js=JS_ADMIN.replace("__ADMIN_URL__",url).replace("__ADMIN_MODE__",mode)
    okj,msg=node_check(js.replace("<script id=\"hz-admin\">","").replace("<\/script>",""))
    if not okj: return False,"JS syntax: "+msg
    wr(HTML,insert_before_body_end(h,js))
    c=rd(CSS)
    if "/* hd72 admin link */" not in c: wr(CSS,c.rstrip()+"\n"+CSS_ADMIN)
    want=hashlib.sha256(open(CSS,"rb").read()).hexdigest(); href=theme_href(rd(HTML)) or "/static/css/horizon-theme.css"
    for b in BASES:
        t=http(b+"/")[2].decode("utf-8","replace")
        if 'id="hz-admin"' not in t or url not in t or 'MODE="'+mode+'"' not in t: return False,"served page lacks admin link on "+b
        cb=http(b+(href if href.startswith("/") else "/"+href))[2]
        if hashlib.sha256(cb).hexdigest()!=want or b"hz-admin" not in cb: return False,"served css mismatch on "+b
        log("verify served page has admin link",b,url,mode)
    return True,"admin link -> "+url+" mode="+mode
step("4 admin link",[CSS,HTML],s4)

# ================= STEP 5: help page (only passed steps) =================
def s5():
    f="media/horizon-help.html"
    if not os.path.exists(f): return False,"media/horizon-help.html missing"
    h=rd(f)
    if 'id="hd72-combo"' in h: return False,"already present"
    items=[]
    if RESULT.get("1a bot names (server)","").startswith("PASS"): items.append("<li>Answer frames show the bot name instead of the prompt/model label: Horizon is 🌅 Horizon, Grok is ☁️ Zenith; other bots show their emoji plus name. Names come from <code>bot_names</code> in horizon.json; <code>GET /horizon/prompts</code> returns them as <code>names</code>.</li>")
    if RESULT.get("1b bot name in input window + click-to-switch","").startswith("PASS"): items.append("<li>The chat input shows the active bot next to the model name. Clicking 🌅 Horizon or ☁️ Zenith (in a frame or the input) switches the model for the next message only.</li>")
    if RESULT.get("2 font bump","").startswith("PASS"): items.append("<li>Page text is 5% larger: root font size 105% in horizon-theme.css.</li>")
    if RESULT.get("3 iPad scaling","").startswith("PASS"): items.append("<li>iPad: viewport is <code>width=device-width, initial-scale=1, viewport-fit=cover</code> and text-size-adjust is 100%.</li>")
    if RESULT.get("4 admin link","").startswith("PASS"): items.append("<li>Each frame has a small <b>admin</b> link to Studio oMLX admin (%s, %s).</li>"%(ADMIN.get("url"),"opens an overlay with a Back to Horizon button" if ADMIN.get("mode")=="overlay" else "opens in a new tab"))
    if not items: return False,"nothing passed to document"
    sec='<section id="hd72-combo"><h2>Bot names, fonts, iPad, admin (HD-72)</h2><ul>'+"".join(items)+'</ul></section>'
    wr(f,insert_before_body_end(h,sec))
    if 'id="hd72-combo"' not in rd(f): return False,"write failed"
    return True,"%d items documented"%len(items)
step("5 help page",["media/horizon-help.html"],s5)

log("==== SUMMARY ====")
for k,v in RESULT.items(): log(k,"=>",v)
log("backups tag:",TAG,"| admin:",ADMIN,"| log:",LOG)
rc,o=sh("systemctl --user is-active horizon"); log("service:",o.strip(),"| error-ish lines in horizon.log:",errcount())
