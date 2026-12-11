//! Archify workflow tab: saved Archify specs (media/archify-*.json) as markdown routing maps for Qwen.
//! A request may name one spec in horizon_workflow (an ordered list; the first is used today). The name is checked
//! against a strict pattern and must be a plain file directly in media/; anything else falls back to no workflow.
use serde_json::{json, Value};
use std::fs;
use std::path::Path;

pub const MD_CAP: usize = 8 * 1024;
const MAX_SPEC_BYTES: u64 = 512 * 1024;

pub fn ok_name(n: &str) -> bool {
    n.len() <= 160
        && n.starts_with("archify-")
        && n.ends_with(".json")
        && !n.contains("..")
        && n.chars().all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '_' || c == '-')
}

fn stem(n: &str) -> &str {
    n.strip_suffix(".json").unwrap_or(n)
}

fn plain_file(p: &Path) -> bool {
    fs::symlink_metadata(p).map(|m| m.file_type().is_file() && m.len() <= MAX_SPEC_BYTES).unwrap_or(false)
}

fn read_spec(media: &Path, name: &str) -> Option<Value> {
    let p = media.join(name);
    if !plain_file(&p) {
        return None;
    }
    serde_json::from_slice::<Value>(&fs::read(p).ok()?).ok().filter(|v| v.is_object())
}

fn s<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(|x| x.as_str()).unwrap_or("")
}

fn one_line(t: &str) -> String {
    t.split_whitespace().collect::<Vec<_>>().join(" ")
}

pub fn title_of(spec: &Value) -> String {
    let t = spec.pointer("/meta/title").and_then(|x| x.as_str()).unwrap_or("");
    if t.is_empty() { "(untitled)".into() } else { one_line(t) }
}

pub fn kind_of(spec: &Value) -> String {
    let k = s(spec, "diagram_type");
    if k.is_empty() { "architecture".into() } else { one_line(k) }
}

/// Markdown of a spec: title, type, nodes, connections, boundaries as groups, cards as notes. No layout. Capped.
pub fn to_markdown(spec: &Value, id: &str) -> String {
    let mut o = format!("# {}\n\nType: {}\nSource: media/{}.json\n", title_of(spec), kind_of(spec), id);
    let sub = spec.pointer("/meta/subtitle").and_then(|x| x.as_str()).unwrap_or("");
    if !sub.is_empty() {
        o += &format!("Summary: {}\n", one_line(sub));
    }
    let arr = |k: &str| spec.get(k).and_then(|x| x.as_array()).cloned().unwrap_or_default();
    let mut labels = std::collections::HashMap::new();
    let mut nodes = arr("components");
    nodes.extend(arr("participants"));
    nodes.extend(arr("nodes"));
    if !nodes.is_empty() {
        o += "\n## Nodes\n";
        for n in &nodes {
            let id = s(n, "id");
            let label = if s(n, "label").is_empty() { id.to_string() } else { one_line(s(n, "label")) };
            labels.insert(id.to_string(), label.clone());
            let ty = s(n, "type");
            let sl = s(n, "sublabel");
            o += &format!("- {label} ({}; id {id}){}\n", if ty.is_empty() { "node" } else { ty }, if sl.is_empty() { String::new() } else { format!(": {}", one_line(sl)) });
        }
    }
    let mut edges = arr("connections");
    edges.extend(arr("messages"));
    edges.extend(arr("steps"));
    if !edges.is_empty() {
        o += "\n## Connections\n";
        for (i, e) in edges.iter().enumerate() {
            let f = s(e, "from");
            let t = s(e, "to");
            let name = |x: &str| labels.get(x).cloned().unwrap_or_else(|| x.to_string());
            let lab = one_line(s(e, "label"));
            o += &format!("{}. {} → {}{}\n", i + 1, name(f), name(t), if lab.is_empty() { String::new() } else { format!(": {lab}") });
        }
    }
    let groups = arr("boundaries");
    if !groups.is_empty() {
        o += "\n## Groups\n";
        for g in &groups {
            let members: Vec<String> = g.get("wraps").and_then(|w| w.as_array()).into_iter().flatten()
                .filter_map(|x| x.as_str()).map(|x| labels.get(x).cloned().unwrap_or_else(|| x.to_string())).collect();
            o += &format!("- {}: {}\n", one_line(s(g, "label")), members.join(", "));
        }
    }
    let cards = arr("cards");
    if !cards.is_empty() {
        o += "\n## Notes\n";
        for c in &cards {
            o += &format!("- {}", one_line(s(c, "title")));
            let items: Vec<String> = c.get("items").and_then(|w| w.as_array()).into_iter().flatten().map(|x| match x {
                Value::String(t) => one_line(t),
                other => one_line(&[s(other, "label"), s(other, "text"), s(other, "value")].iter().filter(|t| !t.is_empty()).cloned().collect::<Vec<_>>().join(": ")),
            }).filter(|t| !t.is_empty()).collect();
            if !items.is_empty() {
                o += &format!(": {}", items.join("; "));
            }
            o += "\n";
        }
    }
    if o.len() > MD_CAP {
        let mut cut = MD_CAP - 40;
        while !o.is_char_boundary(cut) {
            cut -= 1;
        }
        o.truncate(cut);
        o += "\n…(truncated at 8 KB)\n";
    }
    o
}

/// Markdown for one saved spec; (re)generated when missing or older than the spec.
pub fn ensure_md(home: &Path, name: &str) -> Option<String> {
    if !ok_name(name) {
        return None;
    }
    let media = home.join("media");
    let spec = read_spec(&media, name)?;
    let md_path = media.join(format!("{}.md", stem(name)));
    let fresh = match (fs::metadata(&md_path).and_then(|m| m.modified()), fs::metadata(media.join(name)).and_then(|m| m.modified())) {
        (Ok(a), Ok(b)) => a >= b,
        _ => false,
    };
    if fresh {
        if let Ok(t) = fs::read_to_string(&md_path) {
            return Some(t);
        }
    }
    let md = to_markdown(&spec, stem(name));
    let _ = fs::write(&md_path, &md);
    Some(md)
}

/// Saved diagrams, newest first, generating any missing markdown exports.
pub fn list(home: &Path) -> Vec<Value> {
    let media = home.join("media");
    let mut v: Vec<(std::time::SystemTime, String)> = fs::read_dir(&media).into_iter().flatten().flatten()
        .filter_map(|e| {
            let n = e.file_name().to_str()?.to_string();
            if !ok_name(&n) || !plain_file(&e.path()) {
                return None;
            }
            Some((e.metadata().ok()?.modified().ok()?, n))
        }).collect();
    v.sort_by(|a, b| b.0.cmp(&a.0).then(a.1.cmp(&b.1)));
    v.into_iter().take(200).filter_map(|(t, n)| {
        let spec = read_spec(&media, &n)?;
        let md = ensure_md(home, &n).map(|m| m.len()).unwrap_or(0);
        let ms = t.duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0);
        Some(json!({"name": n, "id": stem(&n), "title": title_of(&spec), "type": kind_of(&spec), "mtime_ms": ms, "md": format!("media/{}.md", stem(&n)), "md_bytes": md}))
    }).collect()
}

/// Resolve the requested workflow name: Ok(name) only for a valid, existing plain spec file in media/.
pub fn resolve(home: &Path, req: &str) -> Result<String, String> {
    if !ok_name(req) {
        return Err(format!("workflow name {:?} is not a plain archify-*.json name", req.chars().take(80).collect::<String>()));
    }
    if read_spec(&home.join("media"), req).is_none() {
        return Err(format!("workflow {req} not found in media/ (or not a JSON spec)"));
    }
    Ok(req.to_string())
}

pub const ROUTING: &str = "A WORKFLOW is attached at the end of these instructions. It is the routing map for this chat: follow its nodes and connections to decide which tools to load from TOOLS and in what order.";

/// Prompt text with the workflow attached: a note at the top of the TOOLS catalog plus a WORKFLOW section at the end.
pub fn attach(prompt: &str, name: &str, md: &str) -> String {
    let p = if prompt.contains("<TOOLS>\n") {
        prompt.replacen("<TOOLS>\n", &format!("<TOOLS>\n{ROUTING}\n"), 1)
    } else {
        format!("{ROUTING}\n\n{prompt}")
    };
    format!("{}\n\n<WORKFLOW name=\"{name}\">\nThe attached workflow ({name}) is the routing map for this chat.\n{}\n</WORKFLOW>\n", p.trim_end(), md.trim_end())
}

/// Tell Leia (first tool in a trimmed list) that the attached workflow is the routing map.
pub fn leia_note(body: &mut Value, leia: &str) {
    if let Some(t) = body.get_mut("tools").and_then(|t| t.as_array_mut()).and_then(|a| a.first_mut()) {
        if t.pointer("/function/name").and_then(|n| n.as_str()) == Some(leia) {
            if let Some(d) = t.pointer_mut("/function/description") {
                let nd = format!("{} The attached WORKFLOW in your instructions is the routing map: load tools in the order it shows.", d.as_str().unwrap_or(""));
                *d = json!(nd);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn whitelist() {
        assert!(ok_name("archify-1765130000000.json"));
        assert!(ok_name("archify-1765130000000-prompt-label.json"));
        for bad in ["../horizon.json", "archify-../x.json", "archify-a/b.json", "archify-1.html", "x-archify-1.json", "archify-1.json/..", "archify-a b.json", "/media/archify-1.json", ""] {
            assert!(!ok_name(bad), "{bad}");
        }
    }

    #[test]
    fn markdown_export() {
        let spec = json!({"diagram_type": "architecture", "meta": {"title": "Chat  flow"},
            "components": [{"id": "a", "type": "frontend", "label": "Page", "pos": [0, 0], "size": [1, 1]}, {"id": "b", "type": "backend", "label": "Horizon", "sublabel": "Rust"}],
            "connections": [{"id": "ab", "from": "a", "to": "b", "label": "HTTP"}, {"id": "ba", "from": "b", "to": "a"}],
            "boundaries": [{"label": "Desktop", "wraps": ["a", "b"]}],
            "cards": [{"title": "Rules", "items": ["no deletes", {"label": "k", "text": "v"}]}]});
        let md = to_markdown(&spec, "archify-1");
        assert!(md.starts_with("# Chat flow\n\nType: architecture\nSource: media/archify-1.json\n"));
        assert!(md.contains("- Page (frontend; id a)\n"));
        assert!(md.contains("- Horizon (backend; id b): Rust\n"));
        assert!(md.contains("1. Page → Horizon: HTTP\n2. Horizon → Page\n"));
        assert!(md.contains("## Groups\n- Desktop: Page, Horizon\n"));
        assert!(md.contains("## Notes\n- Rules: no deletes; k: v\n"));
        assert!(!md.contains("pos") && !md.contains("size"));
    }

    #[test]
    fn markdown_cap() {
        let comps: Vec<Value> = (0..2000).map(|i| json!({"id": format!("n{i}"), "type": "backend", "label": format!("Node number {i} with a long label")})).collect();
        let md = to_markdown(&json!({"components": comps}), "archify-big");
        assert!(md.len() <= MD_CAP);
        assert!(md.ends_with("…(truncated at 8 KB)\n"));
    }

    #[test]
    fn attach_and_files() {
        let p = attach("A\n<TOOLS>\nx: y\n</TOOLS>\nB", "archify-1.json", "# T");
        assert!(p.contains("<TOOLS>\nA WORKFLOW is attached"));
        assert!(p.ends_with("<WORKFLOW name=\"archify-1.json\">\nThe attached workflow (archify-1.json) is the routing map for this chat.\n# T\n</WORKFLOW>\n"));
        let dir = std::env::temp_dir().join(format!("hz-wf-test-{}", std::process::id()));
        let media = dir.join("media");
        fs::create_dir_all(&media).unwrap();
        fs::write(media.join("archify-1.json"), r#"{"meta":{"title":"One"},"components":[{"id":"a","label":"A"}]}"#).unwrap();
        fs::write(media.join("archify-2.json"), "not json").unwrap();
        fs::write(media.join("other.json"), "{}").unwrap();
        assert_eq!(resolve(&dir, "archify-1.json").unwrap(), "archify-1.json");
        assert!(resolve(&dir, "archify-2.json").is_err());
        assert!(resolve(&dir, "archify-9.json").is_err());
        assert!(resolve(&dir, "../horizon.json").is_err());
        let l = list(&dir);
        assert_eq!(l.len(), 1);
        assert_eq!(l[0]["title"], "One");
        assert!(media.join("archify-1.md").exists());
        let mut body = json!({"tools": [{"type": "function", "function": {"name": "horizon__leia", "description": "Leia."}}]});
        leia_note(&mut body, "horizon__leia");
        assert!(body["tools"][0]["function"]["description"].as_str().unwrap().contains("routing map"));
        let _ = fs::remove_dir_all(&dir);
    }
}
