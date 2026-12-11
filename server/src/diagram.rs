//! /diagram: description -> Archify spec (written by the selected chat model) -> validated -> rendered HTML.
//! Archify runs as a plain subprocess (argument array, no shell, cwd inside ~/horizon, 60 s timeout, cleared
//! environment with ARCHIFY_UPDATE_CHECK_DISABLED=1). Nothing here touches the network; the model call itself is
//! made by the caller (Grok via grok.rs, or the Qwen upstream) and passed in as a closure.

use serde_json::{json, Map, Value};
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

/// Served with every media/*.html: inline scripts and styles run (Archify's viewer needs them), nothing can
/// connect out, load remote files or submit forms, and only Horizon itself may frame the page.
pub const CSP: &str = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'";

const ARCHIFY_TIMEOUT: Duration = Duration::from_secs(60);
const MAX_DESC: usize = 8000;

pub struct Outcome {
    pub file: String,
    pub kind: &'static str,
    pub title: String,
    pub summary: String,
}

/// "/diagram x", "/ DIAGRAM x", "/diagram\nx": same loose matching as /image and /video.
pub fn parse_command(text: &str) -> Option<String> {
    let rest = text.trim_start().strip_prefix('/')?;
    let rest = rest.trim_start_matches([' ', '\t']);
    let n = "diagram".len();
    if rest.len() >= n && rest.is_char_boundary(n) && rest[..n].eq_ignore_ascii_case("diagram") {
        let after = &rest[n..];
        if after.is_empty() || after.starts_with(char::is_whitespace) {
            return Some(after.trim().to_string());
        }
    }
    None
}

/// The description when the last message of the request is a /diagram command.
pub fn route(body: &Value) -> Option<String> {
    let last = body.get("messages")?.as_array()?.last()?;
    if last.get("role").and_then(|r| r.as_str()) != Some("user") {
        return None;
    }
    parse_command(&crate::mediactx::msg_text(last))
}

pub const SYSTEM_PROMPT: &str = r#"You turn a description into ONE JSON spec for the Archify diagram renderer. Reply with ONLY the JSON object: no markdown fences, no commentary.

Choose diagram_type:
- "architecture": components and how they connect (systems, services, infrastructure, data paths). This is the default.
- "sequence": ordered messages between participants over time (request flows, protocols, call lifecycles).

ARCHITECTURE spec:
{
  "schema_version": 1,
  "diagram_type": "architecture",
  "meta": {"title": "Short title"},
  "layout": {"mode": "grid", "cols": 4},
  "components": [
    {"id": "browser", "type": "frontend", "label": "Browser", "sublabel": "optional small text", "tag": "optional short badge", "row": 0, "col": 0}
  ],
  "connections": [
    {"id": "browser-to-api", "from": "browser", "to": "api", "label": "HTTP", "variant": "default"}
  ],
  "cards": [{"dot": "cyan", "title": "Notes", "items": ["one short line", "another"]}]
}
Rules:
- ids match ^[a-zA-Z][a-zA-Z0-9_-]*$ and are unique. type is one of: frontend, backend, database, cloud, security, messagebus, external.
- Every component has a row and col (0-based integers). No two components share a cell. layout.cols is between 2 and 6 and larger than every col.
- Lay the flow out left to right, one stage per column; put side services in rows above or below. At most 14 components.
- A connection joining two components that are not in neighbouring cells can cross another component and fail validation. Keep most connections between adjacent cells (left/right/above/below) and leave empty cells around busy hubs.
- connection.variant is one of: default, emphasis, security, dashed (dashed = optional or async). Keep labels to 1-3 words. Every from/to must be an existing component id.
- cards are optional: at most 3, each with 2-4 short items.
- Use ONLY the fields shown. Do not add pos, size, via, route, boundaries, brand, sources or any other field.

SEQUENCE spec:
{
  "schema_version": 1,
  "diagram_type": "sequence",
  "meta": {"title": "Short title"},
  "participants": [{"id": "user", "type": "external", "label": "User", "sublabel": "optional"}],
  "messages": [{"id": "m1", "from": "user", "to": "web", "label": "open page", "variant": "default"}]
}
Rules: 2 to 8 participants (order = left to right), up to 16 messages in time order, same id and type rules as above. message.variant is one of: default, emphasis, security, dashed, return (return = a reply). Do NOT include y, viewBox, segments or activations; they are added for you.

Write the diagram in the language of the description. Use only facts from the description; do not invent components.

Whenever you mention horizon__leia, describe her with this definition and nothing else: horizon__leia (Leia) is Horizon's on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches a tool's full schema only when that tool is picked. She is not a file tool or a command tool.
GROUND RULE: intent, validate, double-verify, complete, for every action (every tool call, write, search, render or command). 1) INTENT: in one short line, say what the action will do and the facts it depends on. 2) VALIDATE: before acting, check those facts against live state (read, list or search first; confirm names, paths, tools and values exist). 3) DOUBLE-VERIFY: after acting, re-check the intended result against what actually happened (for example, the write landed in the right file with the right content, or the search returned results for the right query), not just that the call returned success. 4) COMPLETE only when both checks agree; otherwise stop and report the mismatch instead of claiming success. Keep the intent line short and outside the answer frame."#;

/// First JSON object in the model's reply (think spans and code fences ignored).
pub fn extract_json(text: &str) -> Option<Value> {
    let mut t = text.to_string();
    while let (Some(a), Some(b)) = (t.find("<think>"), t.find("</think>")) {
        if b < a {
            break;
        }
        t.replace_range(a..b + "</think>".len(), "");
    }
    let start = t.find('{')?;
    let end = t.rfind('}')?;
    if end <= start {
        return None;
    }
    serde_json::from_str(&t[start..=end]).ok()
}

fn as_obj<'a>(v: &'a mut Value, what: &str) -> Result<&'a mut Map<String, Value>, String> {
    v.as_object_mut().ok_or_else(|| format!("{what} must be a JSON object"))
}

/// Make the model's spec safe and complete for Archify: fixed schema/quality/output fields, no fields that
/// carry URLs or hand-made geometry, grid cells and sequence positions filled in by the server.
pub fn normalize(spec: &mut Value) -> Result<&'static str, String> {
    let root = as_obj(spec, "spec")?;
    let kind: &'static str = match root.get("diagram_type").and_then(|t| t.as_str()) {
        Some("architecture") => "architecture",
        Some("sequence") => "sequence",
        other => return Err(format!("diagram_type must be \"architecture\" or \"sequence\", got {other:?}")),
    };
    root.insert("schema_version".into(), json!(1));
    let meta = root.entry("meta").or_insert_with(|| json!({}));
    let meta = as_obj(meta, "meta")?;
    if meta.get("title").and_then(|t| t.as_str()).map_or(true, |t| t.trim().is_empty()) {
        meta.insert("title".into(), json!("Diagram"));
    }
    for k in ["output", "repository", "animation", "views", "engineering_profile", "viewBox", "column_fit"] {
        meta.remove(k);
    }
    meta.insert("quality_profile".into(), json!("standard"));
    if kind == "architecture" {
        for k in ["boundaries", "segments", "activations", "participants", "messages"] {
            root.remove(k);
        }
        let comps = root.get_mut("components").and_then(|c| c.as_array_mut()).ok_or("components must be an array")?;
        if comps.is_empty() || comps.len() > 20 {
            return Err("components must hold between 1 and 20 entries".into());
        }
        let mut cols = 3usize;
        let mut used: Vec<(u64, u64)> = Vec::new();
        for c in comps.iter() {
            if let (Some(r), Some(cc)) = (c.get("row").and_then(|v| v.as_u64()), c.get("col").and_then(|v| v.as_u64())) {
                used.push((r, cc));
                cols = cols.max(cc as usize + 1);
            }
        }
        for c in comps.iter_mut() {
            let o = as_obj(c, "component")?;
            for k in ["pos", "size", "brand", "sources"] {
                o.remove(k);
            }
            let ok = o.get("row").and_then(|v| v.as_u64()).is_some() && o.get("col").and_then(|v| v.as_u64()).is_some();
            if !ok {
                let mut cell = (0u64, 0u64);
                'find: for r in 0.. {
                    for cc in 0..cols as u64 {
                        if !used.contains(&(r, cc)) {
                            cell = (r, cc);
                            break 'find;
                        }
                    }
                }
                used.push(cell);
                o.insert("row".into(), json!(cell.0));
                o.insert("col".into(), json!(cell.1));
            }
        }
        let cols = cols.clamp(2, 12);
        // wide gaps so connection labels never overlap neighbouring components
        root.insert("layout".into(), json!({"mode": "grid", "cols": cols, "gapX": 160, "gapY": 90}));
        if let Some(conns) = root.get_mut("connections").and_then(|c| c.as_array_mut()) {
            for c in conns.iter_mut() {
                if let Some(o) = c.as_object_mut() {
                    for k in ["via", "labelAt", "labelDx", "labelDy", "labelSegment", "route", "width", "fromSide", "toSide"] {
                        o.remove(k);
                    }
                }
            }
        }
    } else {
        for k in ["boundaries", "components", "connections", "layout", "segments", "activations"] {
            root.remove(k);
        }
        let parts = root.get("participants").and_then(|c| c.as_array()).map(|a| a.len()).ok_or("participants must be an array")?;
        let msgs = root.get_mut("messages").and_then(|c| c.as_array_mut()).ok_or("messages must be an array")?;
        if parts < 2 || parts > 10 || msgs.is_empty() || msgs.len() > 30 {
            return Err("sequence needs 2-10 participants and 1-30 messages".into());
        }
        let n = msgs.len();
        for (i, m) in msgs.iter_mut().enumerate() {
            as_obj(m, "message")?.insert("y".into(), json!(170 + 36 * i as u64));
        }
        let w = (parts as u64 * 150 + 100).max(900);
        let h = (170 + 36 * n as u64 + 90).max(480);
        let meta = root.get_mut("meta").and_then(|m| m.as_object_mut()).ok_or("meta lost")?;
        meta.insert("viewBox".into(), json!([w, h]));
        meta.insert("column_fit".into(), json!("spread"));
    }
    Ok(kind)
}

fn labels(v: Option<&Value>, max: usize) -> String {
    let all: Vec<&str> = v.and_then(|a| a.as_array()).map(|a| a.iter().filter_map(|x| x.get("label").and_then(|l| l.as_str())).collect()).unwrap_or_default();
    let mut s = all.iter().take(max).copied().collect::<Vec<_>>().join(", ");
    if all.len() > max {
        s.push_str(&format!(" and {} more", all.len() - max));
    }
    s
}

pub fn summarize(spec: &Value, kind: &str) -> String {
    let n = |k: &str| spec.get(k).and_then(|a| a.as_array()).map(|a| a.len()).unwrap_or(0);
    if kind == "architecture" {
        format!("Architecture diagram: {} components ({}), {} connections.", n("components"), labels(spec.get("components"), 6), n("connections"))
    } else {
        format!("Sequence diagram: {} participants ({}), {} messages.", n("participants"), labels(spec.get("participants"), 6), n("messages"))
    }
}

/// Where node and the Archify CLI live. horizon.json "archify": {"node": "...", "script": "..."} overrides the defaults.
fn tool_paths(home: &Path, cfg: &Value) -> (String, PathBuf) {
    let user = home.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("/home/USER"));
    let cfg_s = |k: &str| cfg.pointer(&format!("/archify/{k}")).and_then(|v| v.as_str()).map(String::from);
    let script = cfg_s("script").map(PathBuf::from).unwrap_or_else(|| user.join(".agents/skills/archify/bin/archify.mjs"));
    let mut candidates: Vec<String> = Vec::new();
    candidates.extend(cfg_s("node"));
    candidates.push(user.join(".local/share/mise/installs/node/latest/bin/node").display().to_string());
    candidates.push("/usr/bin/node".into());
    candidates.push("/usr/local/bin/node".into());
    let node = candidates.iter().find(|c| Path::new(c.as_str()).is_file()).cloned().unwrap_or_else(|| "node".into());
    (node, script)
}

fn clip(s: &str, n: usize) -> String {
    let s = s.trim();
    if s.chars().count() <= n { s.to_string() } else { format!("{}...", s.chars().take(n).collect::<String>()) }
}

/// Run `node archify.mjs <args>`; Ok(combined output) on exit 0, Err(combined output or reason) otherwise.
fn run_archify(home: &Path, cfg: &Value, args: &[&str]) -> Result<String, String> {
    let (node, script) = tool_paths(home, cfg);
    let user = home.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("/home/USER"));
    let mut child = Command::new(&node)
        .arg(&script)
        .args(args)
        .current_dir(home)
        .env_clear()
        .env("PATH", "/usr/bin:/bin")
        .env("HOME", &user)
        .env("NO_COLOR", "1")
        .env("ARCHIFY_UPDATE_CHECK_DISABLED", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("could not start archify ({node}): {e}"))?;
    let mut so = child.stdout.take().ok_or("no stdout")?;
    let mut se = child.stderr.take().ok_or("no stderr")?;
    let t1 = std::thread::spawn(move || {
        let mut b = Vec::new();
        let _ = so.by_ref().take(1 << 20).read_to_end(&mut b);
        b
    });
    let t2 = std::thread::spawn(move || {
        let mut b = Vec::new();
        let _ = se.by_ref().take(1 << 20).read_to_end(&mut b);
        b
    });
    let t0 = Instant::now();
    let status = loop {
        match child.try_wait() {
            Ok(Some(st)) => break Some(st),
            Ok(None) if t0.elapsed() > ARCHIFY_TIMEOUT => {
                let _ = child.kill();
                let _ = child.wait();
                break None;
            }
            Ok(None) => std::thread::sleep(Duration::from_millis(40)),
            Err(e) => return Err(format!("archify wait failed: {e}")),
        }
    };
    let out = String::from_utf8_lossy(&t1.join().unwrap_or_default()).to_string();
    let err = String::from_utf8_lossy(&t2.join().unwrap_or_default()).to_string();
    let both = format!("{}\n{}", out.trim(), err.trim()).trim().to_string();
    match status {
        None => Err("archify timed out after 60 s".into()),
        Some(st) if st.success() => Ok(both),
        Some(_) => Err(both),
    }
}

fn now_ms() -> u128 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis()).unwrap_or(0)
}

/// `ask` sends chat messages to the selected model and returns its full reply text.
pub fn generate(home: &Path, cfg: &Value, description: &str, ask: &mut dyn FnMut(&[Value]) -> Result<String, String>) -> Result<Outcome, String> {
    let description = description.trim();
    if description.is_empty() {
        return Err("usage: /diagram <describe the system or flow to draw>".into());
    }
    if description.len() > MAX_DESC {
        return Err(format!("description too long (max {MAX_DESC} chars)"));
    }
    let media = home.join("media");
    fs::create_dir_all(&media).map_err(|e| format!("media dir: {e}"))?;
    let name = format!("archify-{}", now_ms());
    let spec_path = media.join(format!("{name}.json"));
    let html_path = media.join(format!("{name}.html"));
    let cleanup = || {
        let _ = fs::remove_file(&spec_path);
        let _ = fs::remove_file(&html_path);
    };
    let mut messages = vec![json!({"role": "system", "content": SYSTEM_PROMPT}), json!({"role": "user", "content": description})];
    let mut last_err = String::new();
    let mut good: Option<(Value, &'static str)> = None;
    for attempt in 0..2 {
        let reply = ask(&messages).map_err(|e| {
            cleanup();
            e
        })?;
        let checked = match extract_json(&reply) {
            None => Err("the reply was not a single JSON object".to_string()),
            Some(mut spec) => normalize(&mut spec).and_then(|kind| {
                fs::write(&spec_path, serde_json::to_vec_pretty(&spec).unwrap_or_default()).map_err(|e| format!("write spec: {e}"))?;
                let sp = spec_path.to_string_lossy().to_string();
                run_archify(home, cfg, &["validate", kind, &sp, "--quality", "standard"]).map(|_| (spec, kind))
            }),
        };
        match checked {
            Ok(g) => {
                good = Some(g);
                break;
            }
            Err(e) => {
                last_err = e;
                if attempt == 0 {
                    messages.push(json!({"role": "assistant", "content": reply}));
                    messages.push(json!({"role": "user", "content": format!("Archify rejected that spec:\n{}\n\nFix every problem and reply with the full corrected JSON object only.", clip(&last_err, 1800))}));
                }
            }
        }
    }
    let Some((spec, kind)) = good else {
        cleanup();
        return Err(format!("spec still invalid after one retry: {}", clip(&last_err.replace('\n', " "), 300)));
    };
    let sp = spec_path.to_string_lossy().to_string();
    let hp = html_path.to_string_lossy().to_string();
    if let Err(e) = run_archify(home, cfg, &["render", kind, &sp, &hp]) {
        cleanup();
        return Err(format!("render failed: {}", clip(&e.replace('\n', " "), 300)));
    }
    match fs::metadata(&html_path) {
        Ok(m) if m.len() > 1000 => {}
        _ => {
            cleanup();
            return Err("render produced no HTML".into());
        }
    }
    let title = spec.pointer("/meta/title").and_then(|t| t.as_str()).unwrap_or("Diagram").to_string();
    Ok(Outcome { file: format!("{name}.html"), kind, title, summary: summarize(&spec, kind) })
}

// ---------- archify__render: native tool served by Horizon itself (no MCP process) ----------

/// Tool name, kept in the server__tool shape so the page's tool loop and mcp_allowed_tools treat it like any other.
pub const TOOL_NAME: &str = "archify__render";
const MAX_SPEC_BYTES: usize = 256 * 1024;

pub const TOOL_DESC: &str = "Render an interactive Archify diagram (architecture or sequence) on this machine and return a link to it. \
Use it when Blake asks for a diagram, map or flow chart. Pass the full spec as a JSON object in spec; add name (a short label for the file name) if useful. \
ARCHITECTURE spec: {schema_version:1, diagram_type:'architecture', meta:{title}, layout:{mode:'grid',cols:4}, \
components:[{id,type,label,sublabel?,tag?,row,col}], connections:[{id,from,to,label,variant}], cards?:[{dot,title,items:[...]}]}. \
ids match ^[a-zA-Z][a-zA-Z0-9_-]*$ and are unique; component type is one of frontend, backend, database, cloud, security, messagebus, external; \
every component has an integer row and col (0-based), no two share a cell, flow left to right, at most 14 components; keep connections between \
neighbouring cells; connection.variant is default, emphasis, security or dashed; labels 1-3 words; use only these fields (no pos, size, via, route, boundaries, brand). \
SEQUENCE spec: {schema_version:1, diagram_type:'sequence', meta:{title}, participants:[{id,type,label,sublabel?}] (2-8), \
messages:[{id,from,to,label,variant}] (up to 16, time order)}; message.variant is default, emphasis, security, dashed or return; no y, viewBox, segments. \
If the result is an error, fix the spec as the message says and call again (at most twice). Use only facts Blake gave you.";

/// Listing entry for GET /v1/mcp/tools: inputSchema and parameters (the chat page reads parameters).
pub fn tool_def() -> Value {
    let schema = json!({
        "type": "object",
        "properties": {
            "spec": {"type": "object", "description": "The Archify spec object (see the tool description)."},
            "name": {"type": "string", "description": "Optional short label used in the file name."},
            "type": {"type": "string", "enum": ["architecture", "sequence"], "description": "Optional; used only if spec.diagram_type is missing."}
        },
        "required": ["spec"]
    });
    json!({"name": TOOL_NAME, "description": TOOL_DESC, "inputSchema": schema.clone(), "parameters": schema})
}

/// The spec from tool arguments: an object, or JSON text holding one. The type argument fills a missing diagram_type.
pub fn spec_from_args(args: &Value) -> Result<Value, String> {
    let mut spec = match args.get("spec") {
        Some(v @ Value::Object(_)) => v.clone(),
        Some(Value::String(s)) => extract_json(s).filter(|v| v.is_object()).ok_or("spec must be a JSON object (the Archify spec), not text")?,
        _ => return Err(format!("spec is required: call {TOOL_NAME} with the Archify spec as a JSON object")),
    };
    if let Some(want) = args.get("type").and_then(|t| t.as_str()).filter(|t| *t == "architecture" || *t == "sequence") {
        match spec.get("diagram_type").and_then(|t| t.as_str()).map(String::from) {
            None => spec["diagram_type"] = json!(want),
            Some(have) if have.is_empty() => spec["diagram_type"] = json!(want),
            Some(have) if have != want => return Err(format!("type is \"{want}\" but spec.diagram_type is \"{have}\"")),
            _ => {}
        }
    }
    if serde_json::to_vec(&spec).map(|b| b.len()).unwrap_or(0) > MAX_SPEC_BYTES {
        return Err("spec too large (max 256 KB)".into());
    }
    Ok(spec)
}

/// File-name label: lowercase ascii letters, digits and single dashes, at most 40 chars.
pub fn slug(name: Option<&str>) -> String {
    let mut out = String::new();
    for c in name.unwrap_or("").to_lowercase().chars() {
        if out.len() >= 40 {
            break;
        }
        if c.is_ascii_alphanumeric() {
            out.push(c);
        } else if !out.is_empty() && !out.ends_with('-') {
            out.push('-');
        }
    }
    out.trim_matches('-').to_string()
}

/// archify__render: model-written spec -> normalize -> archify validate -> archify render (same limits, cleared env,
/// 60 s cap as /diagram). Errors carry Archify's diagnostics so the model can fix the spec and call again.
pub fn render_tool(home: &Path, cfg: &Value, args: &Value) -> Result<Outcome, String> {
    let mut spec = spec_from_args(args)?;
    let kind = normalize(&mut spec).map_err(|e| format!("spec rejected: {e}. Fix it and call {TOOL_NAME} again."))?;
    let media = home.join("media");
    fs::create_dir_all(&media).map_err(|e| format!("media dir: {e}"))?;
    let label = slug(args.get("name").and_then(|n| n.as_str()));
    let name = if label.is_empty() { format!("archify-{}", now_ms()) } else { format!("archify-{}-{label}", now_ms()) };
    let spec_path = media.join(format!("{name}.json"));
    let html_path = media.join(format!("{name}.html"));
    let cleanup = || {
        let _ = fs::remove_file(&spec_path);
        let _ = fs::remove_file(&html_path);
    };
    fs::write(&spec_path, serde_json::to_vec_pretty(&spec).unwrap_or_default()).map_err(|e| format!("write spec: {e}"))?;
    let sp = spec_path.to_string_lossy().to_string();
    let hp = html_path.to_string_lossy().to_string();
    if let Err(e) = run_archify(home, cfg, &["validate", kind, &sp, "--quality", "standard"]) {
        cleanup();
        return Err(format!("Archify rejected the spec:\n{}\n\nFix every problem and call {TOOL_NAME} again with the full corrected spec.", clip(&e, 1800)));
    }
    if let Err(e) = run_archify(home, cfg, &["render", kind, &sp, &hp]) {
        cleanup();
        return Err(format!("render failed: {}", clip(&e.replace('\n', " "), 300)));
    }
    match fs::metadata(&html_path) {
        Ok(m) if m.len() > 1000 => {}
        _ => {
            cleanup();
            return Err("render produced no HTML".into());
        }
    }
    let title = spec.pointer("/meta/title").and_then(|t| t.as_str()).unwrap_or("Diagram").to_string();
    Ok(Outcome { file: format!("{name}.html"), kind, title, summary: summarize(&spec, kind) })
}

/// MCP-style tools/call result the page already understands.
pub fn tool_result(res: &Result<Outcome, String>) -> Value {
    match res {
        Ok(o) => json!({"content": [{"type": "text", "text": format!(
            "Rendered: {}. {}\nLink: /horizon/media/{}\nSaved on this machine: media/{} (spec: media/{}.json). Give Blake the link in your answer; it opens the interactive diagram.",
            o.title, o.summary, o.file, o.file, o.file.trim_end_matches(".html"))}], "isError": false}),
        Err(e) => json!({"content": [{"type": "text", "text": e}], "isError": true}),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn command_is_loose() {
        assert_eq!(parse_command("/diagram a b").unwrap(), "a b");
        assert_eq!(parse_command("  /DIAGRAM\nweb app").unwrap(), "web app");
        assert_eq!(parse_command("/ diagram  x").unwrap(), "x");
        assert_eq!(parse_command("/\tdiagram").unwrap(), "");
        assert!(parse_command("/diagrams x").is_none());
        assert!(parse_command("hello /diagram").is_none());
        assert!(parse_command("/image diagram").is_none());
    }

    #[test]
    fn route_needs_last_user_turn() {
        let b = json!({"messages":[{"role":"user","content":"hi"},{"role":"user","content":[{"type":"text","text":"/diagram a to b"}]}]});
        assert_eq!(route(&b).unwrap(), "a to b");
        let b = json!({"messages":[{"role":"user","content":"/diagram x"},{"role":"assistant","content":"ok"}]});
        assert!(route(&b).is_none());
    }

    #[test]
    fn json_extraction() {
        let v = extract_json("<think>{\"no\":1}</think>```json\n{\"a\": {\"b\": 2}}\n```").unwrap();
        assert_eq!(v["a"]["b"], 2);
        assert!(extract_json("no json here").is_none());
    }

    #[test]
    fn architecture_normalized() {
        let mut s = json!({"diagram_type":"architecture","meta":{"title":"T","output":"/etc/x.html","repository":{"url":"http://x"}},
            "boundaries":[{"kind":"region","label":"r","wraps":["a"]}],
            "components":[{"id":"a","type":"backend","label":"A","row":0,"col":3,"pos":[1,2]},{"id":"b","type":"backend","label":"B"}],
            "connections":[{"from":"a","to":"b","via":[[1,1]]}]});
        assert_eq!(normalize(&mut s).unwrap(), "architecture");
        assert!(s.get("boundaries").is_none() && s["meta"].get("output").is_none() && s["meta"].get("repository").is_none());
        assert_eq!(s["meta"]["quality_profile"], "standard");
        assert_eq!(s["layout"]["cols"], 4);
        assert!(s["components"][0].get("pos").is_none() && s["connections"][0].get("via").is_none());
        assert_eq!((s["components"][1]["row"].as_u64(), s["components"][1]["col"].as_u64()), (Some(0), Some(0)));
        assert!(summarize(&s, "architecture").contains("2 components"));
    }

    #[test]
    fn sequence_gets_positions() {
        let mut s = json!({"diagram_type":"sequence","meta":{},"participants":[{"id":"a","type":"external","label":"A"},{"id":"b","type":"backend","label":"B"}],
            "messages":[{"from":"a","to":"b","label":"x","y":5},{"from":"b","to":"a","label":"y"}]});
        assert_eq!(normalize(&mut s).unwrap(), "sequence");
        assert_eq!(s["messages"][0]["y"], 170);
        assert_eq!(s["messages"][1]["y"], 206);
        assert_eq!(s["meta"]["title"], "Diagram");
        assert!(s["meta"]["viewBox"][0].as_u64().unwrap() >= 900);
        assert!(normalize(&mut json!({"diagram_type":"workflow"})).is_err());
    }
}

#[cfg(test)]
mod tool_tests {
    use super::*;

    #[test]
    fn tool_def_has_parameters() {
        let t = tool_def();
        assert_eq!(t["name"], "archify__render");
        assert_eq!(t["parameters"], t["inputSchema"]);
        assert_eq!(t["parameters"]["required"][0], "spec");
    }

    #[test]
    fn spec_args() {
        assert!(spec_from_args(&json!({})).is_err());
        assert!(spec_from_args(&json!({"spec": "no json"})).is_err());
        let s = spec_from_args(&json!({"spec": "{\"diagram_type\":\"sequence\"}"})).unwrap();
        assert_eq!(s["diagram_type"], "sequence");
        let s = spec_from_args(&json!({"spec": {"meta": {}}, "type": "architecture"})).unwrap();
        assert_eq!(s["diagram_type"], "architecture");
        assert!(spec_from_args(&json!({"spec": {"diagram_type": "sequence"}, "type": "architecture"})).is_err());
    }

    #[test]
    fn slugs() {
        assert_eq!(slug(Some("  My Web App!! v2 ")), "my-web-app-v2");
        assert_eq!(slug(Some("../../etc")), "etc");
        assert_eq!(slug(None), "");
        assert!(slug(Some(&"x".repeat(99))).len() <= 40);
    }

    #[test]
    fn bad_spec_fails_before_any_file() {
        let e = render_tool(Path::new("/nonexistent-horizon"), &json!({}), &json!({"spec": {"diagram_type": "workflow"}})).err().unwrap();
        assert!(e.contains("diagram_type") && e.contains("archify__render"));
    }

    #[test]
    fn result_shapes() {
        let ok = tool_result(&Ok(Outcome { file: "archify-1.html".into(), kind: "architecture", title: "T".into(), summary: "S".into() }));
        assert_eq!(ok["isError"], false);
        assert!(ok["content"][0]["text"].as_str().unwrap().contains("Link: /horizon/media/archify-1.html"));
        let err = tool_result(&Err("bad".into()));
        assert_eq!(err["isError"], true);
    }
}
