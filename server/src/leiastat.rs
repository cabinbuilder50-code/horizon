//! Leia status: an in-memory record of her last action plus a cheap self-check, for GET /horizon/leia/status.
//! Nothing here writes a log line; the polling pane must stay silent in horizon.log.
use serde_json::{json, Value};
use std::path::Path;
use std::sync::Mutex;
use std::time::Instant;

#[derive(Clone, Debug)]
struct Last {
    kind: &'static str,
    name: String,
    ok: bool,
    micros: u128,
    at: u64,
}

static LAST: Mutex<Option<Last>> = Mutex::new(None);

fn now_secs() -> u64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

/// kind: "tool_load" | "index_lookup" | "prompt_enrichment" | "fail".
pub fn record(kind: &'static str, name: &str, ok: bool, micros: u128) {
    if let Ok(mut g) = LAST.lock() {
        *g = Some(Last { kind, name: name.chars().take(160).collect(), ok, micros, at: now_secs() });
    }
}

fn field<'a>(line: &'a str, key: &str) -> &'a str {
    match line.find(key) {
        Some(i) => {
            let rest = &line[i + key.len()..];
            rest.split(' ').next().unwrap_or("")
        }
        None => "",
    }
}

/// Classify one Leia log line (the text returned by lazytools / promptindex) and record it.
pub fn classify(line: &str) -> Option<(&'static str, String, bool)> {
    if line.starts_with("LEIA ok ") {
        Some(("tool_load", field(line, "name=").to_string(), true))
    } else if line.starts_with("LEIA prompt ok") {
        let m = field(line, "matches=");
        Some(("index_lookup", if m.is_empty() { "no match".to_string() } else { m.to_string() }, true))
    } else if line.starts_with("LEIA PROMPT FAIL") {
        let rest = line.trim_start_matches("LEIA PROMPT FAIL").trim();
        Some(("fail", rest.split(" us=").next().unwrap_or("").to_string(), false))
    } else if line.starts_with("LEIA REFUSED") {
        Some(("refusal", field(line, "name=").to_string(), false))
    } else if line.starts_with("LEIA VALIDATE FAIL") || line.starts_with("LEIA VERIFY FAIL") {
        Some(("fail", field(line, "name=").to_string(), false))
    } else {
        None
    }
}

pub fn record_from_log(line: &str, micros: u128) {
    if let Some((k, n, ok)) = classify(line) {
        record(k, &n, ok, micros);
    }
}

fn kind_text(k: &str) -> &'static str {
    match k {
        "tool_load" => "tool load",
        "index_lookup" => "index lookup",
        "prompt_enrichment" => "prompt enrichment",
        "refusal" => "refused unloaded tool",
        _ => "fail",
    }
}

/// {loaded, last_action, micros, at, self_check_us}. Self-check: parse the prompt index and do one exact-name lookup
/// against a one-tool synthetic listing (no MCP spawn, no log line, no record).
pub fn status(home: &Path) -> Value {
    let t = Instant::now();
    let idx = crate::promptindex::load(home);
    let listing = json!({"tools": [{"name": "hz__self_check", "description": "self-check", "parameters": {"type": "object"}}]});
    let (res, _) = crate::lazytools::lookup_gated_inner(&listing, &json!({"name": "hz__self_check"}), true, None);
    let self_us = t.elapsed().as_micros();
    let lookup_ok = res["isError"] == json!(false);
    let last = LAST.lock().ok().and_then(|g| g.clone());
    let (la, micros, at) = match &last {
        Some(l) => (
            json!({"kind": l.kind, "text": kind_text(l.kind), "name": l.name, "ok": l.ok}),
            json!(l.micros as u64),
            json!(l.at),
        ),
        None => (Value::Null, Value::Null, Value::Null),
    };
    json!({
        "loaded": lookup_ok,
        "index_loaded": idx.is_ok(),
        "index_entries": idx.as_ref().map(|i| i.entries.len()).unwrap_or(0),
        "last_action": la,
        "micros": micros,
        "at": at,
        "self_check_us": self_us as u64
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn classifies_log_lines() {
        assert_eq!(classify("LEIA ok name=localweb__search validate=pass verify=pass us=12"), Some(("tool_load", "localweb__search".to_string(), true)));
        assert_eq!(classify("LEIA prompt ok query_words=2 matches=horizon-system.txt:3 us=40"), Some(("index_lookup", "horizon-system.txt:3".to_string(), true)));
        assert_eq!(classify("LEIA VALIDATE FAIL name=nope reason=x us=5"), Some(("fail", "nope".to_string(), false)));
        assert_eq!(classify("LEIA PROMPT FAIL no index us=9"), Some(("fail", "no index".to_string(), false)));
        assert_eq!(classify("LEIA REFUSED name=hz__list reason=not loaded through horizon__leia us=7"), Some(("refusal", "hz__list".to_string(), false)));
        assert_eq!(classify("something else"), None);
    }

    #[test]
    fn status_reports_without_a_home() {
        let v = status(Path::new("/nonexistent-hz-home"));
        assert_eq!(v["loaded"], true);
        assert_eq!(v["index_loaded"], false);
        assert!(v["self_check_us"].is_u64());
    }
}
