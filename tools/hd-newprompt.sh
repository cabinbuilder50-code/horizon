#!/usr/bin/env bash
# INTENT: add the /newprompt questionnaire (7 one-line questions, any model) and POST /horizon/prompts/new to Horizon, plus prompt_emojis/prompt_models/prompt_body_caps metadata, the picker emoji display and wiki section #newprompt. VALIDATE: live /horizon/prompts has "descriptions", house-rule sources and every code anchor found exactly once, else STOP with nothing changed. DOUBLE-VERIFY: cargo tests, restart, self-test prompt through the endpoint (file bytes, horizon.json maps, /horizon/prompts, served picker shows the emoji + description, 409 on repeat, 400 oversized field, 413 over cap), cleanup, then wiki diff + parse + served check. COMPLETE only if all pass; any failure after the first backup restores every backup and the old binary, restarts, and prints MISMATCH.
# Stays inside ~/horizon and its user service; only talks to 127.0.0.1:8091; never prints keys. Output also appended to ~/horizon/tools/hd-newprompt.out
set -Eeuo pipefail
H="$HOME/horizon"
[ -d "$H" ] || { echo "STOP: $H not found"; exit 3; }
cd "$H"
command -v python3 >/dev/null || { echo "STOP: python3 not found"; exit 3; }
TMPD="$(mktemp -d /tmp/hd-newprompt.XXXXXX)"
trap 'rm -rf "$TMPD"' EXIT
cat > "$TMPD/newprompt.rs" <<'HD_NP_RS_EOF'
//! /newprompt (guided questionnaire in the chat, any model, no model call) and POST /horizon/prompts/new.
//! Both save through create(): validate, assemble (house rules first), cap check, backup horizon.json, write
//! prompts/<name>.txt without overwriting, add the picker/Leia metadata to horizon.json, double-verify, roll back on
//! any mismatch. Metadata maps in horizon.json: prompt_descriptions (plain text; the documented Leia read path),
//! prompt_emojis (display-only), prompt_models ("qwen" | "grok"). Body caps: horizon.json prompt_body_caps.
use serde_json::{json, Map, Value};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

pub const LEIA: &str = "horizon__leia (Leia) is Horizon's on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches a tool's full schema only when that tool is picked. She is not a file tool or a command tool.";
pub const LAN_KEYS: &str = "Nothing leaves the LAN. Never print keys or tokens.";
pub const FRAME_REF: &str = "Use Horizon's standard olive answer frame and end every reply with its OPTIONS line, as defined in the FRAME and CLOSING sections of prompts/horizon-system.txt.";
pub const MAX_ANSWER: usize = 200;
pub const MAX_DESC: usize = 60;
pub const MAX_EMOJI_BYTES: usize = 32;
pub const MAX_REQUEST: usize = 16 * 1024;
const ALLOWED_KEYS: [&str; 8] = ["name", "emoji", "description", "model", "purpose", "audience", "tone_constraints", "domain_rules"];

pub struct Q {
    pub key: &'static str,
    pub title: &'static str,
    pub ask: &'static str,
}

pub const QUESTIONS: [Q; 7] = [
    Q { key: "name", title: "Name", ask: "Short file name: lowercase letters, digits and dashes, 2 to 41 characters. It becomes prompts/<name>.txt." },
    Q { key: "description", title: "Description", ask: "One emoji, then a few words, for the picker and Leia (e.g. \u{1F9ED} trip planner). The emoji is optional and display-only; the words are the description. Neither is sent to the model." },
    Q { key: "model", title: "Model", ask: "Which model is this prompt for: Qwen or Grok?" },
    Q { key: "purpose", title: "Purpose", ask: "What this prompt makes the model do, in one short sentence." },
    Q { key: "audience", title: "Audience", ask: "Who it serves, or what context it runs in." },
    Q { key: "tone_constraints", title: "Tone and constraints", ask: "The tone, and what it must never do." },
    Q { key: "domain_rules", title: "Domain rules", ask: "Any domain-specific rules, or none." },
];

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Answers {
    pub name: String,
    pub emoji: String,
    pub description: String,
    pub model: String,
    pub purpose: String,
    pub audience: String,
    pub tone_constraints: String,
    pub domain_rules: String,
}

// ---------- emoji handling (no external crates) ----------

fn is_ri(c: char) -> bool {
    ('\u{1F1E6}'..='\u{1F1FF}').contains(&c)
}

fn is_modifier(c: char) -> bool {
    ('\u{1F3FB}'..='\u{1F3FF}').contains(&c)
}

/// Pictographic base characters (emoji and pictographic symbols), not counting modifiers or regional indicators.
pub fn is_pictographic(c: char) -> bool {
    if is_ri(c) || is_modifier(c) {
        return false;
    }
    let u = c as u32;
    matches!(u,
        0x1F000..=0x1FAFF | 0x2600..=0x27BF | 0x2300..=0x23FF | 0x2B00..=0x2BFF | 0x2190..=0x21FF | 0x25A0..=0x25FF
        | 0x2934 | 0x2935 | 0x3030 | 0x303D | 0x3297 | 0x3299 | 0x00A9 | 0x00AE | 0x203C | 0x2049 | 0x2122 | 0x2139)
}

/// Any character that belongs to an emoji sequence: bases, modifiers, flags, ZWJ, variation selectors, tags, keycap.
pub fn is_emoji_part(c: char) -> bool {
    is_pictographic(c) || is_ri(c) || is_modifier(c) || matches!(c as u32, 0x200D | 0xFE0E | 0xFE0F | 0x20E3 | 0xE0020..=0xE007F)
}

pub fn has_emoji(s: &str) -> bool {
    s.chars().any(is_emoji_part)
}

/// Exactly one emoji grapheme: a flag (two regional indicators), or pictographic bases joined by ZWJ, each with
/// optional skin-tone modifier / variation selector / tags. No letters or digits.
pub fn valid_emoji(s: &str) -> Result<(), String> {
    let bad = || format!("{s:?} is not a single emoji; send one emoji such as \u{1F9ED}, or leave it out");
    if s.is_empty() || s.len() > MAX_EMOJI_BYTES {
        return Err(bad());
    }
    if s.chars().any(|c| c.is_alphanumeric() || c.is_whitespace() || !is_emoji_part(c)) {
        return Err(bad());
    }
    let ris = s.chars().filter(|c| is_ri(*c)).count();
    if ris > 0 {
        return if ris == 2 && s.chars().count() == 2 { Ok(()) } else { Err(bad()) };
    }
    let first = s.chars().next().unwrap_or(' ');
    if !is_pictographic(first) || s.ends_with('\u{200D}') || s.contains("\u{200D}\u{200D}") {
        return Err(bad());
    }
    let bases = s.chars().filter(|c| is_pictographic(*c)).count();
    let zwj = s.chars().filter(|c| *c == '\u{200D}').count();
    if bases != zwj + 1 {
        return Err(bad());
    }
    Ok(())
}

/// "<emoji> <words>" -> (emoji, words); no leading emoji -> ("", whole answer).
pub fn split_emoji_answer(text: &str) -> (String, String) {
    let t = text.trim();
    let end = t.char_indices().find(|(_, c)| !is_emoji_part(*c)).map(|(i, _)| i).unwrap_or(t.len());
    if end == 0 {
        return (String::new(), t.to_string());
    }
    (t[..end].to_string(), t[end..].trim().to_string())
}

// ---------- validation ----------

/// ^[a-z0-9][a-z0-9-]{1,40}$
pub fn valid_name(n: &str) -> bool {
    let b = n.as_bytes();
    (2..=41).contains(&b.len())
        && (b[0].is_ascii_lowercase() || b[0].is_ascii_digit())
        && b.iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'-')
}

fn check_line(title: &str, s: &str, max: usize) -> Result<String, String> {
    let t = s.trim();
    if t.is_empty() {
        return Err(format!("{title} needs a short answer."));
    }
    if t.contains('\n') || t.contains('\r') {
        return Err(format!("{title}: one line only. Paragraphs belong in the prompt body; edit the prompt file after saving."));
    }
    if t.chars().any(|c| c.is_control()) {
        return Err(format!("{title}: control characters are not allowed."));
    }
    let n = t.chars().count();
    if n > max {
        return Err(format!("{title} is {n} characters; keep it to {max} (one short sentence). Paragraphs belong in the prompt body; edit the prompt file after saving."));
    }
    Ok(t.to_string())
}

pub fn check_name(raw: &str, home: Option<&Path>) -> Result<String, String> {
    let n = raw.trim();
    if !valid_name(n) {
        return Err(format!("{:?} is not a usable name: use 2 to 41 lowercase letters, digits or dashes, starting with a letter or digit.", n.chars().take(60).collect::<String>()));
    }
    if let Some(h) = home {
        if fs::symlink_metadata(h.join("prompts").join(format!("{n}.txt"))).is_ok() {
            return Err(format!("prompts/{n}.txt already exists; pick another name."));
        }
    }
    Ok(n.to_string())
}

pub fn check_description(raw: &str) -> Result<String, String> {
    let d = check_line("Description", raw, MAX_DESC)?;
    if has_emoji(&d) {
        return Err("Keep emoji out of the description words: put one emoji first, then the words (e.g. \u{1F9ED} trip planner). The description itself is plain text.".into());
    }
    Ok(d)
}

pub fn check_model(raw: &str) -> Result<String, String> {
    let m = raw.trim().to_ascii_lowercase();
    if m == "qwen" || m == "grok" { Ok(m) } else { Err("Model must be Qwen or Grok.".into()) }
}

pub fn check_domain(raw: &str) -> Result<String, String> {
    let d = check_line("Domain rules", raw, MAX_ANSWER)?;
    Ok(if d.eq_ignore_ascii_case("none") { "none".into() } else { d })
}

/// Apply one chat answer (question index 0..7). home = Some(..) also refuses an existing prompt name.
pub fn apply_answer(a: &mut Answers, idx: usize, raw: &str, home: Option<&Path>) -> Result<(), String> {
    match idx {
        0 => a.name = check_name(raw, home)?,
        1 => {
            let (e, words) = split_emoji_answer(raw);
            if !e.is_empty() {
                valid_emoji(&e)?;
            }
            a.description = check_description(&words)?;
            a.emoji = e;
        }
        2 => a.model = check_model(raw)?,
        3 => a.purpose = check_line("Purpose", raw, MAX_ANSWER)?,
        4 => a.audience = check_line("Audience", raw, MAX_ANSWER)?,
        5 => a.tone_constraints = check_line("Tone and constraints", raw, MAX_ANSWER)?,
        6 => a.domain_rules = check_domain(raw)?,
        _ => return Err("no such question".into()),
    }
    Ok(())
}

/// Re-check every field (the endpoint and the chat save both pass through here).
pub fn validate_all(a: &Answers) -> Result<(), String> {
    check_name(&a.name, None)?;
    if !a.emoji.is_empty() {
        valid_emoji(&a.emoji)?;
    }
    check_description(&a.description)?;
    check_model(&a.model)?;
    check_line("Purpose", &a.purpose, MAX_ANSWER)?;
    check_line("Audience", &a.audience, MAX_ANSWER)?;
    check_line("Tone and constraints", &a.tone_constraints, MAX_ANSWER)?;
    check_domain(&a.domain_rules)?;
    Ok(())
}

/// POST body -> Answers. Unknown keys are refused so dropped fields (role, goal, tools, format...) fail loudly.
pub fn from_json(v: &Value) -> Result<Answers, String> {
    let o = v.as_object().ok_or("body must be a JSON object")?;
    if let Some(k) = o.keys().find(|k| !ALLOWED_KEYS.contains(&k.as_str())) {
        return Err(format!("unknown field {k:?}; allowed: {}", ALLOWED_KEYS.join(", ")));
    }
    let s = |k: &str| -> Result<String, String> { o.get(k).and_then(|x| x.as_str()).map(String::from).ok_or_else(|| format!("{k} is required (string)")) };
    let emoji = match o.get("emoji") {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(e)) => e.trim().to_string(),
        Some(_) => return Err("emoji must be a string".into()),
    };
    let a = Answers {
        name: check_name(&s("name")?, None)?,
        emoji,
        description: check_description(&s("description")?)?,
        model: check_model(&s("model")?)?,
        purpose: check_line("Purpose", &s("purpose")?, MAX_ANSWER)?,
        audience: check_line("Audience", &s("audience")?, MAX_ANSWER)?,
        tone_constraints: check_line("Tone and constraints", &s("tone_constraints")?, MAX_ANSWER)?,
        domain_rules: check_domain(&s("domain_rules")?)?,
    };
    validate_all(&a)?;
    Ok(a)
}

// ---------- assembly and caps ----------

/// (GROUND RULE paragraph from prompts/horizon-docs-rules.txt, approval-card line = first line of prompts/horizon-system.txt), read live.
pub fn house_rules(home: &Path) -> Result<(String, String), String> {
    let sys = fs::read_to_string(home.join("prompts/horizon-system.txt")).map_err(|e| format!("read prompts/horizon-system.txt: {e}"))?;
    let approval = sys.lines().next().unwrap_or("").trim().to_string();
    if !approval.to_ascii_lowercase().contains("approval card") {
        return Err("house rule source changed: the first line of prompts/horizon-system.txt is not the approval-card rule".into());
    }
    let rules = fs::read_to_string(home.join("prompts/horizon-docs-rules.txt")).map_err(|e| format!("read prompts/horizon-docs-rules.txt: {e}"))?;
    let g: Vec<&str> = rules.lines().map(str::trim).filter(|l| l.starts_with("GROUND RULE:")).collect();
    if g.len() != 1 {
        return Err(format!("house rule source changed: prompts/horizon-docs-rules.txt has {} GROUND RULE lines (want 1)", g.len()));
    }
    Ok((g[0].to_string(), approval))
}

/// The prompt body: fixed preamble (never asked), then the answers, then the answer-frame reference.
/// The description, emoji and model are metadata and are not part of the body.
pub fn assemble(ground: &str, approval: &str, a: &Answers) -> String {
    let domain = if a.domain_rules == "none" { "None beyond the house rules above." } else { a.domain_rules.as_str() };
    format!(
        "<HOUSE_RULES>\n{ground}\n{approval}\n{LEIA}\n{LAN_KEYS}\n</HOUSE_RULES>\n<PURPOSE>\n{}\n</PURPOSE>\n<AUDIENCE>\n{}\n</AUDIENCE>\n<TONE_AND_CONSTRAINTS>\n{}\n</TONE_AND_CONSTRAINTS>\n<DOMAIN_RULES>\n{}\n</DOMAIN_RULES>\n<ANSWER_FRAME>\n{FRAME_REF}\n</ANSWER_FRAME>\n",
        a.purpose, a.audience, a.tone_constraints, domain
    )
}

/// Token estimate: ceil(chars / 4). An estimate, not a tokenizer count.
pub fn estimate_tokens(s: &str) -> u64 {
    (s.chars().count() as u64).div_ceil(4)
}

#[derive(Clone, Debug, PartialEq)]
pub struct Cap {
    pub context_tokens: u64,
    pub fraction: f64,
    pub max_tokens: u64,
    pub cap: u64,
    pub from_config: bool,
}

/// horizon.json prompt_body_caps.<model> {context_tokens, fraction, max_tokens}; cap = min(max_tokens, floor(context*fraction)).
/// Missing or invalid values fall back to the built-in defaults (qwen 65536 x 0.10 / 6553, grok 1000000 x 0.02 / 20000).
pub fn body_cap(cfg: &Value, model: &str) -> Cap {
    let (dc, df, dm) = if model == "grok" { (1_000_000u64, 0.02f64, 20_000u64) } else { (65_536, 0.10, 6_553) };
    let c = cfg.get("prompt_body_caps").and_then(|v| v.get(model));
    let ctx = c.and_then(|v| v.get("context_tokens")).and_then(|v| v.as_u64()).filter(|n| *n > 0);
    let frac = c.and_then(|v| v.get("fraction")).and_then(|v| v.as_f64()).filter(|f| *f > 0.0 && *f <= 1.0);
    let max = c.and_then(|v| v.get("max_tokens")).and_then(|v| v.as_u64()).filter(|n| *n > 0);
    let from_config = ctx.is_some() || frac.is_some() || max.is_some();
    let (context_tokens, fraction, max_tokens) = (ctx.unwrap_or(dc), frac.unwrap_or(df), max.unwrap_or(dm));
    let by_frac = (context_tokens as f64 * fraction).floor() as u64;
    Cap { context_tokens, fraction, max_tokens, cap: max_tokens.min(by_frac), from_config }
}

// ---------- horizon.json text-level edits (every other byte is left alone) ----------

fn match_brace(raw: &str, open: usize) -> Option<usize> {
    let b = raw.as_bytes();
    let (mut depth, mut in_str, mut esc) = (0usize, false, false);
    for (i, &c) in b.iter().enumerate().skip(open) {
        if in_str {
            if esc {
                esc = false;
            } else if c == b'\\' {
                esc = true;
            } else if c == b'"' {
                in_str = false;
            }
            continue;
        }
        match c {
            b'"' => in_str = true,
            b'{' => depth += 1,
            b'}' => {
                depth -= 1;
                if depth == 0 {
                    return Some(i);
                }
            }
            _ => {}
        }
    }
    None
}

/// Add map[file] = val to the top-level object map (created if absent). Refuses an existing entry.
pub fn upsert_map_entry(raw: &str, map: &str, file: &str, val: &str) -> Result<String, String> {
    let old: Value = serde_json::from_str(raw).map_err(|e| format!("parse horizon.json: {e}"))?;
    let obj = old.as_object().ok_or("horizon.json is not an object")?;
    let k = serde_json::to_string(file).map_err(|e| e.to_string())?;
    let v = serde_json::to_string(val).map_err(|e| e.to_string())?;
    let out = match obj.get(map) {
        Some(Value::Object(m)) => {
            if m.contains_key(file) {
                return Err(format!("{map} already has an entry for {file}"));
            }
            let keylit = format!("\"{map}\"");
            if raw.matches(&keylit).count() != 1 {
                return Err(format!("{map} key text is not unique in horizon.json"));
            }
            let after = raw.find(&keylit).unwrap_or(0) + keylit.len();
            let rest = &raw[after..];
            let colon = rest.find(':').ok_or(format!("{map}: missing ':'"))?;
            if !rest[..colon].trim().is_empty() {
                return Err(format!("{map}: unexpected text before ':'"));
            }
            let r2 = &rest[colon + 1..];
            let open = after + colon + 1 + (r2.len() - r2.trim_start().len());
            if raw.as_bytes().get(open) != Some(&b'{') {
                return Err(format!("{map}: value is not an object literal"));
            }
            let close = match_brace(raw, open).ok_or(format!("{map}: unbalanced braces"))?;
            let empty = raw[open + 1..close].trim().is_empty();
            let head = raw[..close].trim_end();
            let tail = &raw[head.len()..];
            format!("{head}{}{k}: {v}{tail}", if empty { "" } else { ", " })
        }
        Some(_) => return Err(format!("{map} in horizon.json is not an object")),
        None => {
            let end = raw.rfind('}').ok_or("horizon.json missing closing '}'")?;
            let before = raw[..end].trim_end();
            let sep = if before.ends_with('{') || before.ends_with(',') { "" } else { "," };
            let mut o = format!("{before}{sep}\n  \"{map}\": {{{k}: {v}}}\n{}", &raw[end..]);
            if !o.ends_with('\n') {
                o.push('\n');
            }
            o
        }
    };
    let new: Value = serde_json::from_str(&out).map_err(|e| format!("edited horizon.json is invalid: {e}"))?;
    let nobj = new.as_object().ok_or("edited horizon.json is not an object")?;
    let added = usize::from(!obj.contains_key(map));
    if nobj.len() != obj.len() + added || obj.iter().any(|(kk, vv)| kk != map && nobj.get(kk) != Some(vv)) {
        return Err("edit changed other horizon.json keys".into());
    }
    let nm = nobj.get(map).and_then(|x| x.as_object()).ok_or("edited map missing")?;
    let om = obj.get(map).and_then(|x| x.as_object()).cloned().unwrap_or_default();
    if nm.get(file).and_then(|x| x.as_str()) != Some(val) || nm.len() != om.len() + 1 || om.iter().any(|(kk, vv)| nm.get(kk) != Some(vv)) {
        return Err(format!("edit of {map} did not land as intended"));
    }
    Ok(out)
}

fn filtered_map(cfg: &Value, key: &str, files: &[String], ok: &dyn Fn(&str) -> bool) -> Value {
    let mut out = Map::new();
    if let Some(obj) = cfg.get(key).and_then(|v| v.as_object()) {
        for f in files {
            if let Some(v) = obj.get(f).and_then(|v| v.as_str()).map(str::trim).filter(|v| ok(v)) {
                out.insert(f.clone(), Value::String(v.to_string()));
            }
        }
    }
    Value::Object(out)
}

/// horizon.json prompt_emojis for offered files (display-only, picker). Invalid values are dropped.
pub fn prompt_emojis(cfg: &Value, files: &[String]) -> Value {
    filtered_map(cfg, "prompt_emojis", files, &|v| valid_emoji(v).is_ok())
}

/// horizon.json prompt_models for offered files ("qwen" | "grok").
pub fn prompt_models(cfg: &Value, files: &[String]) -> Value {
    filtered_map(cfg, "prompt_models", files, &|v| v == "qwen" || v == "grok")
}

// ---------- create (shared by the endpoint and the chat flow) ----------

fn now_secs() -> u64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

/// UTC "YYYYMMDD-HHMMSSZ".
pub fn utc_stamp(secs: u64) -> String {
    let days = (secs / 86_400) as i64;
    let rem = secs % 86_400;
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + i64::from(m <= 2);
    format!("{y:04}{m:02}{d:02}-{:02}{:02}{:02}Z", rem / 3600, rem % 3600 / 60, rem % 60)
}

fn write_synced(p: &Path, bytes: &[u8]) -> std::io::Result<()> {
    let mut f = fs::File::create(p)?;
    f.write_all(bytes)?;
    f.sync_all()
}

fn write_new(p: &Path, bytes: &[u8]) -> std::io::Result<()> {
    let mut f = fs::OpenOptions::new().write(true).create_new(true).open(p)?;
    f.write_all(bytes)?;
    f.sync_all()
}

#[derive(Clone, Debug)]
pub struct Created {
    pub file: String,
    pub description: String,
    pub emoji: String,
    pub model: String,
    pub bytes: usize,
    pub est_tokens: u64,
    pub cap: Cap,
    pub backup: String,
}

impl Created {
    pub fn to_json(&self) -> Value {
        json!({"file": self.file, "description": self.description, "emoji": if self.emoji.is_empty() { Value::Null } else { Value::String(self.emoji.clone()) },
               "model": self.model, "bytes": self.bytes, "estimated_tokens": self.est_tokens, "cap_tokens": self.cap.cap,
               "estimate": "ceil(chars/4)", "backup": self.backup, "verified": true})
    }
}

fn err(code: u16, msg: String) -> (u16, Value) {
    (code, json!({"error": msg, "verified": false}))
}

fn verify(home: &Path, file: &str, body: &str, a: &Answers, old_raw: &str) -> Result<(), String> {
    let got = fs::read(home.join("prompts").join(file)).map_err(|e| format!("re-read prompts/{file}: {e}"))?;
    if got != body.as_bytes() {
        return Err(format!("prompts/{file} bytes differ ({} on disk vs {} intended)", got.len(), body.len()));
    }
    if !crate::promptpick::list(home).iter().any(|f| f == file) {
        return Err(format!("prompts/{file} is not offered by the prompt listing"));
    }
    let raw = fs::read_to_string(home.join("horizon.json")).map_err(|e| format!("re-read horizon.json: {e}"))?;
    let new: Value = serde_json::from_str(&raw).map_err(|e| format!("horizon.json invalid after write: {e}"))?;
    let old: Value = serde_json::from_str(old_raw).map_err(|e| e.to_string())?;
    let g = |m: &str| new.get(m).and_then(|x| x.get(file)).and_then(|x| x.as_str()).map(String::from);
    if g("prompt_descriptions").as_deref() != Some(a.description.as_str()) || has_emoji(&a.description) {
        return Err("prompt_descriptions entry missing or wrong".into());
    }
    if g("prompt_models").as_deref() != Some(a.model.as_str()) {
        return Err("prompt_models entry missing or wrong".into());
    }
    let want_emoji = if a.emoji.is_empty() { None } else { Some(a.emoji.as_str()) };
    if g("prompt_emojis").as_deref() != want_emoji {
        return Err("prompt_emojis entry missing or wrong".into());
    }
    let maps = ["prompt_descriptions", "prompt_emojis", "prompt_models"];
    let (oo, no) = (old.as_object().cloned().unwrap_or_default(), new.as_object().cloned().unwrap_or_default());
    for (k, v) in &oo {
        if maps.contains(&k.as_str()) {
            let nm = no.get(k).and_then(|x| x.as_object());
            if let Some(om) = v.as_object() {
                if om.iter().any(|(kk, vv)| nm.and_then(|n| n.get(kk)) != Some(vv)) {
                    return Err(format!("{k}: an existing entry changed"));
                }
            }
        } else if no.get(k) != Some(v) {
            return Err(format!("horizon.json key {k} changed"));
        }
    }
    Ok(())
}

fn rollback(home: &Path, old_raw: &str, prompt: &Path, stamp: &str) -> String {
    let cfg = home.join("horizon.json");
    let tmp = home.join("horizon.json.tmp-newprompt");
    let c = write_synced(&tmp, old_raw.as_bytes()).and_then(|_| fs::rename(&tmp, &cfg));
    let moved = prompt.with_file_name(format!("{}.rolledback.{stamp}", prompt.file_name().and_then(|n| n.to_str()).unwrap_or("prompt")));
    let p = if prompt.exists() { fs::rename(prompt, &moved).map(|_| ()) } else { Ok(()) };
    format!("rolled back: horizon.json restored={} prompt file moved aside={}", c.is_ok(), p.is_ok())
}

pub fn create(home: &Path, lock: &Mutex<()>, a: &Answers, via: &str) -> Result<Created, (u16, Value)> {
    validate_all(a).map_err(|m| err(400, m))?;
    let file = format!("{}.txt", a.name);
    let path: PathBuf = home.join("prompts").join(&file);
    let (ground, approval) = house_rules(home).map_err(|m| err(500, m))?;
    let body = assemble(&ground, &approval, a);
    let _g = lock.lock().unwrap_or_else(|p| p.into_inner());
    if fs::symlink_metadata(&path).is_ok() {
        return Err(err(409, format!("prompts/{file} already exists; nothing written")));
    }
    let cfg_path = home.join("horizon.json");
    let raw = fs::read_to_string(&cfg_path).map_err(|e| err(500, format!("read horizon.json: {e}")))?;
    let cfg: Value = serde_json::from_str(&raw).map_err(|e| err(500, format!("parse horizon.json: {e}")))?;
    let cap = body_cap(&cfg, &a.model);
    let est = estimate_tokens(&body);
    if est > cap.cap {
        crate::log(&format!("NEWPROMPT refused file={file} via={via} reason=over_cap est_tokens={est} cap={}", cap.cap));
        return Err((413, json!({"error": format!("assembled body is about {est} tokens (ceil(chars/4)); the {} cap is {} tokens (min of max_tokens {} and {} x {}); nothing written", a.model, cap.cap, cap.max_tokens, cap.context_tokens, cap.fraction),
            "model": a.model, "chars": body.chars().count(), "estimated_tokens": est, "estimate": "ceil(chars/4)", "cap_tokens": cap.cap,
            "context_tokens": cap.context_tokens, "fraction": cap.fraction, "max_tokens": cap.max_tokens, "verified": false})));
    }
    let edit = |r: &str, m: &str, v: &str| upsert_map_entry(r, m, &file, v).map_err(|e| err(if e.contains("already has an entry") { 409 } else { 500 }, e));
    let mut new_raw = edit(&raw, "prompt_descriptions", &a.description)?;
    if !a.emoji.is_empty() {
        new_raw = edit(&new_raw, "prompt_emojis", &a.emoji)?;
    }
    new_raw = edit(&new_raw, "prompt_models", &a.model)?;
    let stamp = utc_stamp(now_secs());
    let mut bak = home.join(format!("horizon.json.bak.{stamp}-newprompt"));
    let mut n = 2;
    while bak.exists() {
        bak = home.join(format!("horizon.json.bak.{stamp}-{n}-newprompt"));
        n += 1;
    }
    write_new(&bak, raw.as_bytes()).map_err(|e| err(500, format!("backup horizon.json: {e}; nothing written")))?;
    let nanos = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.subsec_nanos()).unwrap_or(0);
    let tmp = home.join("prompts").join(format!(".{file}.tmp-{}-{nanos}", std::process::id()));
    if let Err(e) = write_synced(&tmp, body.as_bytes()) {
        let _ = fs::remove_file(&tmp);
        return Err(err(500, format!("write temp prompt: {e}; nothing kept")));
    }
    // hard_link refuses to replace an existing file, so a racing writer can never be overwritten.
    let linked = fs::hard_link(&tmp, &path);
    let _ = fs::remove_file(&tmp);
    if let Err(e) = linked {
        let code = if e.kind() == std::io::ErrorKind::AlreadyExists { 409 } else { 500 };
        return Err(err(code, format!("create prompts/{file}: {e}; nothing kept")));
    }
    let ctmp = home.join("horizon.json.tmp-newprompt");
    if let Err(e) = write_synced(&ctmp, new_raw.as_bytes()).and_then(|_| fs::rename(&ctmp, &cfg_path)) {
        let rb = rollback(home, &raw, &path, &stamp);
        crate::log(&format!("NEWPROMPT fail file={file} via={via} reason=config_write {rb}"));
        return Err(err(500, format!("write horizon.json: {e}; {rb}")));
    }
    if let Err(why) = verify(home, &file, &body, a, &raw) {
        let rb = rollback(home, &raw, &path, &stamp);
        crate::log(&format!("NEWPROMPT fail file={file} via={via} reason=verify {why} {rb}"));
        return Err(err(500, format!("double-verify failed: {why}; {rb}")));
    }
    let bak_name = bak.file_name().and_then(|x| x.to_str()).unwrap_or("").to_string();
    crate::log(&format!(
        "NEWPROMPT ok file=prompts/{file} via={via} model={} bytes={} est_tokens={est} cap={} desc_chars={} emoji={} backup={bak_name} verified=true",
        a.model, body.len(), cap.cap, a.description.chars().count(), !a.emoji.is_empty()
    ));
    Ok(Created { file: format!("prompts/{file}"), description: a.description.clone(), emoji: a.emoji.clone(), model: a.model.clone(), bytes: body.len(), est_tokens: est, cap, backup: bak_name })
}

// ---------- /newprompt chat flow (stateless: replayed from the user messages sent with each request) ----------

#[derive(Clone, Debug, PartialEq)]
pub enum Step {
    Ask { idx: usize, err: Option<String>, a: Answers },
    Summary { a: Answers, err: Option<String> },
    Save(Answers),
    Cancelled,
}

/// "/newprompt", "/ NEWPROMPT", "/newprompt anything": same loose matching as /help. Rejects "/newprompts".
pub fn parse_command(text: &str) -> bool {
    let Some(rest) = text.trim_start().strip_prefix('/') else { return false };
    let rest = rest.trim_start_matches([' ', '\t']);
    let n = "newprompt".len();
    rest.len() >= n && rest.is_char_boundary(n) && rest[..n].eq_ignore_ascii_case("newprompt") && {
        let after = &rest[n..];
        after.is_empty() || after.starts_with(char::is_whitespace)
    }
}

fn user_texts(body: &Value) -> Option<Vec<String>> {
    let msgs = body.get("messages")?.as_array()?;
    if msgs.last()?.get("role").and_then(|r| r.as_str()) != Some("user") {
        return None;
    }
    Some(msgs.iter().filter(|m| m.get("role").and_then(|r| r.as_str()) == Some("user")).map(|m| crate::mediactx::msg_text(m).to_string()).collect())
}

/// Some(step) only while a /newprompt flow is active through the last user message.
pub fn route(body: &Value, home: &Path) -> Option<Step> {
    route_texts(&user_texts(body)?, Some(home))
}

pub fn route_texts(users: &[String], home: Option<&Path>) -> Option<Step> {
    let start = users.iter().rposition(|t| parse_command(t))?;
    let later = &users[start + 1..];
    let mut a = Answers::default();
    let mut idx = 0usize;
    for (k, raw) in later.iter().enumerate() {
        let last = k + 1 == later.len();
        let t = raw.trim();
        if t.eq_ignore_ascii_case("cancel") {
            return if last { Some(Step::Cancelled) } else { None };
        }
        if idx < QUESTIONS.len() {
            // Earlier answers are only re-checked for shape; the "already exists" check applies to the newest answer.
            match apply_answer(&mut a, idx, t, if last { home } else { None }) {
                Ok(()) => idx += 1,
                Err(e) if last => return Some(Step::Ask { idx, err: Some(e), a }),
                Err(_) => {}
            }
        } else if t.eq_ignore_ascii_case("save") {
            return if last { Some(Step::Save(a)) } else { None };
        } else if last {
            return Some(Step::Summary { a, err: Some("Type save to write it, or cancel to stop.".into()) });
        }
    }
    if idx < QUESTIONS.len() { Some(Step::Ask { idx, err: None, a }) } else { Some(Step::Summary { a, err: None }) }
}

fn row(label: &str, text: &str) -> String {
    format!("<div style=\"{}\"><span style=\"color:#78824b;\">{}</span> {}</div>", crate::MIASMA_CAP, crate::html_esc(label), crate::html_esc(text))
}

fn card(title: &str, rows: &[String]) -> String {
    format!(
        "<div class=\"hz-media hz-newprompt\" style=\"{}\"><div style=\"{}margin-top:0;\"><strong>{}</strong></div>{}</div>",
        crate::MIASMA_BOX,
        crate::MIASMA_CAP,
        crate::html_esc(title),
        rows.concat()
    )
}

fn answer_rows(a: &Answers) -> Vec<String> {
    vec![
        row("Name:", &format!("{} (prompts/{}.txt)", a.name, a.name)),
        row("Description:", &if a.emoji.is_empty() { a.description.clone() } else { format!("{} {}", a.emoji, a.description) }),
        row("Model:", if a.model == "grok" { "Grok" } else { "Qwen" }),
        row("Purpose:", &a.purpose),
        row("Audience:", &a.audience),
        row("Tone and constraints:", &a.tone_constraints),
        row("Domain rules:", &a.domain_rules),
    ]
}

/// The card for one step. Save runs create() and reports its result.
pub fn render(home: &Path, lock: &Mutex<()>, step: Step) -> String {
    match step {
        Step::Cancelled => card("New prompt", &[row("Cancelled.", "Nothing was written.")]),
        Step::Ask { idx, err, a } => {
            let q = &QUESTIONS[idx];
            let mut rows = Vec::new();
            if let Some(e) = err {
                rows.push(row("Not saved:", &e));
            }
            if idx == 2 && a.emoji.is_empty() && err_free(&rows) {
                rows.push(row("Tip:", "you can start the description with one emoji (e.g. \u{1F9ED} trip planner); the picker shows it. Optional."));
            }
            rows.push(row(&format!("{}:", q.title), q.ask));
            rows.push(row("", &format!("Field: {}. Keep it to one line. Type cancel to stop.", q.key)));
            card(&format!("New prompt \u{00B7} question {} of {}", idx + 1, QUESTIONS.len()), &rows)
        }
        Step::Summary { a, err } => {
            let mut rows = answer_rows(&a);
            match house_rules(home) {
                Ok((g, ap)) => {
                    let body = assemble(&g, &ap, &a);
                    let cfg = fs::read_to_string(home.join("horizon.json")).ok().and_then(|s| serde_json::from_str::<Value>(&s).ok()).unwrap_or(json!({}));
                    let cap = body_cap(&cfg, &a.model);
                    let est = estimate_tokens(&body);
                    let verdict = if est > cap.cap { "over the cap; save will be refused" } else { "within the cap" };
                    rows.push(row("Size:", &format!("about {est} tokens (ceil(chars/4)) of a {}-token cap, {verdict}. House rules are added automatically.", cap.cap)));
                }
                Err(e) => rows.push(row("Warning:", &e)),
            }
            if let Some(e) = err {
                rows.push(row("", &e));
            }
            rows.push(row("", "Type save to write it, or cancel to stop."));
            card("New prompt \u{00B7} summary", &rows)
        }
        Step::Save(a) => match create(home, lock, &a, "chat") {
            Ok(c) => {
                let mut rows = vec![
                    row("Saved:", &c.file),
                    row("Description:", &if c.emoji.is_empty() { c.description.clone() } else { format!("{} {}", c.emoji, c.description) }),
                    row("Model:", &c.model),
                    row("Size:", &format!("{} bytes, about {} tokens of a {}-token cap", c.bytes, c.est_tokens, c.cap.cap)),
                    row("Verified:", "file and horizon.json re-read and match"),
                ];
                rows.push(row("", "Open the Prompt picker to choose it (refresh the page if the list is stale)."));
                card("New prompt \u{00B7} saved", &rows)
            }
            Err((code, v)) => {
                let e = v.get("error").and_then(|x| x.as_str()).unwrap_or("unknown error").to_string();
                card("New prompt \u{00B7} not saved", &[row(&format!("Error {code}:"), &e), row("", "Nothing was kept. Start again with /newprompt.")])
            }
        },
    }
}

fn err_free(rows: &[String]) -> bool {
    rows.is_empty()
}

#[cfg(test)]
mod tests {
    use super::*;

    const GROUND: &str = "GROUND RULE: intent, validate, double-verify, complete, for every action.";
    const APPROVAL: &str = "When multiple actions require Blake's explicit approval, bundle them into ONE consolidated approval card.";

    fn sample() -> Answers {
        Answers {
            name: "trip-planner".into(),
            emoji: "\u{1F9ED}".into(),
            description: "trip planner".into(),
            model: "qwen".into(),
            purpose: "Plan weekend trips.".into(),
            audience: "Blake at home.".into(),
            tone_constraints: "Warm; never book anything.".into(),
            domain_rules: "none".into(),
        }
    }

    fn temp_home(tag: &str) -> PathBuf {
        let nanos = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        let h = std::env::temp_dir().join(format!("hz-newprompt-{tag}-{}-{nanos}", std::process::id()));
        fs::create_dir_all(h.join("prompts")).unwrap();
        fs::write(h.join("prompts/horizon-system.txt"), format!("{APPROVAL}\n<IDENTITY>\nx\n</IDENTITY>\n")).unwrap();
        fs::write(h.join("prompts/horizon-docs-rules.txt"), format!("Leia line.\n\n{GROUND}\n")).unwrap();
        fs::write(h.join("horizon.json"), "{\n  \"default_model\": \"Qwen4-35B-A3B-oQ4e-mtp\",\n  \"prompt_descriptions\": {\"horizon-system.txt\": \"general chat\", \"grok-system.txt\": \"general chat\"}\n}\n").unwrap();
        h
    }

    #[test]
    fn name_validation() {
        for ok in ["ab", "trip-planner", "0x", "a-b-c", "hd-selftest-20261207-153000"] {
            assert!(valid_name(ok), "{ok}");
        }
        for bad in ["", "a", "-ab", "Ab", "a_b", "a.b", "a b", "../x", "x.txt", &"a".repeat(42)] {
            assert!(!valid_name(bad), "{bad}");
        }
        assert!(valid_name(&"a".repeat(41)));
    }

    #[test]
    fn emoji_rules() {
        for ok in ["\u{1F9ED}", "\u{1F9EA}", "\u{2764}\u{FE0F}", "\u{1F44D}\u{1F3FD}", "\u{1F468}\u{200D}\u{1F469}\u{200D}\u{1F467}", "\u{1F1FA}\u{1F1F8}", "\u{1F3F3}\u{FE0F}\u{200D}\u{1F308}"] {
            assert!(valid_emoji(ok).is_ok(), "{ok:?}");
        }
        for bad in ["", "a", "1", "\u{1F9ED}a", "\u{1F9ED}\u{1F9EA}", "\u{1F9ED} ", "\u{200D}", "\u{1F9ED}\u{200D}", "\u{1F1FA}", "1\u{FE0F}\u{20E3}", "\u{00E9}"] {
            assert!(valid_emoji(bad).is_err(), "{bad:?}");
        }
    }

    #[test]
    fn description_rejects_emoji_and_split_works() {
        assert!(check_description("trip planner").is_ok());
        assert!(check_description("trip \u{1F9ED} planner").unwrap_err().contains("emoji"));
        assert!(check_description("planner \u{2764}\u{FE0F}").is_err());
        assert!(check_description(&"w".repeat(61)).is_err());
        assert!(check_description(&"\u{00E9}".repeat(60)).is_ok(), "length counts chars, not bytes");
        assert_eq!(split_emoji_answer("\u{1F9ED} trip planner"), ("\u{1F9ED}".to_string(), "trip planner".to_string()));
        assert_eq!(split_emoji_answer("trip planner"), (String::new(), "trip planner".to_string()));
        let mut a = Answers::default();
        apply_answer(&mut a, 1, "\u{1F9EA} self test", None).unwrap();
        assert_eq!((a.emoji.as_str(), a.description.as_str()), ("\u{1F9EA}", "self test"));
        assert!(apply_answer(&mut a, 1, "\u{1F9EA} self \u{1F9EA}", None).is_err());
        assert!(apply_answer(&mut a, 1, "\u{1F9EA}\u{1F9ED} two", None).is_err());
    }

    #[test]
    fn field_caps_and_lines() {
        let long = "x".repeat(201);
        let e = check_line("Purpose", &long, MAX_ANSWER).unwrap_err();
        assert!(e.contains("prompt body"), "{e}");
        assert!(check_line("Purpose", &"x".repeat(200), MAX_ANSWER).is_ok());
        assert!(check_line("Purpose", "a\nb", MAX_ANSWER).unwrap_err().contains("prompt body"));
        assert!(check_line("Purpose", "a\u{0007}b", MAX_ANSWER).is_err());
        assert!(check_line("Purpose", "   ", MAX_ANSWER).is_err());
        assert_eq!(check_domain("NONE").unwrap(), "none");
        assert_eq!(check_model("Grok").unwrap(), "grok");
        assert!(check_model("both").is_err());
    }

    #[test]
    fn from_json_strict() {
        let ok = json!({"name": "trip-planner", "emoji": "\u{1F9ED}", "description": "trip planner", "model": "qwen", "purpose": "p", "audience": "a", "tone_constraints": "t", "domain_rules": "none"});
        let a = from_json(&ok).unwrap();
        assert_eq!(a.emoji, "\u{1F9ED}");
        let mut no_emoji = ok.clone();
        no_emoji.as_object_mut().unwrap().remove("emoji");
        assert_eq!(from_json(&no_emoji).unwrap().emoji, "");
        let mut extra = ok.clone();
        extra["role"] = json!("x");
        assert!(from_json(&extra).unwrap_err().contains("unknown field"));
        let mut missing = ok.clone();
        missing.as_object_mut().unwrap().remove("model");
        assert!(from_json(&missing).is_err());
        let mut bad = ok.clone();
        bad["emoji"] = json!("A");
        assert!(from_json(&bad).is_err());
        let mut mixed = ok;
        mixed["description"] = json!("\u{1F9ED} trip planner");
        assert!(from_json(&mixed).is_err(), "emoji belongs in the emoji field");
    }

    #[test]
    fn assembly_has_house_rules_first() {
        let b = assemble(GROUND, APPROVAL, &sample());
        assert!(b.starts_with("<HOUSE_RULES>\nGROUND RULE:"));
        let order = [GROUND, APPROVAL, LEIA, LAN_KEYS, "<PURPOSE>", "<AUDIENCE>", "<TONE_AND_CONSTRAINTS>", "<DOMAIN_RULES>", FRAME_REF];
        let mut at = 0;
        for p in order {
            let i = b[at..].find(p).unwrap_or_else(|| panic!("missing or out of order: {p}"));
            at += i + p.len();
        }
        assert!(b.contains("None beyond the house rules above."));
        assert!(!b.contains("trip planner") && !b.contains('\u{1F9ED}'), "description and emoji are metadata, not body");
    }

    #[test]
    fn caps() {
        assert_eq!(estimate_tokens(""), 0);
        assert_eq!(estimate_tokens("abcd"), 1);
        assert_eq!(estimate_tokens("abcde"), 2);
        assert_eq!(estimate_tokens("\u{1F9EA}\u{1F9EA}\u{1F9EA}\u{1F9EA}"), 1, "chars, not bytes");
        let q = body_cap(&json!({}), "qwen");
        assert_eq!((q.context_tokens, q.max_tokens, q.cap, q.from_config), (65_536, 6_553, 6_553, false));
        let g = body_cap(&json!({}), "grok");
        assert_eq!((g.context_tokens, g.cap), (1_000_000, 20_000));
        let cfg = json!({"prompt_body_caps": {"qwen": {"context_tokens": 65536, "fraction": 0.10, "max_tokens": 6553}, "grok": {"context_tokens": 1000000, "fraction": 0.02, "max_tokens": 20000}}});
        assert_eq!(body_cap(&cfg, "qwen").cap, 6553);
        assert_eq!(body_cap(&cfg, "grok").cap, 20000);
        let small = json!({"prompt_body_caps": {"qwen": {"context_tokens": 1000, "fraction": 0.05, "max_tokens": 6553}}});
        assert_eq!(body_cap(&small, "qwen").cap, 50, "fraction limit wins when lower");
        let tiny = json!({"prompt_body_caps": {"qwen": {"max_tokens": 10}}});
        assert_eq!(body_cap(&tiny, "qwen").cap, 10);
        let junk = json!({"prompt_body_caps": {"qwen": {"context_tokens": -1, "fraction": 7, "max_tokens": "x"}}});
        assert_eq!(body_cap(&junk, "qwen").cap, 6553);
    }

    #[test]
    fn upsert_preserves_other_bytes() {
        let raw = "{\n  \"a\": 1,\n  \"prompt_descriptions\": {\"x.txt\": \"general chat\"}\n}\n";
        let out = upsert_map_entry(raw, "prompt_descriptions", "n.txt", "self test").unwrap();
        assert_eq!(out, "{\n  \"a\": 1,\n  \"prompt_descriptions\": {\"x.txt\": \"general chat\", \"n.txt\": \"self test\"}\n}\n");
        let out2 = upsert_map_entry(&out, "prompt_emojis", "n.txt", "\u{1F9EA}").unwrap();
        assert!(out2.contains("\"prompt_emojis\": {\"n.txt\": \"\u{1F9EA}\"}"), "real UTF-8, not escaped: {out2}");
        assert!(out2.starts_with(&out[..out.rfind('}').unwrap()].trim_end().to_string()));
        assert!(upsert_map_entry(&out, "prompt_descriptions", "n.txt", "again").is_err());
        let empty = upsert_map_entry("{\"m\": {}}", "m", "f.txt", "v").unwrap();
        assert_eq!(empty, "{\"m\": {\"f.txt\": \"v\"}}");
        assert!(upsert_map_entry("{\"m\": 3}", "m", "f.txt", "v").is_err());
        let tricky = "{\"s\": \"}{\\\"\", \"m\": {\"k\": \"a}b\"}}";
        let t = upsert_map_entry(tricky, "m", "f.txt", "v").unwrap();
        assert_eq!(serde_json::from_str::<Value>(&t).unwrap()["m"]["f.txt"], "v");
    }

    #[test]
    fn exposed_maps_filter() {
        let cfg = json!({"prompt_emojis": {"a.txt": "\u{1F9EA}", "b.txt": "xy", "gone.txt": "\u{1F9ED}"}, "prompt_models": {"a.txt": "grok", "b.txt": "both"}});
        let files: Vec<String> = vec!["a.txt".into(), "b.txt".into()];
        assert_eq!(prompt_emojis(&cfg, &files), json!({"a.txt": "\u{1F9EA}"}));
        assert_eq!(prompt_models(&cfg, &files), json!({"a.txt": "grok"}));
    }

    #[test]
    fn stamp() {
        assert_eq!(utc_stamp(0), "19700101-000000Z");
        assert_eq!(utc_stamp(951_782_400), "20000229-000000Z");
        assert_eq!(utc_stamp(1_796_687_400), "20261207-235000Z");
    }

    #[test]
    fn create_writes_verifies_and_refuses_overwrite() {
        let h = temp_home("create");
        let lock = Mutex::new(());
        let before = fs::read_to_string(h.join("horizon.json")).unwrap();
        let c = create(&h, &lock, &sample(), "test").unwrap();
        assert_eq!(c.file, "prompts/trip-planner.txt");
        let body = fs::read_to_string(h.join("prompts/trip-planner.txt")).unwrap();
        assert!(body.starts_with("<HOUSE_RULES>\nGROUND RULE:") && body.contains(APPROVAL) && body.contains(LEIA));
        let cfg: Value = serde_json::from_str(&fs::read_to_string(h.join("horizon.json")).unwrap()).unwrap();
        assert_eq!(cfg["prompt_descriptions"]["trip-planner.txt"], "trip planner");
        assert_eq!(cfg["prompt_descriptions"]["horizon-system.txt"], "general chat");
        assert_eq!(cfg["prompt_emojis"]["trip-planner.txt"], "\u{1F9ED}");
        assert_eq!(cfg["prompt_models"]["trip-planner.txt"], "qwen");
        assert_eq!(cfg["default_model"], "Qwen4-35B-A3B-oQ4e-mtp");
        assert!(fs::read_to_string(h.join(format!("horizon.json.{}", c.backup.trim_start_matches("horizon.json.")))).unwrap() == before);
        let after = fs::read_to_string(h.join("horizon.json")).unwrap();
        let (code, v) = create(&h, &lock, &sample(), "test").unwrap_err();
        assert_eq!(code, 409, "{v}");
        assert_eq!(fs::read_to_string(h.join("horizon.json")).unwrap(), after, "refusal writes nothing");
        assert_eq!(fs::read_to_string(h.join("prompts/trip-planner.txt")).unwrap(), body);
        let _ = fs::remove_dir_all(&h);
    }

    #[test]
    fn create_refuses_over_cap_and_writes_nothing() {
        let h = temp_home("cap");
        let raw = "{\n  \"prompt_descriptions\": {},\n  \"prompt_body_caps\": {\"qwen\": {\"context_tokens\": 65536, \"fraction\": 0.10, \"max_tokens\": 50}}\n}\n";
        fs::write(h.join("horizon.json"), raw).unwrap();
        let (code, v) = create(&h, &Mutex::new(()), &sample(), "test").unwrap_err();
        assert_eq!(code, 413);
        assert_eq!(v["cap_tokens"], 50);
        assert!(v["estimated_tokens"].as_u64().unwrap() > 50);
        assert!(!h.join("prompts/trip-planner.txt").exists());
        assert_eq!(fs::read_to_string(h.join("horizon.json")).unwrap(), raw);
        let mut g = sample();
        g.model = "grok".into();
        assert!(create(&h, &Mutex::new(()), &g, "test").is_ok(), "grok cap is separate");
        let _ = fs::remove_dir_all(&h);
    }

    #[test]
    fn create_needs_house_rule_sources() {
        let h = temp_home("rules");
        fs::write(h.join("prompts/horizon-system.txt"), "<IDENTITY>\n").unwrap();
        let (code, v) = create(&h, &Mutex::new(()), &sample(), "test").unwrap_err();
        assert_eq!(code, 500, "{v}");
        assert!(!h.join("prompts/trip-planner.txt").exists());
        let _ = fs::remove_dir_all(&h);
    }

    #[test]
    fn chat_flow_replay() {
        let s = |v: &[&str]| v.iter().map(|x| x.to_string()).collect::<Vec<_>>();
        assert_eq!(route_texts(&s(&["hello"]), None), None);
        assert!(parse_command("/newprompt") && parse_command("/ NewPrompt x") && !parse_command("/newprompts") && !parse_command("say /newprompt"));
        assert!(matches!(route_texts(&s(&["/newprompt"]), None), Some(Step::Ask { idx: 0, err: None, .. })));
        match route_texts(&s(&["/newprompt", "Bad Name"]), None) {
            Some(Step::Ask { idx: 0, err: Some(_), .. }) => {}
            o => panic!("{o:?}"),
        }
        match route_texts(&s(&["/newprompt", "Bad Name", "trip-planner", "\u{1F9ED} trip planner"]), None) {
            Some(Step::Ask { idx: 2, err: None, a }) => assert_eq!(a.emoji, "\u{1F9ED}"),
            o => panic!("{o:?}"),
        }
        let full = ["/newprompt", "trip-planner", "\u{1F9ED} trip planner", "Qwen", "Plan trips.", "Blake.", "Warm; never book.", "none"];
        match route_texts(&s(&full), None) {
            Some(Step::Summary { a, err: None }) => assert_eq!((a.model.as_str(), a.domain_rules.as_str()), ("qwen", "none")),
            o => panic!("{o:?}"),
        }
        let mut with_save = full.to_vec();
        with_save.push("save");
        assert!(matches!(route_texts(&s(&with_save), None), Some(Step::Save(_))));
        let mut after = with_save.clone();
        after.push("thanks, now chat normally");
        assert_eq!(route_texts(&s(&after), None), None, "flow ends after save");
        assert_eq!(route_texts(&s(&["/newprompt", "x1", "cancel"]), None), Some(Step::Cancelled));
        assert_eq!(route_texts(&s(&["/newprompt", "cancel", "hi"]), None), None);
        let mut long = full[..4].to_vec();
        let big = "x".repeat(250);
        long.push(&big);
        match route_texts(&s(&long), None) {
            Some(Step::Ask { idx: 3, err: Some(e), .. }) => assert!(e.contains("prompt body")),
            o => panic!("{o:?}"),
        }
    }

    #[test]
    fn chat_flow_name_exists_and_save_renders() {
        let h = temp_home("chat");
        let s = |v: &[&str]| v.iter().map(|x| x.to_string()).collect::<Vec<_>>();
        match route_texts(&s(&["/newprompt", "horizon-system"]), Some(&h)) {
            Some(Step::Ask { idx: 0, err: Some(e), .. }) => assert!(e.contains("already exists")),
            o => panic!("{o:?}"),
        }
        let html = render(&h, &Mutex::new(()), Step::Save(sample()));
        assert!(html.contains("saved") && html.contains("prompts/trip-planner.txt"), "{html}");
        let again = render(&h, &Mutex::new(()), Step::Save(sample()));
        assert!(again.contains("Error 409"), "{again}");
        let ask = render(&h, &Mutex::new(()), Step::Ask { idx: 2, err: None, a: Answers::default() });
        assert!(ask.contains("question 3 of 7") && ask.contains("Tip:"));
        let _ = fs::remove_dir_all(&h);
    }
}
HD_NP_RS_EOF
cat > "$TMPD/main_add.rs" <<'HD_NP_ADD_EOF'

// ---------- /newprompt and POST /horizon/prompts/new (see newprompt.rs) ----------
/// A server-made card as the assistant reply (streamed or not), the same shape /help uses.
fn newprompt_reply(s: &mut TcpStream, stream: bool, model: &str, html: &str) {
    if stream {
        let head = &format!("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-store\r\nX-Accel-Buffering: no\r\nConnection: close\r\n{}\r\n", promptpick::header_line());
        if s.write_all(head.as_bytes()).is_err() {
            return;
        }
        let _ = s.set_nodelay(true);
        let _ = s.write_all(sse_chunk(model, Some(html), None).as_bytes());
        let _ = s.write_all(sse_chunk(model, None, Some("stop")).as_bytes());
        let _ = s.write_all(b"data: [DONE]\n\n");
        let _ = s.flush();
    } else {
        json_resp(
            s,
            200,
            &json!({"id": "hz-newprompt", "object": "chat.completion", "model": model, "choices": [{"index": 0, "message": {"role": "assistant", "content": html}, "finish_reason": "stop"}]}),
        );
    }
}

/// /newprompt typed in the chat (any model): no model call; the questionnaire is replayed from the user messages.
fn newprompt_chat(ctx: &Ctx, s: &mut TcpStream, step: newprompt::Step, stream: bool, model: &str) {
    let kind = match &step {
        newprompt::Step::Ask { idx, .. } => format!("ask{}", idx + 1),
        newprompt::Step::Summary { .. } => "summary".to_string(),
        newprompt::Step::Save(_) => "save".to_string(),
        newprompt::Step::Cancelled => "cancel".to_string(),
    };
    log(&format!("NEWPROMPT chat step={kind}"));
    let html = newprompt::render(&ctx.home, &ctx.config_lock, step);
    newprompt_reply(s, stream, model, &html)
}

/// POST /horizon/prompts/new {name, emoji?, description, model, purpose, audience, tone_constraints, domain_rules}.
/// Same-machine Host/Origin is enforced by handle(); JSON content type only (no form posts).
fn prompts_new(ctx: &Ctx, s: &mut TcpStream, req: &Req) {
    if req.body.len() > newprompt::MAX_REQUEST {
        return json_resp(s, 413, &json!({"error": format!("request body over {} bytes", newprompt::MAX_REQUEST), "verified": false}));
    }
    let ct = req.header("content-type").unwrap_or("").to_ascii_lowercase();
    if !ct.starts_with("application/json") {
        return json_resp(s, 415, &json!({"error": "Content-Type must be application/json", "verified": false}));
    }
    let Ok(v) = serde_json::from_slice::<Value>(&req.body) else {
        return json_resp(s, 400, &json!({"error": "invalid json", "verified": false}));
    };
    let a = match newprompt::from_json(&v) {
        Ok(a) => a,
        Err(e) => return json_resp(s, 400, &json!({"error": e, "verified": false})),
    };
    match newprompt::create(&ctx.home, &ctx.config_lock, &a, "api") {
        Ok(c) => json_resp(s, 200, &c.to_json()),
        Err((code, v)) => json_resp(s, code, &v),
    }
}
HD_NP_ADD_EOF
cat > "$TMPD/wiki-section.html" <<'HD_NP_WIKI_EOF'
<section id="newprompt">
<h2>New prompt workflow</h2>
<h3>What it is</h3>
<p>A guided way to make a new prompt file. Type <code>/newprompt</code> in the chat and Horizon asks seven short questions, one at a time, then saves <code>prompts/&lt;name&gt;.txt</code> and its picker details in <code>horizon.json</code>. It works with any model selected and makes no model call. The server handles the whole flow. Scripts can call the same save step directly with <code>POST /horizon/prompts/new</code>.</p>

<h3>How to use it</h3>
<p>Send <code>/newprompt</code>, then answer each question in one short line. Answers are capped at 200 characters, and the description at 60. A longer answer is refused with a note that paragraphs belong in the prompt body, which you can edit after saving. Type <code>cancel</code> at any point to stop without writing anything.</p>
<ol><li><b>Name</b>: the short file name, made of lowercase letters, digits and dashes (2 to 41 characters). It becomes <code>prompts/&lt;name&gt;.txt</code> and can't replace an existing file.</li><li><b>Description</b>: one emoji, then a few words, for the picker and Leia (for example <code>&#x1F9ED; trip planner</code>). The emoji is optional. The words must not contain any emoji.</li><li><b>Model</b>: Qwen or Grok.</li><li><b>Purpose</b>: what this prompt makes the model do.</li><li><b>Audience</b>: who it serves, or what context it runs in.</li><li><b>Tone and constraints</b>: the tone, and what the model must never do.</li><li><b>Domain rules</b>: any domain-specific rules, or <code>none</code>.</li></ol>
<p>After the last answer Horizon shows a summary with the estimated size. Type <code>save</code> to write it. The reply confirms the file, its size and that both files were re-read and matched. Open the Prompt picker to choose the new prompt.</p>
<h3>Description, emoji, model and prompt</h3>
<ul><li><b>Description</b>: plain-text metadata, stored in <code>horizon.json</code> <code>prompt_descriptions</code> and served as <code>descriptions</code> by <code>GET /horizon/prompts</code>. That map is Leia's read path: Leia reads descriptions only, never the emoji. She does not read it yet, so it is there for a future Leia index.</li><li><b>Emoji</b>: display-only, stored in <code>prompt_emojis</code> and served as <code>emojis</code>. It is never merged into <code>descriptions</code>. The picker shows the emoji, a space and the description when both exist. The hover title stays the file name. Existing prompts have no emoji.</li><li><b>Model</b>: stored in <code>prompt_models</code> and served as <code>models</code>. It picks the size cap. The picker still offers the file with either model.</li><li><b>Prompt</b>: the body in <code>prompts/&lt;name&gt;.txt</code>. It is the only part sent to the model. The description, emoji and model are never sent.</li></ul>
<h3>House rules added automatically</h3>
<p>The body always starts with a fixed preamble that is never asked for:</p>
<ol><li>The GROUND RULE (intent, validate, double-verify, complete), copied from <code>prompts/horizon-docs-rules.txt</code>.</li><li>The one-consolidated-approval-card rule, copied from the first line of <code>prompts/horizon-system.txt</code>.</li><li>The fixed Leia definition: <code>horizon__leia</code> (Leia) is Horizon's on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches a tool's full schema only when that tool is picked. She is not a file tool or a command tool.</li><li>Nothing leaves the LAN. Never print keys or tokens.</li></ol>
<p>The rules are read from the live files at save time. The sections from your answers come next: <code>PURPOSE</code>, <code>AUDIENCE</code>, <code>TONE_AND_CONSTRAINTS</code> and <code>DOMAIN_RULES</code>. The body always ends with a short <code>ANSWER_FRAME</code> line pointing to Horizon's standard olive answer frame and OPTIONS line.</p>
<h3>Size caps</h3>
<table>
<thead><tr><th>Model</th><th>Context window</th><th>Body cap</th></tr></thead>
<tbody>
<tr><td>Qwen (<code>Qwen4-35B-A3B-oQ4e-mtp</code>)</td><td>65,536 tokens: the Studio oMLX <code>/v1/models</code> reports <code>max_model_len</code> 65536</td><td>10% of the window, at most 6,553 tokens</td></tr>
<tr><td>Grok</td><td>1,000,000 tokens for <code>grok-4.3</code>, from xAI's documentation. <code>grok-4.5</code>, <code>4.6</code> and <code>4.7</code> are not verified</td><td>2% of the window, at most 20,000 tokens</td></tr>
</tbody>
</table>
<p>The cap is the smaller of <code>max_tokens</code> and <code>context_tokens</code> times <code>fraction</code>. It covers the whole assembled body, preamble included. Tokens are estimated as characters divided by 4, rounded up, so the count is an estimate and not a tokenizer count. A body over the cap is refused with HTTP 413, the numbers, and nothing written. To change a cap, edit <code>prompt_body_caps</code> in <code>horizon.json</code>. It is read on every save, so no rebuild or restart is needed.</p>
<h3>Data flow</h3>
<ol><li>Chat path: <code>/newprompt</code> is intercepted before any model is chosen, like <code>/help</code>. Each reply card is rebuilt from the user messages sent since the latest <code>/newprompt</code>, so the server keeps no session state.</li><li>Save, from the chat or from <code>POST /horizon/prompts/new</code> with <code>{name, emoji?, description, model, purpose, audience, tone_constraints, domain_rules}</code>:<ul><li>Every field is validated, and any other field is refused.</li><li>The body is assembled and checked against the cap.</li><li><code>horizon.json</code> is backed up to <code>horizon.json.bak.&lt;UTC stamp&gt;-newprompt</code>.</li><li>The prompt file is written without ever overwriting.</li><li>The three metadata entries are added with every other byte of <code>horizon.json</code> left alone.</li><li>Both files are re-read. On any mismatch, both are rolled back and the save returns 500.</li></ul></li><li>The endpoint answers only this machine's own Host and Origin and accepts only JSON. It returns <code>{file, description, emoji, model, bytes, estimated_tokens, cap_tokens, verified:true}</code>. Errors are 400 for a bad field, 409 when the name exists and 413 when the body is over the cap.</li><li>Each save writes a <code>NEWPROMPT</code> line to <code>horizon.log</code>.</li></ol>
<h3>Key files and settings</h3>
<ul><li><code>server/src/newprompt.rs</code> holds the questionnaire, validation, assembly, caps, save and tests. <code>server/src/main.rs</code> holds <code>prompts_new</code>, <code>newprompt_chat</code> and the <code>emojis</code> and <code>models</code> maps in <code>prompts_list</code>.</li><li><code>rendered/chat.html</code>: the picker's emoji display, marked <code>HD-NEWPROMPT-EMOJI</code>.</li><li><code>horizon.json</code>: <code>prompt_descriptions</code>, <code>prompt_emojis</code>, <code>prompt_models</code> and <code>prompt_body_caps</code>.</li><li>@@CAPS_NOTE@@</li></ul>
<h3>Limits</h3>
<ul><li>While a questionnaire is open, every message counts as the next answer until <code>save</code>, <code>cancel</code> or <code>/new</code>.</li><li>It only creates prompts. To edit one, change the file by hand. Nothing is deleted.</li><li>The answer-frame line only points to the frame. A prompt picked in place of <code>horizon-system.txt</code> does not carry the frame's full styles.</li><li>The emoji must be a single emoji, with no letters or digits.</li><li><code>/newprompt</code> is not in the olive Tools strip. Type it instead.</li></ul>
<p class="top"><a href="#top">&uarr; back to top</a></p>
</section>

HD_NP_WIKI_EOF
cat > "$TMPD/driver.py" <<'HD_NP_PY_EOF'
#!/usr/bin/env python3
"""hd-newprompt driver (run by hd-newprompt.sh, which drops this file and its payloads into a temp dir).
INTENT -> VALIDATE -> act -> DOUBLE-VERIFY -> COMPLETE; any failure after the first backup restores everything."""
import hashlib, html.parser, json, math, os, re, shutil, subprocess, sys, time, urllib.error, urllib.request

os.environ["TZ"] = "America/Los_Angeles"
if hasattr(time, "tzset"):
    time.tzset()
TMPD = sys.argv[1]
H = os.path.expanduser("~/horizon")
os.chdir(H)
URL = "http://127.0.0.1:8091"
TS = time.strftime("%Y%m%d-%H%M%S")
SUF = TS + "-newprompt"
RS, MCTX, PAGE, JSONF, BIN, WIKI = "server/src/main.rs", "server/src/mediactx.rs", "rendered/chat.html", "horizon.json", "bin/horizon-server", "media/horizon-help.html"
NEWRS = "server/src/newprompt.rs"
LEIA = "horizon__leia (Leia) is Horizon's on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches a tool's full schema only when that tool is picked. She is not a file tool or a command tool."
FRAME_REF = "Use Horizon's standard olive answer frame and end every reply with its OPTIONS line"
EMOJI = "\U0001F9EA"
SELF = "hd-selftest-" + TS
SELF_FILE = SELF + ".txt"
BACKUPS, CREATED, MOVED = [], [], []
ST = {"restart": False, "caps": "not attempted", "step": "init", "done": False}
OUT = open(os.path.join(H, "tools", "hd-newprompt.out"), "a", encoding="utf-8") if os.path.isdir(os.path.join(H, "tools")) else None


def say(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    if OUT:
        OUT.write(s + "\n"); OUT.flush()


def step(n):
    ST["step"] = n
    say("\n==== STEP %s  %s" % (n, time.strftime("%I:%M:%S %p %Z")))


class Stop(Exception):
    """Clean stop before anything changed."""


class Mismatch(Exception):
    """Failure after changes: roll back."""


def check(cond, why):
    if not cond:
        raise Mismatch(why)


def http(method, path, body=None, ctype="application/json", timeout=30):
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8"))
    req = urllib.request.Request(URL + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return 0, str(e).encode()


def jget(path):
    c, b = http("GET", path)
    try:
        return c, b, json.loads(b.decode("utf-8"))
    except Exception:
        return c, b, None


def rd(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def wr(p, s):
    tmp = p + ".tmp-hdnewprompt"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(s)
    os.replace(tmp, p)


def md5(p):
    with open(p, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def bk(p):
    if not os.path.exists(p):
        return
    b = p + ".bak." + SUF
    shutil.copy2(p, b)
    BACKUPS.append((p, b))
    say("backup:", b)


def run(cmd, cwd=None, timeout=1800):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def health(wait=30):
    c = 0
    for _ in range(wait):
        c, _b = http("GET", "/health", timeout=3)
        if c == 200:
            return 200
        time.sleep(1)
    return c


def restart():
    rc, out = run(["systemctl", "--user", "restart", "horizon.service"], timeout=60)
    say("restart rc=%d; /health %s" % (rc, health()))


def move_aside(p, tag):
    if os.path.exists(p):
        d = "%s.%s.%s" % (p, tag, TS)
        os.replace(p, d)
        MOVED.append(d)
        say("  moved aside:", p, "->", d)


def atomic_copy(src, dst):
    tmp = dst + ".tmp-np"
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def rollback(why):
    if ST["done"]:
        return
    ST["done"] = True
    say("\nROLLBACK (failed in step %s)" % ST["step"])
    for p, b in BACKUPS:
        try:
            atomic_copy(b, p); say("  restored", p)
        except Exception as e:
            say("  RESTORE FAILED", p, e)
    for p in CREATED:
        move_aside(p, "rolledback")
    move_aside(os.path.join("prompts", SELF_FILE), "rolledback")
    if ST["restart"]:
        restart()
    say("MISMATCH:", why)
    say("rollback commands:")
    for p, b in BACKUPS:
        say("  cp -a %s %s" % (b, p))
    say("  systemctl --user restart horizon.service")


def flex(anchor):
    """Anchor text -> regex: exact tokens, any whitespace where the anchor has a space."""
    return re.compile(r"\s*".join(re.escape(t) for t in anchor.split()))


def once(name, text, pat, probs, flags=0):
    rx = pat if hasattr(pat, "finditer") else re.compile(pat, flags)
    m = list(rx.finditer(text))
    say("  anchor %-34s x%d" % (name, len(m)))
    if len(m) != 1:
        probs.append("%s found %d times" % (name, len(m)))
        return None
    return m[0]


# ---------------- anchors ----------------
A_MODS = re.compile(r"^mod [a-z_]+;[ \t]*$", re.M)
A_HELP = re.compile(r"^([ \t]*)if help::route\(&body\)\.is_some\(\) \{[ \t]*$", re.M)
A_ROUTE = re.compile(r'^([ \t]*)\("GET", "/horizon/prompts"\) => prompts_list\(ctx, &mut s\),[ \t]*$', re.M)
A_403 = re.compile(r'^([ \t]*)403 => "Forbidden",[ \t]*$', re.M)
A_MAIN = re.compile(r"^fn main\(\) \{[ \t]*$", re.M)
A_LISTRESP = re.compile(r'^([ \t]*)json_resp\(s, 200, &json!\(\{(.*)"descriptions": descriptions\}\)\);[ \t]*$', re.M)
J_VARS = flex('var descriptions = {}, filesSeen = [];')
J_TAKE = flex('if (d && d.descriptions && typeof d.descriptions === "object") descriptions = d.descriptions;')
J_DESCOF = flex('function descOf(f) {')
J_RET = flex('return { text: d, tag: shared > 1 ? backendTag(f) : "" };')
CAPS_TEXT = "guided questionnaire that writes a new prompt file plus its picker description (any model, no model call)"


def plan(rs, page, mctx):
    probs = []
    say("main.rs:")
    mods = list(A_MODS.finditer(rs))
    say("  anchor %-34s x%d" % ("mod lines", len(mods)))
    if not mods:
        probs.append("no 'mod x;' lines")
    if re.search(r"^mod newprompt;", rs, re.M):
        probs.append("mod newprompt already declared")
    once("chat_completions help::route", rs, A_HELP, probs)
    once("route GET /horizon/prompts", rs, A_ROUTE, probs)
    once("respond_h 403 reason", rs, A_403, probs)
    once("fn main", rs, A_MAIN, probs)
    fi = rs.find("fn prompts_list(")
    fe = rs.find("\n}\n", fi) if fi >= 0 else -1
    if fi < 0 or fe < 0:
        probs.append("fn prompts_list not found")
    else:
        body = rs[fi:fe]
        once("prompts_list descriptions resp", body, A_LISTRESP, probs)
        for need in ("let files = ", "let cfg = config(ctx);", "prompt_descriptions(&cfg, &files)"):
            if need not in body:
                probs.append("prompts_list lacks %r" % need)
    for need, what in (("config_lock", "Ctx.config_lock"), ("fn sse_chunk(", "sse_chunk"), ("fn json_resp(", "json_resp"), ("fn html_esc(", "html_esc"),
                       ("const MIASMA_BOX", "MIASMA_BOX"), ("const MIASMA_CAP", "MIASMA_CAP"), ("fn log(", "log"), ("fn header(&self", "Req::header")):
        if need not in rs:
            probs.append("main.rs lacks " + what)
    for bad in ("fn prompts_new(", "fn newprompt_chat(", "/horizon/prompts/new"):
        if bad in rs:
            probs.append("main.rs already has " + bad)
    if "pub fn msg_text" not in mctx:
        probs.append("mediactx.rs lacks pub fn msg_text")
    pp = rd("server/src/promptpick.rs") if os.path.exists("server/src/promptpick.rs") else ""
    if "pub fn list(home: &Path)" not in pp:
        probs.append("promptpick.rs lacks pub fn list(home: &Path)")
    say("rendered/chat.html:")
    if "HD-PROMPT-DESC BEGIN" not in page or "HD-PROMPT-DESC END" not in page:
        probs.append("chat.html lacks the HD-PROMPT-DESC block (description build not live?)")
    if "HD-NEWPROMPT-EMOJI" in page:
        probs.append("chat.html already has HD-NEWPROMPT-EMOJI")
    once("js descriptions vars", page, J_VARS, probs)
    once("js takeDescriptions descriptions", page, J_TAKE, probs)
    m = once("js descOf", page, J_DESCOF, probs)
    if m:
        eol = page.find("\n", m.end())
        line = page[page.rfind("\n", 0, m.start()) + 1:eol]
        if not line.rstrip().endswith("}"):
            probs.append("js descOf is not a one-line function")
    once("js shownDesc return", page, J_RET, probs)
    return probs


def patch_rust(rs):
    add = rd(os.path.join(TMPD, "main_add.rs"))
    last = list(A_MODS.finditer(rs))[-1]
    rs = rs[:last.end()] + "\nmod newprompt;" + rs[last.end():]
    m = A_HELP.search(rs); ind = m.group(1)
    rs = rs[:m.start()] + ("%sif let Some(step) = newprompt::route(&body, &ctx.home) {\n%s    return newprompt_chat(ctx, s, step, stream, &req_model);\n%s}\n" % (ind, ind, ind)) + rs[m.start():]
    m = A_ROUTE.search(rs); ind = m.group(1)
    rs = rs[:m.end()] + '\n%s("POST", "/horizon/prompts/new") => prompts_new(ctx, &mut s, &req),' % ind + rs[m.end():]
    m = A_403.search(rs); ind = m.group(1)
    extra = "".join('\n%s%s' % (ind, l) for l, c in (('409 => "Conflict",', "409 =>"), ('413 => "Payload Too Large",', "413 =>"), ('415 => "Unsupported Media Type",', "415 =>")) if c not in rs)
    rs = rs[:m.end()] + extra + rs[m.end():]
    fi = rs.find("fn prompts_list(")
    fe = rs.find("\n}\n", fi)
    body = rs[fi:fe]
    m = A_LISTRESP.search(body); ind = m.group(1)
    new = ('%slet emojis = newprompt::prompt_emojis(&cfg, &files);\n%slet models = newprompt::prompt_models(&cfg, &files);\n'
           '%sjson_resp(s, 200, &json!({%s"descriptions": descriptions, "emojis": emojis, "models": models}));') % (ind, ind, ind, m.group(2))
    body = body[:m.start()] + new + body[m.end():]
    rs = rs[:fi] + body + rs[fe:]
    m = A_MAIN.search(rs)
    rs = rs[:m.start()] + add.strip("\n") + "\n\n" + rs[m.start():]
    return rs


def patch_page(page):
    m = J_VARS.search(page)
    eol = page.find("\n", m.end())
    page = page[:eol] + '\n  var emojis = {}; /* HD-NEWPROMPT-EMOJI: display-only emoji per prompt file (horizon.json prompt_emojis, served as "emojis"); never merged into descriptions */' + page[eol:]
    m = J_TAKE.search(page)
    eol = page.find("\n", m.end())
    page = page[:eol] + '\n    if (d && d.emojis && typeof d.emojis === "object") emojis = d.emojis; /* HD-NEWPROMPT-EMOJI */' + page[eol:]
    m = J_DESCOF.search(page)
    eol = page.find("\n", m.end())
    page = page[:eol] + '\n  function withEmoji(f, d) { var e = f && emojis[f]; return (typeof e === "string" && e.trim() && d) ? e.trim() + " " + d : d; } /* HD-NEWPROMPT-EMOJI */' + page[eol:]
    m = J_RET.search(page)
    page = page[:m.start()] + 'return { text: withEmoji(f, d), tag: shared > 1 ? backendTag(f) : "" };' + page[m.end():]
    return page


def patch_caps(src):
    """Best effort: clone the /help line of the Grok RUNTIME CAPABILITIES list. Returns (new_src, note)."""
    lines = src.split("\n")
    cand = [i for i, l in enumerate(lines) if '"/help' in l]
    rawc = [i for i, l in enumerate(lines) if re.match(r"^\s*[-*]\s*/help\b", l)]
    if len(cand) == 1:
        i = cand[0]; l = lines[i]
        lits = re.findall(r'"((?:[^"\\]|\\.)*)"', l)
        if len(lits) == 1 and lits[0].startswith("/help"):
            sep = re.match(r"/help(\W*)", lits[0]).group(1) or " - "
            new = l.replace('"%s"' % lits[0], '"/newprompt%s%s"' % (sep, CAPS_TEXT), 1)
        elif len(lits) == 2 and lits[0].startswith("/help"):
            new = l.replace('"%s"' % lits[0], '"/newprompt"', 1).replace('"%s"' % lits[1], '"%s"' % CAPS_TEXT, 1)
        else:
            return src, "skipped: the /help CAPS line has an unknown shape: %s" % l.strip()[:120]
    elif len(cand) == 0 and len(rawc) == 1:
        i = rawc[0]; l = lines[i]
        m = re.match(r"^(\s*[-*]\s*)/help(\W*)", l)
        new = "%s/newprompt%s%s" % (m.group(1), m.group(2) or " - ", CAPS_TEXT)
    else:
        return src, "skipped: /help appears %d times as a literal and %d times as a list line in mediactx.rs" % (len(cand), len(rawc))
    if "/newprompt" in src:
        return src, "skipped: mediactx.rs already mentions /newprompt"
    lines.insert(i + 1, new)
    say("  CAPS line added:", new.strip()[:160])
    return "\n".join(lines), "patched"


def cargo_test_build():
    rc, out = run(["cargo", "test", "--offline"], cwd="server")
    tail = [l for l in out.splitlines() if l.startswith(("test ", "test result", "error", "running")) or "panicked" in l]
    say("\n".join(tail[-60:]))
    return rc, out


def caps_cfg():
    return '"prompt_body_caps": {"qwen": {"context_tokens": 65536, "fraction": 0.10, "max_tokens": 6553}, "grok": {"context_tokens": 1000000, "fraction": 0.02, "max_tokens": 20000}}'


def add_top_key(raw, keytext):
    end = raw.rstrip().rfind("}")
    head = raw[:end].rstrip()
    sep = "" if head.endswith("{") or head.endswith(",") else ","
    new = head + sep + "\n  " + keytext + "\n" + raw[end:]
    old, nv = json.loads(raw), json.loads(new)
    if any(nv.get(k) != v for k, v in old.items()) or len(nv) != len(old) + 1:
        raise Mismatch("adding a top-level key changed other horizon.json keys")
    return new


def est(s):
    return math.ceil(len(s) / 4)


def cap_of(cfg, model):
    d = {"qwen": (65536, 0.10, 6553), "grok": (1000000, 0.02, 20000)}[model]
    c = (cfg.get("prompt_body_caps") or {}).get(model) or {}
    ctx = c.get("context_tokens") if isinstance(c.get("context_tokens"), int) and c.get("context_tokens") > 0 else d[0]
    fr = c.get("fraction") if isinstance(c.get("fraction"), (int, float)) and 0 < c.get("fraction") <= 1 else d[1]
    mx = c.get("max_tokens") if isinstance(c.get("max_tokens"), int) and c.get("max_tokens") > 0 else d[2]
    return min(mx, math.floor(ctx * fr))


def node_bin():
    n = shutil.which("node")
    if n:
        return n
    try:
        n = json.loads(rd(JSONF))["mcp_local_servers"]["playwright"]["command"]
        return n if os.path.exists(n) else None
    except Exception:
        return None


def picker_text(page_html, prompts_json, file):
    """Run the served picker's HD-PROMPT-DESC functions in node with the live /horizon/prompts data."""
    nb = node_bin()
    if not nb:
        return None, "node not found"
    a = page_html.find("/* HD-PROMPT-DESC BEGIN"); b = page_html.find("/* HD-PROMPT-DESC END */")
    if a < 0 or b < 0:
        return None, "HD-PROMPT-DESC block not in served page"
    js = ('var defaults = { local: "horizon-system.txt", xai: "grok-system.txt" };\nfunction origFetch() { return Promise.reject(new Error("off")); }\nfunction addRows() {}\n'
          + page_html[a:b] + '\nvar fs = require("fs"); var d = JSON.parse(fs.readFileSync(process.argv[2], "utf8")); takeDescriptions(d);\n'
          'process.stdout.write(JSON.stringify({sel: shownDesc(process.argv[3]).text, sys: shownDesc("horizon-system.txt").text, grok: shownDesc("grok-system.txt").text}));\n')
    jp = os.path.join(TMPD, "picker.js"); dp = os.path.join(TMPD, "prompts.json")
    with open(jp, "w", encoding="utf-8") as f:
        f.write(js)
    with open(dp, "wb") as f:
        f.write(prompts_json)
    rc, out = run([nb, jp, dp, file], timeout=30)
    if rc != 0:
        return None, "node rc=%d: %s" % (rc, out[-300:])
    return json.loads(out), "ok"


def main():
    say("INTENT: add /newprompt (7-question chat flow) + POST /horizon/prompts/new, prompt_emojis/prompt_models/prompt_body_caps, picker emoji display, wiki section. Started", time.strftime("%Y-%m-%d %I:%M:%S %p %Z"))
    step("1 VALIDATE live state (read-only)")
    hc = health(5)
    if hc != 200:
        raise Stop("/health is %s, not 200" % hc)
    c, raw0, p0 = jget("/horizon/prompts")
    if c != 200 or not isinstance(p0, dict) or "descriptions" not in p0:
        raise Stop("GET /horizon/prompts has no \"descriptions\" (HTTP %s): the description feature is not live" % c)
    if "emojis" in p0 or "models" in p0:
        raise Stop("/horizon/prompts already has emojis/models: this build looks applied already")
    say("OLD /horizon/prompts:", raw0.decode("utf-8", "replace"))
    cfg0 = json.loads(rd(JSONF))
    if not isinstance(cfg0.get("prompt_descriptions"), dict):
        raise Stop("horizon.json has no prompt_descriptions object")
    sys_first = rd("prompts/horizon-system.txt").split("\n", 1)[0].strip()
    if "approval card" not in sys_first.lower():
        raise Stop("first line of prompts/horizon-system.txt is not the approval-card rule: %r" % sys_first[:100])
    g = [l.strip() for l in rd("prompts/horizon-docs-rules.txt").splitlines() if l.strip().startswith("GROUND RULE:")]
    if len(g) != 1:
        raise Stop("prompts/horizon-docs-rules.txt has %d GROUND RULE lines (want 1)" % len(g))
    if os.path.exists(NEWRS):
        raise Stop(NEWRS + " already exists")
    if os.path.exists(os.path.join("prompts", SELF_FILE)):
        raise Stop("self-test name already exists")
    if not shutil.which("cargo"):
        raise Stop("cargo not on PATH")
    wiki0 = rd(WIKI)
    for need in ('<section id="tbd">', '<li><a href="#tbd">What is still TBD</a></li>'):
        if wiki0.count(need) != 1:
            raise Stop("wiki anchor %r found %d times" % (need, wiki0.count(need)))
    if 'id="newprompt"' in wiki0:
        raise Stop("wiki already has id=newprompt")
    rs0, page0 = rd(RS), rd(PAGE)
    mctx0 = rd(MCTX) if os.path.exists(MCTX) else ""
    probs = plan(rs0, page0, mctx0)
    if probs:
        raise Stop("; ".join(probs))
    say("VALIDATE: all anchors found exactly once; node for picker check:", node_bin() or "not found")

    step("2 BACKUPS")
    for f in (RS, MCTX, PAGE, JSONF, BIN):
        bk(f)
    check(len(BACKUPS) == 5, "expected 5 backups, made %d" % len(BACKUPS))

    step("3 PATCH")
    shutil.copy2(os.path.join(TMPD, "newprompt.rs"), NEWRS); CREATED.append(NEWRS); say("wrote", NEWRS)
    wr(RS, patch_rust(rs0)); say("patched", RS)
    wr(PAGE, patch_page(page0)); say("patched", PAGE)
    newm, ST["caps"] = patch_caps(mctx0)
    if newm != mctx0:
        wr(MCTX, newm)
    say("CAPS:", ST["caps"])
    raw = rd(JSONF)
    if "prompt_body_caps" not in cfg0:
        wr(JSONF, add_top_key(raw, caps_cfg())); say("horizon.json: prompt_body_caps added")
    else:
        say("horizon.json: prompt_body_caps already present, left as is:", json.dumps(cfg0["prompt_body_caps"]))
    cfg1 = json.loads(rd(JSONF))
    check(all(cfg1.get(k) == v for k, v in cfg0.items()), "horizon.json: existing keys changed")
    for f, b in BACKUPS:
        if f == BIN:
            continue
        old, new = rd(b), rd(f)
        say("  %s: %+d lines" % (f, new.count("\n") - old.count("\n")))
    check("withEmoji(f, d)" in rd(PAGE) and "prompts_new(ctx, &mut s, &req)" in rd(RS), "patch markers missing after write")

    step("4 BUILD: cargo test, cargo build --release, install, restart")
    rc, out = cargo_test_build()
    if rc != 0 and ST["caps"] == "patched":
        say("cargo test failed with the CAPS edit; retrying once without it")
        shutil.copy2(MCTX + ".bak." + SUF, MCTX)
        ST["caps"] = "reverted: the build failed with the CAPS edit, so /newprompt is not in Grok's runtime list"
        rc, out = cargo_test_build()
    check(rc == 0, "cargo test failed")
    passed = sum(int(x) for x in re.findall(r"test result: ok\. (\d+) passed", out))
    np_tests = len(re.findall(r"^test newprompt::tests::\S+ \.\.\. ok", out, re.M))
    say("tests passed: %d (newprompt: %d)" % (passed, np_tests))
    check(np_tests >= 15, "newprompt tests did not all run (%d)" % np_tests)
    rc, out = run(["cargo", "build", "--release", "--offline"], cwd="server")
    say("\n".join(out.splitlines()[-3:]))
    check(rc == 0, "cargo build --release failed")
    atomic_copy("server/target/release/horizon-server", BIN)
    ST["restart"] = True
    restart()
    check(health() == 200, "/health not 200 after restart")

    step("5 DOUBLE-VERIFY the build")
    c, raw1, p1 = jget("/horizon/prompts")
    check(c == 200 and isinstance(p1, dict), "/horizon/prompts HTTP %s" % c)
    say("NEW /horizon/prompts:", raw1.decode("utf-8", "replace"))
    check(p1.get("files") == p0.get("files") and p1.get("defaults") == p0.get("defaults") and p1.get("descriptions") == p0.get("descriptions"), "files/defaults/descriptions changed")
    check(isinstance(p1.get("emojis"), dict) and isinstance(p1.get("models"), dict), "emojis/models maps missing")
    check(not p1["emojis"].get("horizon-system.txt") and not p1["emojis"].get("grok-system.txt"), "existing prompts got an emoji")
    pc, pg = http("GET", "/admin/chat")
    check(pc == 200 and b"HD-NEWPROMPT-EMOJI" in pg, "served /admin/chat lacks the emoji logic (HTTP %s)" % pc)

    step("6 LIVE PROOF through the endpoint")
    pre = JSONF + ".bak." + SUF + "-preselftest"
    shutil.copy2(JSONF, pre); say("backup:", pre)
    pay = {"name": SELF, "emoji": EMOJI, "description": "self test", "model": "qwen", "purpose": "Check the new prompt workflow end to end.",
           "audience": "The hd-newprompt build script only.", "tone_constraints": "Plain; never act on anything.", "domain_rules": "none"}
    c, b = http("POST", "/horizon/prompts/new", pay)
    say("POST %s -> HTTP %s %s" % (SELF, c, b.decode("utf-8", "replace")[:400]))
    check(c == 200, "self-test POST HTTP %s" % c)
    r = json.loads(b.decode("utf-8"))
    check(r.get("verified") is True and r.get("file") == "prompts/" + SELF_FILE, "endpoint reply not verified")
    pth = os.path.join("prompts", SELF_FILE)
    body = rd(pth)
    check(os.path.getsize(pth) == r.get("bytes"), "file size %d != reported %s" % (os.path.getsize(pth), r.get("bytes")))
    check(body.startswith("<HOUSE_RULES>\nGROUND RULE:") and sys_first in body and LEIA in body and "Nothing leaves the LAN. Never print keys or tokens." in body and FRAME_REF in body,
          "body is missing house rules or the frame reference")
    check("self test" not in body and EMOJI not in body, "metadata leaked into the body")
    cfgS = json.loads(rd(JSONF))
    cap = cap_of(cfgS, "qwen")
    say("size: %d chars, estimate %d tokens (ceil(chars/4)) vs qwen cap %d; endpoint said %s/%s" % (len(body), est(body), cap, r.get("estimated_tokens"), r.get("cap_tokens")))
    check(est(body) == r.get("estimated_tokens") and cap == r.get("cap_tokens") and est(body) <= cap, "estimate/cap disagree")
    rawS = open(JSONF, "rb").read()
    check(cfgS["prompt_emojis"].get(SELF_FILE) == EMOJI, "prompt_emojis entry wrong")
    check(cfgS["prompt_descriptions"].get(SELF_FILE) == "self test", "prompt_descriptions entry wrong")
    check(cfgS["prompt_models"].get(SELF_FILE) == "qwen", "prompt_models entry wrong")
    check(rawS.count(EMOJI.encode("utf-8")) == 1 and b"\\ud83e" not in rawS.lower(), "emoji not stored once as real UTF-8")
    check(all(EMOJI not in json.dumps(v, ensure_ascii=False) for k, v in cfgS.items() if k != "prompt_emojis"), "emoji outside prompt_emojis")
    c, rawP, pS = jget("/horizon/prompts")
    check(c == 200 and SELF_FILE in pS.get("files", []), "/horizon/prompts does not list the self-test file")
    check(pS["descriptions"].get(SELF_FILE) == "self test", "descriptions != 'self test': %r" % pS["descriptions"].get(SELF_FILE))
    check(pS["emojis"].get(SELF_FILE) == EMOJI and pS["models"].get(SELF_FILE) == "qwen", "emojis/models wrong in /horizon/prompts")
    check(EMOJI.encode("utf-8") in rawP, "/horizon/prompts does not carry the emoji as raw UTF-8")
    say("/horizon/prompts: descriptions=%r emojis=%r models=%r" % (pS["descriptions"][SELF_FILE], pS["emojis"][SELF_FILE], pS["models"][SELF_FILE]))
    pc, pg = http("GET", "/admin/chat")
    pk, why = picker_text(pg.decode("utf-8"), rawP, SELF_FILE)
    if pk is None:
        say("picker check: NOT RUN (%s)" % why)
        ST["picker"] = "not run: " + why
    else:
        say("picker check (served code + live data): self-test shows %r; horizon-system shows %r" % (pk["sel"], pk["sys"]))
        check(pk["sel"] == EMOJI + " self test", "picker shows %r, want %r" % (pk["sel"], EMOJI + " self test"))
        check(pk["sys"] == pS["descriptions"].get("horizon-system.txt", "horizon-system.txt"), "existing prompt display changed")
        ST["picker"] = "PASS: %s" % pk["sel"]
    m1, f1 = md5(JSONF), md5(pth)
    c, b = http("POST", "/horizon/prompts/new", pay)
    say("second POST same name -> HTTP %s %s" % (c, b.decode("utf-8", "replace")[:200]))
    check(c == 409 and md5(JSONF) == m1 and md5(pth) == f1, "second POST was not refused cleanly with 409")
    big = dict(pay, name=SELF + "-big", domain_rules="x" * 5000)
    c, b = http("POST", "/horizon/prompts/new", big)
    say("oversized field POST -> HTTP %s %s" % (c, b.decode("utf-8", "replace")[:200]))
    check(c == 400 and md5(JSONF) == m1 and not os.path.exists("prompts/%s-big.txt" % SELF), "oversized field not refused cleanly")
    capcopy = JSONF + ".captest-" + TS
    shutil.copy2(JSONF, capcopy)
    try:
        t = rd(JSONF)
        if t.count('"max_tokens": 6553') == 1:
            wr(JSONF, t.replace('"max_tokens": 6553', '"max_tokens": 50'))
        else:
            d = json.loads(t); d["prompt_body_caps"]["qwen"]["max_tokens"] = 50; wr(JSONF, json.dumps(d, ensure_ascii=False, indent=2) + "\n")
        m50 = md5(JSONF)
        c, b = http("POST", "/horizon/prompts/new", dict(pay, name=SELF + "-cap"))
        say("over-cap POST (qwen max_tokens set to 50 for this test) -> HTTP %s %s" % (c, b.decode("utf-8", "replace")[:300]))
        rj = json.loads(b.decode("utf-8")) if b[:1] == b"{" else {}
        ok413 = c == 413 and rj.get("cap_tokens") == 50 and (rj.get("estimated_tokens") or 0) > 50 and md5(JSONF) == m50 and not os.path.exists("prompts/%s-cap.txt" % SELF)
    finally:
        shutil.copy2(capcopy, JSONF)
        os.replace(capcopy, capcopy + ".done")
    check(md5(JSONF) == m1, "horizon.json not restored exactly after the cap test")
    check(ok413, "over-cap POST was not refused cleanly with 413")
    log = os.path.join(H, "horizon.log")
    if os.path.exists(log):
        n = sum(1 for l in open(log, errors="replace").read().splitlines()[-400:] if "NEWPROMPT ok file=prompts/" + SELF_FILE in l)
        say("horizon.log NEWPROMPT ok lines for the self-test:", n)
        ST["log"] = n
    say("cleanup: moving the self-test prompt aside and restoring horizon.json from", pre)
    os.replace(pth, pth + ".bak." + SUF + "-selftest")
    cur, prv = json.loads(rd(JSONF)), json.loads(rd(pre))
    for k in ("prompt_descriptions", "prompt_emojis", "prompt_models"):
        if isinstance(cur.get(k), dict):
            cur[k].pop(SELF_FILE, None)
            if not cur[k] and k not in prv:
                cur.pop(k)
    if cur == prv:
        shutil.copy2(pre, JSONF); say("  horizon.json restored byte-for-byte")
    else:
        wr(JSONF, json.dumps(cur, ensure_ascii=False, indent=2) + "\n"); say("  horizon.json changed meanwhile; removed only the self-test entries")
    c, _r, pE = jget("/horizon/prompts")
    check(c == 200 and SELF_FILE not in pE.get("files", []) and SELF_FILE not in json.dumps(pE), "self-test entries still served")
    check(pE.get("descriptions") == p0.get("descriptions") and pE.get("files") == p0.get("files"), "prompt list differs from before after cleanup")

    step("7 WIKI section (only after the live proof passed)")
    bk(WIKI)
    sec = rd(os.path.join(TMPD, "wiki-section.html"))
    note = ("<code>server/src/mediactx.rs</code> (<code>CAPS</code>): <code>/newprompt</code> is listed in Grok's RUNTIME CAPABILITIES." if ST["caps"] == "patched"
            else "<code>/newprompt</code> is not yet in Grok's RUNTIME CAPABILITIES list (<code>CAPS</code> in <code>server/src/mediactx.rs</code>); Grok may not know the command exists.")
    sec = sec.replace("@@CAPS_NOTE@@", note)
    li = '<li><a href="#newprompt">New prompt workflow</a></li>\n'
    w1 = wiki0.replace('<li><a href="#tbd">What is still TBD</a></li>', li + '<li><a href="#tbd">What is still TBD</a></li>', 1)
    w1 = w1.replace('<section id="tbd">', sec + '<section id="tbd">', 1)
    wr(WIKI, w1)
    w2 = rd(WIKI)
    check(w2.replace(sec, "", 1).replace(li, "", 1) == wiki0, "wiki: something besides the new section and contents link changed")

    class P(html.parser.HTMLParser):
        def __init__(s):
            super().__init__(); s.stack = []; s.bad = []
        def handle_starttag(s, t, a):
            if t in ("section", "ul", "ol", "table", "tbody", "thead", "tr", "p", "h2", "h3"):
                s.stack.append(t)
        def handle_endtag(s, t):
            if t in ("section", "ul", "ol", "table", "tbody", "thead", "tr", "p", "h2", "h3"):
                if not s.stack or s.stack[-1] != t:
                    s.bad.append(t)
                else:
                    s.stack.pop()
    pp = P(); pp.feed(sec); pp.close()
    check(not pp.bad and not pp.stack, "wiki section tags unbalanced: %r %r" % (pp.bad, pp.stack))
    pp2 = P(); pp2.feed(w2); pp2.close()
    say("wiki parse: new section balanced; whole page unbalanced tags (pre-existing included): %d" % len(pp2.bad))
    c, hb = http("GET", "/horizon/help")
    check(c == 200 and b'id="newprompt"' in hb and b"New prompt workflow" in hb and b'href="#newprompt"' in hb, "GET /horizon/help does not serve the new section")
    ST["done"] = True
    step("COMPLETE")
    say("CAPS:", ST["caps"])
    say("picker:", ST.get("picker"))
    say("backups:"); [say("  %s -> %s" % x) for x in BACKUPS]
    say("rollback: " + "; ".join("cp -a %s %s" % (b, p) for p, b in BACKUPS) + "; systemctl --user restart horizon.service")
    say("COMPLETE: /newprompt + POST /horizon/prompts/new live; self-test passed and cleaned up; wiki section #newprompt served. Refresh the chat page with Ctrl+Shift+R.")


if __name__ == "__main__":
    try:
        main()
    except Stop as e:
        say("STOP (nothing changed): %s" % e)
        sys.exit(3)
    except BaseException as e:
        if isinstance(e, SystemExit) and e.code == 0:
            raise
        rollback("%s: %s" % (type(e).__name__, e))
        sys.exit(5)
HD_NP_PY_EOF
set +e
python3 "$TMPD/driver.py" "$TMPD"
RC=$?
set -e
echo "hd-newprompt exit code: $RC (0 COMPLETE, 3 STOP nothing changed, 5 MISMATCH rolled back)"
if [ "$RC" = 0 ]; then "$H/tools/hz-postcheck.sh" --change "/newprompt questionnaire (hd-newprompt)" --gate pass || RC=7
else "$H/tools/hz-postcheck.sh" --change "/newprompt questionnaire (hd-newprompt)" --gate fail || true; fi
exit "$RC"
