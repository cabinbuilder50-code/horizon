//! Prompt-file choice per request. The page sends horizon_prompt: a file name, or an ordered list of names (a later
//! prompt-grouping feature; only the first name is used today). A name is matched exactly against a listing of plain
//! files directly inside prompts/, so no path taken from a request is ever opened.
use serde_json::Value;
use std::cell::RefCell;
use std::fs;
use std::path::Path;

thread_local! {
    static USED: RefCell<String> = RefCell::new(String::new());
    static WF: RefCell<String> = RefCell::new(String::new());
}

pub fn clear() {
    USED.with(|u| u.borrow_mut().clear());
    WF.with(|u| u.borrow_mut().clear());
    crate::agents::clear();
}

/// The Archify workflow attached to this request ("none" when none); reported in X-Horizon-Workflow.
pub fn set_workflow(name: &str) {
    if name == "none" || crate::workflow::ok_name(name) {
        WF.with(|u| *u.borrow_mut() = name.to_string());
    }
}

/// The prompt file this request actually used; reported in the X-Horizon-Prompt response header.
pub fn set_used(name: &str) {
    if ok_name(name) {
        USED.with(|u| *u.borrow_mut() = name.to_string());
    }
}

/// "X-Horizon-Prompt: name\r\n", or nothing when no prompt was chosen for this request.
pub fn header_line() -> String {
    USED.with(|u| {
        let n = u.borrow();
        if n.is_empty() {
            String::new()
        } else {
            format!("X-Horizon-Prompt: {}\r\n", n.as_str())
        }
    }) + &WF.with(|w| {
        let w = w.borrow();
        if w.is_empty() { String::new() } else { format!("X-Horizon-Workflow: {}\r\n", w.as_str()) }
    }) + &crate::agents::header_line()
}

/// Plain file names only: letters, digits, dot, dash, underscore; .txt or .md; no leading dot, no "..", no slash.
pub fn ok_name(n: &str) -> bool {
    !n.is_empty()
        && n.len() <= 120
        && !n.starts_with('.')
        && !n.contains("..")
        && n.chars().all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '_' || c == '-')
        && (n.ends_with(".txt") || n.ends_with(".md"))
}

/// Regular files (not symlinks) directly inside prompts/ that pass ok_name, sorted.
pub fn list(home: &Path) -> Vec<String> {
    let mut v: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(home.join("prompts")) {
        for e in rd.flatten() {
            let Some(name) = e.file_name().to_str().map(String::from) else { continue };
            if !ok_name(&name) {
                continue;
            }
            if let Ok(m) = fs::symlink_metadata(e.path()) {
                if m.is_file() && m.len() <= 512 * 1024 {
                    v.push(name);
                }
            }
        }
    }
    v.sort();
    v
}

/// The requested name (first of a string or an ordered list) and how many names were asked for.
pub fn requested(v: Option<&Value>) -> (Option<String>, usize) {
    match v {
        None | Some(Value::Null) => (None, 0),
        Some(Value::String(s)) => (Some(s.clone()), 1),
        Some(Value::Array(a)) => match a.first() {
            None => (None, 0),
            Some(f) => (Some(f.as_str().unwrap_or("").to_string()), a.len()),
        },
        Some(_) => (Some(String::new()), 1),
    }
}

/// Ok(name) only when the request names one of the listed files exactly.
pub fn resolve(req: &str, available: &[String]) -> Result<String, String> {
    if available.iter().any(|a| a == req) {
        Ok(req.to_string())
    } else {
        Err(format!("not a prompt file in prompts/: {:?}", req.chars().take(80).collect::<String>()))
    }
}

/// "MODEL // PROMPT-FILE" as shown in the answer frame bar (xai/ prefix dropped from the model id).
pub fn label(model: &str, file: &str) -> String {
    let m = model.strip_prefix("xai/").unwrap_or(model);
    let m: String = m.chars().filter(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-' | ':' | '/')).take(80).collect();
    let m = if m.is_empty() { "model".to_string() } else { m };
    format!("{m} // {file}")
}

/// Replace the frame bar's fixed label in a prompt with the live label.
pub fn swap_label(text: &str, old: &str, new: &str) -> String {
    text.replace(old, new)
}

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

/// HD-79: span for an explicit bot name and slug (agents). Same markup as bot_span; slug "custom" is not clickable.
pub fn span_named(cfg: &Value, name: &str, slug: &str) -> String {
    let name = clean_name(name);
    let sl: String = slug.chars().filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == '-').take(40).collect();
    let sl = if sl.is_empty() { "custom".to_string() } else { sl };
    if cfg.get("bot_label_span").and_then(|v| v.as_bool()) == Some(false) {
        return name;
    }
    if sl == "custom" {
        format!("<span class=\"hz-bot\" data-bot=\"custom\">{name}</span>")
    } else {
        format!("<span class=\"hz-bot\" data-bot=\"{sl}\" title=\"Click: use {name} for the next message\">{name}</span>")
    }
}

/// HD-79: replace the fixed frame labels with an agent's "<emoji> <name>".
pub fn apply_label_named(cfg: &Value, text: &str, name: &str, slug: &str) -> String {
    let span = span_named(cfg, name, slug);
    let mut t = text.to_string();
    for old in OLD_LABELS {
        t = swap_label(&t, old, &span);
    }
    t
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn names() {
        assert!(ok_name("horizon-system.txt") && ok_name("skill.md") && ok_name("horizon-system.v2-violet-20261206-180904.txt"));
        for bad in ["", ".hidden.txt", "../horizon.json", "a/b.txt", "a\\b.txt", "x..y.txt", "notes", "horizon.json", "grok-system.txt.bak.20261207-105240-archify", "sp ace.txt", "a\nb.txt"] {
            assert!(!ok_name(bad), "{bad:?} should be refused");
        }
        assert!(!ok_name(&format!("{}.txt", "a".repeat(130))));
    }

    #[test]
    fn requests() {
        assert_eq!(requested(None), (None, 0));
        assert_eq!(requested(Some(&json!(null))), (None, 0));
        assert_eq!(requested(Some(&json!("a.txt"))), (Some("a.txt".into()), 1));
        assert_eq!(requested(Some(&json!(["a.txt", "b.md"]))), (Some("a.txt".into()), 2));
        assert_eq!(requested(Some(&json!([]))), (None, 0));
        assert_eq!(requested(Some(&json!([5]))), (Some(String::new()), 1));
        assert_eq!(requested(Some(&json!(7))), (Some(String::new()), 1));
    }

    #[test]
    fn resolve_is_exact() {
        let avail = vec!["grok-system.txt".to_string(), "horizon-system.txt".to_string()];
        assert_eq!(resolve("grok-system.txt", &avail).unwrap(), "grok-system.txt");
        for bad in ["../horizon.json", "/etc/passwd", "nope.txt", "", "GROK-SYSTEM.TXT", "grok-system.txt ", "prompts/grok-system.txt"] {
            assert!(resolve(bad, &avail).is_err(), "{bad:?}");
        }
    }

    #[test]
    fn labels() {
        assert_eq!(label("Qwen4-35B-A3B-oQ4e-mtp", "horizon-system.txt"), "Qwen4-35B-A3B-oQ4e-mtp // horizon-system.txt");
        assert_eq!(label("xai/grok-4.7", "grok-system.txt"), "grok-4.7 // grok-system.txt");
        assert_eq!(label("<b>x</b>", "a.txt"), "bx/b // a.txt");
        assert_eq!(label("", "a.txt"), "model // a.txt");
        assert_eq!(swap_label("<span>STUDIO // M1 MAX</span>", "STUDIO // M1 MAX", "Q // f.txt"), "<span>Q // f.txt</span>");
    }

    #[test]
    fn header_follows_used() {
        clear();
        assert_eq!(header_line(), "");
        set_used("../x.txt");
        assert_eq!(header_line(), "");
        set_used("horizon-system.txt");
        assert_eq!(header_line(), "X-Horizon-Prompt: horizon-system.txt\r\n");
        clear();
        assert_eq!(header_line(), "");
    }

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
}
