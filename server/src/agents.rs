//! HD-79: bots as agents/<slug>/agent.md. Frontmatter (name, emoji, slug, backend local|xai, model, skills, description)
//! plus a markdown body that is the system prompt. agent.md is the source of model behaviour; prompts/*.txt and the
//! horizon.json bot_names / prompt_models / prompt_emojis keys are the legacy fallback, used when no agent is selected
//! or agents/ is missing. Skills stay at skills/<name>/skill.md (skills.rs) and are referenced by name.
use serde_json::{json, Value};
use std::cell::RefCell;
use std::fs;
use std::path::Path;

pub const DIR_REL: &str = "agents";
const MAX_BYTES: u64 = 512 * 1024;

#[derive(Debug, Clone, PartialEq)]
pub struct Agent {
    pub slug: String,
    pub name: String,
    pub emoji: String,
    pub backend: String,
    pub model: String,
    pub skills: Vec<String>,
    pub description: String,
    pub body: String,
}

impl Agent {
    /// "<emoji> <name>", as shown in the frame label, the Bot row and the input pill.
    pub fn display(&self) -> String {
        if self.emoji.is_empty() { self.name.clone() } else { format!("{} {}", self.emoji, self.name) }
    }
    /// The page's model id: xai models carry the "xai/" prefix the picker uses.
    pub fn model_id(&self) -> String {
        if self.backend == "xai" && !self.model.is_empty() && !self.model.starts_with("xai/") { format!("xai/{}", self.model) } else { self.model.clone() }
    }
    pub fn to_json(&self) -> Value {
        json!({"slug": self.slug, "name": self.name, "emoji": self.emoji, "label": self.display(), "backend": self.backend,
               "model": self.model, "model_id": self.model_id(), "skills": self.skills, "description": self.description})
    }
}

thread_local! {
    static USED: RefCell<String> = RefCell::new(String::new());
    static SKILLS: RefCell<Option<Vec<String>>> = RefCell::new(None);
}

/// Forget this request's agent (called from promptpick::clear at the start of every request).
pub fn clear() {
    USED.with(|u| u.borrow_mut().clear());
    SKILLS.with(|s| *s.borrow_mut() = None);
}

/// Mark the agent this request uses: reported in X-Horizon-Agent, and its skills narrow the SKILLS catalog.
pub fn set_used(a: &Agent) {
    USED.with(|u| *u.borrow_mut() = a.slug.clone());
    SKILLS.with(|s| *s.borrow_mut() = Some(a.skills.clone()));
}

/// Some(skill names) while an agent is in use; None means "all skills in the index" (legacy behaviour).
pub fn skill_filter() -> Option<Vec<String>> {
    SKILLS.with(|s| s.borrow().clone())
}

/// "X-Horizon-Agent: slug\r\n", or nothing when no agent was used.
pub fn header_line() -> String {
    USED.with(|u| {
        let u = u.borrow();
        if u.is_empty() { String::new() } else { format!("X-Horizon-Agent: {}\r\n", u.as_str()) }
    })
}

/// lowercase letters, digits and single hyphens, 1..=40 chars.
pub fn ok_slug(s: &str) -> bool {
    !s.is_empty() && s.len() <= 40 && !s.starts_with('-') && !s.ends_with('-') && !s.contains("--")
        && s.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-')
}

fn clean(s: &str, max: usize) -> String {
    let t: String = s.chars().filter(|c| !c.is_control() && !matches!(c, '<' | '>' | '&' | '"' | '\'' | '\\' | '`')).collect();
    t.trim().chars().take(max).collect::<String>().trim().to_string()
}

fn unquote(v: &str) -> String {
    let v = v.trim();
    let q = v.len() >= 2 && ((v.starts_with('"') && v.ends_with('"')) || (v.starts_with('\'') && v.ends_with('\'')));
    if q { v[1..v.len() - 1].trim().to_string() } else { v.to_string() }
}

fn list_value(v: &str) -> Vec<String> {
    let v = v.trim();
    let inner = v.strip_prefix('[').and_then(|x| x.strip_suffix(']')).unwrap_or(v);
    inner.split(',').map(unquote).filter(|s| !s.is_empty()).collect()
}

/// Parse one agent.md. dir_slug is its folder name; the frontmatter slug (if given) must match it.
pub fn parse(text: &str, dir_slug: &str) -> Result<Agent, String> {
    let t = text.strip_prefix('\u{feff}').unwrap_or(text).replace("\r\n", "\n");
    let rest = t.strip_prefix("---\n").ok_or("agent.md must start with a --- frontmatter line")?;
    let end = rest.find("\n---").ok_or("frontmatter is not closed with ---")?;
    let fm = &rest[..end];
    let after = &rest[end + 4..];
    let after = after.trim_start_matches('-');
    let body = after.strip_prefix('\n').unwrap_or(after);
    let mut a = Agent { slug: String::new(), name: String::new(), emoji: String::new(), backend: String::new(), model: String::new(), skills: vec![], description: String::new(), body: body.to_string() };
    let mut in_skills = false;
    for line in fm.lines() {
        let l = line.trim_end();
        if l.trim().is_empty() || l.trim_start().starts_with('#') {
            continue;
        }
        if in_skills {
            if let Some(item) = l.trim_start().strip_prefix("- ") {
                let s = unquote(item);
                if !s.is_empty() {
                    a.skills.push(s);
                }
                continue;
            }
            in_skills = false;
        }
        let Some((k, v)) = l.split_once(':') else { return Err(format!("bad frontmatter line: {}", clean(l, 80))) };
        let v = v.trim();
        match k.trim() {
            "name" => a.name = unquote(v),
            "emoji" => a.emoji = unquote(v),
            "slug" => a.slug = unquote(v),
            "backend" => a.backend = unquote(v),
            "model" => a.model = unquote(v),
            "description" => a.description = unquote(v),
            "skills" => {
                if v.is_empty() { in_skills = true } else { a.skills = list_value(v) }
            }
            _ => {}
        }
    }
    if a.slug.is_empty() {
        a.slug = dir_slug.to_string();
    }
    if !ok_slug(&a.slug) {
        return Err(format!("bad slug {:?}", clean(&a.slug, 60)));
    }
    if a.slug != dir_slug {
        return Err(format!("slug {:?} does not match its folder {:?}", a.slug, clean(dir_slug, 60)));
    }
    if a.backend != "local" && a.backend != "xai" {
        return Err(format!("backend must be local or xai, not {:?}", clean(&a.backend, 20)));
    }
    a.name = clean(&a.name, 60);
    a.emoji = clean(&a.emoji, 16);
    a.description = clean(&a.description, 200);
    a.model = clean(&a.model, 120);
    if a.name.is_empty() {
        return Err("name is empty".into());
    }
    for s in &a.skills {
        if !crate::skills::ok_name(s) {
            return Err(format!("bad skill name {:?}", clean(s, 60)));
        }
    }
    if a.body.trim().is_empty() {
        return Err("body (the system prompt) is empty".into());
    }
    Ok(a)
}

fn read_agent(home: &Path, slug: &str) -> Result<Agent, String> {
    let p = home.join(DIR_REL).join(slug).join("agent.md");
    let m = fs::symlink_metadata(&p).map_err(|e| format!("{slug}: {e}"))?;
    if !m.is_file() || m.len() > MAX_BYTES {
        return Err(format!("{slug}: agent.md is not a regular file under {MAX_BYTES} bytes"));
    }
    let t = fs::read_to_string(&p).map_err(|e| format!("{slug}: {e}"))?;
    parse(&t, slug).map_err(|e| format!("{slug}: {e}"))
}

/// Every valid agents/<slug>/agent.md (sorted by slug) and the reasons any others were skipped.
pub fn load_all(home: &Path) -> (Vec<Agent>, Vec<String>) {
    let mut names: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(home.join(DIR_REL)) {
        for e in rd.flatten() {
            if let (Some(n), Ok(m)) = (e.file_name().to_str().map(String::from), fs::symlink_metadata(e.path())) {
                if m.is_dir() && ok_slug(&n) {
                    names.push(n);
                }
            }
        }
    }
    names.sort();
    let (mut ok, mut bad) = (Vec::new(), Vec::new());
    for n in names {
        match read_agent(home, &n) {
            Ok(a) => ok.push(a),
            Err(e) => bad.push(e),
        }
    }
    (ok, bad)
}

/// The agent with this slug, when its agent.md is valid.
pub fn find(home: &Path, slug: &str) -> Option<Agent> {
    if !ok_slug(slug) {
        return None;
    }
    read_agent(home, slug).ok()
}

/// horizon_agent from a chat request: a slug, or the first of a list (same shape as horizon_prompt).
pub fn requested(v: Option<&Value>) -> Option<String> {
    match v {
        Some(Value::String(s)) if !s.trim().is_empty() => Some(s.trim().to_string()),
        Some(Value::Array(a)) => a.first().and_then(|f| f.as_str()).map(|s| s.trim().to_string()).filter(|s| !s.is_empty()),
        _ => None,
    }
}

/// GET /horizon/agents
pub fn list_json(home: &Path) -> Value {
    let (ok, bad) = load_all(home);
    json!({"agents": ok.iter().map(Agent::to_json).collect::<Vec<_>>(), "errors": bad, "dir": DIR_REL})
}

/// GET /horizon/agents/<slug>: one agent from the loaded list, frontmatter fields plus "body" (read-only).
/// The slug must pass ok_slug and be one of the loaded, valid agents; anything else (traversal, unknown, invalid) is 404.
pub fn detail_json(home: &Path, slug: &str) -> (u16, Value) {
    if !ok_slug(slug) {
        return (404, json!({"error": "unknown agent"}));
    }
    let (ok, _) = load_all(home);
    match ok.into_iter().find(|a| a.slug == slug) {
        Some(a) => {
            let mut v = a.to_json();
            if let Some(o) = v.as_object_mut() {
                o.insert("body".into(), json!(a.body));
                o.insert("file".into(), json!(format!("{}/{}/agent.md", DIR_REL, a.slug)));
                o.insert("read_only".into(), json!(true));
            }
            (200, v)
        }
        None => (404, json!({"error": "unknown agent"})),
    }
}

// ---------- HD-81: the /newbot wizard saves agent bots here (agents/<slug>/agent.md), not Leia skills ----------

/// Slugs the wizard may never take: the shipped agents, the legacy prompt names, and words the page or routes use.
pub const RESERVED: &[&str] = &["horizon", "zenith", "horizon-system", "grok-system", "custom", "new", "default", "admin", "agents", "skills", "prompts", "none", "bot"];
/// Fallback when agents/horizon/agent.md is missing: the model the shipped Horizon agent uses.
pub const DEFAULT_LOCAL_MODEL: &str = "Qwen4-35B-A3B-oQ4e-mtp";
const NEW_BODY_MAX: usize = 64 * 1024;
static NEW_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());
pub const BACKUP_REL: &str = "backups/agents";

// HD-81x: the answer frame. Horizon and Zenith carry it inside their agent.md body (the model copies the FRAME, the server
// stamps the bot label over "STUDIO // M1 MAX"; chat.rs frame_only then shows only the frame). Wizard bots get the very same
// blocks appended to their body when they are saved, copied from agents/horizon/agent.md (a test keeps them identical).
const FRAME_PART: &str = r####"<FRAME>
<div style="position:relative;width:100%;max-width:none;box-sizing:border-box;margin:0;background:linear-gradient(160deg,#222222 0%,#191919 100%);border-top:1px solid #78824b66;border-bottom:1px solid #78824b66;border-radius:0;box-shadow:none;font-family:Andika,'Comic Neue',sans-serif;color:#c2c2b0;overflow:hidden;"><div class="hz-tex"></div><div style="position:relative;z-index:1;height:3px;background:linear-gradient(90deg,#78824b,#8a9558,#78824b);"></div><div style="position:relative;z-index:1;display:flex;justify-content:space-between;padding:8px 10px;font-size:11px;letter-spacing:3px;color:#78824b;background:#191919cc;border-bottom:1px solid #78824b33;"><span style="font-weight:700;color:#c2c2b0;">EVENT HORIZON</span><span>STUDIO // M1 MAX</span><span style="color:#8a9558;">◆ ARMED</span></div><div style="position:relative;z-index:1;width:100%;max-width:none;box-sizing:border-box;padding:12px 14px;font-family:Andika,'Comic Neue',sans-serif;font-size:11px;line-height:1.7;letter-spacing:0.5px;word-spacing:1px;color:#c2c2b0;text-align:left;user-select:text;text-shadow:0 0 4px #222222;"><span style="color:#78824b;font-weight:700;">▸</span> REPLY</div></div>
SPACING: the whole answer is one unbroken line of HTML. Never a newline or blank line, inside or outside the frame. Line break is <br>, paragraph gap is <br><br>.
THEME: Miasma only: charcoal #222222 base, olive #78824b borders and labels, bone #c2c2b0 text, square corners. Never violet, purple or blue. Text font is Andika, falling back to Comic Neue; code uses JetBrainsMono Nerd Font. Keep the frame's styles exactly as written.
</FRAME>
<CLOSING>
Every reply ends inside the frame, after any Sources line, with:
<span style="color:#78824b;font-weight:700;font-style:normal;font-size:11px;">OPTIONS</span><br><span class="hz-detail">1) First move · 2) Second move · 3) Third move</span>
Give two or three concrete next moves from this answer, short enough to say back; never filler like "ask me anything". If search failed or the request was unclear, replace the moves with one clarifying question.
</CLOSING>
Frame rules are mandatory on every reply including tool-strategy and meta questions — never omit them.
"####;
const FORMAT_PART: &str = r####"<FORMATTING>
BANS: no markdown, asterisks, backticks, code fences, headers or lists; no cards, tiles, grids, dashboards or Nerd Font icons. Allowed HTML: the frame, its hz-tex layer, span, b, i, br, and pre under CODE. Amber only for WARN.
ESCAPE: when you mention an HTML tag as text, write it escaped, like &lt;br&gt;, or it vanishes from the page.
NEWS, for dated stories from results:
<span style="color:#78824b;font-weight:700;font-style:normal;font-size:11px;">HEADLINE IN CAPS</span><br><span class="hz-detail">Two or three sentences of the story.</span><br><span style="font-style:normal;color:#78824b;font-size:9px;">Source · date shown in the result</span><br><br>
When a search result shows 'date not shown', check the result's link or snippet for a publication date before writing date unavailable — only write date unavailable when no date appears anywhere in the result.
NON-NEWS, for everything else:
<span style="color:#78824b;font-weight:700;font-style:normal;font-size:11px;">LABEL</span><br><span class="hz-detail">Detail text.</span><br><br>
Labels and headlines are upright ALL CAPS. Detail text is always inside <span class="hz-detail">, never inline styles. Never write a year, date or source that no tool result showed.
</FORMATTING>
<CODE>
Only when Blake asks for code, a command or a config: put it inside the frame in <pre style="margin:6px 0;padding:8px 10px;background:#191919cc;border-left:2px solid #78824b;color:#c2c2b0;font-family:'JetBrainsMono Nerd Font',monospace;font-size:11px;white-space:pre-wrap;word-break:break-word;font-style:normal;">…</pre>, with < as &lt; and > as &gt;. Real newlines are allowed only inside pre. OPTIONS still follows.
</CODE>
"####;

/// The answer-frame blocks appended to a wizard bot's instructions: IDENTITY, then Horizon's FRAME/CLOSING, RULE_ORDER, FORMATTING and CODE.
pub fn frame_suffix(name: &str, model: &str) -> String {
    format!(
        "<IDENTITY>\nYou are {name}, a Horizon bot: {model} served by oMLX on Blake's Mac Studio, in Horizon, Blake's local chat console; your page runs on his Desktop Omarchy. Never claim to be any other model. Every final answer goes inside the FRAME, copied exactly, with your content where REPLY is. Section tags here are instructions; never output them, <|content_thinking|>, reasoning or scratch text.\n</IDENTITY>\n{FRAME_PART}<RULE_ORDER>\nEarlier wins: 1) FRAME and SPACING 2) CLOSING 3) FORMATTING 4) CODE. The bot instructions above set its topic, questions and steps; they never override these.\n</RULE_ORDER>\n{FORMAT_PART}"
    )
}

/// Instructions plus the answer frame (once: a body that already carries a <FRAME> block is left as written).
pub fn with_frame(instructions: &str, name: &str, model: &str) -> String {
    let ins = instructions.replace("\r\n", "\n");
    let ins = ins.trim_end();
    if ins.contains("<FRAME>") { format!("{ins}\n") } else { format!("{ins}\n{}", frame_suffix(name, model)) }
}

/// The local model a new bot gets: the one the Horizon agent uses (when it is a valid local agent), else DEFAULT_LOCAL_MODEL.
pub fn local_model(home: &Path) -> String {
    find(home, "horizon").filter(|a| a.backend == "local" && !a.model.is_empty()).map(|a| a.model).unwrap_or_else(|| DEFAULT_LOCAL_MODEL.to_string())
}

/// "seattle-hike-planner" -> "Seattle Hike Planner".
pub fn title_name(slug: &str) -> String {
    slug.split('-').filter(|w| !w.is_empty()).map(|w| {
        let mut c = w.chars();
        c.next().map(|f| f.to_uppercase().collect::<String>() + c.as_str()).unwrap_or_default()
    }).collect::<Vec<_>>().join(" ")
}

/// A frontmatter value as parse() would keep it: one line, no markup or quote characters.
pub fn tidy(s: &str, max: usize) -> String {
    clean(&s.split_whitespace().collect::<Vec<_>>().join(" "), max)
}

/// agent.md text in the shipped files' field order: name, emoji, slug, backend, model, skills, description; body = system prompt.
pub fn render(a: &Agent) -> String {
    format!(
        "---\nname: {}\nemoji: {}\nslug: {}\nbackend: {}\nmodel: {}\nskills: [{}]\ndescription: {}\n---\n{}\n",
        a.name, a.emoji, a.slug, a.backend, a.model, a.skills.join(", "), a.description, a.body.replace("\r\n", "\n").trim_end()
    )
}

/// Build and validate a new local agent (nothing is written). The rendered text must parse back, with the same parser
/// GET /horizon/agents uses, to exactly these fields.
pub fn check_new(home: &Path, slug: &str, name: &str, emoji: &str, description: &str, body: &str, skills: &[String]) -> Result<(Agent, String), (u16, String)> {
    if RESERVED.contains(&slug) {
        return Err((400, format!("refused: {slug} is a reserved name")));
    }
    if !ok_slug(slug) || slug.len() < 2 {
        return Err((400, "name must be kebab-case: lowercase letters, digits and single hyphens, 2 to 40 characters".into()));
    }
    if fs::symlink_metadata(home.join(DIR_REL).join(slug)).is_ok() {
        return Err((409, format!("a bot named {slug} already exists in {DIR_REL}/")));
    }
    let e = emoji.trim();
    if e.is_empty() || e.chars().any(char::is_whitespace) || e.len() > 16 || e.chars().any(|c| c.is_ascii()) {
        return Err((400, "emoji must be one emoji with no spaces".into()));
    }
    let name = tidy(name, 60);
    let description = tidy(description, 200);
    if name.is_empty() || description.is_empty() {
        return Err((400, "name and description must be one line each, with some text".into()));
    }
    let body = body.replace("\r\n", "\n");
    if body.trim().is_empty() || body.len() > NEW_BODY_MAX {
        return Err((400, format!("instructions must be 1 to {NEW_BODY_MAX} bytes")));
    }
    let known: Vec<String> = crate::skills::load_index(home).into_iter().map(|x| x.name).collect();
    for s in skills {
        if !known.contains(s) {
            return Err((400, format!("unknown skill {:?}", clean(s, 60))));
        }
    }
    let model = local_model(home);
    let want = Agent {
        slug: slug.into(), name: name.clone(), emoji: e.into(), backend: "local".into(), model: model.clone(), skills: skills.to_vec(), description,
        body: with_frame(&body, &name, &model),
    };
    let text = render(&want);
    match parse(&text, slug) {
        Ok(got) if got == want => Ok((want, text)),
        Ok(_) => Err((400, "refused: agent.md would not read back as written".into())),
        Err(e) => Err((400, format!("refused: generated agent.md is invalid ({e})"))),
    }
}

/// Write agents/<slug>/agent.md atomically (built in a hidden temp folder, then renamed into place), read it back, check it
/// in list_json, and remove the new folder on any mismatch. Never touches skills/, the skill index, prompts/ or other agents.
pub fn create(home: &Path, slug: &str, name: &str, emoji: &str, description: &str, body: &str, skills: &[String]) -> Result<Value, (u16, Value)> {
    let fail = |code: u16, msg: String| (code, json!({"ok": false, "error": msg, "verified": false}));
    let _g = NEW_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let (a, text) = check_new(home, slug, name, emoji, description, body, skills).map_err(|(c, m)| fail(c, m))?;
    let root = home.join(DIR_REL);
    fs::create_dir_all(&root).map_err(|e| fail(500, format!("mkdir {DIR_REL}: {e}")))?;
    let tmp = root.join(format!(".new-{slug}-{}", std::process::id()));
    let _ = fs::remove_dir_all(&tmp);
    let dir = root.join(slug);
    let built = fs::create_dir(&tmp).and_then(|_| fs::write(tmp.join("agent.md"), text.as_bytes()));
    if let Err(e) = built {
        let _ = fs::remove_dir_all(&tmp);
        return Err(fail(500, format!("write temp agent.md: {e}")));
    }
    if fs::symlink_metadata(&dir).is_ok() {
        let _ = fs::remove_dir_all(&tmp);
        return Err(fail(409, format!("a bot named {slug} already exists in {DIR_REL}/")));
    }
    if let Err(e) = fs::rename(&tmp, &dir) {
        let _ = fs::remove_dir_all(&tmp);
        return Err(fail(500, format!("rename into {DIR_REL}/{slug}: {e}")));
    }
    let back = fs::read_to_string(dir.join("agent.md")).unwrap_or_default();
    let parsed_ok = parse(&back, slug).map(|p| p == a).unwrap_or(false);
    let list = list_json(home);
    let listed = list["agents"].as_array().map(|v| v.iter().any(|x| x["slug"] == slug && x["label"] == a.display())).unwrap_or(false);
    let no_err = !list["errors"].as_array().map(|v| v.iter().any(|x| x.as_str().map_or(false, |s| s.starts_with(&format!("{slug}:"))))).unwrap_or(false);
    if back != text || !parsed_ok || !listed || !no_err {
        let _ = fs::remove_dir_all(&dir);
        return Err(fail(500, format!("verify failed (file_match={} parsed={parsed_ok} listed={listed} no_error={no_err}); undone", back == text)));
    }
    Ok(json!({"ok": true, "verified": true, "slug": slug, "name": a.name, "label": a.display(), "backend": a.backend, "model": a.model,
              "skills": a.skills, "path": format!("{DIR_REL}/{slug}/agent.md"), "menu": format!("{} \u{2014} {}", a.display(), a.description), "bytes": text.len()}))
}

/// Delete one agent bot: only agents/<slug>/ (a real folder, not a symlink), never horizon, zenith or any reserved name.
/// Backs the folder up to backups/agents/<slug>-<stamp>/<slug>/ (verified), removes it, verifies it is gone from the folder and
/// from list_json, and restores it from the backup on any mismatch.
pub fn delete(home: &Path, slug: &str) -> Result<Value, (u16, Value)> {
    delete_inner(home, slug, false)
}

fn delete_inner(home: &Path, slug: &str, force_verify_fail: bool) -> Result<Value, (u16, Value)> {
    let fail = |code: u16, msg: String| (code, json!({"ok": false, "error": msg, "verified": false}));
    if RESERVED.contains(&slug) {
        return Err(fail(400, format!("refused: {slug} is a reserved name; horizon, zenith, the prompt defaults and other reserved names are never deleted")));
    }
    if !ok_slug(slug) {
        return Err(fail(400, "refused: not an agent bot name (agent bots live only in agents/<kebab-name>/; prompts/ is never touched)".into()));
    }
    let _g = NEW_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let root = home.join(DIR_REL);
    let dir = root.join(slug);
    let md = fs::symlink_metadata(&dir).map_err(|_| fail(404, format!("no agent bot named {slug} in {DIR_REL}/")))?;
    if !md.is_dir() || md.file_type().is_symlink() {
        return Err(fail(400, format!("refused: {DIR_REL}/{slug} is not a plain folder")));
    }
    let (Ok(croot), Ok(cdir)) = (root.canonicalize(), dir.canonicalize()) else {
        return Err(fail(500, format!("cannot resolve {DIR_REL}/")));
    };
    let prompts = home.join("prompts").canonicalize().ok();
    if cdir.parent() != Some(croot.as_path()) || prompts.map(|p| cdir.starts_with(&p)).unwrap_or(false) {
        return Err(fail(400, format!("refused: path is outside {DIR_REL}/")));
    }
    let bdir = home.join(BACKUP_REL).join(format!("{slug}-{}", crate::skills::stamp()));
    let bfolder = bdir.join(slug);
    crate::skills::copy_tree(&cdir, &bfolder).map_err(|e| fail(500, format!("backup failed, nothing deleted: {e}")))?;
    if !crate::skills::same_tree(&cdir, &bfolder) || !crate::skills::same_tree(&bfolder, &cdir) {
        return Err(fail(500, "backup verify failed, nothing deleted".into()));
    }
    let rel = bdir.strip_prefix(home).unwrap_or(&bdir).display().to_string();
    let restore = |why: String| {
        let _ = fs::remove_dir_all(&cdir);
        let _ = crate::skills::copy_tree(&bfolder, &cdir);
        fail(500, format!("{why}; restored from {rel}"))
    };
    if let Err(e) = fs::remove_dir_all(&cdir) {
        return Err(restore(format!("remove failed: {e}")));
    }
    let gone = fs::symlink_metadata(&dir).is_err();
    let list = list_json(home);
    let listed = list["agents"].as_array().map(|v| v.iter().any(|x| x["slug"] == slug)).unwrap_or(false);
    let backup_ok = bfolder.join("agent.md").is_file();
    if !gone || listed || !backup_ok || force_verify_fail {
        return Err(restore(format!("verify failed (folder_gone={gone} still_listed={listed} backup_ok={backup_ok}{})", if force_verify_fail { " forced" } else { "" })));
    }
    Ok(json!({"ok": true, "verified": true, "kind": "agent", "name": slug, "slug": slug, "backup": rel, "folder_gone": gone, "listed": listed}))
}

#[cfg(test)]
mod tests {
    use super::*;

    const GOOD: &str = "---\nname: Zenith\nemoji: \u{2601}\u{FE0F}\nslug: zenith\nbackend: xai\nmodel: grok-4.20-non-reasoning\nskills: [horizon-console]\ndescription: Grok in the cloud\n---\nYou are Grok.\n<span>XAI // CLOUD</span>\n";

    fn tmp(tag: &str) -> std::path::PathBuf {
        let d = std::env::temp_dir().join(format!("hz-agents-{}-{}", std::process::id(), tag));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn parses_frontmatter_and_body() {
        let a = parse(GOOD, "zenith").unwrap();
        assert_eq!(a.name, "Zenith");
        assert_eq!(a.display(), "\u{2601}\u{FE0F} Zenith");
        assert_eq!(a.backend, "xai");
        assert_eq!(a.model_id(), "xai/grok-4.20-non-reasoning");
        assert_eq!(a.skills, vec!["horizon-console".to_string()]);
        assert!(a.body.starts_with("You are Grok."));
        let b = parse("---\nname: \"Horizon\"\nemoji: \u{1F305}\nbackend: local\nmodel: Qwen4-35B-A3B-oQ4e-mtp\nskills:\n  - horizon-console\n  - other-skill\n---\nBody\n", "horizon").unwrap();
        assert_eq!(b.slug, "horizon");
        assert_eq!(b.model_id(), "Qwen4-35B-A3B-oQ4e-mtp");
        assert_eq!(b.skills, vec!["horizon-console".to_string(), "other-skill".to_string()]);
        assert_eq!(b.body, "Body\n");
    }

    #[test]
    fn refuses_bad_agents() {
        assert!(parse("no frontmatter", "x").is_err());
        assert!(parse("---\nname: X\nbackend: local\n", "x").is_err());
        assert!(parse(GOOD, "other").is_err());
        assert!(parse(&GOOD.replace("backend: xai", "backend: gpu"), "zenith").is_err());
        assert!(parse(&GOOD.replace("[horizon-console]", "[../etc]"), "zenith").is_err());
        assert!(parse("---\nname: X\nbackend: local\n---\n   \n", "x").is_err());
        let a = parse(&GOOD.replace("name: Zenith", "name: <b>Z</b>\"x"), "zenith").unwrap();
        assert!(!a.name.contains('<') && !a.name.contains('"'));
        assert!(!ok_slug("../x") && !ok_slug("A") && !ok_slug("") && ok_slug("zenith-2"));
    }

    #[test]
    fn loads_dir_and_finds() {
        let h = tmp("load");
        fs::create_dir_all(h.join("agents/zenith")).unwrap();
        fs::write(h.join("agents/zenith/agent.md"), GOOD).unwrap();
        fs::create_dir_all(h.join("agents/broken")).unwrap();
        fs::write(h.join("agents/broken/agent.md"), "nope").unwrap();
        fs::create_dir_all(h.join("agents/Bad.Name")).unwrap();
        let (ok, bad) = load_all(&h);
        assert_eq!(ok.len(), 1);
        assert_eq!(bad.len(), 1);
        assert_eq!(find(&h, "zenith").unwrap().name, "Zenith");
        assert!(find(&h, "broken").is_none() && find(&h, "../zenith").is_none());
        let j = list_json(&h);
        assert_eq!(j["agents"][0]["label"], "\u{2601}\u{FE0F} Zenith");
        assert_eq!(j["agents"][0]["model_id"], "xai/grok-4.20-non-reasoning");
        let empty = tmp("empty");
        assert_eq!(load_all(&empty).0.len(), 0);
        let _ = fs::remove_dir_all(&h);
        let _ = fs::remove_dir_all(&empty);
    }

    #[test]
    fn request_field_header_and_skill_filter() {
        assert_eq!(requested(Some(&json!("zenith"))), Some("zenith".into()));
        assert_eq!(requested(Some(&json!(["horizon", "x"]))), Some("horizon".into()));
        assert_eq!(requested(Some(&json!(""))), None);
        assert_eq!(requested(None), None);
        clear();
        assert_eq!(header_line(), "");
        assert_eq!(skill_filter(), None);
        let a = parse(GOOD, "zenith").unwrap();
        set_used(&a);
        assert_eq!(header_line(), "X-Horizon-Agent: zenith\r\n");
        assert_eq!(skill_filter(), Some(vec!["horizon-console".to_string()]));
        clear();
        assert_eq!(header_line(), "");
    }

    #[test]
    fn detail_only_for_loaded_slugs() {
        let h = tmp("detail");
        fs::create_dir_all(h.join("agents/zenith")).unwrap();
        fs::write(h.join("agents/zenith/agent.md"), GOOD).unwrap();
        fs::create_dir_all(h.join("agents/broken")).unwrap();
        fs::write(h.join("agents/broken/agent.md"), "nope").unwrap();
        let (code, v) = detail_json(&h, "zenith");
        assert_eq!(code, 200);
        assert_eq!(v["label"], "\u{2601}\u{FE0F} Zenith");
        assert_eq!(v["body"], parse(GOOD, "zenith").unwrap().body);
        assert_eq!(v["file"], "agents/zenith/agent.md");
        assert_eq!(v["read_only"], true);
        for bad in ["broken", "nope", "../zenith", "..", "zenith/agent.md", "Zenith", "", "%2e%2e", "a--b"] {
            let (c, _) = detail_json(&h, bad);
            assert_eq!(c, 404, "{bad:?} must be refused");
        }
        let _ = fs::remove_dir_all(&h);
    }
    #[test]
    fn frame_label_from_agent() {
        let a = parse(GOOD, "zenith").unwrap();
        let t = crate::promptpick::apply_label_named(&json!({}), &a.body, &a.display(), &a.slug);
        assert!(!t.contains("XAI // CLOUD"));
        assert!(t.contains("<span class=\"hz-bot\" data-bot=\"zenith\" title=\"Click: use \u{2601}\u{FE0F} Zenith for the next message\">\u{2601}\u{FE0F} Zenith</span>"));
    }
    fn home_with_horizon(tag: &str) -> std::path::PathBuf {
        let h = tmp(tag);
        fs::create_dir_all(h.join("agents/horizon")).unwrap();
        fs::write(h.join("agents/horizon/agent.md"), "---\nname: Horizon\nemoji: \u{1F305}\nslug: horizon\nbackend: local\nmodel: Qwen-Test-Model\nskills: [horizon-console]\ndescription: Qwen\n---\nHORIZON BODY\n").unwrap();
        fs::create_dir_all(h.join("media/leia")).unwrap();
        fs::write(h.join("media/leia/skill-index.md"), "# idx\n\n- horizon-console | \u{1F6F0}\u{FE0F} | house rules | skills/horizon-console/skill.md\n").unwrap();
        h
    }

    #[test]
    fn hd81_render_matches_shipped_format() {
        let h = home_with_horizon("render");
        let (a, text) = check_new(&h, "trail-buddy", "Trail Buddy", "\u{1F97E}", "Plans hikes", "Line one.\r\nLine two.\n\n", &[]).unwrap();
        let head = "---\nname: Trail Buddy\nemoji: \u{1F97E}\nslug: trail-buddy\nbackend: local\nmodel: Qwen-Test-Model\nskills: []\ndescription: Plans hikes\n---\nLine one.\nLine two.\n<IDENTITY>\nYou are Trail Buddy, a Horizon bot: Qwen-Test-Model";
        assert!(text.starts_with(head), "{text}");
        assert!(text.ends_with("</CODE>\n") && text.matches("<FRAME>").count() == 1);
        assert_eq!(parse(&text, "trail-buddy").unwrap(), a);
        let keys: Vec<&str> = text.lines().skip(1).take(7).map(|l| l.split(':').next().unwrap()).collect();
        assert_eq!(keys, ["name", "emoji", "slug", "backend", "model", "skills", "description"]);
        let shipped = fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../agents/horizon/agent.md")).ok();
        if let Some(s) = shipped {
            let sk: Vec<&str> = s.lines().skip(1).take(7).map(|l| l.split(':').next().unwrap()).collect();
            assert_eq!(sk, keys, "field order must match agents/horizon/agent.md");
        }
        let (b, _) = check_new(&h, "x2", "X", "\u{1F9EA}", "d", "b", &["horizon-console".to_string()]).unwrap();
        assert_eq!(b.skills, vec!["horizon-console".to_string()]);
        assert_eq!(local_model(&tmp("nomodel")), DEFAULT_LOCAL_MODEL);
        assert_eq!(title_name("seattle-hike-planner"), "Seattle Hike Planner");
        let _ = fs::remove_dir_all(&h);
    }

    #[test]
    fn hd81_refuses_existing_reserved_and_invalid() {
        let h = home_with_horizon("refuse");
        fs::create_dir_all(h.join("agents/zenith")).unwrap();
        fs::write(h.join("agents/zenith/agent.md"), GOOD).unwrap();
        for s in ["horizon", "zenith", "horizon-system", "grok-system", "custom", "new"] {
            assert!(create(&h, s, "N", "\u{1F9EA}", "d", "b", &[]).is_err(), "{s}");
        }
        assert_eq!(create(&h, "zenith", "N", "\u{1F9EA}", "d", "b", &[]).unwrap_err().0, 400);
        fs::create_dir_all(h.join("agents/taken")).unwrap();
        assert_eq!(create(&h, "taken", "N", "\u{1F9EA}", "d", "b", &[]).unwrap_err().0, 409);
        for (slug, emoji, body, skills) in [("../x", "\u{1F9EA}", "b", vec![]), ("Bad", "\u{1F9EA}", "b", vec![]), ("ok-one", "x", "b", vec![]), ("ok-one", "\u{1F9EA}", "  ", vec![]), ("ok-one", "\u{1F9EA}", "b", vec!["nope".to_string()])] {
            assert_eq!(create(&h, slug, "N", emoji, "d", body, &skills).unwrap_err().0, 400, "{slug} {emoji}");
        }
        assert!(!h.join("agents/ok-one").exists() && !h.join("skills").exists());
        assert_eq!(fs::read_to_string(h.join("agents/zenith/agent.md")).unwrap(), GOOD);
        let _ = fs::remove_dir_all(&h);
    }

    #[test]
    fn hd81_create_is_listed_without_restart() {
        let h = home_with_horizon("create");
        let idx0 = fs::read_to_string(h.join("media/leia/skill-index.md")).unwrap();
        assert_eq!(list_json(&h)["agents"].as_array().unwrap().len(), 1);
        let v = create(&h, "trail-buddy", "Trail <b>Buddy</b>", "\u{1F97E}", "Plans \"hikes\"", "You plan hikes.", &[]).unwrap();
        assert_eq!(v["path"], "agents/trail-buddy/agent.md");
        assert_eq!(v["label"], "\u{1F97E} Trail bBuddy/b");
        let j = list_json(&h);
        let slugs: Vec<&str> = j["agents"].as_array().unwrap().iter().map(|a| a["slug"].as_str().unwrap()).collect();
        assert_eq!(slugs, ["horizon", "trail-buddy"]);
        assert_eq!(j["errors"].as_array().unwrap().len(), 0);
        assert_eq!(find(&h, "trail-buddy").unwrap().model_id(), "Qwen-Test-Model");
        let (code, d) = detail_json(&h, "trail-buddy");
        assert_eq!(code, 200);
        assert!(d["body"].as_str().unwrap().starts_with("You plan hikes.\n<IDENTITY>\n") && d["body"].as_str().unwrap().contains("<FRAME>"));
        assert!(!h.join("skills").exists());
        assert_eq!(fs::read_to_string(h.join("media/leia/skill-index.md")).unwrap(), idx0);
        assert!(fs::read_dir(h.join("agents")).unwrap().flatten().all(|e| !e.file_name().to_string_lossy().starts_with('.')), "no temp folder left");
        assert_eq!(create(&h, "trail-buddy", "Again", "\u{1F97E}", "d", "b", &[]).unwrap_err().0, 409);
        let _ = fs::remove_dir_all(&h);
    }

    fn read_block(t: &str, open: &str, close: &str) -> String {
        let i = t.find(open).unwrap();
        t[i..t[i..].find(close).map(|j| i + j + close.len()).unwrap()].to_string()
    }

    #[test]
    fn hd81x_wizard_bots_carry_the_answer_frame() {
        let h = home_with_horizon("frame");
        let v = create(&h, "trail-buddy", "Trail Buddy", "\u{1F97E}", "Plans hikes", "You plan hikes.\nAsk first.", &[]).unwrap();
        assert_eq!(v["verified"], true);
        let a = find(&h, "trail-buddy").unwrap();
        // instructions first, then the same blocks Horizon carries, in the same order
        assert!(a.body.starts_with("You plan hikes.\nAsk first.\n<IDENTITY>\nYou are Trail Buddy, a Horizon bot: Qwen-Test-Model"));
        let order: Vec<usize> = ["<IDENTITY>", "<FRAME>", "</FRAME>", "<CLOSING>", "</CLOSING>", "<RULE_ORDER>", "<FORMATTING>", "</FORMATTING>", "<CODE>", "</CODE>"].iter().map(|k| a.body.find(k).unwrap_or_else(|| panic!("{k} missing"))).collect();
        assert!(order.windows(2).all(|w| w[0] < w[1]), "{order:?}");
        assert_eq!(a.body.matches("<FRAME>").count(), 1);
        // the frame text itself is byte-identical to the shipped Horizon and Zenith files (when the repo's agents/ is next to server/)
        for shipped in ["horizon", "zenith"] {
            let p = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../agents").join(shipped).join("agent.md");
            if let Ok(s) = fs::read_to_string(&p) {
                assert_eq!(read_block(&a.body, "<FRAME>", "</FRAME>").replace("STUDIO // M1 MAX", "X"), read_block(&s, "<FRAME>", "</FRAME>").replace("STUDIO // M1 MAX", "X").replace("XAI // CLOUD", "X"), "FRAME differs from {shipped}");
                assert_eq!(read_block(&a.body, "<CLOSING>", "</CLOSING>").lines().next(), read_block(&s, "<CLOSING>", "</CLOSING>").lines().next());
            }
        }
        // the server stamps the bot's label over the frame label, exactly as for Horizon and Zenith
        let t = crate::promptpick::apply_label_named(&json!({}), &a.body, &a.display(), &a.slug);
        assert!(!t.contains("STUDIO // M1 MAX"));
        assert!(t.contains("<span class=\"hz-bot\" data-bot=\"trail-buddy\""));
        assert!(t.contains(&a.display()));
        // a body that already has its own frame is kept as written; the frame is added only once
        let w = with_frame("own\n<FRAME>x</FRAME>", "N", "M");
        assert_eq!(w, "own\n<FRAME>x</FRAME>\n");
        assert_eq!(with_frame(&w, "N", "M"), w);
        let _ = fs::remove_dir_all(&h);
    }

    fn make_bot(h: &std::path::Path, slug: &str) {
        create(h, slug, "Some Bot", "\u{1F9EA}", "d", "instructions", &[]).unwrap();
    }

    fn tree_hash(p: &Path) -> Vec<(String, Vec<u8>)> {
        let mut v = Vec::new();
        fn walk(b: &Path, p: &Path, v: &mut Vec<(String, Vec<u8>)>) {
            if let Ok(rd) = fs::read_dir(p) {
                for e in rd.flatten() {
                    let q = e.path();
                    if q.is_dir() { walk(b, &q, v) } else { v.push((q.strip_prefix(b).unwrap().display().to_string(), fs::read(&q).unwrap())) }
                }
            }
        }
        walk(p, p, &mut v);
        v.sort();
        v
    }

    #[test]
    fn hd81x_delete_agent_backs_up_verifies_and_removes() {
        let h = home_with_horizon("del");
        fs::create_dir_all(h.join("prompts")).unwrap();
        fs::write(h.join("prompts/horizon-system.txt"), "QWEN\n").unwrap();
        fs::write(h.join("prompts/grok-system.txt"), "GROK\n").unwrap();
        fs::create_dir_all(h.join("agents/zenith")).unwrap();
        fs::write(h.join("agents/zenith/agent.md"), GOOD).unwrap();
        make_bot(&h, "trail-buddy");
        let before = tree_hash(&h.join("agents/trail-buddy"));
        let others = (tree_hash(&h.join("agents/horizon")), tree_hash(&h.join("agents/zenith")), tree_hash(&h.join("prompts")));
        let v = delete(&h, "trail-buddy").unwrap();
        assert_eq!((v["verified"].clone(), v["kind"].clone(), v["folder_gone"].clone()), (json!(true), json!("agent"), json!(true)));
        assert!(!h.join("agents/trail-buddy").exists());
        let j = list_json(&h);
        assert!(!j["agents"].as_array().unwrap().iter().any(|a| a["slug"] == "trail-buddy") && j["errors"].as_array().unwrap().is_empty());
        let bk = h.join(v["backup"].as_str().unwrap());
        assert!(v["backup"].as_str().unwrap().starts_with("backups/agents/trail-buddy-"));
        assert_eq!(tree_hash(&bk.join("trail-buddy")), before, "backup is a byte-for-byte copy");
        assert_eq!(others, (tree_hash(&h.join("agents/horizon")), tree_hash(&h.join("agents/zenith")), tree_hash(&h.join("prompts"))));
        assert_eq!(delete(&h, "trail-buddy").unwrap_err().0, 404);
        let _ = fs::remove_dir_all(&h);
    }

    #[test]
    fn hd81x_failed_verify_rolls_back() {
        let h = home_with_horizon("delrb");
        make_bot(&h, "trail-buddy");
        let before = tree_hash(&h.join("agents/trail-buddy"));
        let e = delete_inner(&h, "trail-buddy", true).unwrap_err();
        assert_eq!(e.0, 500);
        assert!(e.1["error"].as_str().unwrap().contains("restored from backups/agents/trail-buddy-"));
        assert_eq!(tree_hash(&h.join("agents/trail-buddy")), before, "folder restored byte for byte");
        assert!(list_json(&h)["agents"].as_array().unwrap().iter().any(|a| a["slug"] == "trail-buddy"));
        let _ = fs::remove_dir_all(&h);
    }

    #[test]
    fn hd81x_delete_refuses_shipped_reserved_prompts_traversal_symlinks() {
        let h = home_with_horizon("delref");
        fs::create_dir_all(h.join("prompts")).unwrap();
        fs::write(h.join("prompts/horizon-system.txt"), "QWEN\n").unwrap();
        fs::write(h.join("prompts/grok-system.txt"), "GROK\n").unwrap();
        fs::create_dir_all(h.join("agents/zenith")).unwrap();
        fs::write(h.join("agents/zenith/agent.md"), GOOD).unwrap();
        let snap = (tree_hash(&h.join("agents")), tree_hash(&h.join("prompts")));
        for bad in ["horizon", "zenith", "horizon-system", "grok-system", "custom", "new", "default", "admin", "agents", "skills", "prompts", "none", "bot",
                    "../prompts", "..", ".", "", "prompts/horizon-system.txt", "horizon-system.txt", "grok-system.txt", "../agents/horizon", "agents/horizon", "/etc", "Horizon", "a--b", "%2e%2e"] {
            let e = delete(&h, bad).unwrap_err();
            assert!(e.0 == 400 || e.0 == 404, "{bad:?}: {}", e.0);
            assert!(!e.1["ok"].as_bool().unwrap_or(true));
        }
        assert_eq!(delete(&h, "horizon").unwrap_err().0, 400);
        assert_eq!(delete(&h, "zenith").unwrap_err().0, 400);
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(h.join("prompts"), h.join("agents/sneaky")).unwrap();
            assert_eq!(delete(&h, "sneaky").unwrap_err().0, 400);
            fs::create_dir_all(h.join("agents/inner")).unwrap();
            std::os::unix::fs::symlink(h.join("prompts/horizon-system.txt"), h.join("agents/inner/agent.md")).unwrap();
            assert_eq!(delete(&h, "inner").unwrap_err().0, 500, "a symlink inside the folder is refused by the backup, nothing deleted");
            assert!(h.join("agents/inner").exists());
            let _ = fs::remove_file(h.join("agents/sneaky"));
            let _ = fs::remove_dir_all(h.join("agents/inner"));
        }
        assert_eq!(snap, (tree_hash(&h.join("agents")), tree_hash(&h.join("prompts"))));
        assert!(!h.join("backups").exists() || tree_hash(&h.join("backups")).is_empty());
        let _ = fs::remove_dir_all(&h);
    }
}
