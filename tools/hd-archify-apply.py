#!/usr/bin/env python3
"""HD archify native tool: patch diagram.rs, main.rs, xresp.rs (backups already taken)."""
import sys
SRC = "/home/USER/horizon/server/src/"

def once(text, old, new, what):
    n = text.count(old)
    if n != 1:
        sys.exit(f"ABORT {what}: anchor found {n} times")
    return text.replace(old, new)

DIAG_ADD = r'''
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

'''

DIAG_TESTS = r'''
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
'''

p = SRC + "diagram.rs"
t = open(p).read()
if "TOOL_NAME" in t:
    sys.exit("ABORT diagram.rs already patched")
t = once(t, "\n#[cfg(test)]\nmod tests {", DIAG_ADD + "#[cfg(test)]\nmod tests {", "diagram tests anchor")
t = t.rstrip("\n") + "\n" + DIAG_TESTS
open(p, "w").write(t)

p = SRC + "main.rs"
t = open(p).read()
t = once(t, '''    v["disabled_tools"] = json!(disabled);
    let v = mcp::list_with_openai_parameters(v);''', '''    // Native tools served by Horizon itself (no process), gated by mcp_allowed_tools like local tools.
    {
        let mut t2 = diagram::tool_def();
        let allowed = mcp::local_permitted(diagram::TOOL_NAME, narrow.as_deref());
        t2["horizon_source"] = json!("native");
        t2["horizon_allowed"] = json!(allowed);
        if allowed {
            if let Some(a) = v["tools"].as_array_mut() {
                a.push(t2);
            }
        } else {
            disabled.push(t2);
        }
    }
    v["disabled_tools"] = json!(disabled);
    let v = mcp::list_with_openai_parameters(v);''', "main mcp_tools")
t = once(t, '''    if let Some(name) = v.get("tool_name").and_then(|n| n.as_str()) {
        let hit = local_servers(ctx)''', '''    if let Some(name) = v.get("tool_name").and_then(|n| n.as_str()) {
        if name == diagram::TOOL_NAME {
            if !mcp::local_permitted(name, mcp_narrow(ctx).as_deref()) {
                log(&format!("MCP BLOCKED native tool not allowed: {name}"));
                return json_resp(s, 403, &json!({"error": format!("tool not allowed: {name} (native tool is disabled; add it to horizon.json mcp_allowed_tools to enable)")}));
            }
            let mut args = v.get("arguments").cloned().unwrap_or(json!({}));
            if let Some(txt) = args.as_str() {
                args = serde_json::from_str(txt).unwrap_or(json!({}));
            }
            let t0 = std::time::Instant::now();
            let res = diagram::render_tool(&ctx.home, &config(ctx), &args);
            let ms = t0.elapsed().as_millis();
            match &res {
                Ok(o) => log(&format!("ARCHIFY tool ok ms={ms} file=media/{} err=none", o.file)),
                Err(e) => log(&format!("ARCHIFY tool fail ms={ms} file=none err={}", e.replace('\\n', " ").chars().take(200).collect::<String>())),
            }
            return json_resp(s, 200, &json!({"tool_name": name, "result": diagram::tool_result(&res)}));
        }
        let hit = local_servers(ctx)''', "main mcp_execute")
open(p, "w").write(t)

p = SRC + "xresp.rs"
t = open(p).read()
t = once(t, '''        assert_eq!(r["input"][3]["type"], "function_call_output");
''', '''        assert_eq!(r["input"][3]["type"], "function_call_output");
        // Horizon's native archify__render is forwarded to Grok like any page tool.
        let chat2 = json!({"model": "grok-4.7", "messages": [{"role": "user", "content": "draw"}],
            "tools": [{"type": "function", "function": {"name": "archify__render", "description": "d", "parameters": {"type": "object", "properties": {"spec": {"type": "object"}}}}}]});
        let r2 = to_responses(&chat2, &[]);
        assert_eq!(r2["tools"][0]["name"], "archify__render");
        assert_eq!(r2["tools"][0]["parameters"]["properties"]["spec"]["type"], "object");
''', "xresp test")
open(p, "w").write(t)
print("PATCHED diagram.rs main.rs xresp.rs")
