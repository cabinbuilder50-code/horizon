//! Leia skills (HD-70, agentic /newbot HD-71): one folder per bot, skills/<name>/skill.md, listed in media/leia/skill-index.md.
//! skill.md line 1 is the menu entry: "<emoji> <name> — <one-line description>"; the rest is the skill body.
//! horizon__leia {"skill": "<name>"} returns the whole skill.md byte for byte (Leia's third mode, next to tool-name
//! lookup and prompt mode). /newbot and /deletebot in the chat, and POST /horizon/skills/new and /delete, create and remove
//! bots. Delete backs up to backups/skills/<name>-<stamp>/ first, verifies, and restores on any mismatch. It only ever
//! touches skills/<name>/ and its index line: never prompts/, horizon-system.txt or grok-system.txt.
//! HD-81: /newbot (wizard and one-line form) and POST /horizon/skills/new now save AGENT bots, agents/<slug>/agent.md
//! via agents::create (save_agent below); they no longer write skills/ or the skill index. Leia skill reading, the
//! catalog and /deletebot (skills/ only) are unchanged.
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

pub const DIR_REL: &str = "skills";
pub const INDEX_REL: &str = "media/leia/skill-index.md";
pub const BACKUP_REL: &str = "backups/skills";
pub const MAX_BODY: usize = 64 * 1024;
pub const MAX_REQUEST: usize = 80 * 1024;
const SEP: &str = " — ";
#[cfg_attr(not(test), allow(dead_code))] // HD-81: only skills::create (tests) writes the index now
const INDEX_HEAD: &str = "# Leia skill index\n\nLeia's third mode: horizon__leia {\"skill\": \"<name>\"} returns skills/<name>/skill.md byte for byte.\nOne line per skill: - name | emoji | description | path. Written by /newbot and /deletebot (and POST /horizon/skills/new, /delete).\n\n";
const END_MARK: &str = "<!--hz-newbot-end-->";
const CARD_MARK: &str = "<!--hz-newbot-->";

static LOCK: Mutex<()> = Mutex::new(());

#[derive(Clone, Debug, PartialEq)]
pub struct Entry {
    pub name: String,
    pub emoji: String,
    pub description: String,
    pub path: String,
}

fn home_dir() -> PathBuf {
    std::env::var("HOME").map(|h| PathBuf::from(h).join("horizon")).unwrap_or_else(|_| PathBuf::from("."))
}

/// kebab-case, 2..=48 chars, letters/digits/single hyphens; no dots or slashes, so it can never name a prompt file or leave skills/.
pub fn ok_name(n: &str) -> bool {
    n.len() >= 2
        && n.len() <= 48
        && n.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-')
        && !n.starts_with('-')
        && !n.ends_with('-')
        && !n.contains("--")
}

fn one_line(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

pub fn parse_index(text: &str) -> Vec<Entry> {
    text.lines()
        .filter_map(|l| {
            let kv = l.trim().strip_prefix("- ")?;
            let p: Vec<&str> = kv.split(" | ").map(str::trim).collect();
            if p.len() != 4 || !ok_name(p[0]) {
                return None;
            }
            Some(Entry { name: p[0].into(), emoji: p[1].into(), description: p[2].into(), path: p[3].into() })
        })
        .collect()
}

#[cfg_attr(not(test), allow(dead_code))] // HD-81: only skills::create (tests) writes the index now
pub fn index_line(e: &Entry) -> String {
    format!("- {} | {} | {} | {}", e.name, e.emoji, e.description, e.path)
}

pub fn load_index(home: &Path) -> Vec<Entry> {
    fs::read_to_string(home.join(INDEX_REL)).map(|t| parse_index(&t)).unwrap_or_default()
}

pub fn header_line(emoji: &str, name: &str, description: &str) -> String {
    format!("{emoji} {name}{SEP}{description}")
}

/// (emoji, name, description) from skill.md line 1.
pub fn parse_header(line: &str) -> Option<(String, String, String)> {
    let (emoji, rest) = line.trim().split_once(' ')?;
    let (name, desc) = rest.split_once(SEP)?;
    Some((emoji.to_string(), name.trim().to_string(), desc.trim().to_string()))
}

/// SKILLS block appended to the system text (deterministic; empty when there are no skills). Returns (block, line count).
pub fn catalog_block(home: &Path) -> (String, usize) {
    let mut idx = load_index(home);
    // HD-79: while an agent is in use, only the skills its agent.md lists.
    if let Some(f) = crate::agents::skill_filter() {
        idx.retain(|e| f.contains(&e.name));
    }
    if idx.is_empty() {
        return (String::new(), 0);
    }
    let mut b = String::from("\n\nSKILLS (load one with horizon__leia {\"skill\": \"<name>\"}; she returns that skill's full instructions):\n");
    for e in &idx {
        b.push_str(&format!("- {}: {} {}\n", e.name, e.emoji, e.description));
    }
    (b, idx.len())
}

fn skill_path(home: &Path, name: &str) -> PathBuf {
    home.join(DIR_REL).join(name).join("skill.md")
}

fn fnv_hex(s: &[u8]) -> String {
    let mut h: u64 = 0xcbf29ce484222325;
    for b in s {
        h ^= *b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    format!("{h:016x}")
}

/// The skill named in a "LEIA SKILL <name> ..." log line (success lines only).
pub fn loaded_name(line: &str) -> Option<String> {
    let rest = line.strip_prefix("LEIA SKILL ")?;
    if rest.starts_with("FAIL") {
        return None;
    }
    rest.split_whitespace().next().map(String::from)
}

/// horizon__leia {"skill": name}: the index must list it at skills/<name>/skill.md, and the file must be inside skills/.
pub fn leia_skill_inner(home: Option<&Path>, name: &str) -> (Value, String) {
    let h = home.map(Path::to_path_buf).unwrap_or_else(home_dir);
    let fail = |reason: String| {
        let avail: Vec<String> = load_index(&h).into_iter().map(|e| e.name).collect();
        (json!({"content": [{"type": "text", "text": format!("LEIA SKILL FAIL: {name} {reason}. Skills: {}", avail.join(", "))}], "isError": true}),
         format!("LEIA SKILL FAIL name={} reason={reason}", one_line(name)))
    };
    if !ok_name(name) {
        return fail("is not a valid skill name".into());
    }
    let want = format!("{DIR_REL}/{name}/skill.md");
    match load_index(&h).into_iter().find(|e| e.name == name) {
        None => return fail(format!("is not in {INDEX_REL}")),
        Some(e) if e.path != want => return fail(format!("index path {} is not {want}", e.path)),
        _ => {}
    }
    let p = skill_path(&h, name);
    if let (Ok(cp), Ok(root)) = (p.canonicalize(), h.join(DIR_REL).canonicalize()) {
        if !cp.starts_with(&root) {
            return fail("resolves outside skills/".into());
        }
    }
    match fs::read(&p) {
        Ok(b) => match String::from_utf8(b) {
            Ok(text) => {
                let line = format!("LEIA SKILL {name} bytes={} fnv={}", text.len(), fnv_hex(text.as_bytes()));
                (json!({"content": [{"type": "text", "text": text}], "isError": false, "skill": name}), line)
            }
            Err(_) => fail("skill.md is not UTF-8".into()),
        },
        Err(e) => fail(format!("read {want}: {e}")),
    }
}

pub fn list_json(home: &Path) -> Value {
    let skills: Vec<Value> = load_index(home)
        .into_iter()
        .map(|e| {
            let exists = skill_path(home, &e.name).is_file();
            json!({"name": e.name, "emoji": e.emoji, "description": e.description, "path": e.path, "menu": header_line(&e.emoji, &e.name, &e.description), "exists": exists})
        })
        .collect();
    json!({"skills": skills, "index": INDEX_REL})
}

/// UTC stamp like 20261209-213000Z (std only).
pub fn stamp() -> String {
    let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0) as i64;
    let (days, sec) = (t.div_euclid(86400), t.rem_euclid(86400));
    let z = days + 719468;
    let era = z.div_euclid(146097);
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{y:04}{m:02}{d:02}-{:02}{:02}{:02}Z", sec / 3600, (sec % 3600) / 60, sec % 60)
}

fn err(code: u16, msg: String) -> (u16, Value) {
    (code, json!({"ok": false, "error": msg, "verified": false}))
}

fn write_atomic(p: &Path, data: &str) -> std::io::Result<()> {
    let tmp = p.with_file_name(format!(".{}.tmp-{}", p.file_name().and_then(|n| n.to_str()).unwrap_or("f"), std::process::id()));
    fs::write(&tmp, data.as_bytes())?;
    fs::rename(&tmp, p)
}

#[cfg(test)]
pub fn validate(name: &str, emoji: &str, description: &str, body: &str) -> Result<(), String> {
    if RESERVED.contains(&name) {
        return Err("refused: horizon-system and grok-system are the read-only defaults, not bot names".into());
    }
    if !ok_name(name) {
        return Err("name must be kebab-case: lowercase letters, digits and single hyphens, 2 to 48 characters".into());
    }
    let e = emoji.trim();
    if e.is_empty() || e.chars().any(char::is_whitespace) || e.len() > 32 || e.chars().any(|c| c.is_ascii_alphanumeric()) {
        return Err("emoji must be one emoji with no spaces".into());
    }
    let d = one_line(description);
    if d.is_empty() || d.chars().count() > 160 || d.contains('|') || d.contains(SEP.trim()) {
        return Err("description must be one line, 1 to 160 characters, without | or —".into());
    }
    if body.trim().is_empty() || body.len() > MAX_BODY {
        return Err(format!("body must be 1 to {MAX_BODY} bytes"));
    }
    Ok(())
}

/// Create skills/<name>/skill.md and append its index line; verify both, undo on any mismatch.
/// HD-81: no runtime caller any more (the wizard saves agents); kept for the skills tests only.
#[cfg(test)]
pub fn create(home: &Path, name: &str, emoji: &str, description: &str, body: &str) -> Result<Value, (u16, Value)> {
    validate(name, emoji, description, body).map_err(|e| err(400, e))?;
    let _g = LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let (emoji, description) = (emoji.trim().to_string(), one_line(description));
    let dir = home.join(DIR_REL).join(name);
    let ip = home.join(INDEX_REL);
    let old_idx = fs::read_to_string(&ip).ok();
    if dir.exists() || old_idx.as_deref().map(|t| parse_index(t).iter().any(|e| e.name == name)).unwrap_or(false) {
        return Err(err(409, format!("a bot named {name} already exists")));
    }
    let st = stamp();
    let content = format!("{}\n\n{}\n", header_line(&emoji, name, &description), body.trim_end());
    let entry = Entry { name: name.into(), emoji: emoji.clone(), description: description.clone(), path: format!("{DIR_REL}/{name}/skill.md") };
    let undo = |why: String| {
        let _ = fs::remove_file(dir.join("skill.md"));
        let _ = fs::remove_dir(&dir);
        match &old_idx {
            Some(t) => {
                let _ = fs::write(&ip, t.as_bytes());
            }
            None => {
                let _ = fs::remove_file(&ip);
            }
        }
        err(500, format!("{why}; undone"))
    };
    if let Some(t) = &old_idx {
        let bak = ip.with_file_name(format!("skill-index.md.bak.{st}-newbot"));
        fs::write(&bak, t.as_bytes()).map_err(|e| err(500, format!("backup {INDEX_REL}: {e}")))?;
    }
    fs::create_dir_all(&dir).map_err(|e| err(500, format!("mkdir skills/{name}: {e}")))?;
    if let Err(e) = fs::write(dir.join("skill.md"), content.as_bytes()) {
        return Err(undo(format!("write skill.md: {e}")));
    }
    let mut new_idx = old_idx.clone().unwrap_or_else(|| INDEX_HEAD.to_string());
    if !new_idx.ends_with('\n') {
        new_idx.push('\n');
    }
    new_idx.push_str(&index_line(&entry));
    new_idx.push('\n');
    if let Some(parent) = ip.parent() {
        let _ = fs::create_dir_all(parent);
    }
    if let Err(e) = write_atomic(&ip, &new_idx) {
        return Err(undo(format!("write {INDEX_REL}: {e}")));
    }
    let back = fs::read_to_string(dir.join("skill.md")).unwrap_or_default();
    let idx_ok = load_index(home).iter().any(|e| *e == entry);
    let (_, line) = leia_skill_inner(Some(home), name);
    if back != content || !idx_ok || !line.starts_with(&format!("LEIA SKILL {name} ")) {
        return Err(undo(format!("verify failed (file_match={} index_ok={idx_ok} leia={line})", back == content)));
    }
    Ok(json!({"ok": true, "verified": true, "name": name, "path": entry.path, "menu": header_line(&emoji, name, &description), "bytes": content.len(), "fnv": fnv_hex(content.as_bytes())}))
}

pub(crate) fn copy_tree(from: &Path, to: &Path) -> std::io::Result<Vec<PathBuf>> {
    let mut out = Vec::new();
    fs::create_dir_all(to)?;
    for ent in fs::read_dir(from)? {
        let ent = ent?;
        let ft = ent.file_type()?;
        let dst = to.join(ent.file_name());
        if ft.is_symlink() {
            return Err(std::io::Error::new(std::io::ErrorKind::Other, "symlink inside skill folder; refusing"));
        } else if ft.is_dir() {
            out.extend(copy_tree(&ent.path(), &dst)?);
        } else {
            fs::copy(ent.path(), &dst)?;
            out.push(dst);
        }
    }
    Ok(out)
}

pub(crate) fn same_tree(a: &Path, b: &Path) -> bool {
    let Ok(rd) = fs::read_dir(a) else { return false };
    for ent in rd.flatten() {
        let (pa, pb) = (ent.path(), b.join(ent.file_name()));
        let ok = if pa.is_dir() { same_tree(&pa, &pb) } else { fs::read(&pa).ok().is_some() && fs::read(&pa).ok() == fs::read(&pb).ok() };
        if !ok {
            return false;
        }
    }
    true
}

/// Delete one bot: refuse anything that is not exactly skills/<name>/ (a real folder, not a symlink); back up the folder and
/// the index to backups/skills/<name>-<stamp>/, verify the backup, remove, drop the index line, verify both are gone, and
/// restore from the backup on any mismatch.
pub fn delete(home: &Path, name: &str) -> Result<Value, (u16, Value)> {
    if !ok_name(name) {
        return Err(err(400, "refused: not a bot name (bots live only in skills/<kebab-name>/; prompts/ is never touched)".into()));
    }
    let _g = LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let root = home.join(DIR_REL);
    let dir = root.join(name);
    let md = fs::symlink_metadata(&dir).map_err(|_| err(404, format!("no bot named {name} in skills/")))?;
    if !md.is_dir() || md.file_type().is_symlink() {
        return Err(err(400, format!("refused: skills/{name} is not a plain folder")));
    }
    let (Ok(croot), Ok(cdir)) = (root.canonicalize(), dir.canonicalize()) else {
        return Err(err(500, "cannot resolve skills/".into()));
    };
    let prompts = home.join("prompts").canonicalize().ok();
    if cdir.parent() != Some(croot.as_path()) || prompts.map(|p| cdir.starts_with(&p)).unwrap_or(false) {
        return Err(err(400, "refused: path is outside skills/".into()));
    }
    let ip = home.join(INDEX_REL);
    let old_idx = fs::read_to_string(&ip).unwrap_or_default();
    let st = stamp();
    let bdir = home.join(BACKUP_REL).join(format!("{name}-{st}"));
    let bfolder = bdir.join(name);
    copy_tree(&cdir, &bfolder).map_err(|e| err(500, format!("backup failed, nothing deleted: {e}")))?;
    fs::write(bdir.join("skill-index.md"), old_idx.as_bytes()).map_err(|e| err(500, format!("index backup failed, nothing deleted: {e}")))?;
    if !same_tree(&cdir, &bfolder) || fs::read_to_string(bdir.join("skill-index.md")).ok().as_deref() != Some(old_idx.as_str()) {
        return Err(err(500, "backup verify failed, nothing deleted".into()));
    }
    let restore = |why: String| {
        let _ = copy_tree(&bfolder, &cdir);
        let _ = fs::write(&ip, old_idx.as_bytes());
        err(500, format!("{why}; restored from {}", bdir.strip_prefix(home).unwrap_or(&bdir).display()))
    };
    if let Err(e) = fs::remove_dir_all(&cdir) {
        return Err(restore(format!("remove failed: {e}")));
    }
    let kept: Vec<&str> = old_idx.lines().filter(|l| parse_index(l).first().map(|e| e.name != name).unwrap_or(true)).collect();
    let mut new_idx = kept.join("\n");
    new_idx.push('\n');
    if let Err(e) = write_atomic(&ip, &new_idx) {
        return Err(restore(format!("index write failed: {e}")));
    }
    let gone = !dir.exists();
    let idx_clean = !load_index(home).iter().any(|e| e.name == name);
    let backup_ok = bfolder.join("skill.md").is_file() || fs::read_dir(&bfolder).map(|mut r| r.next().is_some()).unwrap_or(false);
    if !gone || !idx_clean || !backup_ok {
        return Err(restore(format!("verify failed (folder_gone={gone} index_clean={idx_clean} backup_ok={backup_ok})")));
    }
    Ok(json!({"ok": true, "verified": true, "name": name, "backup": bdir.strip_prefix(home).unwrap_or(&bdir).display().to_string(), "folder_gone": gone, "index_clean": idx_clean}))
}

/// POST /horizon/skills/new {name, emoji, description, body, skills?}: HD-81 saves an agent bot (same path as /newbot).
pub fn create_json(home: &Path, v: &Value) -> Result<Value, (u16, Value)> {
    let g = |k: &str| v.get(k).and_then(|x| x.as_str()).unwrap_or("").to_string();
    let skills: Vec<String> = v.get("skills").and_then(|s| s.as_array()).map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default();
    save_agent(home, &g("name"), &g("emoji"), &g("description"), &g("body"), &skills)
}

/// HD-81: the one save path for new bots. A kebab-case name is the slug (display name in Title Case); any other name is
/// slugified and kept as the display name. Existing and reserved slugs are refused, never renamed.
pub fn save_agent(home: &Path, name: &str, emoji: &str, description: &str, body: &str, skills: &[String]) -> Result<Value, (u16, Value)> {
    let raw = name.trim();
    let (slug, display) = if crate::agents::ok_slug(raw) { (raw.to_string(), crate::agents::title_name(raw)) } else { (slugify(raw), raw.to_string()) };
    crate::agents::create(home, &slug, &display, emoji, description, body, skills)
}

/// POST /horizon/skills/delete {name, kind?}: HD-81x removes agent bots (agents/<slug>/) as well as skill bots (skills/<name>/).
pub fn delete_json(home: &Path, v: &Value) -> Result<Value, (u16, Value)> {
    delete_any(home, v.get("name").and_then(|x| x.as_str()).unwrap_or(""), v.get("kind").and_then(|x| x.as_str()).unwrap_or(""))
}

fn agent_exists(home: &Path, n: &str) -> bool {
    crate::agents::ok_slug(n) && fs::symlink_metadata(home.join(crate::agents::DIR_REL).join(n)).is_ok()
}

fn skill_exists(home: &Path, n: &str) -> bool {
    ok_name(n) && fs::symlink_metadata(home.join(DIR_REL).join(n)).is_ok()
}

/// "agent:x" / "skill:x" force the kind; a plain name means the agent bot when only agents/<x> exists, the skill bot when only
/// skills/<x> exists, and is refused as ambiguous when both do. Reserved names (horizon, zenith, the prompt defaults...) are always refused.
fn split_kind<'a>(raw: &'a str, kind: &'a str) -> (&'a str, &'a str) {
    let raw = raw.trim();
    if let Some(r) = raw.strip_prefix("agent:") { return ("agent", r.trim()); }
    if let Some(r) = raw.strip_prefix("skill:") { return ("skill", r.trim()); }
    (kind.trim(), raw)
}

pub fn delete_any(home: &Path, raw: &str, kind: &str) -> Result<Value, (u16, Value)> {
    let (k, name) = split_kind(raw, kind);
    if crate::agents::RESERVED.contains(&name) || RESERVED.contains(&name) {
        return Err(err(400, format!("refused: {} is a reserved name; horizon, zenith, the prompt defaults and other reserved names are never deleted", one_line(name))));
    }
    match k {
        "agent" => crate::agents::delete(home, name),
        "skill" => delete(home, name),
        "" => match (agent_exists(home, name), skill_exists(home, name)) {
            (true, true) => Err(err(409, format!("{} is both an agent bot and a skill bot; use agent:{} or skill:{}", one_line(name), one_line(name), one_line(name)))),
            (true, false) => crate::agents::delete(home, name),
            _ => delete(home, name),
        },
        _ => Err(err(400, "kind must be agent or skill".into())),
    }
}

// ---------- chat wizard (HD-71; HD-81 saves agents/<slug>/agent.md): agentic /newbot and /deletebot (server cards; state replayed from the history) ----------
// /newbot asks for the idea, then 2-4 follow-up questions written by the local model (one per turn), then the model drafts
// the name, emoji, description and body. A preview is shown; "yes" or "save" saves it, "cancel" stops at any point.
// The one-line form "/newbot name | emoji | description | instructions" still saves directly.

pub const FIRST_Q: &str = "Explain your general idea about what you want to do with this bot.";
pub const MIN_Q: usize = 2;
pub const MAX_Q: usize = 4;
pub const RESERVED: &[&str] = &["horizon-system", "grok-system"];
const L_IDEA: &str = "NEW BOT · IDEA";
const L_Q: &str = "NEW BOT · QUESTION";
const L_PREVIEW: &str = "NEW BOT · PREVIEW";
const L_RETRY: &str = "NEW BOT · RETRY";

/// The local model: chat messages in, assistant text out.
pub type Model<'a> = &'a dyn Fn(&Value) -> Result<String, String>;

fn msg_text(m: &Value) -> String {
    match m.get("content") {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Array(a)) => a.iter().filter_map(|p| p.get("text").and_then(|t| t.as_str())).collect::<Vec<_>>().join(" "),
        _ => String::new(),
    }
}

fn role(m: &Value) -> &str {
    m.get("role").and_then(|r| r.as_str()).unwrap_or("")
}

fn esc(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

fn unesc(s: &str) -> String {
    s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", "\"").replace("&#39;", "'").replace("&amp;", "&")
}

fn is_card(t: &str) -> bool {
    t.contains(CARD_MARK) || t.contains("NEW BOT")
}

fn is_end(t: &str) -> bool {
    t.contains(END_MARK) || t.contains("NEW BOT SAVED") || t.contains("NEW BOT CANCELLED") || t.contains("NEW BOT NOT SAVED")
}

fn card(label: &str, detail: &str, end: bool) -> String {
    format!(
        "{CARD_MARK}{}<span style=\"color:#78824b;font-weight:700;font-style:normal;font-size:11px;\">{}</span><br><span class=\"hz-detail\">{}</span>",
        if end { END_MARK } else { "" },
        esc(label),
        detail
    )
}

const B64: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

pub fn b64e(data: &[u8]) -> String {
    let mut out = String::new();
    for ch in data.chunks(3) {
        let b = [ch[0], *ch.get(1).unwrap_or(&0), *ch.get(2).unwrap_or(&0)];
        let n = ((b[0] as u32) << 16) | ((b[1] as u32) << 8) | b[2] as u32;
        for i in 0..4 {
            if i <= ch.len() {
                out.push(B64[((n >> (18 - 6 * i)) & 63) as usize] as char);
            } else {
                out.push('=');
            }
        }
    }
    out
}

pub fn b64d(s: &str) -> Option<Vec<u8>> {
    let mut out = Vec::new();
    let mut buf = 0u32;
    let mut bits = 0;
    for c in s.bytes() {
        if c == b'=' {
            break;
        }
        let v = B64.iter().position(|x| *x == c)? as u32;
        buf = (buf << 6) | v;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((buf >> bits) as u8);
            buf &= (1 << bits) - 1;
        }
    }
    Some(out)
}

fn hidden(tag: &str, v: &str) -> String {
    format!("<!--hz-{tag}:{}-->", b64e(v.as_bytes()))
}

fn read_hidden(t: &str, tag: &str) -> Option<String> {
    let pre = format!("<!--hz-{tag}:");
    let i = t.find(&pre)? + pre.len();
    let j = t[i..].find("-->")? + i;
    String::from_utf8(b64d(&t[i..j])?).ok()
}

fn strip_tags(s: &str) -> String {
    let mut out = String::new();
    let mut inside = false;
    for c in s.chars() {
        match c {
            '<' => inside = true,
            '>' => inside = false,
            _ if !inside => out.push(c),
            _ => {}
        }
    }
    unesc(&out)
}

/// Content words of a text (lowercase, 4+ letters, a few stopwords dropped), for the "follow-up relates to the idea" check.
pub fn keywords(s: &str) -> Vec<String> {
    const STOP: &[&str] = &["that", "this", "with", "from", "into", "about", "what", "want", "would", "will", "should", "could", "your", "them", "they", "their", "have", "some", "like", "just", "also", "bot", "make", "when", "then", "than", "there", "here", "which", "while", "help", "helps"];
    let mut v: Vec<String> = s
        .to_lowercase()
        .split(|c: char| !c.is_alphanumeric())
        .filter(|w| w.chars().count() >= 4 && !STOP.contains(w))
        .map(String::from)
        .collect();
    v.dedup();
    v
}

fn relates(q: &str, idea: &str) -> bool {
    let ql = q.to_lowercase();
    keywords(idea).iter().any(|k| ql.contains(k.as_str()) || (k.len() > 5 && ql.contains(&k[..k.len() - 1])))
}

/// First JSON object in a model reply (tolerates think blocks, code fences and chatter around it).
pub fn json_in(reply: &str) -> Option<Value> {
    let mut t = reply.to_string();
    if let Some(i) = t.rfind("</think>") {
        t = t[i + 8..].to_string();
    }
    let t = t.replace("```json", "").replace("```", "");
    let s = t.find('{')?;
    let e = t.rfind('}')?;
    if e <= s {
        return None;
    }
    serde_json::from_str(&t[s..=e]).ok()
}

/// kebab-case form of any text (may be empty or invalid; callers check). Reserved prompt names become <x>-helper.
fn slugify(raw: &str) -> String {
    let mut s = String::new();
    for c in raw.trim().to_lowercase().chars() {
        if c.is_ascii_lowercase() || c.is_ascii_digit() {
            s.push(c);
        } else if !s.ends_with('-') {
            s.push('-');
        }
    }
    let mut s = s.trim_matches('-').to_string();
    for r in RESERVED {
        s = s.replace(r, &format!("{}-helper", r.split('-').next().unwrap_or("x")));
    }
    if s.len() > 40 {
        s = s[..40].trim_end_matches('-').to_string();
        if let Some(i) = s.rfind('-') {
            if i >= 8 {
                s.truncate(i);
            }
        }
    }
    s
}

/// A safe kebab-case slug from the model's suggestion; never reserved; unique inside agents/ (adds -2..-9). HD-81: agents/, not skills/.
pub fn derive_name(home: &Path, raw: &str) -> Option<String> {
    let s = slugify(raw);
    if !ok_name(&s) || !crate::agents::ok_slug(&s) {
        return None;
    }
    let free = |n: &str| !crate::agents::RESERVED.contains(&n) && fs::symlink_metadata(home.join(crate::agents::DIR_REL).join(n)).is_err();
    if free(&s) {
        return Some(s);
    }
    (2..=9).map(|i| format!("{s}-{i}")).find(|n| ok_name(n) && free(n))
}

pub fn emoji_ok(e: &str) -> bool {
    let e = e.trim();
    !e.is_empty() && !e.chars().any(char::is_whitespace) && e.len() <= 32 && !e.chars().any(|c| c.is_ascii())
}

fn clean_desc(d: &str) -> String {
    let d = one_line(d).replace('|', "/").replace('—', "-");
    d.chars().take(160).collect::<String>().trim().to_string()
}

#[derive(Clone, Debug, PartialEq)]
pub struct Draft {
    pub name: String,
    pub emoji: String,
    pub description: String,
    pub body: String,
    pub skills: Vec<String>,
}

impl Draft {
    fn to_json(&self) -> String {
        json!({"name": self.name, "emoji": self.emoji, "description": self.description, "body": self.body, "skills": self.skills}).to_string()
    }
    fn from_json(s: &str) -> Option<Draft> {
        let v: Value = serde_json::from_str(s).ok()?;
        let g = |k: &str| v.get(k).and_then(|x| x.as_str()).map(String::from);
        let skills = v.get("skills").and_then(|s| s.as_array()).map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default();
        Some(Draft { name: g("name")?, emoji: g("emoji")?, description: g("description")?, body: g("body")?, skills })
    }
}

fn transcript(idea: &str, qa: &[(String, String)]) -> String {
    let mut t = format!("Idea: {idea}\n");
    for (i, (q, a)) in qa.iter().enumerate() {
        t.push_str(&format!("Q{}: {q}\nA{}: {a}\n", i + 1, i + 1));
    }
    t
}

/// Ask the model for the next follow-up question. Ok(None) means the model says it knows enough (only allowed after MIN_Q).
pub fn next_question(model: Model, idea: &str, qa: &[(String, String)]) -> Result<Option<String>, String> {
    let allow_done = qa.len() >= MIN_Q;
    let kw = keywords(idea);
    let mut sys = String::from("You help Blake design a new Horizon bot. A bot is an agent: a system prompt (written instructions) the assistant follows when Blake picks that bot. Ask exactly ONE short follow-up question (under 25 words) that helps write the bot's instructions, aligned with Blake's idea. Use at least one key word from the idea in the question. Do not repeat earlier questions. Never ask for a name, an emoji or a file name. Reply with JSON only: {\"question\": \"...\"}");
    if allow_done {
        sys.push_str(" If the answers so far are already enough to write good instructions, reply {\"done\": true} instead.");
    }
    for attempt in 0..2 {
        let mut user = transcript(idea, qa);
        if attempt == 1 {
            user.push_str(&format!("\nYour last reply was not usable. Reply with JSON only, and use one of these words from the idea: {}.", kw.iter().take(8).cloned().collect::<Vec<_>>().join(", ")));
        }
        let reply = model(&json!([{"role": "system", "content": sys}, {"role": "user", "content": user}]))?;
        let Some(v) = json_in(&reply) else { continue };
        if allow_done && v.get("done").and_then(|d| d.as_bool()) == Some(true) {
            return Ok(None);
        }
        if let Some(q) = v.get("question").and_then(|q| q.as_str()).map(one_line).filter(|q| !q.is_empty()) {
            if relates(&q, idea) || attempt == 1 {
                return Ok(Some(q.chars().take(300).collect()));
            }
        }
    }
    Err("the local model did not give a usable question".into())
}

/// Ask the model to draft the bot. Returns the draft and whether every field came straight from the model.
pub fn draft_bot(model: Model, home: &Path, idea: &str, qa: &[(String, String)]) -> Result<Draft, String> {
    let sys = "You write a Horizon bot (an agent: its system prompt) from Blake's idea and answers. Reply with JSON only, no other text: {\"name\": \"2 to 4 lowercase words joined by hyphens, saying what the bot does\", \"emoji\": \"one emoji that fits\", \"description\": \"one line under 120 characters, no | characters\", \"body\": \"the full instructions in plain text, 12 to 40 lines: the bot's role, what it asks the user, the steps it follows, its output format and its limits\"}";
    let mut last = String::from("no reply");
    for attempt in 0..2 {
        let mut user = transcript(idea, qa);
        if attempt == 1 {
            user.push_str(&format!("\nYour last reply was not usable ({last}). Reply with the JSON object only."));
        }
        let reply = model(&json!([{"role": "system", "content": sys}, {"role": "user", "content": user}]))?;
        let Some(v) = json_in(&reply) else {
            last = "not JSON".into();
            continue;
        };
        let g = |k: &str| v.get(k).and_then(|x| x.as_str()).unwrap_or("").to_string();
        let Some(name) = derive_name(home, &g("name")) else {
            last = "name not usable".into();
            continue;
        };
        let emoji = g("emoji").trim().to_string();
        if !emoji_ok(&emoji) {
            last = "emoji not a single emoji".into();
            continue;
        }
        let description = clean_desc(&g("description"));
        let body = g("body").trim().to_string();
        if description.is_empty() || body.is_empty() || body.len() > MAX_BODY {
            last = "description or body missing".into();
            continue;
        }
        // HD-81: skills only when the draft clearly names existing ones (its "skills" list or a skill name in the body).
        let known: Vec<String> = load_index(home).into_iter().map(|e| e.name).collect();
        let listed: Vec<String> = v.get("skills").and_then(|s| s.as_array()).map(|a| a.iter().filter_map(|x| x.as_str().map(|s| s.trim().to_string())).collect()).unwrap_or_default();
        let skills: Vec<String> = known.iter().filter(|k| listed.contains(k) || body.contains(k.as_str())).cloned().collect();
        if crate::agents::check_new(home, &name, &crate::agents::title_name(&name), &emoji, &description, &body, &skills).is_err() {
            last = "draft failed validation".into();
            continue;
        }
        return Ok(Draft { name, emoji, description, body, skills });
    }
    Err(format!("the local model did not give a usable draft ({last})"))
}

#[derive(Clone, Debug, PartialEq)]
enum Kind {
    Idea,
    Question(String),
    Preview(Option<Draft>),
    Retry,
}

fn classify(t: &str) -> Option<Kind> {
    if t.contains(L_IDEA) {
        Some(Kind::Idea)
    } else if t.contains(L_Q) {
        let q = read_hidden(t, "q").unwrap_or_else(|| {
            let s = strip_tags(t);
            s.split("Q: ").nth(1).map(|x| x.split("Type cancel").next().unwrap_or(x).trim().to_string()).unwrap_or_default()
        });
        Some(Kind::Question(q))
    } else if t.contains(L_PREVIEW) {
        Some(Kind::Preview(read_hidden(t, "draft").and_then(|d| Draft::from_json(&d))))
    } else if t.contains(L_RETRY) {
        Some(Kind::Retry)
    } else {
        None
    }
}

fn idea_card() -> (String, String) {
    ("newbot ask-idea".into(), card(L_IDEA, &format!("{FIRST_Q}<br>Type cancel to stop. (One line also works: /newbot name | emoji | description | instructions)"), false))
}

fn question_card(n: usize, q: &str) -> (String, String) {
    (format!("newbot followup{n}"), format!("{}{}", card(&format!("{L_Q} {n}"), &format!("Q: {}<br>Type cancel to stop.", esc(q)), false), hidden("q", q)))
}

fn retry_card(why: &str) -> (String, String) {
    ("newbot retry".into(), card(L_RETRY, &format!("The local model did not answer well ({}). Send any message to try again, or type cancel.", esc(why)), false))
}

fn summary(body: &str) -> String {
    let lines = body.lines().count();
    let head: String = body.lines().filter(|l| !l.trim().is_empty()).take(3).collect::<Vec<_>>().join(" / ");
    let head: String = head.chars().take(280).collect();
    format!("{head}{} ({lines} lines, {} characters)", if body.chars().count() > 280 { "…" } else { "" }, body.chars().count())
}

fn preview_card(home: &Path, d: &Draft, note: &str) -> (String, String) {
    let detail = format!(
        "{}Name: <b style=\"color:#c2c2b0;\">{}</b><br>Emoji: {}<br>Description: {}<br>Bot row: {}<br>Saved as: {}/{}/agent.md (backend local, model {}, skills: {}; the Horizon answer frame is added to the instructions)<br>Body: {}<br><br>Type yes or save to save it, or cancel.",
        if note.is_empty() { String::new() } else { format!("{}<br>", esc(note)) },
        esc(&d.name),
        esc(&d.emoji),
        esc(&d.description),
        esc(&format!("{} {} \u{2014} {}", d.emoji, crate::agents::title_name(&d.name), d.description)),
        crate::agents::DIR_REL,
        esc(&d.name),
        esc(&crate::agents::local_model(home)),
        if d.skills.is_empty() { "none".to_string() } else { esc(&d.skills.join(", ")) },
        esc(&summary(&d.body))
    );
    (format!("newbot preview name={} source=model", d.name), format!("{}{}", card(L_PREVIEW, &detail, false), hidden("draft", &d.to_json())))
}

/// Some((log kind, card html)) when the last user message is /newbot, /deletebot, or an answer inside an open /newbot session.
pub fn route(body: &Value, home: &Path, model: Model) -> Option<(String, String)> {
    let msgs = body.get("messages")?.as_array()?;
    let last_user = msgs.iter().rposition(|m| role(m) == "user")?;
    let text = msg_text(&msgs[last_user]);
    let t = text.trim();
    if t == "/deletebot" || t.starts_with("/deletebot ") {
        return Some(delete_card(home, t["/deletebot".len()..].trim()));
    }
    if t.starts_with("/newbot ") {
        let parts: Vec<&str> = t["/newbot ".len()..].splitn(4, '|').map(str::trim).collect();
        if parts.len() == 4 {
            return Some(save_card(home, parts[0], parts[1], parts[2], parts[3], &[]));
        }
        return Some(idea_card());
    }
    if t.starts_with('/') && t != "/newbot" {
        return None;
    }
    let start = msgs.iter().rposition(|m| role(m) == "user" && msg_text(m).trim() == "/newbot")?;
    if start == last_user {
        return Some(idea_card());
    }
    let after = &msgs[start + 1..=last_user];
    if after.iter().any(|m| role(m) == "assistant" && (is_end(&msg_text(m)) || !is_card(&msg_text(m)))) {
        return None;
    }
    if t.eq_ignore_ascii_case("cancel") || t.eq_ignore_ascii_case("cancel.") {
        return Some(("newbot cancel".into(), card("NEW BOT CANCELLED", "Nothing was saved.", true)));
    }
    // Replay: pair each card with the user reply that follows it.
    let mut idea = String::new();
    let mut qa: Vec<(String, String)> = Vec::new();
    let mut last: Option<Kind> = None;
    for m in after {
        match role(m) {
            "assistant" => last = classify(&msg_text(m)),
            "user" => {
                let a = msg_text(m).trim().to_string();
                match &last {
                    Some(Kind::Idea) => idea = a,
                    Some(Kind::Question(q)) => qa.push((q.clone(), a)),
                    _ => {}
                }
            }
            _ => {}
        }
    }
    let last = last?;
    if idea.is_empty() {
        return Some(idea_card());
    }
    if let Kind::Preview(d) = &last {
        let yes = matches!(t.to_ascii_lowercase().trim_end_matches(['.', '!']), "yes" | "save" | "y" | "yes, save" | "yes save");
        return Some(match (yes, d) {
            (true, Some(d)) => save_card(home, &d.name, &d.emoji, &d.description, &d.body, &d.skills),
            (true, None) => match draft_bot(model, home, &idea, &qa) {
                Ok(d) => preview_card(home, &d, "The earlier draft was not in the history, so here is a fresh one."),
                Err(e) => retry_card(&e),
            },
            (false, Some(d)) => preview_card(home, d, "Not saved yet."),
            (false, None) => retry_card("draft missing"),
        });
    }
    let n = qa.len();
    if n < MAX_Q {
        match next_question(model, &idea, &qa) {
            Ok(Some(q)) => return Some(question_card(n + 1, &q)),
            Ok(None) => {}
            Err(e) => return Some(retry_card(&e)),
        }
    }
    Some(match draft_bot(model, home, &idea, &qa) {
        Ok(d) => preview_card(home, &d, ""),
        Err(e) => retry_card(&e),
    })
}

fn save_card(home: &Path, name: &str, emoji: &str, description: &str, body: &str, skills: &[String]) -> (String, String) {
    match save_agent(home, name, emoji, description, body, skills) {
        Ok(v) => (
            format!("newbot saved {}", v["slug"].as_str().unwrap_or("")),
            card(
                "NEW BOT SAVED",
                &format!(
                    "{}<br>Saved agent bot {} (backend local, model {}). It is in the Bot row menu and the chat-list Bots now; pick it there to chat with it.",
                    esc(v["menu"].as_str().unwrap_or("")),
                    esc(v["path"].as_str().unwrap_or("")),
                    esc(v["model"].as_str().unwrap_or(""))
                ),
                true,
            ),
        ),
        Err((_, v)) => (format!("newbot fail {}", one_line(name)), card("NEW BOT NOT SAVED", &esc(v["error"].as_str().unwrap_or("error")), true)),
    }
}

fn delete_card(home: &Path, arg: &str) -> (String, String) {
    let mut it = arg.split_whitespace();
    let name = it.next().unwrap_or("");
    let confirm = it.next() == Some("confirm");
    if name.is_empty() {
        let (agents, _) = crate::agents::load_all(home);
        let mut list: Vec<String> = agents.iter().filter(|a| !crate::agents::RESERVED.contains(&a.slug.as_str())).map(|a| format!("agent:{} \u{2014} {}", esc(&a.slug), esc(&a.display()))).collect();
        list.extend(load_index(home).iter().map(|e| format!("skill:{} \u{2014} {}", esc(&e.name), esc(&header_line(&e.emoji, &e.name, &e.description)))));
        let body = if list.is_empty() { "No bots yet.".to_string() } else { list.join("<br>") };
        return ("deletebot list".into(), card("DELETE BOT", &format!("{body}<br><br>Type /deletebot name to delete one (agent bots live in agents/, skill bots in skills/). Horizon, Zenith and the defaults in prompts/ are never deleted."), true));
    }
    let (k, bare) = split_kind(name, "");
    if crate::agents::RESERVED.contains(&bare) || RESERVED.contains(&bare) {
        return (format!("deletebot refused {}", one_line(name)), card("DELETE BOT REFUSED", &format!("{} is a reserved name (Horizon, Zenith, the prompt defaults and other reserved names are never deleted). Nothing was deleted.", esc(bare)), true));
    }
    if !confirm {
        let (a, s) = (agent_exists(home, bare), skill_exists(home, bare));
        let (kind, folder, back) = match (k, a, s) {
            ("agent", true, _) | ("", true, false) => ("agent", crate::agents::DIR_REL, crate::agents::BACKUP_REL),
            ("skill", _, true) | ("", false, true) => ("skill", DIR_REL, BACKUP_REL),
            ("", true, true) => return (format!("deletebot refused {}", one_line(name)), card("DELETE BOT REFUSED", &format!("{} is both an agent bot and a skill bot. Type /deletebot agent:{} or /deletebot skill:{}. Nothing was deleted.", esc(bare), esc(bare), esc(bare)), true)),
            _ => return (format!("deletebot refused {}", one_line(name)), card("DELETE BOT REFUSED", &format!("{} is not a bot in agents/ or skills/. Nothing was deleted.", esc(bare)), true)),
        };
        return (format!("deletebot ask {name}"), card("DELETE BOT", &format!("Delete the {kind} bot {} ({folder}/{}/)? It is backed up to {back}/{}-&lt;stamp&gt;/ first. Type /deletebot {} confirm to go ahead.", esc(bare), esc(bare), esc(bare), esc(name)), true));
    }
    match delete_any(home, name, "") {
        Ok(v) => {
            let agent = v["kind"] == "agent";
            let what = if agent { format!("Removed agents/{}. It is gone from the Bot row menu and the chat-list Bots.", esc(bare)) } else { format!("Removed skills/{} and its index line.", esc(bare)) };
            (format!("deletebot deleted {bare} backup={}", v["backup"].as_str().unwrap_or("")), card("BOT DELETED", &format!("{what} Backup: {}", esc(v["backup"].as_str().unwrap_or(""))), true))
        }
        Err((_, v)) => (format!("deletebot fail {}", one_line(name)), card("DELETE BOT FAILED", &esc(v["error"].as_str().unwrap_or("error")), true)),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    fn tmp_home(tag: &str) -> PathBuf {
        let h = std::env::temp_dir().join(format!("hz-skills71-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&h);
        fs::create_dir_all(h.join("prompts")).unwrap();
        fs::create_dir_all(h.join("media/leia")).unwrap();
        fs::write(h.join("prompts/horizon-system.txt"), "QWEN DEFAULT\n").unwrap();
        fs::write(h.join("prompts/grok-system.txt"), "GROK DEFAULT\n").unwrap();
        fs::create_dir_all(h.join("agents/horizon")).unwrap();
        fs::write(h.join("agents/horizon/agent.md"), "---\nname: Horizon\nemoji: 🌅\nslug: horizon\nbackend: local\nmodel: Qwen-Wizard-Model\nskills: []\ndescription: Qwen\n---\nHORIZON\n").unwrap();
        h
    }

    fn no_model(_: &Value) -> Result<String, String> {
        Err("no model in this test".into())
    }

    #[test]
    fn names_and_header() {
        assert!(ok_name("horizon-console") && ok_name("a1"));
        for bad in ["", "x", "Horizon", "a_b", "../prompts", "horizon-system.txt", "-a", "a-", "a--b", "a/b"] {
            assert!(!ok_name(bad), "{bad}");
        }
        assert!(validate("horizon-system", "🧪", "d", "b").is_err() && validate("grok-system", "🧪", "d", "b").is_err());
        let h = header_line("🛰️", "horizon-console", "house style");
        assert_eq!(parse_header(&h), Some(("🛰️".into(), "horizon-console".into(), "house style".into())));
        assert_eq!(loaded_name("LEIA SKILL abc bytes=3 fnv=1 us=2"), Some("abc".into()));
        assert_eq!(loaded_name("LEIA SKILL FAIL name=abc reason=x"), None);
        assert_eq!(stamp().len(), 16);
        for s in ["", "a", "hello wörld", "{\"x\":1}🧭"] {
            assert_eq!(b64d(&b64e(s.as_bytes())).unwrap(), s.as_bytes());
        }
    }

    #[test]
    fn derive_name_is_safe_and_unique() {
        let h = tmp_home("dn");
        assert_eq!(derive_name(&h, "Trail Planner!").as_deref(), Some("trail-planner"));
        assert_eq!(derive_name(&h, "horizon-system").as_deref(), Some("horizon-helper"));
        assert_eq!(derive_name(&h, "../grok-system").as_deref(), Some("grok-helper"));
        assert_eq!(derive_name(&h, "!!"), None);
        fs::create_dir_all(h.join("agents/trail-planner")).unwrap();
        assert_eq!(derive_name(&h, "trail planner").as_deref(), Some("trail-planner-2"));
        assert_eq!(derive_name(&h, "Horizon").as_deref(), Some("horizon-2"), "reserved agent slugs are never taken");
        assert_eq!(derive_name(&h, "zenith").as_deref(), Some("zenith-2"));
        assert!(emoji_ok("🥾") && !emoji_ok(":boot:") && !emoji_ok("🥾 🧭") && !emoji_ok(""));
        let _ = fs::remove_dir_all(&h);
    }

    #[test]
    fn create_load_delete_roundtrip() {
        let h = tmp_home("rt");
        let v = create(&h, "test-bot", "🧪", "a test bot", "Body line.\nSecond.").unwrap();
        assert_eq!(v["path"], "skills/test-bot/skill.md");
        let disk = fs::read_to_string(h.join("skills/test-bot/skill.md")).unwrap();
        assert_eq!(disk, "🧪 test-bot — a test bot\n\nBody line.\nSecond.\n");
        let (r, line) = leia_skill_inner(Some(&h), "test-bot");
        assert_eq!(r["content"][0]["text"].as_str().unwrap(), disk);
        assert!(line.starts_with("LEIA SKILL test-bot bytes="));
        let d = delete(&h, "test-bot").unwrap();
        assert!(!h.join("skills/test-bot").exists() && load_index(&h).is_empty());
        assert_eq!(fs::read_to_string(h.join(d["backup"].as_str().unwrap()).join("test-bot/skill.md")).unwrap(), disk);
        assert_eq!(fs::read_to_string(h.join("prompts/horizon-system.txt")).unwrap(), "QWEN DEFAULT\n");
        let _ = fs::remove_dir_all(&h);
    }

    #[test]
    fn delete_refuses_outside_skills() {
        let h = tmp_home("ref");
        for bad in ["../prompts", "prompts", "horizon-system.txt", "grok-system.txt", "", "/etc"] {
            let e = delete(&h, bad).unwrap_err();
            assert!(e.0 == 400 || e.0 == 404, "{bad}: {}", e.0);
        }
        fs::create_dir_all(h.join("skills")).unwrap();
        #[cfg(unix)]
        std::os::unix::fs::symlink(h.join("prompts"), h.join("skills/sneaky")).unwrap();
        #[cfg(unix)]
        assert_eq!(delete(&h, "sneaky").unwrap_err().0, 400);
        assert!(h.join("prompts/horizon-system.txt").is_file());
        let _ = fs::remove_dir_all(&h);
    }

    /// A fake local model: follow-up questions reuse words from the idea; the draft returns a fixed bot.
    fn fake(calls: &RefCell<Vec<String>>) -> impl Fn(&Value) -> Result<String, String> + '_ {
        move |m: &Value| {
            let sys = m[0]["content"].as_str().unwrap_or("").to_string();
            let user = m[1]["content"].as_str().unwrap_or("").to_string();
            calls.borrow_mut().push(sys.chars().take(30).collect());
            if sys.contains("Ask exactly ONE") {
                let n = user.matches("\nQ").count();
                if n >= 3 {
                    return Ok("{\"done\": true}".into());
                }
                return Ok(format!("<think>hmm</think>```json\n{{\"question\": \"Which hiking difficulty do you want, question {}?\"}}\n```", n + 1));
            }
            Ok("Here: {\"name\": \"Seattle Hike Planner\", \"emoji\": \"🥾\", \"description\": \"Plans weekend hikes | with gear lists\", \"body\": \"You plan weekend hikes.\\nAsk about difficulty.\\nCheck trail weather.\"}".into())
        }
    }

    fn post(h: &Path, msgs: &[Value], model: Model) -> (String, String) {
        route(&json!({"messages": msgs}), h, model).expect("routed")
    }

    #[test]
    fn agentic_wizard_end_to_end() {
        let h = tmp_home("wiz");
        let calls = RefCell::new(Vec::new());
        let f = fake(&calls);
        let u = |t: &str| json!({"role": "user", "content": t});
        let a = |t: &str| json!({"role": "assistant", "content": t});
        let mut msgs = vec![u("/newbot")];
        let (k, html) = post(&h, &msgs, &f);
        assert_eq!(k, "newbot ask-idea");
        assert!(html.contains(FIRST_Q));
        assert!(calls.borrow().is_empty(), "no model call before the idea");
        msgs.push(a(&html));
        msgs.push(u("Plan weekend hiking trips around Seattle with trail weather and a gear checklist"));
        let mut followups = Vec::new();
        let answers = ["moderate", "day hikes", "two adults and a dog", "short lists"];
        let mut i = 0;
        let preview = loop {
            let (k, html) = post(&h, &msgs, &f);
            if k.starts_with("newbot followup") {
                let q = classify(&html).unwrap();
                let Kind::Question(q) = q else { panic!() };
                assert!(!q.is_empty() && relates(&q, "Plan weekend hiking trips"));
                followups.push(q);
                msgs.push(a(&html));
                msgs.push(u(answers[i]));
                i += 1;
                continue;
            }
            assert!(k.starts_with("newbot preview name=seattle-hike-planner source=model"), "{k}");
            break html;
        };
        assert!(followups.len() >= MIN_Q && followups.len() <= MAX_Q, "{}", followups.len());
        assert!(preview.contains("seattle-hike-planner") && preview.contains("🥾") && preview.contains("Plans weekend hikes / with gear lists"));
        msgs.push(a(&preview));
        msgs.push(u("maybe"));
        let (k, again) = post(&h, &msgs, &f);
        assert!(k.starts_with("newbot preview") && again.contains("Not saved yet"));
        assert!(preview.contains("agents/seattle-hike-planner/agent.md") && preview.contains("Seattle Hike Planner") && preview.contains("Qwen-Wizard-Model"));
        assert!(!h.join("agents/seattle-hike-planner").exists());
        msgs.push(a(&again));
        msgs.push(u("yes"));
        let (k, saved) = post(&h, &msgs, &f);
        assert_eq!(k, "newbot saved seattle-hike-planner");
        assert!(saved.contains("NEW BOT SAVED") && saved.contains("agents/seattle-hike-planner/agent.md") && saved.contains("Bot row"));
        assert!(!saved.contains("skill-index") && !saved.contains("horizon__leia"));
        let disk = fs::read_to_string(h.join("agents/seattle-hike-planner/agent.md")).unwrap();
        assert!(disk.starts_with("---\nname: Seattle Hike Planner\nemoji: 🥾\nslug: seattle-hike-planner\nbackend: local\nmodel: Qwen-Wizard-Model\nskills: []\ndescription: Plans weekend hikes / with gear lists\n---\nYou plan weekend hikes.\nAsk about difficulty.\nCheck trail weather.\n<IDENTITY>\nYou are Seattle Hike Planner, a Horizon bot: Qwen-Wizard-Model"));
        assert!(disk.contains("<FRAME>") && disk.contains("<CLOSING>") && disk.contains("STUDIO // M1 MAX") && disk.ends_with("</CODE>\n"));
        assert!(preview.contains("answer frame"));
        let j = crate::agents::list_json(&h);
        assert!(j["agents"].as_array().unwrap().iter().any(|x| x["slug"] == "seattle-hike-planner" && x["label"] == "🥾 Seattle Hike Planner" && x["model_id"] == "Qwen-Wizard-Model"));
        assert!(!h.join("skills").exists(), "the wizard no longer writes skills/");
        assert!(!h.join(INDEX_REL).exists(), "the wizard no longer writes the skill index");
        msgs.push(a(&saved));
        msgs.push(u("thanks"));
        assert!(route(&json!({"messages": msgs}), &h, &f).is_none(), "session closed after save");
        let _ = fs::remove_dir_all(&h);
    }

    #[test]
    fn cancel_retry_oneline_and_delete() {
        let h = tmp_home("misc");
        let u = |t: &str| json!({"role": "user", "content": t});
        let a = |t: &str| json!({"role": "assistant", "content": t});
        let (_, idea) = post(&h, &[u("/newbot")], &no_model);
        let (k, _) = post(&h, &[u("/newbot"), a(&idea), u("cancel")], &no_model);
        assert_eq!(k, "newbot cancel");
        let (k, retry) = post(&h, &[u("/newbot"), a(&idea), u("a bot for trail weather")], &no_model);
        assert_eq!(k, "newbot retry");
        assert!(retry.contains("NEW BOT · RETRY"));
        let calls = RefCell::new(Vec::new());
        let f = fake(&calls);
        let (k, _) = post(&h, &[u("/newbot"), a(&idea), u("a bot for trail weather"), a(&retry), u("again")], &f);
        assert_eq!(k, "newbot followup1");
        let (k, _) = post(&h, &[u("/newbot one-line | 🧪 | one liner | body")], &no_model);
        assert_eq!(k, "newbot saved one-line");
        assert!(crate::agents::find(&h, "one-line").map(|a| a.name == "One Line" && a.body.starts_with("body\n<IDENTITY>\n") && a.body.contains("<FRAME>")).unwrap_or(false));
        let (k, _) = post(&h, &[u("/newbot Trail Buddy | 🥾 | hikes | You plan hikes.")], &no_model);
        assert_eq!(k, "newbot saved trail-buddy");
        assert_eq!(crate::agents::find(&h, "trail-buddy").unwrap().name, "Trail Buddy");
        for bad in ["horizon-system", "horizon", "zenith", "one-line"] {
            let (k, html) = post(&h, &[u(&format!("/newbot {bad} | 🧪 | sneaky | body"))], &no_model);
            assert!(k.starts_with("newbot fail") && html.contains("NEW BOT NOT SAVED"), "{bad}: {k}");
        }
        assert!(!h.join("skills").exists() && !h.join(INDEX_REL).exists());
        let v = create_json(&h, &json!({"name": "http-bot", "emoji": "🧪", "description": "via POST", "body": "b"})).unwrap();
        assert_eq!(v["path"], "agents/http-bot/agent.md");
        assert_eq!(create_json(&h, &json!({"name": "http-bot", "emoji": "🧪", "description": "again", "body": "b"})).unwrap_err().0, 409);
        assert!(!h.join("skills").exists());
        // HD-81x: /deletebot removes agent bots (agents/<slug>/) and still removes skill bots (skills/<name>/).
        let (k, html) = post(&h, &[u("/deletebot one-line")], &no_model);
        assert_eq!(k, "deletebot ask one-line");
        assert!(html.contains("agent bot") && html.contains("backups/agents/one-line-"));
        assert!(h.join("agents/one-line/agent.md").is_file(), "asking deletes nothing");
        let (k, html) = post(&h, &[u("/deletebot one-line confirm")], &no_model);
        assert!(k.starts_with("deletebot deleted one-line backup=backups/agents/one-line-"), "{k}");
        assert!(html.contains("BOT DELETED") && html.contains("Bot row menu"));
        assert!(!h.join("agents/one-line").exists() && !crate::agents::list_json(&h)["agents"].as_array().unwrap().iter().any(|a| a["slug"] == "one-line"));
        for bad in ["horizon", "zenith", "horizon-system", "grok-system", "prompts", "../prompts", "agent:horizon", "agent:zenith", "skill:horizon", "agent:../prompts"] {
            let (k, html) = post(&h, &[u(&format!("/deletebot {bad} confirm"))], &no_model);
            assert!(k.starts_with("deletebot fail") || k.starts_with("deletebot refused"), "{bad}: {k}");
            assert!(html.contains("DELETE BOT REFUSED") || html.contains("DELETE BOT FAILED"), "{bad}");
            let (k, _) = post(&h, &[u(&format!("/deletebot {bad}"))], &no_model);
            assert!(k.starts_with("deletebot refused"), "{bad}: {k}");
        }
        assert!(h.join("agents/horizon/agent.md").is_file() && h.join("prompts/horizon-system.txt").is_file() && h.join("prompts/grok-system.txt").is_file());
        // a skill bot still deletes exactly as before; a name that is both gets a clear question, not a guess
        create(&h, "one-line", "🧪", "one liner", "body").unwrap();
        let (k, _) = post(&h, &[u("/deletebot one-line")], &no_model);
        assert_eq!(k, "deletebot ask one-line");
        let (k, _) = post(&h, &[u("/newbot one-line | 🧪 | agent twin | body")], &no_model);
        assert_eq!(k, "newbot saved one-line");
        let (k, html) = post(&h, &[u("/deletebot one-line")], &no_model);
        assert!(k.starts_with("deletebot refused") && html.contains("agent:one-line") && html.contains("skill:one-line"), "{k}");
        let (k, _) = post(&h, &[u("/deletebot one-line confirm")], &no_model);
        assert!(k.starts_with("deletebot fail"));
        assert!(h.join("agents/one-line").exists() && h.join("skills/one-line").exists());
        let (k, _) = post(&h, &[u("/deletebot agent:one-line confirm")], &no_model);
        assert!(k.starts_with("deletebot deleted one-line backup=backups/agents/"), "{k}");
        assert!(h.join("skills/one-line/skill.md").is_file());
        let (k, _) = post(&h, &[u("/deletebot skill:one-line confirm")], &no_model);
        assert!(k.starts_with("deletebot deleted one-line backup=backups/skills/one-line-"), "{k}");
        assert!(!h.join("skills/one-line").exists());
        let v = create_json(&h, &json!({"name": "http-bot", "emoji": "🧪", "description": "via POST", "body": "b"})).unwrap_or_else(|_| json!({"slug": "http-bot"}));
        let _ = v;
        let d = delete_json(&h, &json!({"name": "http-bot"})).unwrap();
        assert_eq!(d["kind"], "agent");
        assert_eq!(delete_json(&h, &json!({"name": "horizon"})).unwrap_err().0, 400);
        assert_eq!(delete_json(&h, &json!({"name": "zenith", "kind": "agent"})).unwrap_err().0, 400);
        assert_eq!(delete_json(&h, &json!({"name": "x1", "kind": "other"})).unwrap_err().0, 400);
        let (k, _) = post(&h, &[u("/deletebot ../prompts confirm")], &no_model);
        assert!(k.starts_with("deletebot fail"));
        assert!(route(&json!({"messages": [u("plain chat")]}), &h, &no_model).is_none());
        assert!(route(&json!({"messages": [u("/newbot"), a(&idea), u("/help")]}), &h, &no_model).is_none());
        let _ = fs::remove_dir_all(&h);
    }
}
