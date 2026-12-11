//! Leia: on-demand tool schemas for the local model (Qwen). Not the Laya scorer.
//! The prompt carries a one-line catalog of every tool. A Qwen request keeps full schemas only for horizon__leia,
//! the always-on tools, and tools the model has already loaded (via horizon__leia) or called in this chat.
//! Execution is unchanged: every call still goes through /v1/mcp/execute and its mcp_allowed_tools gate.
use serde_json::{json, Value};
use std::collections::BTreeSet;

pub const LEIA: &str = "horizon__leia";
/// Attached with full schema on every request (search is the most common first call).
pub const ALWAYS: &[&str] = &["localweb__search"];

fn fname(t: &Value) -> Option<&str> {
    t.pointer("/function/name").and_then(|n| n.as_str())
}

fn args_of(v: Option<&Value>) -> Value {
    match v {
        Some(Value::String(s)) => serde_json::from_str(s).unwrap_or(Value::Null),
        Some(v) => v.clone(),
        None => Value::Null,
    }
}

pub fn leia_def(names: &[String]) -> Value {
    json!({"type": "function", "function": {
        "name": LEIA,
        "description": "Leia tool router. Tools: pass name to load the full schema of one tool from the TOOLS catalog in your instructions; call it before using a tool for the first time, and that tool is then callable on your next step. Skills: pass skill (a name from the SKILLS catalog) instead, and she returns that skill's full instructions.",
        "parameters": {"type": "object", "properties": {"name": {"type": "string", "enum": names, "description": "Tool name from the catalog"}, "skill": {"type": "string", "description": "Skill name from the SKILLS catalog (use instead of name)"}}}
    }})
}

/// Tool names the model has loaded through Leia or already called in this conversation.
pub fn loaded(messages: &Value) -> BTreeSet<String> {
    let mut out = BTreeSet::new();
    for m in messages.as_array().into_iter().flatten() {
        if m.get("role").and_then(|r| r.as_str()) != Some("assistant") {
            continue;
        }
        for tc in m.get("tool_calls").and_then(|t| t.as_array()).into_iter().flatten() {
            let Some(n) = tc.pointer("/function/name").and_then(|n| n.as_str()) else { continue };
            if n == LEIA {
                let a = args_of(tc.pointer("/function/arguments"));
                for k in ["name", "tool"] {
                    if let Some(x) = a.get(k).and_then(|x| x.as_str()) {
                        out.insert(x.to_string());
                    }
                }
            } else {
                out.insert(n.to_string());
            }
        }
    }
    out
}

/// Trim a Qwen request's tool list in place. Returns (full_bytes, sent_bytes, expanded names); None if no tools.
pub fn trim(body: &mut Value) -> Option<(usize, usize, Vec<String>)> {
    let tools = body.get("tools")?.as_array()?.clone();
    if tools.is_empty() {
        return None;
    }
    let full = serde_json::to_vec(&tools).map(|b| b.len()).unwrap_or(0);
    let names: Vec<String> = tools.iter().filter_map(|t| fname(t).map(String::from)).filter(|n| n != LEIA).collect();
    let mut want = loaded(&body["messages"]);
    for a in ALWAYS {
        want.insert(a.to_string());
    }
    if let Some(n) = body.pointer("/tool_choice/function/name").and_then(|n| n.as_str()) {
        want.insert(n.to_string());
    }
    let mut kept = vec![leia_def(&names)];
    let mut expanded = Vec::new();
    for t in &tools {
        if let Some(n) = fname(t) {
            if n != LEIA && want.contains(n) {
                kept.push(t.clone());
                expanded.push(n.to_string());
            }
        }
    }
    let sent = serde_json::to_vec(&kept).map(|b| b.len()).unwrap_or(0);
    body["tools"] = Value::Array(kept);
    Some((full, sent, expanded))
}

/// horizon__leia with the intent/validate/double-verify gate.
/// VALIDATE: the requested name must exist in the TOOLS catalog (the allowed listing) AND be permitted by mcp_allowed_tools / mcp_narrow.
/// DOUBLE-VERIFY before returning: the returned schema's parameters parse as JSON, the returned function name equals the requested name,
/// and the tool is in the attached set (always-on tools, tools already loaded in this chat, plus the tool this call loads for the next step).
pub fn lookup_gated(listing: &Value, args: &Value, permitted: bool, messages: Option<&Value>) -> (Value, String) {
    let t0 = std::time::Instant::now();
    let (res, line) = lookup_gated_inner(listing, args, permitted, messages);
    let us = t0.elapsed().as_micros();
    crate::leiastat::record_from_log(&line, us);
    (res, format!("{line} us={us}"))
}

/// The gate itself: no timing, no status record, no log text change (used by the status self-check).
pub fn lookup_gated_inner(listing: &Value, args: &Value, permitted: bool, messages: Option<&Value>) -> (Value, String) {
    let name = args.get("name").or_else(|| args.get("tool")).and_then(|n| n.as_str()).unwrap_or("").to_string();
    // Prompt mode (no "name"): {"prompt": "<description>", "model"?: "qwen"|"grok"} resolves a prompt description against
    // media/leia/prompt-index.md by word overlap (no model call). The exact-name tool lookup below is unchanged.
    if name.is_empty() {
        if let Some(q) = args.get("prompt").or_else(|| args.get("describe")).and_then(|q| q.as_str()) {
            let model = args.get("model").and_then(|m| m.as_str()).unwrap_or("");
            return crate::promptindex::leia_prompt_inner(None, q, model);
        }
    }
    // Skill mode (HD-70, no "name"): {"skill": "<name>"} returns skills/<name>/skill.md byte for byte (see skills.rs).
    if name.is_empty() {
        if let Some(sk) = args.get("skill").and_then(|q| q.as_str()) {
            return crate::skills::leia_skill_inner(None, sk);
        }
    }
    let tools = listing.get("tools").and_then(|t| t.as_array()).cloned().unwrap_or_default();
    let found = tools.iter().find(|t| t.get("name").and_then(|n| n.as_str()) == Some(name.as_str()));
    let fail = |reason: &str| {
        let avail: Vec<&str> = tools.iter().filter_map(|t| t.get("name").and_then(|n| n.as_str())).collect();
        (json!({"content": [{"type": "text", "text": format!("LEIA VALIDATE FAIL: {name} {reason}. Allowed tools: {}", avail.join(", "))}], "isError": true}),
         format!("LEIA VALIDATE FAIL name={name} reason={reason}"))
    };
    if name.is_empty() {
        return fail("no tool name given");
    }
    if !permitted {
        return fail("not permitted by mcp_allowed_tools");
    }
    let t = match found {
        Some(t) => t,
        None => return fail("not in the TOOLS catalog"),
    };
    let schema = t.get("parameters").or_else(|| t.get("inputSchema")).cloned().unwrap_or(json!({"type": "object"}));
    let desc = t.get("description").and_then(|d| d.as_str()).unwrap_or("");
    let fname = t.get("name").and_then(|n| n.as_str()).unwrap_or("");
    // DOUBLE-VERIFY
    let schema_text = schema.to_string();
    let parses = serde_json::from_str::<Value>(&schema_text).is_ok();
    let mut attached: BTreeSet<String> = match messages {
        Some(m) => loaded(m),
        None => BTreeSet::new(),
    };
    for a in ALWAYS {
        attached.insert(a.to_string());
    }
    attached.insert(name.clone()); // this successful Leia load attaches the tool on the next step
    let in_attached = attached.contains(&name);
    if !(parses && fname == name && in_attached) {
        let why = format!("schema_parses={parses} name_matches={} in_attached={in_attached}", fname == name);
        return (json!({"content": [{"type": "text", "text": format!("LEIA VERIFY FAIL: {name} {why}")}], "isError": true}),
                format!("LEIA VERIFY FAIL name={name} {why}"));
    }
    (json!({"content": [{"type": "text", "text": format!(
        "Loaded {name}. Call it by name on your next step (it may not appear in your tool list; calling it by name works).\nDescription: {desc}\nParameters: {schema}")}],
        "isError": false}),
     format!("LEIA ok name={name} validate=pass verify=pass"))
}

/// horizon__leia result: one tool's full schema, looked up in the allowed listing (GET /v1/mcp/tools shape).
pub fn lookup(listing: &Value, args: &Value) -> Value {
    let name = args.get("name").or_else(|| args.get("tool")).and_then(|n| n.as_str()).unwrap_or("");
    let tools = listing.get("tools").and_then(|t| t.as_array()).cloned().unwrap_or_default();
    match tools.iter().find(|t| t.get("name").and_then(|n| n.as_str()) == Some(name)) {
        Some(t) => {
            let schema = t.get("parameters").or_else(|| t.get("inputSchema")).cloned().unwrap_or(json!({"type": "object"}));
            let desc = t.get("description").and_then(|d| d.as_str()).unwrap_or("");
            json!({"content": [{"type": "text", "text": format!(
                "Loaded {name}. Call it by name on your next step (it may not appear in your tool list; calling it by name works).\nDescription: {desc}\nParameters: {schema}")}],
                "isError": false})
        }
        None => {
            let avail: Vec<&str> = tools.iter().filter_map(|t| t.get("name").and_then(|n| n.as_str())).collect();
            json!({"content": [{"type": "text", "text": format!("unknown or disabled tool {name:?}. Allowed tools: {}", avail.join(", "))}], "isError": true})
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tool(n: &str) -> Value {
        json!({"type": "function", "function": {"name": n, "description": "d", "parameters": {"type": "object", "properties": {"x": {"type": "string"}}}}})
    }

    #[test]
    fn first_turn_keeps_leia_and_search_only() {
        let mut b = json!({"messages": [{"role": "user", "content": "hi"}], "tools": [tool("localweb__search"), tool("hz__read"), tool("archify__render")]});
        let (_full, _sent, exp) = trim(&mut b).unwrap();
        // Don't assert sent < full here: Leia's description plus the name enum is larger than these tiny stub schemas.
        assert_eq!(exp, vec!["localweb__search"]);
        let names: Vec<&str> = b["tools"].as_array().unwrap().iter().map(|t| t["function"]["name"].as_str().unwrap()).collect();
        assert_eq!(names, vec![LEIA, "localweb__search"]);
        let en = b["tools"][0]["function"]["parameters"]["properties"]["name"]["enum"].as_array().unwrap();
        assert_eq!(en, &vec![json!("localweb__search"), json!("hz__read"), json!("archify__render")]);
    }

    #[test]
    fn leia_call_expands_next_turn() {
        let mut b = json!({"messages": [
            {"role": "user", "content": "read"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function", "function": {"name": LEIA, "arguments": "{\"name\":\"hz__read\"}"}}]},
            {"role": "tool", "tool_call_id": "1", "content": "schema"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "2", "type": "function", "function": {"name": "archify__render", "arguments": "{}"}}]}
        ], "tools": [tool("localweb__search"), tool("hz__read"), tool("archify__render"), tool("hz__write")]});
        let (_, _, exp) = trim(&mut b).unwrap();
        assert_eq!(exp, vec!["localweb__search", "hz__read", "archify__render"]);
    }

    #[test]
    fn no_tools_untouched() {
        let mut b = json!({"messages": []});
        assert!(trim(&mut b).is_none());
        assert!(b.get("tools").is_none());
        let mut b = json!({"messages": [], "tools": []});
        assert!(trim(&mut b).is_none());
    }

    #[test]
    fn lookup_known_and_unknown() {
        let listing = json!({"tools": [{"name": "hz__read", "description": "Read", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}]});
        let ok = lookup(&listing, &json!({"name": "hz__read"}));
        assert_eq!(ok["isError"], false);
        assert!(ok["content"][0]["text"].as_str().unwrap().contains("\"path\""));
        let bad = lookup(&listing, &json!({"name": "rag__index_text"}));
        assert_eq!(bad["isError"], true);
        assert!(bad["content"][0]["text"].as_str().unwrap().contains("hz__read"));
    }

    #[test]
    fn leia_gate_unknown_name_validate_fail() {
        let listing = json!({"tools": [{"name": "localweb__search", "description": "Search", "parameters": {"type": "object"}}]});
        let (r, log) = lookup_gated(&listing, &json!({"name": "no_such__tool"}), true, None);
        assert_eq!(r["isError"], true);
        assert!(r["content"][0]["text"].as_str().unwrap().starts_with("LEIA VALIDATE FAIL: no_such__tool"));
        assert!(log.starts_with("LEIA VALIDATE FAIL"));
    }

    #[test]
    fn leia_gate_forbidden_name_validate_fail() {
        let listing = json!({"tools": [{"name": "localweb__search", "description": "Search", "parameters": {"type": "object"}}]});
        let (r, log) = lookup_gated(&listing, &json!({"name": "rag__index_text"}), false, None);
        assert_eq!(r["isError"], true);
        assert!(r["content"][0]["text"].as_str().unwrap().contains("LEIA VALIDATE FAIL: rag__index_text not permitted"));
        assert!(log.contains("validate fail") || log.contains("VALIDATE FAIL"));
    }

    #[test]
    fn leia_prompt_mode_does_not_touch_name_lookup() {
        let listing = json!({"tools": [{"name": "localweb__search", "description": "Search", "parameters": {"type": "object"}}]});
        let (r, _) = lookup_gated(&listing, &json!({"name": "localweb__search", "prompt": "general chat"}), true, None);
        assert!(r["content"][0]["text"].as_str().unwrap().contains("Loaded localweb__search"));
        let (_, log) = lookup_gated(&listing, &json!({"prompt": "general chat"}), false, None);
        assert!(log.starts_with("LEIA prompt") || log.starts_with("LEIA PROMPT FAIL"), "{log}");
    }

    #[test]
    fn leia_gate_good_name_passes_both() {
        let listing = json!({"tools": [{"name": "localweb__search", "description": "Search", "parameters": {"type": "object", "properties": {"q": {"type": "string"}}}}]});
        let (r, log) = lookup_gated(&listing, &json!({"name": "localweb__search"}), true, None);
        assert_eq!(r["isError"], false);
        assert!(log.starts_with("LEIA ok name=localweb__search validate=pass verify=pass us="), "{log}");
        assert!(log.rsplit("us=").next().unwrap().parse::<u128>().is_ok(), "{log}");
        assert!(r["content"][0]["text"].as_str().unwrap().contains("Loaded localweb__search"));
    }

}

// ---------- HD-64: Leia as the mandatory MCP router ----------

fn msg_text(m: &Value) -> String {
    match &m["content"] {
        Value::String(s) => s.clone(),
        Value::Array(a) => a.iter().filter_map(|p| p.get("text").and_then(|t| t.as_str())).collect::<Vec<_>>().join("\n"),
        Value::Null => String::new(),
        other => other.to_string(),
    }
}

/// Tools Leia actually loaded in this conversation: a horizon__leia call whose tool result says "Loaded <name>.".
/// A tool the model merely called (or that was refused or failed to load) does not count.
pub fn leia_loaded(messages: &Value) -> BTreeSet<String> {
    let mut asked: Vec<(String, String)> = Vec::new();
    let mut out = BTreeSet::new();
    for m in messages.as_array().into_iter().flatten() {
        match m.get("role").and_then(|r| r.as_str()) {
            Some("assistant") => {
                for tc in m.get("tool_calls").and_then(|t| t.as_array()).into_iter().flatten() {
                    if tc.pointer("/function/name").and_then(|n| n.as_str()) != Some(LEIA) {
                        continue;
                    }
                    let a = args_of(tc.pointer("/function/arguments"));
                    let name = ["name", "tool"].iter().find_map(|k| a.get(*k).and_then(|x| x.as_str())).unwrap_or("").to_string();
                    let id = tc.get("id").and_then(|i| i.as_str()).unwrap_or("").to_string();
                    if !name.is_empty() {
                        asked.push((id, name));
                    }
                }
            }
            Some("tool") => {
                let id = m.get("tool_call_id").and_then(|i| i.as_str()).unwrap_or("");
                if let Some((_, name)) = asked.iter().find(|(i, _)| i == id) {
                    if msg_text(m).contains(&format!("Loaded {name}.")) {
                        out.insert(name.clone());
                    }
                }
            }
            _ => {}
        }
    }
    out
}

fn fnv1a(s: &str) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for b in s.bytes() {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    h
}

/// Stable per-conversation key: hash of the first user message (the page resends the whole history every turn).
pub fn conv_key(messages: &Value) -> String {
    let first = messages.as_array().into_iter().flatten().find(|m| m.get("role").and_then(|r| r.as_str()) == Some("user")).map(msg_text).unwrap_or_default();
    format!("{:016x}", fnv1a(&first))
}

/// Which tools each recent conversation has loaded through Leia. /v1/mcp/execute carries no conversation, so the relay
/// judges a call against the conversation of the most recent chat request (single-user local app; documented limit).
pub struct Reg {
    last: String,
    convs: Vec<(String, BTreeSet<String>)>,
}

impl Reg {
    pub const fn new() -> Reg {
        Reg { last: String::new(), convs: Vec::new() }
    }
    fn entry(&mut self, key: &str) -> &mut BTreeSet<String> {
        if let Some(i) = self.convs.iter().position(|(k, _)| k == key) {
            return &mut self.convs[i].1;
        }
        if self.convs.len() >= 64 {
            self.convs.remove(0);
        }
        self.convs.push((key.to_string(), BTreeSet::new()));
        let n = self.convs.len() - 1;
        &mut self.convs[n].1
    }
    /// A chat request arrived: remember its conversation and what Leia loaded in it so far.
    pub fn note_conversation(&mut self, messages: &Value) -> String {
        let key = conv_key(messages);
        let loaded = leia_loaded(messages);
        self.entry(&key).extend(loaded);
        self.last = key.clone();
        key
    }
    /// Leia loaded a tool through /v1/mcp/execute.
    pub fn note_load(&mut self, name: &str) {
        let key = self.last.clone();
        self.entry(&key).insert(name.to_string());
    }
    pub fn gate(&self, name: &str) -> Result<(), String> {
        if name == LEIA || ALWAYS.contains(&name) {
            return Ok(());
        }
        if self.convs.iter().any(|(k, s)| *k == self.last && s.contains(name)) {
            return Ok(());
        }
        Err(refusal_text(name))
    }
}

pub fn refusal_text(name: &str) -> String {
    format!("{name} was not loaded through {LEIA} in this conversation, so it was not run. Call {LEIA} with {{\"name\":\"{name}\"}} first, then call {name} again.")
}

static REG: std::sync::Mutex<Reg> = std::sync::Mutex::new(Reg::new());

pub fn note_conversation(messages: &Value) -> String {
    REG.lock().unwrap_or_else(|e| e.into_inner()).note_conversation(messages)
}
pub fn note_load(name: &str) {
    REG.lock().unwrap_or_else(|e| e.into_inner()).note_load(name)
}
pub fn gate(name: &str) -> Result<(), String> {
    REG.lock().unwrap_or_else(|e| e.into_inner()).gate(name)
}

/// Grok path: the tools array is Leia plus the ALWAYS tools only, in a fixed order, independent of the messages.
/// xAI caches the prompt prefix and the tools array sits in front of the messages, so changing the array mid-chat would
/// void the cache for the rest of the conversation. A tool Leia loads is not added: its full schema comes back in Leia's
/// tool result and the model calls it by name (the relay executes by name; the chat page never checks its own tool list).
/// Unverified against the live API (no paid call was made): if xAI refuses calls to tools missing from the array, set
/// backends.xai.leia_stable_tools=false to send the page's full, still stable, tool list instead.
pub fn trim_stable(body: &mut Value) -> Option<(usize, usize)> {
    let tools = body.get("tools")?.as_array()?.clone();
    if tools.is_empty() {
        return None;
    }
    let full = serde_json::to_vec(&tools).map(|b| b.len()).unwrap_or(0);
    let mut names: Vec<String> = tools.iter().filter_map(|t| fname(t).map(String::from)).filter(|n| n != LEIA).collect();
    names.sort();
    names.dedup();
    let mut kept = vec![leia_def(&names)];
    for a in ALWAYS {
        if let Some(t) = tools.iter().find(|t| fname(t) == Some(a)) {
            kept.push(t.clone());
        }
    }
    let sent = serde_json::to_vec(&kept).map(|b| b.len()).unwrap_or(0);
    body["tools"] = Value::Array(kept);
    Some((full, sent))
}

/// Grok path with backends.xai.leia_stable_tools=false (HD-67): the page's full tool list is sent unchanged, with horizon__leia put
/// first when the page did not send her. Deterministic (names sorted), so the array stays byte-identical for a whole conversation.
/// Reason: with the trimmed array Grok loaded tools through Leia but never called them by name (it only emits calls to tools in the array).
pub fn with_leia(body: &mut Value) -> bool {
    let Some(tools) = body.get("tools").and_then(|t| t.as_array()).cloned() else { return false };
    if tools.is_empty() || tools.iter().any(|t| fname(t) == Some(LEIA)) {
        return false;
    }
    let mut names: Vec<String> = tools.iter().filter_map(|t| fname(t).map(String::from)).collect();
    names.sort();
    names.dedup();
    let mut all = vec![leia_def(&names)];
    all.extend(tools);
    body["tools"] = Value::Array(all);
    true
}

/// Appended to the Grok system text when the full tool list is sent: the relay refuses unloaded tools, so tell the model up front.
pub const ROUTE_NOTE: &str = "\n\nTool routing: before you first call any tool other than horizon__leia and localweb__search, call horizon__leia with that tool's exact name. The relay refuses tools that were not loaded through her. When she confirms the load, call the tool by name on your next step.";

/// Short stable hash of a string (16 hex digits), for log lines that prove two tool arrays were byte-identical.
pub fn fnv_hex(s: &str) -> String {
    format!("{:016x}", fnv1a(s))
}

/// True when the prompt text already has a catalog line for the tool ("name: ..." with an optional "- " bullet).
pub fn prompt_has_line(prompt: &str, name: &str) -> bool {
    let pre = format!("{name}:");
    prompt.lines().any(|l| l.trim_start().trim_start_matches("- ").trim_start().starts_with(&pre))
}

/// One short catalog line from an MCP tool description: first sentence, whitespace collapsed, at most 110 characters.
pub fn auto_line(name: &str, desc: &str) -> String {
    let flat = desc.split_whitespace().collect::<Vec<_>>().join(" ");
    let first = match flat.find(". ") {
        Some(i) => &flat[..i + 1],
        None => flat.as_str(),
    };
    let mut s: String = first.chars().take(110).collect();
    if first.chars().count() > 110 {
        s.push_str("...");
    }
    if s.is_empty() {
        s = "(no description from the MCP server)".to_string();
    }
    format!("{name}: {s}")
}

/// Auto catalog for a request's tools (OpenAI function tools). The TOOLS lines already in the prompt override: a tool
/// the prompt already lists gets no auto line. Returns the block to append (empty when nothing is missing) and, per tool, its source.
pub fn catalog_block(tools: &Value, prompt: &str) -> (String, Vec<(String, &'static str)>) {
    let mut rows: Vec<(String, String)> = tools
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|t| fname(t).map(|n| (n.to_string(), t.pointer("/function/description").and_then(|d| d.as_str()).unwrap_or("").to_string())))
        .filter(|(n, _)| n != LEIA)
        .collect();
    rows.sort();
    rows.dedup_by(|a, b| a.0 == b.0);
    let mut block = String::new();
    let mut src = Vec::new();
    for (n, d) in &rows {
        if prompt_has_line(prompt, n) {
            src.push((n.clone(), "prompt"));
        } else {
            block.push_str(&format!("- {}\n", auto_line(n, d)));
            src.push((n.clone(), "auto"));
        }
    }
    if !block.is_empty() {
        block = format!("\n\nTOOLS (auto catalog from the MCP tool descriptions; the lines above override it). Load a tool with {LEIA} before first use:\n{block}");
    }
    (block, src)
}

/// Append the catalog block to the first system message (string content only). Deterministic: no timestamps.
pub fn inject_catalog(body: &mut Value, block: &str) -> bool {
    if block.is_empty() {
        return false;
    }
    if let Some(m) = body.get_mut("messages").and_then(|m| m.as_array_mut()).and_then(|a| a.first_mut()) {
        if m.get("role").and_then(|r| r.as_str()) == Some("system") {
            if let Some(Value::String(s)) = m.get_mut("content") {
                s.push_str(block);
                return true;
            }
        }
    }
    false
}

/// A GET /v1/mcp/tools listing as OpenAI function tools.
pub fn listing_to_openai(listing: &Value) -> Value {
    Value::Array(
        listing
            .get("tools")
            .and_then(|t| t.as_array())
            .into_iter()
            .flatten()
            .filter_map(|t| {
                let n = t.get("name").and_then(|n| n.as_str())?;
                Some(json!({"type": "function", "function": {"name": n, "description": t.get("description").and_then(|d| d.as_str()).unwrap_or(""), "parameters": t.get("parameters").cloned().unwrap_or(json!({"type": "object"}))}}))
            })
            .collect(),
    )
}

#[cfg(test)]
mod hd64_tests {
    use super::*;

    fn tool(n: &str, d: &str) -> Value {
        json!({"type": "function", "function": {"name": n, "description": d, "parameters": {"type": "object", "properties": {"q": {"type": "string"}}}}})
    }
    fn leia_turn(id: &str, name: &str, ok: bool) -> Vec<Value> {
        vec![
            json!({"role": "assistant", "content": null, "tool_calls": [{"id": id, "type": "function", "function": {"name": LEIA, "arguments": format!("{{\"name\":\"{name}\"}}")}}]}),
            json!({"role": "tool", "tool_call_id": id, "content": if ok { format!("{{\"content\":[{{\"type\":\"text\",\"text\":\"Loaded {name}. Call it directly\"}}]}}") } else { format!("LEIA VALIDATE FAIL: {name} not permitted") }}),
        ]
    }

    #[test]
    fn leia_loaded_counts_only_successful_loads() {
        let mut m = vec![json!({"role": "user", "content": "hi"})];
        m.extend(leia_turn("a", "hz__list", true));
        m.extend(leia_turn("b", "playwright__screenshot_url", false));
        m.push(json!({"role": "assistant", "content": null, "tool_calls": [{"id": "c", "type": "function", "function": {"name": "localweb__scrape", "arguments": "{}"}}]}));
        let l = leia_loaded(&Value::Array(m));
        assert_eq!(l.into_iter().collect::<Vec<_>>(), vec!["hz__list".to_string()]);
    }

    #[test]
    fn gate_refuses_unloaded_then_allows_after_load_and_exempts_always() {
        let mut r = Reg::new();
        let msgs = json!([{"role": "user", "content": "hello"}]);
        r.note_conversation(&msgs);
        let e = r.gate("hz__list").unwrap_err();
        assert!(e.contains("horizon__leia") && e.contains("hz__list") && e.contains("not loaded"), "{e}");
        assert!(r.gate(LEIA).is_ok() && r.gate("localweb__search").is_ok());
        r.note_load("hz__list");
        assert!(r.gate("hz__list").is_ok());
        assert!(r.gate("localweb__scrape").is_err());
        // a new conversation starts clean
        r.note_conversation(&json!([{"role": "user", "content": "something else"}]));
        assert!(r.gate("hz__list").is_err());
        // the next turn of the first conversation carries the Leia call and result: loads are restored from the messages
        let mut m = vec![json!({"role": "user", "content": "hello"})];
        m.extend(leia_turn("a", "localweb__scrape", true));
        r.note_conversation(&Value::Array(m));
        assert!(r.gate("localweb__scrape").is_ok() && r.gate("hz__list").is_ok());
    }

    #[test]
    fn conv_key_is_stable_across_turns() {
        let t1 = json!([{"role": "system", "content": "s"}, {"role": "user", "content": "plan a trip"}]);
        let t2 = json!([{"role": "system", "content": "s"}, {"role": "user", "content": "plan a trip"}, {"role": "assistant", "content": "ok"}, {"role": "user", "content": "more"}]);
        assert_eq!(conv_key(&t1), conv_key(&t2));
        assert_ne!(conv_key(&t1), conv_key(&json!([{"role": "user", "content": "other"}])));
    }

    #[test]
    fn grok_tools_array_is_byte_identical_across_turns() {
        let tools = Value::Array(vec![tool("hz__list", "List"), tool("localweb__search", "Search"), tool("playwright__screenshot_url", "Shot"), tool("hz__git_status", "Git")]);
        let mk = |msgs: Value| {
            let mut b = json!({"model": "xai/grok-4.7", "messages": msgs, "tools": tools.clone()});
            trim_stable(&mut b).unwrap();
            serde_json::to_vec(&b["tools"]).unwrap()
        };
        let t1 = mk(json!([{"role": "user", "content": "hi"}]));
        let mut m2 = vec![json!({"role": "user", "content": "hi"})];
        m2.extend(leia_turn("a", "hz__list", true));
        let t2 = mk(Value::Array(m2.clone()));
        m2.extend(leia_turn("b", "playwright__screenshot_url", true));
        m2.push(json!({"role": "user", "content": "again"}));
        let t3 = mk(Value::Array(m2));
        assert_eq!(t1, t2);
        assert_eq!(t2, t3);
        let v: Value = serde_json::from_slice(&t1).unwrap();
        let names: Vec<&str> = v.as_array().unwrap().iter().filter_map(|t| fname(t)).collect();
        assert_eq!(names, vec![LEIA, "localweb__search"]);
        assert!(v[0]["function"]["parameters"]["properties"]["name"]["enum"].as_array().unwrap().len() == 4);
    }

    #[test]
    fn auto_catalog_covers_every_tool_and_prompt_lines_override() {
        let tools = Value::Array(vec![tool("hz__list", "List the dev tools.\nSecond sentence."), tool("hz__git_status", "Read-only git state"), tool("x__nodesc", ""), tool(LEIA, "router")]);
        let prompt = "TOOLS\nhz__git_status: custom override line\n- hz__list: also has one\n";
        let (block, src) = catalog_block(&tools, prompt);
        assert!(!src.iter().any(|(n, _)| n == LEIA));
        assert_eq!(src.iter().find(|(n, _)| n == "hz__git_status").unwrap().1, "prompt");
        assert_eq!(src.iter().find(|(n, _)| n == "hz__list").unwrap().1, "prompt");
        assert_eq!(src.iter().find(|(n, _)| n == "x__nodesc").unwrap().1, "auto");
        assert!(block.contains("x__nodesc: (no description from the MCP server)") && !block.contains("hz__git_status"));
        let (b2, s2) = catalog_block(&tools, "");
        assert!(s2.iter().all(|(_, s)| *s == "auto"));
        for n in ["hz__list", "hz__git_status", "x__nodesc"] {
            assert!(b2.contains(&format!("- {n}: ")), "{n}");
        }
        assert!(b2.contains("hz__list: List the dev tools.") && !b2.contains("Second sentence"));
        let mut body = json!({"messages": [{"role": "system", "content": "SYS"}, {"role": "user", "content": "u"}]});
        assert!(inject_catalog(&mut body, &b2));
        assert!(body["messages"][0]["content"].as_str().unwrap().starts_with("SYS\n\nTOOLS (auto catalog"));
        assert!(!inject_catalog(&mut body, ""));
        assert!(auto_line("a__b", &"word ".repeat(60)).ends_with("..."));
    }
}

#[cfg(test)]
mod hd67_tests {
    use super::*;

    fn tool(n: &str) -> Value {
        json!({"type": "function", "function": {"name": n, "description": "d", "parameters": {"type": "object"}}})
    }

    #[test]
    fn with_leia_adds_her_once_and_is_stable_across_turns() {
        let page = Value::Array(vec![tool("hz__list"), tool("localweb__search"), tool("hz__git_status")]);
        let mk = |msgs: Value| {
            let mut b = json!({"messages": msgs, "tools": page.clone()});
            assert!(with_leia(&mut b));
            serde_json::to_string(&b["tools"]).unwrap()
        };
        let a = mk(json!([{"role": "user", "content": "hi"}]));
        let b = mk(json!([{"role": "user", "content": "hi"}, {"role": "assistant", "content": "x"}, {"role": "user", "content": "more"}]));
        assert_eq!(a, b);
        assert_eq!(fnv_hex(&a), fnv_hex(&b));
        let v: Value = serde_json::from_str(&a).unwrap();
        let names: Vec<&str> = v.as_array().unwrap().iter().filter_map(|t| fname(t)).collect();
        assert_eq!(names, vec![LEIA, "hz__list", "localweb__search", "hz__git_status"]);
        assert_eq!(v[0]["function"]["parameters"]["properties"]["name"]["enum"].as_array().unwrap().len(), 3);
        // already there: untouched
        let mut c = json!({"tools": [leia_def(&["a".to_string()]), tool("hz__list")]});
        let before = c["tools"].to_string();
        assert!(!with_leia(&mut c));
        assert_eq!(before, c["tools"].to_string());
        assert!(!with_leia(&mut json!({"messages": []})));
        assert!(ROUTE_NOTE.contains("horizon__leia") && ROUTE_NOTE.starts_with("\n\n"));
    }
}
