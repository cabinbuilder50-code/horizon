#!/usr/bin/env python3
"""Horizon chain 1, one run:
(A) prompt switcher  (B) Archify workflow tab  (+ slash-command entries) as rows in the olive Tools strip (#hz-tools-panel),
server endpoints GET /horizon/prompts and GET /horizon/workflows, request fields horizon_prompt / horizon_workflow,
response headers X-Horizon-Prompt / X-Horizon-Workflow, markdown exports media/archify-<id>.md.
Backups (.bak.<ts>-chain1) -> patch -> cargo test -> release build -> install -> restart -> verify -> auto-rollback.
After everything passes: (C) read-only wiki drift audit, Archify version, timers/cron; (D) Qwen wiki-rewrite trial
(draft to tools/hd-wiki-draft-leia.html; media/horizon-help.html is never written; failures only warn).
Never deletes anything. Output mirrored to tools/hd-chain1.out."""
import glob, json, os, re, subprocess, sys, time, urllib.request, urllib.error

os.environ["TZ"] = "America/Los_Angeles"
if hasattr(time, "tzset"):
    time.tzset()
H = os.environ.get("HD_HOME", "/home/USER/horizon/")
URL = "http://127.0.0.1:8091"
TS = time.strftime("%Y%m%d-%H%M%S") + "-chain1b"
FILES = ["server/src/main.rs", "rendered/chat.html", "static/css/horizon-theme.css", "bin/horizon-server"]
NEW_FILES = ["server/src/promptpick.rs", "server/src/workflow.rs", "tools/hd-chain1-browser.mjs", "tools/hd-chain1.out"]
QWEN = "Qwen4-35B-A3B-oQ4e-mtp"
OUT = None
PROVEN = {}

PROMPTPICK_RS = r'''//! Prompt-file choice per request. The page sends horizon_prompt: a file name, or an ordered list of names (a later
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
    })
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
}
'''
WORKFLOW_RS = r'''//! Archify workflow tab: saved Archify specs (media/archify-*.json) as markdown routing maps for Qwen.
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
'''
LABEL_JS = r'''<!-- HZ-PROMPT-LABEL BEGIN -->
<script>
/* Horizon prompt switcher + Archify workflow tab, as two rows in the olive Tools strip (#hz-tools-panel, filled by
   hz-chat-ux.js). Picks are kept per window and per backend (sessionStorage) and sent with every chat request as
   horizon_prompt / horizon_workflow (ordered lists; the server uses the first name today). */
(function () {
  "use strict";
  var PKEY = "hz.promptFile:", WKEY = "hz.workflow:";
  var menu = null, menuFor = null, lastUsed = {}, lastWf = {}, wfTitles = {}, defaults = { local: "horizon-system.txt", xai: "grok-system.txt" };

  function backendOf(model) { return /^(xai\/|grok)/i.test(String(model || "")) ? "xai" : "local"; }
  function get(k) { try { return sessionStorage.getItem(k) || ""; } catch (e) { return ""; } }
  function set(k, v) { try { if (v) sessionStorage.setItem(k, v); else sessionStorage.removeItem(k); } catch (e) {} }
  function currentModel() {
    var el = document.querySelector("[x-data]");
    try { var d = el && (el._x_dataStack ? el._x_dataStack[0] : null); if (d && d.currentModel) return d.currentModel; } catch (e) {}
    return "";
  }

  var origFetch = window.fetch;
  window.fetch = function (input, init) {
    var backend = null;
    try {
      var url = typeof input === "string" ? input : (input && input.url) || "";
      if (url.indexOf("/v1/chat/completions") !== -1 && init && typeof init.body === "string") {
        var body = JSON.parse(init.body);
        if (body && typeof body === "object" && !Array.isArray(body)) {
          backend = backendOf(body.model);
          var p = get(PKEY + backend), w = get(WKEY + backend), changed = false;
          if (p) { body.horizon_prompt = [p]; changed = true; }
          if (w) { body.horizon_workflow = [w]; changed = true; }
          if (changed) init = Object.assign({}, init, { body: JSON.stringify(body) });
        }
      }
    } catch (e) { backend = null; }
    var pr = origFetch.call(this, input, init);
    if (!backend) return pr;
    return pr.then(function (res) {
      try {
        var u = res.headers.get("X-Horizon-Prompt"); if (u) lastUsed[backend] = u;
        var wf = res.headers.get("X-Horizon-Workflow"); if (wf) lastWf[backend] = wf;
        setTimeout(addRows, 0);
      } catch (e) {}
      return res;
    });
  };

  function short(t, n) { t = String(t || ""); return t.length > n ? t.slice(0, n - 1) + "\u2026" : t; }
  function promptText(b) { return get(PKEY + b) || lastUsed[b] || defaults[b]; }
  function wfText(b) { var w = get(WKEY + b); return w ? short(wfTitles[w] || w, 28) : "none"; }

  function row(kind, text, title) {
    var r = document.createElement("button");
    r.type = "button";
    r.className = "hz-tools-row hz-pick-row";
    r.setAttribute("data-hz-pick", kind);
    r.setAttribute("title", title);
    var g = document.createElement("span"); g.className = "hz-pick-glyph"; g.textContent = kind === "prompt" ? "\u00A7" : "\u25C7";
    var s = document.createElement("span"); s.className = "hz-pick-text"; s.textContent = text;
    r.appendChild(g); r.appendChild(s);
    return r;
  }

  /* Slash commands, built by the install script from the live server sources (and the page's own /new handler). */
  var HZ_CMDS = @@CMDS@@;
  function chatScope() {
    var ta = document.querySelector('textarea[x-ref="messageInput"]');
    if (!ta) return null;
    try { if (window.Alpine && window.Alpine.$data) return window.Alpine.$data(ta); } catch (e) {}
    try { var el = ta; while (el && !el._x_dataStack) el = el.parentElement; return el ? el._x_dataStack[0] : null; } catch (e2) { return null; }
  }
  /* Every entry sends at once through the composer's normal send path (so the page's and server's own handlers
     catch it, exactly like typing it and pressing Enter). Composer text, if any, becomes the subject. */
  function runCmd(c) {
    var d = chatScope(), ta = document.querySelector('textarea[x-ref="messageInput"]');
    if (!d || !ta || typeof d.sendMessage !== "function") { toast("Composer not ready"); return; }
    if (c.grok && backendOf(currentModel()) !== "xai") { toast(c.cmd + " needs a Grok model; pick one in the model menu first"); return; }
    if (d.isCurrentChatStreaming && d.isCurrentChatStreaming()) { toast("Wait for the current reply to finish"); return; }
    var subject = String(d.inputMessage || "").trim();
    if (!subject && c.subject) {
      d.inputMessage = c.cmd + " ";
      setTimeout(function () { ta.focus(); try { ta.setSelectionRange(ta.value.length, ta.value.length); } catch (e) {} }, 0);
      toast(c.cmd + " needs a subject: " + c.ask + " Type it after " + c.cmd + " and press Enter (nothing was sent).");
      return;
    }
    d.inputMessage = subject ? c.cmd + " " + subject : c.cmd;
    Promise.resolve(d.sendMessage()).catch(function () {});
  }
  function specRows(b) {
    var out = [
      { key: "prompt", text: "Prompt \u00B7 " + promptText(b), glyph: "\u00A7", title: "Prompt file for this window. Click to choose; used from your next message." },
      { key: "workflow", text: "Archify workflow \u00B7 " + wfText(b), glyph: "\u25C7", title: "Attach a saved Archify diagram as the workflow (routing map) for this window." }
    ];
    HZ_CMDS.forEach(function (c, i) {
      out.push({ key: "cmd:" + i, text: c.cmd + (c.grok ? " (Grok)" : ""), glyph: "/", title: c.desc, off: !!(c.grok && b !== "xai") });
    });
    return out;
  }
  function addRows() {
    var panel = document.getElementById("hz-tools-panel");
    if (!panel) return;
    var specs = specRows(backendOf(currentModel()));
    var sig = JSON.stringify(specs);
    var have = panel.querySelectorAll("[data-hz-pick]");
    if (have.length === specs.length && panel.getAttribute("data-hz-pick-sig") === sig) return;
    for (var i = 0; i < have.length; i++) have[i].remove();
    var head = panel.querySelector(".hz-tools-hint") || panel.querySelector(".hz-tools-head");
    var ref = head ? head.nextSibling : panel.firstChild;
    specs.forEach(function (sp) {
      var r = document.createElement("button");
      r.type = "button";
      r.className = "hz-tools-row hz-pick-row" + (sp.off ? " is-grok-only" : "");
      r.setAttribute("data-hz-pick", sp.key);
      r.setAttribute("title", sp.title + (sp.off ? " (needs a Grok model)" : ""));
      if (sp.off) r.setAttribute("aria-disabled", "true");
      var g = document.createElement("span"); g.className = "hz-pick-glyph"; g.textContent = sp.glyph;
      var x = document.createElement("span"); x.className = "hz-pick-text"; x.textContent = sp.text;
      r.appendChild(g); r.appendChild(x);
      panel.insertBefore(r, ref);
    });
    panel.setAttribute("data-hz-pick-sig", sig);
  }

  function closeMenu() { if (menu && menu.parentNode) menu.parentNode.removeChild(menu); menu = null; menuFor = null; }
  function toast(text) {
    var t = document.createElement("div"); t.className = "hz-ptoast"; t.textContent = text;
    document.body.appendChild(t);
    setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 2800);
  }

  function buildMenu(anchor, headText, items, current, onPick) {
    menu = document.createElement("div");
    menu.className = "hz-prompt-menu";
    menu.setAttribute("role", "listbox");
    var h = document.createElement("div"); h.className = "hz-pm-head"; h.textContent = headText; menu.appendChild(h);
    items.forEach(function (it) {
      var bt = document.createElement("button");
      bt.type = "button";
      bt.className = "hz-pm-item" + (it.value === current ? " is-current" : "");
      bt.setAttribute("role", "option");
      bt.setAttribute("data-value", it.value);
      bt.textContent = (it.value === current ? "\u25B8 " : "  ") + it.text;
      bt.addEventListener("click", function (ev) { ev.preventDefault(); ev.stopPropagation(); onPick(it); closeMenu(); addRows(); });
      menu.appendChild(bt);
    });
    var n = document.createElement("div"); n.className = "hz-pm-note"; n.textContent = "This window only. Applies from your next message."; menu.appendChild(n);
    document.body.appendChild(menu);
    var r = anchor.getBoundingClientRect(), w = menu.offsetWidth, hgt = menu.offsetHeight;
    menu.style.left = Math.max(4, Math.min(r.left, window.innerWidth - w - 4)) + "px";
    var top = r.bottom + 2;
    if (top + hgt > window.innerHeight - 4) top = Math.max(4, r.top - hgt - 2);
    menu.style.top = top + "px";
  }

  function openMenu(anchor) {
    var kind = anchor.getAttribute("data-hz-pick");
    if (menuFor === anchor) { closeMenu(); return; }
    closeMenu();
    menuFor = anchor;
    var b = backendOf(currentModel());
    var url = kind === "prompt" ? "/horizon/prompts" : "/horizon/workflows";
    origFetch(url, { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : Promise.reject(new Error("HTTP " + r.status)); })
      .then(function (d) {
        if (menuFor !== anchor) return;
        if (kind === "prompt") {
          if (d.defaults) defaults = d.defaults;
          var def = defaults[b] || "";
          var items = [{ text: "Default \u00B7 " + def, value: "", name: def }];
          (d.files || []).forEach(function (f) { if (f !== def) items.push({ text: f, value: f, name: f }); });
          buildMenu(anchor, "PROMPT FILE \u00B7 THIS WINDOW", items, get(PKEY + b), function (it) {
            set(PKEY + b, it.value); toast("Prompt file: " + it.name + " \u2014 used from your next message in this window");
          });
        } else {
          var list = d.workflows || [];
          var witems = [{ text: "none", value: "", name: "none" }];
          list.forEach(function (x) { wfTitles[x.name] = x.title; witems.push({ text: short(x.title, 40) + " \u00B7 " + x.type + " \u00B7 " + x.id, value: x.name, name: x.title }); });
          buildMenu(anchor, "ARCHIFY WORKFLOW \u00B7 THIS WINDOW", witems, get(WKEY + b), function (it) {
            set(WKEY + b, it.value); toast(it.value ? "Workflow attached: " + it.name + " \u2014 from your next message" : "No workflow attached");
          });
        }
      })
      .catch(function (e) { menuFor = null; toast("Could not load the list: " + e.message); });
  }

  document.addEventListener("click", function (e) {
    var t = e.target && e.target.closest ? e.target.closest("[data-hz-pick]") : null;
    if (t) {
      e.preventDefault(); e.stopPropagation();
      var k = t.getAttribute("data-hz-pick");
      if (k.indexOf("cmd:") === 0) { closeMenu(); runCmd(HZ_CMDS[+k.slice(4)]); return; }
      openMenu(t); return;
    }
    if (menu && !menu.contains(e.target)) closeMenu();
  }, true);
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") closeMenu(); }, true);

  function start() {
    var hooked = null;
    function hook() {
      var panel = document.getElementById("hz-tools-panel");
      if (!panel || panel === hooked) return;
      hooked = panel;
      new MutationObserver(function () { if (panel.querySelectorAll("[data-hz-pick]").length !== HZ_CMDS.length + 2) { panel.removeAttribute("data-hz-pick-sig"); addRows(); } }).observe(panel, { childList: true });
      addRows();
    }
    hook();
    new MutationObserver(function () { hook(); }).observe(document.body, { childList: true, subtree: false });
    setInterval(function () { hook(); addRows(); }, 1500);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();

  window.__hzPicks = { cmds: HZ_CMDS, runCmd: runCmd, addRows: addRows, get: get, set: set, lastUsed: lastUsed, lastWf: lastWf, PKEY: PKEY, WKEY: WKEY };
})();
</script>
<!-- HZ-PROMPT-LABEL END -->'''
LABEL_CSS = r'''/* HZ-PROMPT-LABEL BEGIN */
/* Prompt switcher + Archify workflow rows in the olive Tools strip, and their Miasma dropdown (square 2px olive border). */
.hz-pick-row .hz-pick-glyph {
  display: inline-block;
  width: 14px;
  text-align: center;
  color: #78824b;
  font-weight: 700;
}
.hz-pick-row .hz-pick-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hz-pick-row.is-grok-only {
  opacity: 0.45;
  cursor: not-allowed;
}
.hz-prompt-menu {
  position: fixed;
  z-index: 10050;
  min-width: 260px;
  max-width: min(92vw, 460px);
  max-height: 50vh;
  overflow-y: auto;
  background: #191919;
  border: 2px solid #78824b;
  border-radius: 0;
  box-shadow: none;
  color: #c2c2b0;
  font: 11px/1.5 'Andika', 'Comic Neue', sans-serif;
  padding: 0;
}
.hz-pm-head {
  padding: 6px 10px;
  color: #78824b;
  font-weight: 700;
  letter-spacing: 0.12em;
  border-bottom: 1px solid #595959;
}
.hz-pm-item {
  display: block;
  width: 100%;
  padding: 5px 10px;
  background: transparent;
  color: #c2c2b0;
  border: 0;
  border-radius: 0;
  font: inherit;
  text-align: left;
  white-space: pre;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: pointer;
}
.hz-pm-item:hover,
.hz-pm-item:focus-visible {
  background: #2c2c2c;
  color: #78824b;
  outline: none;
}
.hz-pm-item.is-current { color: #78824b; font-weight: 700; }
.hz-pm-note {
  padding: 5px 10px;
  color: #8a8a7e;
  border-top: 1px solid #595959;
  font-size: 10px;
}
.hz-ptoast {
  position: fixed;
  left: 50%;
  bottom: 24px;
  transform: translateX(-50%);
  z-index: 10051;
  background: #191919;
  color: #c2c2b0;
  border: 2px solid #78824b;
  border-radius: 0;
  padding: 6px 12px;
  font: 11px/1.4 'Andika', 'Comic Neue', sans-serif;
}
/* HZ-PROMPT-LABEL END */'''
BROWSER_MJS = r'''// Browser check for the Tools-strip prompt switcher and Archify workflow rows. Two windows against the live server,
// chat API stubbed so no model is called. Proves rows sit in #hz-tools-panel, dropdowns list the server's files,
// picks are per window, and the next request carries them.
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const BASE = "http://127.0.0.1:8091";
let failed = 0;
function rec(name, ok, extra) { console.log((ok ? "PASS " : "FAIL ") + name + (extra ? " - " + extra : "")); if (!ok) failed++; }
let pw = null;
for (const p of ["/home/USER/horizon/mcp/playwright/node_modules/playwright", "/home/USER/horizon/mcp/playwright/node_modules/playwright-core"]) {
  try { pw = require(p); break; } catch (e) {}
}
if (!pw) { console.log("SKIP browser test: playwright module not found"); process.exit(0); }
let browser;
try { browser = await pw.chromium.launch({ executablePath: process.env.HZ_CHROMIUM || "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] }); }
catch (e) { console.log("SKIP browser test: " + String(e).slice(0, 200)); process.exit(0); }

async function openWindow(ctx, seen) {
  const page = await ctx.newPage();
  await page.route("**/v1/chat/completions", async (route) => {
    seen.push(JSON.parse(route.request().postData() || "{}"));
    await route.fulfill({ status: 200, contentType: "application/json", headers: { "X-Horizon-Prompt": "horizon-system.txt", "X-Horizon-Workflow": "none" },
      body: JSON.stringify({ choices: [{ message: { role: "assistant", content: "ok" } }] }) });
  });
  await page.goto(BASE + "/admin/chat", { waitUntil: "domcontentloaded" });
  await page.waitForSelector('#hz-tools-panel [data-hz-pick="prompt"]', { state: "attached", timeout: 8000 });
  return page;
}
const send = (page, m) => page.evaluate(async (m) => (await fetch("/v1/chat/completions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model: m, messages: [{ role: "user", content: "x" }] }) })).status, m);
const clickPick = (page, kind) => page.evaluate((k) => document.querySelector('#hz-tools-panel [data-hz-pick="' + k + '"]').click(), kind);
const items = (page) => page.$$eval(".hz-prompt-menu .hz-pm-item", (els) => els.map((e) => ({ t: e.textContent.trim().replace(/^\u25B8\s*/, ""), v: e.getAttribute("data-value") })));
const pickValue = (page, v) => page.evaluate((v) => [...document.querySelectorAll(".hz-prompt-menu .hz-pm-item")].find((e) => e.getAttribute("data-value") === v).click(), v);

try {
  const ctx = await browser.newContext();
  const seenA = [], seenB = [];
  const A = await openWindow(ctx, seenA);
  const B = await openWindow(ctx, seenB);
  const rows = await A.$$eval("#hz-tools-panel .hz-tools-row", (els) => els.map((e) => e.textContent.replace(/\s+/g, " ").trim()));
  console.log("TOOLS STRIP ROWS: " + JSON.stringify(rows));
  rec("prompt + workflow rows sit inside the olive Tools strip (#hz-tools-panel)", rows.some((r) => r.includes("Prompt \u00B7 horizon-system.txt")) && rows.some((r) => r.includes("Archify workflow \u00B7 none")));
  const pickRows = await A.$$eval("#hz-tools-panel [data-hz-pick]", (els) => els.map((e) => e.textContent.replace(/\s+/g, " ").trim()));
  console.log("OLIVE STRIP ENTRIES (ours, in order): " + JSON.stringify(pickRows));
  const order = pickRows.map((r) => (r.match(/(Prompt|Archify workflow|\/new|\/help|\/diagram|\/image|\/video)/) || [""])[0]);
  rec("order: Prompt, Archify workflow, /new, /help, /diagram, /image (Grok), /video (Grok)", JSON.stringify(order.slice(0, 7)) === JSON.stringify(["Prompt", "Archify workflow", "/new", "/help", "/diagram", "/image", "/video"]) && /\(Grok\)/.test(pickRows[5]) && /\(Grok\)/.test(pickRows[6]), JSON.stringify(pickRows));
  rec("the strip's existing rows are still there", rows.some((r) => /Cage speech/.test(r)), rows.length + " rows");

  await clickPick(A, "prompt");
  await A.waitForSelector(".hz-prompt-menu", { timeout: 5000 });
  const pi = await items(A);
  rec("prompt dropdown lists prompts/", pi.some((x) => x.t.includes("horizon-system.txt")) && pi.some((x) => x.v === "horizon-system.v1-original.txt") && !pi.some((x) => x.t.includes(".bak")), pi.length + " items");
  const border = await A.$eval(".hz-prompt-menu", (e) => { const s = getComputedStyle(e); return s.borderTopWidth + " " + s.borderTopStyle + " " + s.borderRadius; });
  rec("Miasma dropdown (2px solid, square)", border === "2px solid 0px", border);
  await pickValue(A, "horizon-system.v1-original.txt");
  rec("prompt pick stored in window A only", (await A.evaluate(() => sessionStorage.getItem("hz.promptFile:local"))) === "horizon-system.v1-original.txt" && (await B.evaluate(() => sessionStorage.getItem("hz.promptFile:local"))) === null);
  await A.waitForTimeout(300);
  const rowA = await A.$eval('#hz-tools-panel [data-hz-pick="prompt"]', (e) => e.textContent.trim());
  console.log("RENDERED prompt row after pick: " + rowA);
  rec("prompt row shows the picked file", rowA.includes("horizon-system.v1-original.txt"));

  await clickPick(A, "workflow");
  await A.waitForSelector(".hz-prompt-menu", { timeout: 5000 });
  const wi = await items(A);
  console.log("WORKFLOW ITEMS: " + JSON.stringify(wi.slice(0, 4)));
  rec("workflow dropdown has 'none' plus saved diagrams", wi[0] && wi[0].t === "none" && wi.length >= 2, wi.length + " items");
  const wf = wi.find((x) => x.v);
  if (wf) await pickValue(A, wf.v);
  await A.waitForTimeout(300);
  const wrow = await A.$eval('#hz-tools-panel [data-hz-pick="workflow"]', (e) => e.textContent.trim());
  console.log("RENDERED workflow row after pick: " + wrow);

  await send(A, "Qwen4-35B-A3B-oQ4e-mtp");
  const a1 = seenA[seenA.length - 1];
  rec("next message in A carries both picks", JSON.stringify(a1.horizon_prompt) === '["horizon-system.v1-original.txt"]' && wf && JSON.stringify(a1.horizon_workflow) === JSON.stringify([wf.v]), JSON.stringify([a1.horizon_prompt, a1.horizon_workflow]));
  await send(A, "xai/grok-4.7");
  const a2 = seenA[seenA.length - 1];
  rec("Grok request in A does not get the local picks", a2.horizon_prompt === undefined && a2.horizon_workflow === undefined);
  await send(B, "Qwen4-35B-A3B-oQ4e-mtp");
  const b1 = seenB[seenB.length - 1];
  rec("window B is unaffected", b1.horizon_prompt === undefined && b1.horizon_workflow === undefined);
  await clickPick(A, "workflow");
  await A.waitForSelector(".hz-prompt-menu", { timeout: 5000 });
  await pickValue(A, "");
  await send(A, "Qwen4-35B-A3B-oQ4e-mtp");
  rec("picking 'none' stops sending a workflow", seenA[seenA.length - 1].horizon_workflow === undefined);
  // slash entries: click-to-run through the normal send path
  const lastUser = (seen) => { const b = seen[seen.length - 1] || {}; const u = (b.messages || []).filter((x) => x.role === "user").pop(); return u ? (typeof u.content === "string" ? u.content : JSON.stringify(u.content)) : ""; };
  const ready = await A.evaluate(() => { const d = window.Alpine && window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]')); return !!(d && d.currentModel && d.apiKeySet); });
  if (!ready) console.log("WARN composer has no model/API key in the headless page; slash click checks may not send");
  const clickCmd = (cmd) => A.evaluate((c) => [...document.querySelectorAll('#hz-tools-panel [data-hz-pick^="cmd:"]')].find((e) => e.textContent.includes(c)).click(), cmd);
  const setInput = (v) => A.evaluate((v) => { window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]')).inputMessage = v; }, v);
  const getInput = () => A.evaluate(() => window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]')).inputMessage);
  let n0 = seenA.length;
  await clickCmd("/help"); await A.waitForTimeout(1500);
  rec("/help click sends '/help' at once", seenA.length > n0 && lastUser(seenA) === "/help", lastUser(seenA));
  n0 = seenA.length;
  await clickCmd("/diagram"); await A.waitForTimeout(800);
  rec("bare /diagram sends nothing and asks for a subject", seenA.length === n0 && (await getInput()) === "/diagram ", JSON.stringify(await getInput()));
  await setInput("browser to Horizon to Qwen");
  await clickCmd("/diagram"); await A.waitForTimeout(1500);
  rec("/diagram with composer text sends '/diagram <text>' and clears the composer", lastUser(seenA) === "/diagram browser to Horizon to Qwen" && !(await getInput()), lastUser(seenA));
  n0 = seenA.length;
  await clickCmd("/image"); await A.waitForTimeout(500);
  rec("/image greyed for a non-Grok model and does nothing", seenA.length === n0);
  await setInput("");
  n0 = seenA.length;
  await clickCmd("/new"); await A.waitForTimeout(1500);
  const newSent = seenA.length > n0 ? lastUser(seenA) : "(no chat request: handled in the page)";
  console.log("RESULT /new click: " + newSent + "; composer now " + JSON.stringify(await getInput()) + "; dividers " + (await A.$$eval(".hz-new-divider", (e) => e.length)));
} catch (e) { rec("browser test ran", false, String(e).slice(0, 300)); }
await browser.close();
console.log(failed ? "BROWSER RESULT: " + failed + " FAILED" : "BROWSER RESULT: ALL PASS");
process.exit(failed ? 1 : 0);
'''

JS_BEGIN, JS_END = "<!-- HZ-PROMPT-LABEL BEGIN -->", "<!-- HZ-PROMPT-LABEL END -->"
CSS_BEGIN, CSS_END = "/* HZ-PROMPT-LABEL BEGIN */", "/* HZ-PROMPT-LABEL END */"


def say(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    if OUT:
        OUT.write(s + "\n")
        OUT.flush()


def now():
    return time.strftime("%I:%M:%S %p %Z")


def sh(cmd, cwd=None, timeout=900):
    p = subprocess.run(cmd, cwd=cwd or H, shell=True, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)


def rd(rel):
    return open(H + rel, encoding="utf-8", errors="replace").read()


def wr(rel, text):
    if rel.startswith("media/"):
        raise SystemExit("refusing to write under media/: " + rel)
    open(H + rel, "w", encoding="utf-8").write(text)


def once(text, old, new, what):
    n = text.count(old)
    if n != 1:
        raise SystemExit(f"ABORT {what}: anchor found {n} times")
    return text.replace(old, new)


# ---------------------------------------------------------------- slash commands from the live code
BASE_CMDS = [
    {"cmd": "/new", "desc": "Fresh model context in this chat (the page's own /new handler).", "subject": False, "grok": False, "ask": ""},
    {"cmd": "/help", "desc": "Answer from the Horizon help wiki (/horizon/help).", "subject": False, "grok": False, "ask": ""},
    {"cmd": "/diagram", "desc": "Draw an Archify diagram of what you type.", "subject": True, "grok": False, "ask": "say what to draw."},
    {"cmd": "/image", "desc": "Grok image generation from what you type.", "subject": True, "grok": True, "ask": "describe the image."},
    {"cmd": "/video", "desc": "Grok video generation from what you type.", "subject": True, "grok": True, "ask": "describe the video."},
]
HTTPISH = {"admin", "health", "horizon", "v1", "api", "static", "media", "chat", "models", "tools", "execute", "help-arch"}


def discover_cmds():
    say("== SLASH COMMANDS: grep of the live sources")
    rc, o = sh("grep -rn -- '/new' server/src/*.rs rendered/chat.html static/horizon/*.js 2>/dev/null | grep -v '\\.bak' | cut -c1-220 | head -20")
    say("grep '/new':\n" + (o.strip() or "(no matches)"))
    rc, o = sh("grep -rn -E 'parse_command|for \\(cmd|\\(\"/(image|video)\"' server/src/*.rs | cut -c1-200 | head -30")
    say("grep parse_command / cmd list:\n" + (o.strip() or "(no matches)"))
    server, client = {}, {}
    strong = re.compile(r'parse_command|for \(cmd|starts_with\("/|strip_prefix\("/|^\s*//[/!].*"/[a-z]+|\("/[a-z]+", "')
    for f in sorted(glob.glob(H + "server/src/*.rs")):
        for ln in open(f, errors="replace"):
            if "pointer(" in ln or '("GET"' in ln or '("POST"' in ln:
                continue
            if not strong.search(ln):
                continue
            for m in re.finditer(r'"/\s*([a-z]{2,12})\b', ln):
                w = m.group(1)
                if w in HTTPISH or "assert" in ln or "is_none" in ln or "lookalike" in ln.lower():
                    continue
                if any(w != b["cmd"][1:] and w.startswith(b["cmd"][1:]) for b in BASE_CMDS):
                    continue
                server.setdefault("/" + w, os.path.basename(f))
    js = [H + "rendered/chat.html"] + sorted(glob.glob(H + "static/horizon/*.js"))
    for f in js:
        try:
            t = open(f, errors="replace").read()
        except OSError:
            continue
        t = t.replace(JS_BEGIN, "\0").split("\0")[0] if f.endswith("chat.html") else t
        for m in re.finditer(r'\^\\/([a-z]{2,12})\$', t):
            client.setdefault("/" + m.group(1), os.path.basename(f))
    for c in BASE_CMDS:
        w = c["cmd"][1:]
        if c["cmd"] in server or c["cmd"] == "/new":
            continue
        best = None
        for f in sorted(glob.glob(H + "server/src/*.rs")):
            txt = open(f, errors="replace").read()
            if re.search(r'(?<![\w/])/\s*' + w + r'\b(?![-\w])', txt) and ("parse_command" in txt or "fn route" in txt):
                if best is None or os.path.basename(f).startswith(w):
                    best = os.path.basename(f) + " (loose match)"
        if best:
            server[c["cmd"]] = best
    say("server-side commands found:", server or "none")
    say("page-side commands found:", client or "none")
    found = dict(server)
    found.update(client)
    cmds, diff = [], []
    for c in BASE_CMDS:
        if c["cmd"] in found:
            cmds.append(dict(c, where=found[c["cmd"]]))
        elif c["cmd"] == "/new":
            cmds.append(dict(c, where="NOT FOUND (sent through the normal path anyway)"))
            diff.append("/new: no handler found in server/src or page JS; the entry still sends '/new' through the normal send path")
        else:
            diff.append(c["cmd"] + ": expected but NOT found in the live code; left out of the strip")
    for k in sorted(found):
        if k not in [c["cmd"] for c in BASE_CMDS]:
            cmds.append({"cmd": k, "desc": "Horizon command " + k + " (found in " + found[k] + ").", "subject": False, "grok": False, "ask": "", "where": found[k]})
            diff.append(k + ": EXTRA command found in " + found[k] + "; added to the strip (sends at once)")
    say("STRIP COMMANDS:", [c["cmd"] + " <- " + c["where"] for c in cmds])
    say("COMMAND DIFFERENCES vs box copies:", diff or "none")
    PROVEN["cmds"] = cmds
    PROVEN["cmd_diff"] = diff
    return [{k: c[k] for k in ("cmd", "desc", "subject", "grok", "ask")} for c in cmds]


# ---------------------------------------------------------------- Rust patches (pure functions, dry-runnable)
NEW_FNS = r'''
/// First name of horizon_prompt that exactly matches a plain file in prompts/ (None = use the default).
fn chosen_name(ctx: &Ctx, hp: Option<&Value>) -> Option<String> {
    let (req, n) = promptpick::requested(hp);
    let req = req?;
    if n > 1 {
        log(&format!("PROMPT list of {n} names sent; only the first is used (grouping is not built)"));
    }
    match promptpick::resolve(&req, &promptpick::list(&ctx.home)) {
        Ok(name) => Some(name),
        Err(why) => {
            log(&format!("PROMPT refused: {why}; using the default prompt"));
            None
        }
    }
}

/// (prompt text, file name used) for the local model. Read fresh every request.
fn qwen_prompt_choice(ctx: &Ctx, hp: Option<&Value>) -> (String, String) {
    let default = "horizon-system.txt";
    if let Some(name) = chosen_name(ctx, hp) {
        if name != default {
            match fs::read_to_string(ctx.home.join("prompts").join(&name)) {
                Ok(t) if !t.trim().is_empty() => return (t, name),
                _ => log(&format!("PROMPT {name} is empty or unreadable; using the default prompt")),
            }
        }
    }
    (prompt(ctx), default.to_string())
}

/// (prompt text, log file label, file name used) for Grok. Read fresh every request.
fn xai_prompt_choice(ctx: &Ctx, cfg: &Value, hp: Option<&Value>) -> (String, String, String) {
    if let Some(name) = chosen_name(ctx, hp) {
        match fs::read_to_string(ctx.home.join("prompts").join(&name)) {
            Ok(t) if !t.trim().is_empty() => {
                let models = grok::xai_model_ids(cfg);
                let (caps, n) = mediactx::caps_block(cfg, &|k, d| grok::xai_str(cfg, k, d), &models);
                return (format!("{}{}", t.trim_end(), caps), format!("{name}+caps={n}"), name);
            }
            _ => log(&format!("PROMPT {name} is empty or unreadable; using the default prompt")),
        }
    }
    let (text, file) = xai_prompt(ctx, cfg);
    let used = if file.contains("(fallback)") {
        "horizon-system.txt".to_string()
    } else {
        let rel = grok::xai_str(cfg, "system_prompt_file", "prompts/grok-system.txt");
        let n = Path::new(&rel).file_name().and_then(|n| n.to_str()).unwrap_or("grok-system.txt").to_string();
        if promptpick::ok_name(&n) { n } else { "grok-system.txt".to_string() }
    };
    (text, file, used)
}

/// GET /horizon/prompts: the prompt files the picker may offer, and each backend's default.
fn prompts_list(ctx: &Ctx, s: &mut TcpStream) {
    let cfg = config(ctx);
    let rel = grok::xai_str(&cfg, "system_prompt_file", "prompts/grok-system.txt");
    let xai = Path::new(&rel).file_name().and_then(|n| n.to_str()).filter(|n| promptpick::ok_name(n)).unwrap_or("grok-system.txt").to_string();
    json_resp(s, 200, &json!({"files": promptpick::list(&ctx.home), "defaults": {"local": "horizon-system.txt", "xai": xai}}));
}

/// GET /horizon/workflows: saved Archify specs, newest first (missing markdown exports are generated here).
fn workflows_list(ctx: &Ctx, s: &mut TcpStream) {
    json_resp(s, 200, &json!({"workflows": workflow::list(&ctx.home)}));
}

/// Attach the requested Archify workflow (markdown) to the Qwen prompt. Falls back to none; reports what was used.
fn attach_workflow(ctx: &Ctx, pr: String, hw: Option<&Value>) -> (String, Option<String>) {
    let (req, n) = promptpick::requested(hw);
    let Some(req) = req.filter(|r| r != "none") else {
        promptpick::set_workflow("none");
        return (pr, None);
    };
    if n > 1 {
        log(&format!("WORKFLOW list of {n} names sent; only the first is used"));
    }
    let got = workflow::resolve(&ctx.home, &req)
        .and_then(|name| workflow::ensure_md(&ctx.home, &name).map(|md| (name, md)).ok_or_else(|| "markdown export failed".to_string()));
    match got {
        Ok((name, md)) => {
            log(&format!("WORKFLOW attached={name} md_bytes={}", md.len()));
            promptpick::set_workflow(&name);
            (workflow::attach(&pr, &name, &md), Some(name))
        }
        Err(why) => {
            log(&format!("WORKFLOW refused: {why}; no workflow attached"));
            promptpick::set_workflow("none");
            (pr, None)
        }
    }
}

'''

SSE_RE = re.compile(r'let head = "(HTTP/1\.1 200 OK\\r\\nContent-Type: text/event-stream\\r\\nCache-Control: no-store\\r\\nX-Accel-Buffering: no\\r\\nConnection: close\\r\\n)\\r\\n";')


def patch_main(t):
    if "promptpick" in t or "mod workflow" in t:
        raise SystemExit("ABORT main.rs already mentions promptpick/workflow (a finished earlier run?)")
    t = once(t, "mod lazytools;\n", "mod lazytools;\nmod promptpick;\nmod workflow;\n", "mod decl")
    t = once(t, '    let head = format!(\n        "HTTP/1.1 {code} {reason}',
             '    let extra = format!("{extra}{}", promptpick::header_line());\n    let head = format!(\n        "HTTP/1.1 {code} {reason}', "respond_h header")
    t, n = SSE_RE.subn(lambda m: 'let head = &format!("' + m.group(1) + '{}\\r\\n", promptpick::header_line());', t)
    if n != 4:
        raise SystemExit(f"ABORT sse heads: expected 4, found {n}")
    t = once(t, "    let Some(req) = read_req(&mut s) else { return };\n",
             "    let Some(req) = read_req(&mut s) else { return };\n    promptpick::clear();\n", "handle clear")
    t = once(t, "fn chat_completions(ctx: &Ctx, s: &mut TcpStream, req: &Req) {", NEW_FNS.lstrip("\n") + "fn chat_completions(ctx: &Ctx, s: &mut TcpStream, req: &Req) {", "new fns")
    t = once(t, "    if help::route(&body).is_some() {\n",
             '    let mut body = body;\n'
             '    let hp = body.as_object_mut().and_then(|o| o.remove("horizon_prompt"));\n'
             '    let hw = body.as_object_mut().and_then(|o| o.remove("horizon_workflow"));\n'
             '    if help::route(&body).is_some() {\n', "extract horizon_prompt/horizon_workflow")
    t = once(t, "        let (gpr, gfile) = xai_prompt(ctx, &cfg);\n",
             '        let (gpr, gfile, gname) = xai_prompt_choice(ctx, &cfg, hp.as_ref());\n'
             '        promptpick::set_used(&gname);\n'
             '        log(&format!("PROMPT used={gname} backend=xai requested={:?} workflow_ignored={}", promptpick::requested(hp.as_ref()).0, hw.is_some()));\n', "grok choice")
    t = once(t, "    let pr = prompt(ctx);\n    let (mut out, injected) = chat::prepare_request(body, &pr, &default_model(ctx));\n",
             '    let (pr, pname) = qwen_prompt_choice(ctx, hp.as_ref());\n'
             '    promptpick::set_used(&pname);\n'
             '    log(&format!("PROMPT used={pname} backend=local requested={:?}", promptpick::requested(hp.as_ref()).0));\n'
             '    let (pr, wname) = attach_workflow(ctx, pr, hw.as_ref());\n'
             '    let mut body = body;\n'
             '    strip_system(&mut body);\n'
             '    let (mut out, injected) = chat::prepare_request(body, &pr, &default_model(ctx));\n', "qwen choice")
    t = once(t, '            log(&format!("LEIA tools full_bytes={full} sent_bytes={sent} expanded={exp:?}"));\n        }\n    }\n',
             '            log(&format!("LEIA tools full_bytes={full} sent_bytes={sent} expanded={exp:?}"));\n        }\n    }\n'
             '    if let Some(w) = &wname {\n'
             '        workflow::leia_note(&mut out, lazytools::LEIA);\n'
             '        log(&format!("WORKFLOW routing note on Leia for {w}"));\n'
             '    }\n', "leia workflow note")
    t = once(t, '                Ok(o) => log(&format!("ARCHIFY tool ok ms={ms} file=media/{} err=none", o.file)),\n',
             '                Ok(o) => {\n'
             '                    log(&format!("ARCHIFY tool ok ms={ms} file=media/{} err=none", o.file));\n'
             '                    let spec = format!("{}.json", o.file.trim_end_matches(".html"));\n'
             '                    let md = workflow::ensure_md(&ctx.home, &spec).map(|m| m.len());\n'
             '                    log(&format!("ARCHIFY md for media/{spec}: bytes={md:?}"));\n'
             '                }\n', "archify md export")
    t = once(t, '        ("GET", "/horizon/system-prompt") =>',
             '        ("GET", "/horizon/prompts") => prompts_list(ctx, &mut s),\n'
             '        ("GET", "/horizon/workflows") => workflows_list(ctx, &mut s),\n'
             '        ("GET", "/horizon/system-prompt") =>', "routes")
    return t


def patch_chat(t, version, cmds):
    block = LABEL_JS.replace("@@CMDS@@", json.dumps(cmds, ensure_ascii=True))
    if JS_BEGIN in t:
        a = t.index(JS_BEGIN)
        b = t.index(JS_END, a) + len(JS_END)
        say("leftover chat.html block found: replacing it")
        t = t[:a] + block + t[b:]
    else:
        anchor = '<script src="/admin/static/horizon/hz-chat-ux.js?v=20261207-031200"></' + 'script>'
        t = once(t, anchor, anchor + "\n" + block, "chat.html hz-chat-ux.js tag")
    t, n = re.subn(r"horizon-theme\.css\?v=[0-9A-Za-z_-]+", "horizon-theme.css?v=" + version, t)
    if n != 1:
        raise SystemExit(f"ABORT chat.html css cache-bust: found {n}")
    if 'id="hz-tools-panel"' not in t:
        raise SystemExit("ABORT chat.html: #hz-tools-panel (the olive Tools strip) not found")
    return t


def patch_css(t):
    if CSS_BEGIN in t:
        a = t.index(CSS_BEGIN)
        b = t.index(CSS_END, a) + len(CSS_END)
        say("leftover css block found: replacing it")
        return t[:a] + LABEL_CSS + t[b:]
    return t.rstrip("\n") + "\n\n" + LABEL_CSS + "\n"


# ---------------------------------------------------------------- HTTP helpers
def call(path, body=None, method=None, timeout=300):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, method=method or ("POST" if data else "GET"), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            return f.status, dict(f.headers), f.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")


def hdr(h, name="X-Horizon-Prompt"):
    for k, v in h.items():
        if k.lower() == name.lower():
            return v
    return None


def content_of(text):
    try:
        return json.loads(text)["choices"][0]["message"].get("content") or ""
    except Exception:
        return ""


def chat(model, q, extra=None, max_tokens=700):
    b = {"model": model, "messages": [{"role": "user", "content": q}], "stream": False, "max_tokens": max_tokens}
    b.update(extra or {})
    return call("/v1/chat/completions", b)


def log_lines():
    try:
        return open(H + "horizon.log", errors="replace").read().splitlines()
    except OSError:
        return []


def restore(which):
    for f in which:
        sh(f"cp -a {f}.bak.{TS} {f}")
    say("RESTORED", which)


def verify(fails, warns, log_before):
    def check(name, ok, extra=""):
        say(("PASS " if ok else "FAIL ") + name + (" - " + str(extra) if extra else ""))
        if not ok:
            fails.append(name)
        return ok

    # A1 prompt list
    s, h, b = call("/horizon/prompts")
    d = json.loads(b) if s == 200 else {}
    files = d.get("files", [])
    check("GET /horizon/prompts lists .txt/.md only, no backups", s == 200 and "horizon-system.txt" in files and not any(".bak" in f for f in files), f"{len(files)} files {files[:10]}")
    check("prompt list reports defaults", d.get("defaults", {}).get("local") == "horizon-system.txt", d.get("defaults"))
    PROVEN["prompt_files"] = files
    # A2 default + choice
    s, h, b = chat(QWEN, "Reply with just the word ready.", None, 200)
    check("Qwen, no choice: X-Horizon-Prompt horizon-system.txt, X-Horizon-Workflow none", hdr(h) == "horizon-system.txt" and hdr(h, "X-Horizon-Workflow") == "none", f"status {s} prompt={hdr(h)} workflow={hdr(h, 'X-Horizon-Workflow')}")
    other = next((f for f in files if f not in ("horizon-system.txt", "grok-system.txt")), None)
    if other:
        s, h, b = chat(QWEN, "Reply with just the word ready.", {"horizon_prompt": [other]}, 200)
        check("Qwen, choice of another file: header names it", hdr(h) == other, f"asked {other} got {hdr(h)} status {s}")
        s, h, b = chat(QWEN, "Reply with just the word ready.", {"horizon_prompt": other}, 100)
        check("string form of horizon_prompt works too", hdr(h) == other, hdr(h))
    s, h, b = chat(QWEN, "Reply with just the word ready.", None, 100)
    check("next request without a choice is back to the default (no server-side stickiness)", hdr(h) == "horizon-system.txt", hdr(h))
    for bad in ["../horizon.json", "/etc/passwd", "nope.txt", "", ["../horizon.json", "grok-system.txt"], 7]:
        s, h, b = chat(QWEN, "Reply with just the word ready.", {"horizon_prompt": bad}, 60)
        check(f"bad prompt name {str(bad)[:40]!r} falls back to default", hdr(h) == "horizon-system.txt" and s == 200, f"status {s} header {hdr(h)}")
    sreq = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps({"model": QWEN, "messages": [{"role": "user", "content": "hi"}], "stream": True, "max_tokens": 8}).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(sreq, timeout=120) as f:
        f.read()
        check("streaming response also carries X-Horizon-Prompt", f.headers.get("X-Horizon-Prompt") == "horizon-system.txt", f.headers.get("X-Horizon-Prompt"))
    gm = "xai/grok-4.7"
    try:
        ids = [m.get("id", "") for m in json.loads(call("/v1/models")[2]).get("data", [])]
        gm = next((i for i in ids if i.startswith("xai/")), gm)
    except Exception:
        pass
    s, h, b = chat(gm, "Reply with just the word ready.", None, 300)
    check("Grok (" + gm + "): X-Horizon-Prompt grok-system.txt and a reply", hdr(h) == "grok-system.txt" and s == 200 and bool(content_of(b).strip()), f"status {s} header {hdr(h)}")
    PROVEN["grok_model"] = gm
    # B: Archify render (also creates the md export going forward)
    s, h, b = call("/v1/mcp/tools")
    tl = json.loads(b)["tools"]
    names = [t["name"] for t in tl]
    check("tool list still 13 tools incl. archify__render", len(tl) == 13 and "archify__render" in names, len(tl))
    spec = {"diagram_type": "architecture", "meta": {"title": "Chain1 workflow check"},
            "components": [{"id": "page", "type": "frontend", "label": "Page", "row": 0, "col": 0},
                           {"id": "srv", "type": "backend", "label": "Server", "row": 0, "col": 1},
                           {"id": "qwen", "type": "external", "label": "Qwen", "row": 0, "col": 2}],
            "connections": [{"id": "a", "from": "page", "to": "srv", "label": "HTTP"}, {"id": "b", "from": "srv", "to": "qwen", "label": "chat"}]}
    s, h, b = call("/v1/mcp/execute", {"tool_name": "archify__render", "arguments": {"spec": spec, "name": "chain1"}}, timeout=120)
    try:
        res = json.loads(b)["result"]
        rtext = res["content"][0]["text"]
        rerr = res.get("isError")
    except Exception:
        res, rtext, rerr = {}, b, True
    link = next((l[6:] for l in rtext.splitlines() if l.startswith("Link: ")), None)
    if not link:
        say("ARCHIFY RENDER RESPONSE (no link): HTTP", s, "isError", rerr, "\n" + rtext[:3000])
    ls = call(link)[0] if link else 0
    rendered_ok = check("archify__render executes and its link serves 200", not rerr and ls == 200, link)
    if link:
        new_name = link.rsplit("/", 1)[-1].replace(".html", ".json")
    else:
        saved = sorted(glob.glob(H + "media/archify-*.json"), key=os.path.getmtime, reverse=True)
        new_name = os.path.basename(saved[0]) if saved else "archify-none.json"
        say("FALLBACK: using the newest saved diagram for the attach, markdown and list checks:", new_name)
    md_path = H + "media/" + new_name.replace(".json", ".md")
    if rendered_ok:
        check("archify__render now writes the markdown export", os.path.isfile(md_path), md_path)
    else:
        call("/horizon/workflows")
    if os.path.isfile(md_path):
        md = open(md_path).read()
        say("MD EXPORT (" + new_name.replace(".json", ".md") + ", " + str(len(md)) + " bytes):\n" + md)
        if rendered_ok:
            check("md export has title, nodes, connections and no coordinates", all(x in md for x in ["# Chain1 workflow check", "## Nodes", "1. Page → Server: HTTP"]) and '"row"' not in md)
        else:
            check("md export of the newest saved diagram has a title and nodes", md.startswith("# ") and "## Nodes" in md)
    # B2 list endpoint (generates missing exports)
    before_md = len(glob.glob(H + "media/archify-*.md"))
    s, h, b = call("/horizon/workflows")
    wl = json.loads(b).get("workflows", []) if s == 200 else []
    after_md = len(glob.glob(H + "media/archify-*.md"))
    specs = len([p for p in glob.glob(H + "media/archify-*.json") if not os.path.islink(p)])
    check("GET /horizon/workflows lists saved diagrams newest first, with title and type", s == 200 and wl and (wl[0]["name"] == new_name or not rendered_ok) and all("title" in w and "type" in w for w in wl), f"{len(wl)} listed, newest {wl[0]['name'] if wl else None}")
    check("every listed spec has its markdown export", all(os.path.isfile(H + w["md"]) for w in wl), f"md files {before_md} -> {after_md}, specs {specs}")
    say("WORKFLOWS (first 5):", [(w["name"], w["title"], w["type"], w["md_bytes"]) for w in wl[:5]])
    PROVEN["workflows"] = len(wl)
    # B3 attach: reported and injected (system message length grows by about the md size)
    def sys_len_after(n0):
        for l in reversed(log_lines()[n0:]):
            m = re.search(r"\bsystem:(\d+)", l)
            if m:
                return int(m.group(1))
        return None
    n0 = len(log_lines())
    s, h, b = chat(QWEN, "Reply with just the word ready.", {"horizon_workflow": "none"}, 60)
    base_len = sys_len_after(n0)
    n0 = len(log_lines())
    s, h, b = chat(QWEN, "Reply with just the word ready.", {"horizon_workflow": [new_name]}, 60)
    wf_len = sys_len_after(n0)
    lines = log_lines()[n0:]
    check("attached workflow is reported back (X-Horizon-Workflow)", hdr(h, "X-Horizon-Workflow") == new_name, hdr(h, "X-Horizon-Workflow"))
    check("attached workflow is injected (log + longer system prompt)", any("WORKFLOW attached=" + new_name in l for l in lines) and (base_len is None or wf_len is None or wf_len > base_len + 100), f"system chars {base_len} -> {wf_len}")
    s, h, b = chat(QWEN, "Reply with just the word ready.", {"horizon_workflow": [new_name], "tools": [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""), "parameters": t.get("parameters")}} for t in tl]}, 8)
    check("Leia gets the workflow routing note when tools are sent", any("WORKFLOW routing note on Leia" in l for l in log_lines()[n0:]))
    for bad in ["../horizon.json", "archify-../../etc/passwd.json", "archify-0000-nope.json", "horizon-help.html", "archify-x/../y.json", 5]:
        s, h, b = chat(QWEN, "Reply with just the word ready.", {"horizon_workflow": bad}, 40)
        check(f"bad workflow {str(bad)[:40]!r} refused, none attached", s == 200 and hdr(h, "X-Horizon-Workflow") == "none", f"status {s} workflow={hdr(h, 'X-Horizon-Workflow')}")
    s, h, b = chat(gm, "Reply with just the word ready.", {"horizon_workflow": [new_name]}, 60)
    check("Grok request with a workflow still works (workflow is Qwen-only)", s == 200, f"status {s}")
    # page + css
    s, h, page = call("/admin/chat")
    check("served chat.html has the strip rows code", s == 200 and all(x in page for x in ["HZ-PROMPT-LABEL BEGIN", "hz-tools-panel", "data-hz-pick", "/horizon/prompts", "/horizon/workflows", "horizon_prompt", "horizon_workflow", "sessionStorage", "TOOL_TIMEOUT_MS: 60000"]))
    m = re.search(r"var HZ_CMDS = (\[.*?\]);", page)
    check("served chat.html carries the command list", bool(m), m.group(1)[:200] if m else "")
    s, h, css = call("/admin/static/css/horizon-theme.css")
    check("served CSS has the dropdown styles", s == 200 and ".hz-prompt-menu" in css and ".hz-pick-row" in css)
    # trim still fine
    s, h, b = call("/v1/mcp/execute", {"tool_name": "horizon__leia", "arguments": {"name": "hz__read"}})
    check("horizon__leia lookup still works", s == 200 and not json.loads(b)["result"]["isError"])
    lines = log_lines()[log_before:]
    check("Leia trim still active on the Qwen path", any("LEIA tools" in l and "sent_bytes" in l for l in lines))
    check("refused names were logged", any("PROMPT refused" in l for l in lines) and any("WORKFLOW refused" in l for l in lines))
    hits = [l for l in lines if re.search(r"\b403\b|BLOCKED|bad origin|bad host|panic|NON-2XX 5|ERROR", l)]
    say("LOG since restart:", len(lines), "lines;", len(hits), "403/BLOCKED/error lines")
    for l in hits[:8]:
        say("   HIT", l[:200])
    for l in [l for l in lines if "PROMPT" in l or "WORKFLOW" in l or "ARCHIFY md" in l][:20]:
        say("   ", l[:200])
    check("no 403s or server errors in the log", not hits)
    # browser (WARN only)
    rc, o = sh("node tools/hd-chain1-browser.mjs", timeout=300)
    say("BROWSER TEST", now(), "\n" + o.strip()[-4000:])
    if "FAIL " in o:
        warns.append("browser test had failures (see output above)")
    elif rc and "SKIP" not in o:
        warns.append("browser test could not run: " + o.strip()[-160:])
    PROVEN["browser"] = o


# ---------------------------------------------------------------- (C) read-only drift audit
def drift_audit():
    say("\n== DRIFT AUDIT (read-only; the wiki is NOT edited)", now())
    wiki = ""
    for p in ["media/horizon-help.html"] + sorted(x[len(H):] for x in glob.glob(H + "media/help-arch*") if ".bak" not in x):
        try:
            t = rd(p)
            wiki += "\n" + t
            say("read", p, len(t), "bytes, modified", time.strftime("%Y-%m-%d %I:%M %p %Z", time.localtime(os.path.getmtime(H + p))))
        except OSError:
            say("missing", p)
    low = wiki.lower()
    cfg = json.loads(rd("horizon.json"))
    allowed = cfg.get("mcp_allowed_tools") or []
    main = rd("server/src/main.rs")
    page = rd("rendered/chat.html")
    mism = []

    def need(topic, token, why):
        if token.lower() not in low:
            mism.append(f"[{topic}] wiki never mentions {token!r}: {why}")
    need("Leia", "horizon__leia", "the trim router is in mcp_allowed_tools")
    need("Leia", "catalog", "Qwen gets a one-line TOOLS catalog, not full schemas")
    if not re.search(r"localweb__search[^.]{0,200}(always|every request|first turn)", wiki, re.I):
        mism.append("[Leia] wiki does not say localweb__search is always attached with its full schema")
    if not re.search(r"grok[^.]{0,200}full schema", wiki, re.I):
        mism.append("[Leia] wiki does not say Grok still gets full schemas")
    need("Archify", "archify__render", "native tool in diagram.rs")
    need("Archify", "diagram.rs", "native tool source")
    need("Prompt switcher", "/horizon/prompts", "new GET endpoint")
    need("Prompt switcher", "horizon_prompt", "new request field")
    need("Prompt switcher", "X-Horizon-Prompt", "new response header")
    need("Archify tab", "/horizon/workflows", "new GET endpoint")
    need("Archify tab", "horizon_workflow", "new request field")
    need("Archify tab", "X-Horizon-Workflow", "new response header")
    if not re.search(r"archify-[^ ]*\.md|markdown export", wiki, re.I):
        mism.append("[Archify tab] wiki does not mention the media/archify-<id>.md exports")
    need("UI", "hz-tools-panel", "the olive Tools strip now holds Prompt, Archify workflow and the slash entries") if "tools strip" not in low and "tools panel" not in low else None
    for t in allowed:
        need("Allowlist", t, "in mcp_allowed_tools")
    for t in sorted(set(re.findall(r"\b[a-z]+__[a-z_]+\b", wiki))):
        if t not in allowed and not t.startswith("hz__x"):
            mism.append(f"[Allowlist] wiki mentions {t} but it is not in mcp_allowed_tools")
    m = re.search(r"TOOL_TIMEOUT_MS:\s*(\d+)", page)
    tt = int(m.group(1)) if m else None
    if tt and not re.search(r"\b(%d|%d ?s|%d seconds)\b" % (tt, tt // 1000, tt // 1000), wiki):
        mism.append(f"[Timeouts] page TOOL_TIMEOUT_MS is {tt} ms; wiki mentions of timeouts: " + "; ".join(sorted(set(re.findall(r"[^.<>]{0,40}timeout[^.<>]{0,40}", wiki, re.I)))[:4]))
    routes = sorted(set(re.findall(r'\("(?:GET|POST)", "(/[^"]+)"\)', main)))
    for r in routes:
        if r.lower() not in low:
            mism.append(f"[Endpoints] {r} is served but not in the wiki")
    for c in PROVEN.get("cmds", []):
        if c["cmd"] not in wiki:
            mism.append(f"[Slash commands] {c['cmd']} works but is not in the wiki")
    say("DRIFT MISMATCHES (%d):" % len(mism))
    for x in mism:
        say("  - " + x)
    PROVEN["drift"] = mism
    # Archify version
    say("\n== ARCHIFY VERSION")
    rc, o = sh("for p in $(find /home/USER/horizon /home/USER/.local /home/USER/archify /home/USER/src /home/USER/code -maxdepth 5 -name package.json -path '*rchify*' -not -path '*/node_modules/*/node_modules/*' 2>/dev/null | head -8); do printf '%s ' \"$p\"; python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get(\"name\"), d.get(\"version\"))' \"$p\"; done; command -v archify && (archify --version 2>&1 | head -2)")
    say(o.strip() or "no Archify package.json found in the searched folders")
    # timers / cron
    say("\n== TIMERS AND CRON touching ~/horizon")
    rc, o = sh("systemctl --user list-timers --all --no-pager 2>&1 | head -30; echo '-- user units mentioning horizon:'; grep -ls 'horizon' ~/.config/systemd/user/*.timer ~/.config/systemd/user/*.service 2>/dev/null; echo '-- crontab:'; (crontab -l 2>&1 | grep -i horizon || echo 'no horizon lines in the user crontab'); echo '-- /etc/cron*:'; (grep -rls horizon /etc/cron* 2>/dev/null || echo 'none')")
    say(o.strip())


# ---------------------------------------------------------------- (D) Qwen wiki-rewrite trial (read-only for the wiki)
OMLX = "http://<STUDIO_LAN_IP>:8000/v1/chat/completions"
WIKI_SYSTEM = (
    "You are updating a hand-edited HTML help wiki for Horizon, a local chat console. "
    "Return ONLY the updated HTML for the section or sections the change list actually affects. "
    "No markdown fences, no preamble, no explanation, no olive reply frame, no OPTIONS block, no thinking or reasoning.\n\n"
    "Rules:\n- Keep the existing markup and CSS classes exactly (<section id>, <h2>, <h3>, <p>, <ul>, <ol>, <li>, <table>, <code>, <pre>, the closing <p class=\"top\"> link).\n"
    "- Keep each section id and h2 text.\n- Change only what the change list affects; keep the rest word for word.\n"
    "- Plain factual tone, short sentences. Wrap tool names, paths, endpoints and config keys in <code>.\n"
    "- Do not invent facts beyond the change list and the original.\n- Do not mention these instructions.\n"
    "- Several sections: output each complete <section>...</section> in the same order, separated by a blank line; omit sections needing no change.")


def omlx_key():
    """A plain key value from horizon.json's non-xAI upstream config, if any (never printed, files never read)."""
    try:
        cfg = json.loads(rd("horizon.json"))
    except Exception:
        return None, "horizon.json unreadable"
    found = []

    def walk(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                p = path + "." + k if path else k
                if re.search(r"api[_-]?key|authorization|bearer|token", k, re.I) and isinstance(v, str) and v.strip() and not re.search(r"xai|grok", p, re.I) and not re.search(r"file|path", k, re.I):
                    found.append((p, v.strip()))
                walk(v, p)
    walk(cfg, "")
    return (found[0][1], "horizon.json " + found[0][0] + " (value not printed)") if found else (None, "none in horizon.json; no Authorization header sent")


def wiki_trial():
    say("\n== QWEN WIKI TRIAL (read-only; media/horizon-help.html is never written)", now())
    html = rd("media/horizon-help.html")
    secs = []
    for m in re.finditer(r"<section\b[^>]*>.*?</section>", html, re.I | re.S):
        blk = m.group(0)
        sid = (re.search(r'\bid="([^"]+)"', blk) or [None, ""])[1]
        h2 = re.sub(r"<[^>]+>|\s+", " ", (re.search(r"<h2\b[^>]*>(.*?)</h2>", blk, re.I | re.S) or [None, ""])[1]).strip()
        secs.append((sid, h2, blk))
    inc = re.compile(r"mcp|passthrough|hz__|tool|qwen|prompt|allowlist|schema|leia|archify|diagram|slash|command", re.I)
    exc = re.compile(r"picker row|message tools|playwright|cage\b", re.I)
    picked = [s for s in secs if inc.search(s[0] + " " + s[1]) and not (exc.search(s[0] + " " + s[1]) and not re.search(r"\bmcp\b|tool|prompt", s[0] + " " + s[1], re.I))][:4]
    say("sections picked:", [(s[0], s[1], len(s[2])) for s in picked])
    if not picked:
        return "no tool/MCP/Qwen sections found"
    original = "\n\n".join(s[2] for s in picked)
    cl = ["Leia tool trim (live since 11:14 AM PT today): Qwen gets a one-line TOOLS catalog in its prompt instead of all 13 full tool schemas. "
          "On the first turn only horizon__leia and localweb__search carry full schemas; localweb__search is always attached. "
          "horizon__leia loads one tool's full schema by name on demand; a tool loaded or used stays attached for the rest of the chat. "
          "First-turn tool context fell from about 1,645 tokens to about 186; the whole prompt from 6,152 to 4,997 tokens. "
          "Grok still gets full schemas. Execution is still gated by mcp_allowed_tools. Turn the trim off by removing horizon__leia from mcp_allowed_tools and restarting."]
    cmds = ", ".join(c["cmd"] for c in PROVEN.get("cmds", []))
    cl.append("Prompt switcher (proven in this run): the olive Tools strip has a 'Prompt' row showing the active prompt file (e.g. horizon-system.txt). "
              "Clicking it lists the .txt and .md files in prompts/ from GET /horizon/prompts. The pick is kept per window and sent as horizon_prompt; "
              "the server only accepts plain file names directly in prompts/, falls back to the default for that backend, and reports the file used in the X-Horizon-Prompt header.")
    cl.append("Archify workflow tab (proven in this run): an 'Archify workflow' row in the same strip lists saved diagrams (media/archify-*.json, newest first) from GET /horizon/workflows, with a 'none' option. "
              "Each diagram has a markdown export media/archify-<id>.md (written on every archify__render and generated for older ones). The pick is kept per window and sent as horizon_workflow; "
              "on the Qwen path the server attaches that markdown as a WORKFLOW section, tells Leia it is the routing map, and reports it in X-Horizon-Workflow. Bad names attach nothing.")
    if cmds:
        cl.append("Slash entries (proven in this run): the strip also has one row per slash command (" + cmds + "). Clicking a row sends the command at once through the normal send path; "
                  "text already in the composer becomes its subject. /image and /video need a Grok model. A bare /diagram, /image or /video asks for a subject instead of sending.")
    change = "\n".join("- " + c for c in cl)
    key, ksrc = omlx_key()
    say("auth:", ksrc)
    payload = {"model": QWEN, "temperature": 0.3, "max_tokens": 8192, "stream": False, "enable_thinking": False,
               "chat_template_kwargs": {"enable_thinking": False},
               "messages": [{"role": "system", "content": WIKI_SYSTEM}, {"role": "user", "content": "Change list (apply only these facts):\n" + change + "\n\nOriginal HTML section(s):\n" + original}]}
    hd = {"Content-Type": "application/json"}
    if key:
        hd["Authorization"] = "Bearer " + key
    t0 = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(OMLX, data=json.dumps(payload).encode(), headers=hd), timeout=480) as f:
            data = json.loads(f.read().decode("utf-8", "replace"))
    except Exception as e:
        return "oMLX call failed after %.1f s: %s" % (time.time() - t0, str(e)[:200])
    secs_used = time.time() - t0
    msg = (data.get("choices") or [{}])[0].get("message") or {}
    text = (msg.get("content") or "").strip()
    fence = chr(96) * 3
    fenced = text.startswith(fence)
    if fenced:
        text = re.sub(r"^" + fence + r"[a-zA-Z]*\n?|\n?" + fence + r"$", "", text).strip()
    wr("tools/hd-wiki-draft-leia.html", text + "\n")
    wr("tools/hd-wiki-draft-leia.original.html", original + "\n")
    tags = lambda h: set(re.findall(r"</?([a-z0-9]+)", h))
    cls = lambda h: set(c for g in re.findall(r'class="([^"]+)"', h) for c in g.split())
    say("time %.1f s; usage %s" % (secs_used, json.dumps(data.get("usage") or {})))
    say("CHECK starts with <section>:", bool(re.match(r"\s*<section\b", text)), "| fenced:", fenced,
        "| new tags:", sorted(tags(text) - tags(original)) or "none", "| missing tags:", sorted(tags(original) - tags(text)) or "none",
        "| new classes:", sorted(cls(text) - cls(original)) or "none",
        "| frame leak:", bool(re.search(r"STUDIO\s*//|XAI\s*//|OPTIONS</span>|EVENT HORIZON|hz-detail", text)),
        "| reasoning leak:", bool(re.search(r"<think|</think>|reasoning_content", text) or msg.get("reasoning_content")),
        "| preamble:", bool(re.match(r"\s*(here is|here's|sure|i have|i've)", text, re.I)))
    say("FACTS in draft:", {k: bool(re.search(v, text, re.I)) for k, v in {"horizon__leia": "horizon__leia", "186/4,997": r"186|4,?997", "Grok full schemas": r"grok[^.]{0,120}full schema", "/horizon/prompts": "/horizon/prompts", "/horizon/workflows": "/horizon/workflows", "X-Horizon-Prompt": "X-Horizon-Prompt", "slash rows": r"/new|/help"}.items()})
    say("saved: tools/hd-wiki-draft-leia.html and tools/hd-wiki-draft-leia.original.html")
    say("=== ORIGINAL SECTION(S) BEGIN ===\n" + original + "\n=== ORIGINAL SECTION(S) END ===")
    say("=== QWEN DRAFT BEGIN ===\n" + text + "\n=== QWEN DRAFT END ===")
    return None


def main():
    global OUT
    if os.path.exists(H + "tools/hd-chain1.out"):
        sh(f"cp -a tools/hd-chain1.out tools/hd-chain1.out.bak.{TS}")
    OUT = open(H + "tools/hd-chain1.out", "w", encoding="utf-8")
    say("START", now(), "suffix", TS)
    for f in FILES:
        rc, o = sh(f"cp -a {f} {f}.bak.{TS}")
        if rc:
            raise SystemExit(f"ABORT backup {f}: {o}")
    say("BACKUPS ok:", ", ".join(f + ".bak." + TS for f in FILES))
    for rel in NEW_FILES[:3]:
        if os.path.exists(H + rel):
            sh(f"cp -a {rel} {rel}.bak.{TS}")
            say("backed up existing", rel, "->", rel + ".bak." + TS)
    src = FILES[:3]
    try:
        cmds = discover_cmds()
        wr("server/src/promptpick.rs", PROMPTPICK_RS)
        wr("server/src/workflow.rs", WORKFLOW_RS)
        wr("tools/hd-chain1-browser.mjs", BROWSER_MJS)
        wr("server/src/main.rs", patch_main(rd("server/src/main.rs")))
        wr("rendered/chat.html", patch_chat(rd("rendered/chat.html"), time.strftime("%Y%m%d-%H%M%S"), cmds))
        wr("static/css/horizon-theme.css", patch_css(rd("static/css/horizon-theme.css")))
    except SystemExit as e:
        say(str(e)); restore(src); return
    say("PATCHED main.rs promptpick.rs workflow.rs chat.html horizon-theme.css", now())
    rc, o = sh("cargo test --offline 2>&1 | grep -E '^error|^warning: unused|test result|FAILED|panicked|-->'", cwd=H + "server")
    say("CARGO TEST", now(), "\n" + o.strip())
    if "FAILED" in o or re.search(r"^error", o, re.M) or "test result: ok" not in o:
        restore(src); say("STOP: tests/compile failed; sources restored"); return
    rc, o = sh("cargo build --release --offline 2>&1 | grep -E '^(error|warning)|Finished'", cwd=H + "server")
    say("CARGO BUILD", now(), o.strip())
    if "Finished" not in o:
        restore(src); say("STOP: build failed; sources restored"); return
    log_before = len(log_lines())
    sh("cp -f server/target/release/horizon-server bin/horizon-server && systemctl --user restart horizon.service && sleep 1.5")
    rc, act = sh("systemctl --user is-active horizon.service")
    st = call("/v1/models", timeout=10)[0]
    say("INSTALLED+RESTARTED", now(), act.strip(), "health", st)
    if act.strip() != "active" or st != 200:
        restore(FILES); sh("systemctl --user restart horizon.service"); say("ROLLED BACK: service unhealthy"); return
    fails, warns = [], []
    try:
        verify(fails, warns, log_before)
    except Exception as e:
        fails.append("verification crashed: " + repr(e)[:200])
        say("FAIL verification crashed:", repr(e)[:300])
    if fails:
        restore(FILES)
        sh("systemctl --user restart horizon.service")
        say("ROLLED BACK: failed checks:", fails, "- sources, page, css and binary restored; service restarted", now())
        return
    say("LIVE.", now(), "suffix", TS)
    try:
        drift_audit()
    except Exception as e:
        warns.append("drift audit crashed: " + repr(e)[:200])
    try:
        w = wiki_trial()
        if w:
            warns.append("Qwen wiki trial: " + w)
    except Exception as e:
        warns.append("Qwen wiki trial crashed: " + repr(e)[:200])
    for w in warns:
        say("WARN", w)
    say("DONE", now(), "warnings:", len(warns))


if __name__ == "__main__":
    main()
