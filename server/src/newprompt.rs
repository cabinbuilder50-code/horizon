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
    Q { key: "purpose", title: "Purpose", ask: "What it makes the model do, as a short phrase, not a paragraph (e.g. plan weekend trips). Leia adds the house rules and matching background herself." },
    Q { key: "audience", title: "Audience", ask: "Who it serves, as a short phrase (e.g. Blake at home)." },
    Q { key: "tone_constraints", title: "Tone and constraints", ask: "Tone and hard limits, as a short phrase (e.g. warm; never book anything). Skip the LAN and ground rules: they are always added." },
    Q { key: "domain_rules", title: "Domain rules", ask: "Domain rules as a short phrase, or none (e.g. prices in USD)." },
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
    let d = normalize_phrase(&check_line("Domain rules", raw, MAX_ANSWER)?);
    Ok(if d.eq_ignore_ascii_case("none") || d.eq_ignore_ascii_case("none.") { "none".into() } else { d })
}

/// Purpose, audience and tone: one line, then normalized to a short phrase.
pub fn check_short(title: &str, raw: &str) -> Result<String, String> {
    Ok(normalize_phrase(&check_line(title, raw, MAX_ANSWER)?))
}

// ---------- trim-awareness: short phrases, padding flags, duplicate removal ----------

/// Filler lead-ins dropped from the start of an answer (repeatedly). Real content is never cut: if nothing would be left, the answer is kept.
pub const LEAD_INS: &[&str] = &[
    "i want it to", "i want this to", "i want the model to", "i'd like it to", "i would like it to", "i need it to", "this prompt should",
    "the prompt should", "it should", "the idea is to", "the goal is to", "basically", "essentially", "honestly", "i think", "so", "well", "um",
    "okay", "ok", "just",
];
/// Hedge and filler words that make an answer look like padding.
pub const HEDGES: &[&str] = &[
    "basically", "really", "very", "just", "maybe", "perhaps", "kind of", "sort of", "somewhat", "i think", "i guess", "probably", "actually",
    "literally", "honestly", "try to", "hopefully", "generally", "pretty much", "in general", "stuff", "and so on", "etc",
];
pub const PAD_WORDS: usize = 25;
/// A sentence is a duplicate when at least this share of its words appear in the rule or background text.
pub const DUP_OVERLAP: f64 = 0.7;

/// Collapse whitespace and drop filler lead-ins ("I want it to", "basically"...). Never returns an empty string for non-empty input.
pub fn normalize_phrase(s: &str) -> String {
    let orig = s.split_whitespace().collect::<Vec<_>>().join(" ");
    let mut t = orig.clone();
    loop {
        let low = t.to_ascii_lowercase();
        let mut cut = None;
        for l in LEAD_INS {
            if low.starts_with(l) && t.is_char_boundary(l.len()) {
                let rest = &t[l.len()..];
                if rest.starts_with([' ', ',', ':']) {
                    let r = rest.trim_start_matches([' ', ',', ':']);
                    if !r.is_empty() {
                        cut = Some(r.to_string());
                        break;
                    }
                }
            }
        }
        match cut {
            Some(r) => t = r,
            None => break,
        }
    }
    if t.is_empty() {
        return orig;
    }
    if t != orig {
        let mut c = t.chars();
        if let Some(f) = c.next() {
            t = f.to_uppercase().collect::<String>() + c.as_str();
        }
    }
    t
}

/// Split one-line text into sentences, keeping each sentence's end mark.
pub fn sentences(s: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    let cs: Vec<char> = s.chars().collect();
    for (i, c) in cs.iter().enumerate() {
        cur.push(*c);
        if matches!(c, '.' | ';' | '!' | '?') && cs.get(i + 1).map_or(true, |n| n.is_whitespace()) {
            if !cur.trim().is_empty() {
                out.push(cur.trim().to_string());
            }
            cur.clear();
        }
    }
    if !cur.trim().is_empty() {
        out.push(cur.trim().to_string());
    }
    out
}

/// Rule/background word sets a sentence is checked against: (label, words).
pub type DupSets = Vec<(&'static str, std::collections::BTreeSet<String>)>;

pub fn dup_sets(ground: &str, lan: &str, background: &str) -> DupSets {
    use crate::promptindex::word_set;
    let mut v: DupSets = vec![("the ground rule", word_set(ground)), ("the LAN rule", word_set(lan))];
    if !background.trim().is_empty() {
        v.push(("Leia's background", word_set(background)));
    }
    v
}

fn dup_label(sentence: &str, sets: &DupSets) -> Option<&'static str> {
    if sentence.contains(crate::promptindex::LAN_RULE) || sentence.contains("Nothing leaves the LAN") {
        return Some("the LAN rule");
    }
    if sentence.contains("GROUND RULE:") {
        return Some("the ground rule");
    }
    let w = crate::promptindex::word_set(sentence);
    if w.len() < 3 {
        return None;
    }
    sets.iter()
        .find(|(_, set)| !set.is_empty() && w.intersection(set).count() as f64 / w.len() as f64 >= DUP_OVERLAP)
        .map(|(l, _)| *l)
}

/// (kept text, dropped (sentence, label)) for one answer.
pub fn dedup_answer(s: &str, sets: &DupSets) -> (String, Vec<(String, &'static str)>) {
    let mut kept = Vec::new();
    let mut dropped = Vec::new();
    for sn in sentences(s) {
        match dup_label(&sn, sets) {
            Some(l) => dropped.push((sn, l)),
            None => kept.push(sn),
        }
    }
    (kept.join(" "), dropped)
}

/// Short "trim?" reasons for one answer (empty when it looks like purpose, not padding).
pub fn trim_flags(s: &str, sets: &DupSets) -> Vec<String> {
    let mut why = Vec::new();
    let n = s.split_whitespace().count();
    if n > PAD_WORDS {
        why.push(format!("{n} words; aim for a short phrase"));
    }
    let low = format!(" {} ", s.to_lowercase().chars().map(|c| if c.is_alphanumeric() || c == '\'' { c } else { ' ' }).collect::<String>().split_whitespace().collect::<Vec<_>>().join(" "));
    let hits: Vec<&str> = HEDGES.iter().copied().filter(|h| low.contains(&format!(" {h} "))).collect();
    if !hits.is_empty() {
        why.push(format!("filler: {}", hits.join(", ")));
    }
    let (_, dropped) = dedup_answer(s, sets);
    let mut labels: Vec<&str> = dropped.iter().map(|(_, l)| *l).collect();
    labels.dedup();
    for l in labels {
        why.push(format!("repeats {l} (dropped on save)"));
    }
    why
}

/// The saved body plus what Leia matched and what was dropped as a duplicate.
pub struct Built {
    pub body: String,
    pub ground: String,
    pub lan: String,
    pub background: String,
    pub matches: Vec<(String, String, usize)>,
    pub fallback: Option<String>,
    pub dropped: Vec<(&'static str, String, &'static str)>,
    pub kept: Answers,
    /// Microseconds spent in Leia's prompt-index enrichment for this build.
    pub leia_us: u128,
}

impl Built {
    pub fn sets(&self) -> DupSets {
        dup_sets(&self.ground, &self.lan, &self.background)
    }
    pub fn leia_note(&self) -> String {
        match &self.fallback {
            Some(why) => format!("prompt index unavailable ({why}); fixed template used"),
            None if self.matches.is_empty() => "no index entry overlapped; ground rule and LAN rule only".to_string(),
            None => format!("matched {}", self.matches.iter().map(|(k, d, s)| format!("{k} ({d}, overlap {s})")).collect::<Vec<_>>().join(", ")),
        }
    }
}

/// Leia's enriched background (ground rule + LAN rule + description-matched background), then only what it does not already cover.
pub fn build(home: &Path, a: &Answers) -> Result<Built, String> {
    let (ground, approval) = house_rules(home)?;
    let leia_t0 = std::time::Instant::now();
    let enriched = crate::promptindex::enrich(home, &a.description, &a.purpose, &a.model);
    let leia_us = leia_t0.elapsed().as_micros();
    crate::leiastat::record(if enriched.is_ok() { "prompt_enrichment" } else { "fail" }, &a.description, enriched.is_ok(), leia_us);
    let (lan, background, matches, fallback) = match enriched {
        Ok(en) => (en.lan.clone(), en.background.join("\n"), en.matches.clone(), None),
        Err(e) => (LAN_KEYS.to_string(), String::new(), Vec::new(), Some(e)),
    };
    let rules_only = dup_sets(&ground, &lan, "");
    let all = dup_sets(&ground, &lan, &background);
    let mut kept = a.clone();
    let mut dropped = Vec::new();
    {
        let mut fix = |field: &'static str, v: &mut String, sets: &DupSets| {
            if v == "none" {
                return;
            }
            let (k, d) = dedup_answer(v, sets);
            for (sn, l) in d {
                dropped.push((field, sn, l));
            }
            *v = if k.trim().is_empty() { "Covered by the background above.".to_string() } else { k };
        };
        // Purpose drove the match, so it is only checked against the two rules, never against the background it matched.
        fix("purpose", &mut kept.purpose, &rules_only);
        fix("audience", &mut kept.audience, &all);
        fix("tone_constraints", &mut kept.tone_constraints, &all);
        fix("domain_rules", &mut kept.domain_rules, &all);
    }
    let body = if fallback.is_some() {
        assemble(&ground, &approval, &kept)
    } else {
        let domain = if kept.domain_rules == "none" { "None beyond the background and house rules above." } else { kept.domain_rules.as_str() };
        let bg = if background.is_empty() { String::new() } else { format!("{background}\n") };
        format!(
            "<BACKGROUND>\n{ground}\n{lan}\n{bg}</BACKGROUND>\n<HOUSE_RULES>\n{approval}\n{LEIA}\n</HOUSE_RULES>\n<PURPOSE>\n{}\n</PURPOSE>\n<AUDIENCE>\n{}\n</AUDIENCE>\n<TONE_AND_CONSTRAINTS>\n{}\n</TONE_AND_CONSTRAINTS>\n<DOMAIN_RULES>\n{}\n</DOMAIN_RULES>\n<ANSWER_FRAME>\n{FRAME_REF}\n</ANSWER_FRAME>\n",
            kept.purpose, kept.audience, kept.tone_constraints, domain
        )
    };
    let lan_n = body.matches(lan.as_str()).count();
    let g_n = body.matches("GROUND RULE:").count();
    if lan_n != 1 || g_n != 1 {
        return Err(format!("assembled body has {g_n} ground rules and {lan_n} LAN rules (want exactly 1 each); nothing written"));
    }
    Ok(Built { body, ground, lan, background, matches, fallback, dropped, kept, leia_us })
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
        3 => a.purpose = check_short("Purpose", raw)?,
        4 => a.audience = check_short("Audience", raw)?,
        5 => a.tone_constraints = check_short("Tone and constraints", raw)?,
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
        purpose: check_short("Purpose", &s("purpose")?)?,
        audience: check_short("Audience", &s("audience")?)?,
        tone_constraints: check_short("Tone and constraints", &s("tone_constraints")?)?,
        domain_rules: check_domain(&s("domain_rules")?)?,
    };
    validate_all(&a)?;
    Ok(a)
}

// ---------- assembly and caps ----------

/// (GROUND RULE paragraph from prompts/horizon-docs-rules.txt, approval-card line = first line of prompts/horizon-system.txt), read live.
/// The approval-card line is found by content, not by line number: the first line starting "When multiple actions require" that
/// mentions an approval card, else the first non-CHAIN RULE line. The CHAIN RULE line (read live, const fallback) follows it,
/// so the returned "approval" text carries both house rules exactly once.
pub fn house_rules(home: &Path) -> Result<(String, String), String> {
    let sys = fs::read_to_string(home.join("prompts/horizon-system.txt")).map_err(|e| format!("read prompts/horizon-system.txt: {e}"))?;
    let (approval, chain) = approval_and_chain(&sys)?;
    let approval = format!("{approval}\n{chain}");
    let rules = fs::read_to_string(home.join("prompts/horizon-docs-rules.txt")).map_err(|e| format!("read prompts/horizon-docs-rules.txt: {e}"))?;
    let g: Vec<&str> = rules.lines().map(str::trim).filter(|l| l.starts_with("GROUND RULE:")).collect();
    if g.len() != 1 {
        return Err(format!("house rule source changed: prompts/horizon-docs-rules.txt has {} GROUND RULE lines (want 1)", g.len()));
    }
    Ok((g[0].to_string(), approval))
}

pub const CHAIN_RULE: &str = "CHAIN RULE: When several functions or tasks can run in sequence without breaking anything, run them as one chain: fold related sequential work into one script per job and raise one approval card, never one card per step.";

/// (approval-card line, CHAIN RULE line) from the text of prompts/horizon-system.txt.
pub fn approval_and_chain(sys: &str) -> Result<(String, String), String> {
    let lines: Vec<&str> = sys.lines().map(str::trim).collect();
    let is_chain = |l: &str| l.starts_with("CHAIN RULE:");
    let by_prefix = lines.iter().find(|l| !is_chain(l) && l.starts_with("When multiple actions require") && l.to_ascii_lowercase().contains("approval card"));
    let approval = by_prefix.or_else(|| lines.iter().find(|l| !is_chain(l) && !l.is_empty())).copied().unwrap_or("").to_string();
    if !approval.to_ascii_lowercase().contains("approval card") {
        return Err("house rule source changed: prompts/horizon-system.txt has no approval-card rule line".into());
    }
    let chain = lines.iter().find(|l| is_chain(l)).copied().unwrap_or(CHAIN_RULE).to_string();
    Ok((approval, chain))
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
    pub leia: String,
    pub dropped: usize,
}

impl Created {
    pub fn to_json(&self) -> Value {
        json!({"file": self.file, "description": self.description, "emoji": if self.emoji.is_empty() { Value::Null } else { Value::String(self.emoji.clone()) },
               "model": self.model, "bytes": self.bytes, "estimated_tokens": self.est_tokens, "cap_tokens": self.cap.cap,
               "estimate": "ceil(chars/4)", "backup": self.backup, "leia": self.leia, "dropped_duplicates": self.dropped, "verified": true})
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
    let built = build(home, a).map_err(|m| err(500, m))?;
    if let Some(why) = &built.fallback {
        crate::log(&format!("NEWPROMPT index fallback file={file} via={via} reason={why}"));
    }
    let body = built.body.clone();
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
    // Add the new prompt to Leia's index. Never fails the save.
    let k = &built.kept;
    let entry_bg = format!("Audience: {}. Tone and constraints: {}", k.audience.trim_end_matches('.'), k.tone_constraints);
    match crate::promptindex::append_entry(home, &file, &a.model, &a.description, &k.purpose, &entry_bg, &stamp) {
        Ok(m) => crate::log(&format!("NEWPROMPT index ok file={file} {m}")),
        Err(e) => crate::log(&format!("NEWPROMPT index skipped file={file} reason={e}")),
    }
    crate::log(&format!("NEWPROMPT leia file={file} via={via} {} dropped_duplicates={} us={}", built.leia_note(), built.dropped.len(), built.leia_us));
    crate::log(&format!(
        "NEWPROMPT ok file=prompts/{file} via={via} model={} bytes={} est_tokens={est} cap={} desc_chars={} emoji={} backup={bak_name} verified=true",
        a.model, body.len(), cap.cap, a.description.chars().count(), !a.emoji.is_empty()
    ));
    Ok(Created { file: format!("prompts/{file}"), description: a.description.clone(), emoji: a.emoji.clone(), model: a.model.clone(), bytes: body.len(), est_tokens: est, cap, backup: bak_name, leia: built.leia_note(), dropped: built.dropped.len() })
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
            let built = build(home, &a);
            let sets = match &built {
                Ok(b) => b.sets(),
                Err(_) => DupSets::new(),
            };
            let mut rows = Vec::new();
            for (i, r) in answer_rows(&a).into_iter().enumerate() {
                rows.push(r);
                let (title, v) = match i {
                    3 => ("Purpose", &a.purpose),
                    4 => ("Audience", &a.audience),
                    5 => ("Tone and constraints", &a.tone_constraints),
                    6 => ("Domain rules", &a.domain_rules),
                    _ => continue,
                };
                let f = trim_flags(v, &sets);
                if !f.is_empty() {
                    rows.push(row("trim?", &format!("{title}: {}", f.join("; "))));
                }
            }
            match built {
                Ok(b) => {
                    let body = b.body.clone();
                    rows.push(row("Leia:", &b.leia_note()));
                    for (field, sn, l) in &b.dropped {
                        rows.push(row("Will drop:", &format!("{field}: \"{sn}\" (repeats {l})")));
                    }
                    let cfg = fs::read_to_string(home.join("horizon.json")).ok().and_then(|s| serde_json::from_str::<Value>(&s).ok()).unwrap_or(json!({}));
                    let cap = body_cap(&cfg, &a.model);
                    let est = estimate_tokens(&body);
                    let verdict = if est > cap.cap { "over the cap; save will be refused" } else { "within the cap" };
                    rows.push(row("Size:", &format!("about {est} tokens (ceil(chars/4)) of a {}-token cap, {verdict}. Leia's background and the house rules are added automatically.", cap.cap)));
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
                    row("Leia:", &c.leia),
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
    fn approval_found_by_content_and_chain_rule_once() {
        let sys = format!("{CHAIN_RULE}\n{APPROVAL}\n<IDENTITY>\nx\n</IDENTITY>\n");
        let (a, c) = approval_and_chain(&sys).unwrap();
        assert_eq!((a.as_str(), c.as_str()), (APPROVAL, CHAIN_RULE));
        // old layout (no chain line): approval still line 1, chain falls back to the const
        let (a, c) = approval_and_chain(&format!("{APPROVAL}\n<IDENTITY>\n")).unwrap();
        assert_eq!((a.as_str(), c.as_str()), (APPROVAL, CHAIN_RULE));
        // chain line mentions an approval card but must never be picked as the approval line
        assert!(approval_and_chain(&format!("{CHAIN_RULE}\n<IDENTITY>\n")).is_err());
        // reworded approval line: falls back to the first non-CHAIN RULE line
        let (a, _) = approval_and_chain(&format!("{CHAIN_RULE}\nBundle every approval card into one.\nrest\n")).unwrap();
        assert_eq!(a, "Bundle every approval card into one.");
        let h = temp_home("chain");
        fs::write(h.join("prompts/horizon-system.txt"), sys).unwrap();
        let c = create(&h, &Mutex::new(()), &sample(), "test").unwrap();
        let body = fs::read_to_string(h.join(&c.file)).unwrap();
        assert_eq!(body.matches("CHAIN RULE:").count(), 1, "{body}");
        assert_eq!(body.matches(APPROVAL).count(), 1);
        assert!(body.find(APPROVAL).unwrap() < body.find("CHAIN RULE:").unwrap());
        assert!(!body.contains(&format!("{CHAIN_RULE}\n{CHAIN_RULE}")));
        let _ = fs::remove_dir_all(&h);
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
    fn index_home(tag: &str) -> PathBuf {
        let h = temp_home(tag);
        fs::create_dir_all(h.join("media/leia")).unwrap();
        fs::write(h.join("media/leia/prompt-index.md"), "# idx\n\n## _rules\n- lan_rule: Nothing leaves the LAN. Never print keys or tokens.\n\n## horizon-system.txt\n- file: prompts/horizon-system.txt\n- model: qwen\n- description: general chat\n- when_to_use: everyday general chat on local Qwen\n- background: QWENBG local Qwen answers inside the olive frame\n- status: live\n").unwrap();
        h
    }

    #[test]
    fn normalize_drops_lead_ins_only() {
        assert_eq!(normalize_phrase("  Basically   I want it to  plan trips "), "Plan trips");
        assert_eq!(normalize_phrase("basically"), "basically", "never empties an answer");
        assert_eq!(normalize_phrase("Soft tone"), "Soft tone", "'so' only as a whole word");
        assert_eq!(check_domain(" basically none ").unwrap(), "none");
    }

    #[test]
    fn trim_flags_and_dedup() {
        let sets = dup_sets(GROUND, LAN_KEYS, "");
        let t = "Be really friendly and kind of casual. Nothing leaves the LAN. Never print keys or tokens.";
        let f = trim_flags(t, &sets);
        assert!(f.iter().any(|x| x.starts_with("filler:") && x.contains("really") && x.contains("kind of")), "{f:?}");
        assert!(f.iter().any(|x| x.contains("the LAN rule")), "{f:?}");
        let (k, d) = dedup_answer(t, &sets);
        assert_eq!(k, "Be really friendly and kind of casual.");
        assert_eq!(d.len(), 2);
        let long = "word ".repeat(30);
        assert!(trim_flags(&long, &sets).iter().any(|x| x.contains("30 words")));
        assert!(trim_flags("Plan weekend trips", &sets).is_empty());
    }

    #[test]
    fn create_with_index_uses_background_once_each_and_appends_entry() {
        let h = index_home("idx");
        let mut a = sample();
        a.name = "chat-test".into();
        a.description = "general chat test".into();
        a.tone_constraints = "Be warm. Nothing leaves the LAN. Never print keys or tokens.".into();
        let c = create(&h, &Mutex::new(()), &a, "test").unwrap();
        let body = fs::read_to_string(h.join("prompts/chat-test.txt")).unwrap();
        assert!(body.starts_with("<BACKGROUND>\nGROUND RULE:"), "{body}");
        assert_eq!(body.matches("GROUND RULE:").count(), 1);
        assert_eq!(body.matches(LAN_KEYS).count(), 1);
        assert!(body.contains("QWENBG") && body.contains(APPROVAL) && body.contains(LEIA) && body.contains(FRAME_REF) && body.contains("Be warm."));
        assert!(c.leia.contains("horizon-system.txt"), "{}", c.leia);
        assert_eq!(c.dropped, 2);
        let idx = fs::read_to_string(h.join("media/leia/prompt-index.md")).unwrap();
        assert!(idx.contains("## chat-test.txt") && idx.contains("- description: general chat test"));
        let html = render(&h, &Mutex::new(()), Step::Summary { a: Answers { name: "other".into(), ..a.clone() }, err: None });
        assert!(html.contains("trim?") && html.contains("Size:") && html.contains("Will drop:") && html.contains("horizon-system.txt"), "{html}");
        let _ = fs::remove_dir_all(&h);
    }
}
