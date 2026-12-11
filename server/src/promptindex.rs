//! Leia prompt index: media/leia/prompt-index.md, one entry per prompt keyed by its exact file name (like the TOOLS catalog).
//! Leia resolves a prompt description against it by plain word overlap and returns an enriched background.
//! No model call, no embeddings: lowercase words, split on non-alphanumerics, stopwords dropped.
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

pub const INDEX_REL: &str = "media/leia/prompt-index.md";
/// Fallback LAN rule (same text as newprompt::LAN_KEYS) when the index's _rules section has none.
pub const LAN_RULE: &str = "Nothing leaves the LAN. Never print keys or tokens.";
/// At most this many matched entries contribute background.
pub const MAX_MATCHES: usize = 2;

const STOP: &[&str] = &[
    "a", "an", "the", "and", "or", "but", "if", "of", "to", "in", "on", "for", "with", "by", "as", "at", "from", "into", "about", "is", "are",
    "was", "were", "be", "been", "it", "its", "this", "that", "these", "those", "you", "your", "me", "my", "we", "our", "i", "he", "she",
    "they", "them", "do", "does", "not", "no", "so", "than", "then", "too", "very", "can", "will", "just", "any", "all", "each", "every",
    "use", "used", "using", "when", "what", "which", "who", "how", "also", "only", "one", "make", "makes", "should", "must", "never", "always",
    "test", "prompt", "prompts", "txt", "model",
];

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Entry {
    pub key: String,
    pub file: String,
    pub model: String,
    pub description: String,
    pub when_to_use: String,
    pub background: String,
    pub status: String,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Index {
    pub lan_rule: String,
    pub entries: Vec<Entry>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Enriched {
    pub ground: String,
    pub lan: String,
    /// (key, description, overlap score) for each entry whose background was pulled in.
    pub matches: Vec<(String, String, usize)>,
    /// One line per matched entry: "From <key> (<description>): <background>".
    pub background: Vec<String>,
}

impl Enriched {
    pub fn text(&self) -> String {
        let mut v = vec![self.ground.clone(), self.lan.clone()];
        v.extend(self.background.iter().cloned());
        v.join("\n")
    }
}

pub fn words(s: &str) -> Vec<String> {
    s.to_lowercase()
        .split(|c: char| !c.is_alphanumeric())
        .filter(|w| !w.is_empty() && !STOP.contains(w))
        .map(String::from)
        .collect()
}

pub fn word_set(s: &str) -> BTreeSet<String> {
    words(s).into_iter().collect()
}

pub fn index_path(home: &Path) -> PathBuf {
    home.join(INDEX_REL)
}

/// "## key" starts an entry; "- field: value" lines fill it. "## _rules" holds the always-included rules.
pub fn parse(text: &str) -> Index {
    let mut idx = Index::default();
    let mut cur: Option<Entry> = None;
    let mut in_rules = false;
    for line in text.lines() {
        let t = line.trim();
        if let Some(h) = t.strip_prefix("## ") {
            if let Some(e) = cur.take() {
                idx.entries.push(e);
            }
            let h = h.trim().trim_matches('\u{60}').to_string();
            in_rules = h == "_rules";
            if !in_rules {
                cur = Some(Entry { key: h, status: "live".into(), ..Default::default() });
            }
            continue;
        }
        let Some(kv) = t.strip_prefix("- ") else { continue };
        let Some((k, v)) = kv.split_once(':') else { continue };
        let (k, v) = (k.trim().to_ascii_lowercase(), v.trim().to_string());
        if in_rules {
            if k == "lan_rule" {
                idx.lan_rule = v;
            }
            continue;
        }
        if let Some(e) = cur.as_mut() {
            match k.as_str() {
                "file" => e.file = v,
                "model" => e.model = v.to_ascii_lowercase(),
                "description" => e.description = v,
                "when_to_use" => e.when_to_use = v,
                "background" => e.background = v,
                "status" => e.status = v.to_ascii_lowercase(),
                _ => {}
            }
        }
    }
    if let Some(e) = cur.take() {
        idx.entries.push(e);
    }
    idx
}

pub fn load(home: &Path) -> Result<Index, String> {
    let p = index_path(home);
    let t = fs::read_to_string(&p).map_err(|e| format!("read {INDEX_REL}: {e}"))?;
    let idx = parse(&t);
    if idx.entries.is_empty() {
        return Err(format!("{INDEX_REL} has no entries"));
    }
    Ok(idx)
}

/// The one "GROUND RULE:" line of prompts/horizon-docs-rules.txt, read live so it cannot drift.
pub fn ground_rule(home: &Path) -> Result<String, String> {
    let rules = fs::read_to_string(home.join("prompts/horizon-docs-rules.txt")).map_err(|e| format!("read prompts/horizon-docs-rules.txt: {e}"))?;
    let g: Vec<&str> = rules.lines().map(str::trim).filter(|l| l.starts_with("GROUND RULE:")).collect();
    if g.len() != 1 {
        return Err(format!("prompts/horizon-docs-rules.txt has {} GROUND RULE lines (want 1)", g.len()));
    }
    Ok(g[0].to_string())
}

fn model_ok(entry_model: &str, model: &str) -> bool {
    entry_model.is_empty() || entry_model == "any" || model.is_empty() || entry_model == model
}

/// Live entries scored by word overlap with the query; same-model (or "any") entries are preferred.
pub fn score(idx: &Index, query: &str, model: &str) -> Vec<(usize, bool, Entry)> {
    let q = word_set(query);
    let model = model.trim().to_ascii_lowercase();
    let mut out: Vec<(usize, bool, Entry)> = idx
        .entries
        .iter()
        .filter(|e| e.status != "archived")
        .map(|e| {
            let ew = word_set(&format!("{} {} {}", e.description, e.when_to_use, e.background));
            (q.intersection(&ew).count(), model_ok(&e.model, &model), e.clone())
        })
        .filter(|(s, _, _)| *s > 0)
        .collect();
    if out.iter().any(|(_, m, _)| *m) {
        out.retain(|(_, m, _)| *m);
    }
    // Stable: index order breaks ties, so the first entry (general chat) wins an even match.
    out.sort_by(|a, b| b.0.cmp(&a.0).then(b.1.cmp(&a.1)));
    out
}

pub fn enrich_with(idx: &Index, ground: &str, description: &str, purpose: &str, model: &str) -> Enriched {
    let lan = if idx.lan_rule.contains("Nothing leaves the LAN") { idx.lan_rule.clone() } else { LAN_RULE.to_string() };
    let query = format!("{description} {purpose}");
    let mut matches = Vec::new();
    let mut background = Vec::new();
    for (s, _, e) in score(idx, &query, model).into_iter().filter(|(_, _, e)| !e.background.is_empty()).take(MAX_MATCHES) {
        background.push(format!("From {} ({}): {}", e.key, e.description, e.background));
        matches.push((e.key.clone(), e.description.clone(), s));
    }
    Enriched { ground: ground.to_string(), lan, matches, background }
}

/// Leia's prompt mode for the /newprompt wizard: description (+ purpose, model) in, enriched background out.
pub fn enrich(home: &Path, description: &str, purpose: &str, model: &str) -> Result<Enriched, String> {
    let idx = load(home)?;
    let ground = ground_rule(home)?;
    Ok(enrich_with(&idx, &ground, description, purpose, model))
}

fn home_dir() -> PathBuf {
    std::env::var("HOME").map(|h| PathBuf::from(h).join("horizon")).unwrap_or_else(|_| PathBuf::from("."))
}

/// horizon__leia {"prompt": "...", "model"?: "qwen"|"grok"} (no "name"): resolve a prompt description against the index.
pub fn leia_prompt_mode(home: Option<&Path>, q: &str, model: &str) -> (Value, String) {
    let t0 = std::time::Instant::now();
    let (res, line) = leia_prompt_inner(home, q, model);
    let us = t0.elapsed().as_micros();
    crate::leiastat::record_from_log(&line, us);
    (res, format!("{line} us={us}"))
}

/// Prompt mode without timing or status record (lookup_gated times the whole call itself).
pub fn leia_prompt_inner(home: Option<&Path>, q: &str, model: &str) -> (Value, String) {
    let h = home.map(Path::to_path_buf).unwrap_or_else(home_dir);
    match enrich(&h, q, "", model) {
        Ok(en) => {
            let keys: Vec<String> = en.matches.iter().map(|(k, _, s)| format!("{k}:{s}")).collect();
            (json!({"content": [{"type": "text", "text": format!("Leia prompt index match for {q:?}: {}\nBACKGROUND:\n{}", if keys.is_empty() { "none".to_string() } else { keys.join(", ") }, en.text())}],
                    "isError": false, "matches": en.matches.iter().map(|(k, d, s)| json!({"key": k, "description": d, "score": s})).collect::<Vec<_>>()}),
             format!("LEIA prompt ok query_words={} matches={}", words(q).len(), keys.join(",")))
        }
        Err(e) => (json!({"content": [{"type": "text", "text": format!("LEIA PROMPT FAIL: {e}")}], "isError": true}), format!("LEIA PROMPT FAIL {e}")),
    }
}

/// After a successful /newprompt save: append the new prompt's entry (backup first). Never fails the save; returns a log line.
pub fn append_entry(home: &Path, file: &str, model: &str, description: &str, when_to_use: &str, background: &str, stamp: &str) -> Result<String, String> {
    let p = index_path(home);
    let old = fs::read_to_string(&p).map_err(|e| format!("read {INDEX_REL}: {e}"))?;
    if parse(&old).entries.iter().any(|e| e.key == file) {
        return Err(format!("{INDEX_REL} already has an entry for {file}"));
    }
    let bak = p.with_file_name(format!("prompt-index.md.bak.{stamp}-newprompt"));
    fs::write(&bak, old.as_bytes()).map_err(|e| format!("backup {INDEX_REL}: {e}"))?;
    let one = |s: &str| s.split_whitespace().collect::<Vec<_>>().join(" ");
    let entry = format!(
        "\n## {file}\n- file: prompts/{file}\n- model: {}\n- description: {}\n- when_to_use: {}\n- background: {}\n- status: live\n",
        one(model), one(description), one(when_to_use), one(background)
    );
    let mut new = old.clone();
    if !new.ends_with('\n') {
        new.push('\n');
    }
    new.push_str(&entry);
    let tmp = p.with_file_name(format!(".prompt-index.md.tmp-{}", std::process::id()));
    fs::write(&tmp, new.as_bytes()).and_then(|_| fs::rename(&tmp, &p)).map_err(|e| format!("write {INDEX_REL}: {e}"))?;
    let back = fs::read_to_string(&p).map_err(|e| format!("re-read {INDEX_REL}: {e}"))?;
    if back != new || !parse(&back).entries.iter().any(|e| e.key == file) {
        let _ = fs::write(&p, old.as_bytes());
        return Err(format!("{INDEX_REL} verify failed; restored"));
    }
    Ok(format!("index entry added for {file} backup={}", bak.file_name().and_then(|n| n.to_str()).unwrap_or("")))
}

#[cfg(test)]
mod tests {
    use super::*;

    const IDX: &str = "# Leia prompt index\n\n## _rules\n- ground_rule: read live from prompts/horizon-docs-rules.txt\n- lan_rule: Nothing leaves the LAN. Never print keys or tokens.\n\n## horizon-system.txt\n- file: prompts/horizon-system.txt\n- model: qwen\n- description: general chat\n- when_to_use: everyday general chat and quick answers on local Qwen\n- background: QWENBG local Qwen chat with the olive frame\n- status: live\n\n## grok-system.txt\n- file: prompts/grok-system.txt\n- model: grok\n- description: general chat\n- when_to_use: general chat on Grok\n- background: GROKBG cloud Grok chat\n- status: live\n\n## horizon-system.v1-original.txt\n- model: qwen\n- description: general chat original\n- background: OLDBG\n- status: archived\n";

    #[test]
    fn parses_rules_and_entries() {
        let i = parse(IDX);
        assert_eq!(i.lan_rule, LAN_RULE);
        assert_eq!(i.entries.len(), 3);
        assert_eq!(i.entries[0].key, "horizon-system.txt");
        assert_eq!(i.entries[0].description, "general chat");
        assert_eq!(i.entries[2].status, "archived");
    }

    #[test]
    fn multiword_overlap_prefers_model_and_skips_archived() {
        let i = parse(IDX);
        let q = enrich_with(&i, "GROUND RULE: x", "general chat test", "", "qwen");
        assert_eq!(q.matches.first().map(|m| m.0.as_str()), Some("horizon-system.txt"));
        assert!(q.background.iter().any(|b| b.contains("QWENBG")));
        assert!(!q.background.iter().any(|b| b.contains("GROKBG") || b.contains("OLDBG")));
        let g = enrich_with(&i, "GROUND RULE: x", "general chat", "", "grok");
        assert_eq!(g.matches.first().map(|m| m.0.as_str()), Some("grok-system.txt"));
        let none = enrich_with(&i, "GROUND RULE: x", "zebra", "", "qwen");
        assert!(none.matches.is_empty());
        assert!(none.text().starts_with("GROUND RULE: x\nNothing leaves the LAN."));
    }

    #[test]
    fn words_split_and_stop() {
        assert_eq!(words("General-chat, the TEST!"), vec!["general", "chat"]);
    }
}
