//! Request/response shaping for /v1/chat/completions.
use crate::filter::{strip_all, ThinkFilter};
use serde_json::{json, Map, Value};
use std::collections::HashMap;

fn has_system(messages: &[Value]) -> bool {
    messages.iter().any(|m| {
        m.get("role").and_then(|r| r.as_str()) == Some("system")
            && match m.get("content") {
                Some(Value::String(s)) => !s.trim().is_empty(),
                Some(Value::Array(a)) => !a.is_empty(),
                _ => false,
            }
    })
}

/// Count image_url parts across message content arrays (vision passthrough audit).
pub fn count_image_parts(body: &Value) -> usize {
    body.get("messages")
        .and_then(|m| m.as_array())
        .map(|msgs| {
            msgs.iter()
                .filter_map(|m| m.get("content")?.as_array())
                .flatten()
                .filter(|p| p.get("type").and_then(|t| t.as_str()) == Some("image_url"))
                .count()
        })
        .unwrap_or(0)
}

/// Hard cap on tool result content (chars). Protects the context window from
/// oversized MCP tool outputs; matches the workflow.rs truncation spirit.
const TOOL_RESULT_CAP: usize = 8000;

/// Truncate oversized role:"tool" message content in place.
fn cap_tool_results(body: &mut Value) {
    if let Some(Value::Array(msgs)) = body.get_mut("messages") {
        for m in msgs.iter_mut() {
            if m.get("role").and_then(|r| r.as_str()) == Some("tool") {
                if let Some(Value::String(s)) = m.get_mut("content") {
                    if s.chars().count() > TOOL_RESULT_CAP {
                        let cut: String = s.chars().take(TOOL_RESULT_CAP).collect();
                        *s = format!("{cut}\n…(tool result truncated at {TOOL_RESULT_CAP} chars)");
                    }
                }
            }
        }
    }
}

/// Returns (new body, system_injected).
pub fn prepare_request(mut body: Value, prompt: &str, default_model: &str) -> (Value, bool) {
    let mut injected = false;
    cap_tool_results(&mut body);
    if let Some(obj) = body.as_object_mut() {
        if obj.get("model").and_then(|m| m.as_str()).map_or(true, |m| m.is_empty()) {
            obj.insert("model".into(), json!(default_model));
        }
        if !prompt.is_empty() {
            if let Some(Value::Array(msgs)) = obj.get_mut("messages") {
                if !has_system(msgs) {
                    msgs.retain(|m| m.get("role").and_then(|r| r.as_str()) != Some("system"));
                    msgs.insert(0, json!({"role": "system", "content": prompt}));
                    injected = true;
                }
            }
        }
        // Thinking is on by default unless explicitly disabled.
        let explicit = obj.contains_key("enable_thinking")
            || obj.get("chat_template_kwargs").and_then(|c| c.get("enable_thinking")).is_some();
        if !explicit {
            let ctk = obj.entry("chat_template_kwargs").or_insert_with(|| Value::Object(Map::new()));
            if let Some(c) = ctk.as_object_mut() {
                c.insert("enable_thinking".into(), json!(true));
            }
        }
    }
    (body, injected)
}

/// Non-streaming response: drop reasoning fields and think spans.
pub fn filter_response(mut v: Value, frame_only: bool) -> Value {
    if let Some(choices) = v.get_mut("choices").and_then(|c| c.as_array_mut()) {
        for ch in choices {
            if let Some(m) = ch.get_mut("message").and_then(|m| m.as_object_mut()) {
                m.remove("reasoning_content");
                m.remove("reasoning");
                let has_tools = m.contains_key("tool_calls");
                if let Some(Value::String(s)) = m.get_mut("content") {
                    *s = strip_all(s);
                    if frame_only {
                        if let Some(i) = s.find("<div") {
                            *s = s[i..].to_string();
                        } else if has_tools {
                            s.clear();
                        }
                    }
                }
            }
        }
    }
    v
}

/// Non-streaming: (visible text, was a tool round) from an already filtered response.
pub fn response_speech(v: &Value) -> (String, bool) {
    let mut text = String::new();
    let mut tool = false;
    if let Some(chs) = v.get("choices").and_then(|c| c.as_array()) {
        for ch in chs {
            if ch.get("finish_reason").and_then(|f| f.as_str()) == Some("tool_calls") {
                tool = true;
            }
            if let Some(m) = ch.get("message") {
                if m.get("tool_calls").map_or(false, |t| !t.is_null()) {
                    tool = true;
                }
                if let Some(Value::String(s)) = m.get("content") {
                    text.push_str(s);
                }
            }
        }
    }
    (text, tool)
}

fn strip_links(l: &str) -> String {
    let cs: Vec<char> = l.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    while i < cs.len() {
        let c = cs[i];
        if c == '!' && cs.get(i + 1) == Some(&'[') {
            i += 1;
            continue;
        }
        if c == '[' {
            if let Some(close) = cs[i + 1..].iter().position(|&x| x == ']') {
                let j = i + 1 + close;
                if cs.get(j + 1) == Some(&'(') {
                    if let Some(pc) = cs[j + 2..].iter().position(|&x| x == ')') {
                        out.extend(&cs[i + 1..j]);
                        i = j + 2 + pc + 1;
                        continue;
                    }
                }
            }
        }
        out.push(c);
        i += 1;
    }
    out
}

/// Plain spoken-text version of a finished reply: no code fences, HTML, markdown marks or bare URLs.
pub fn plain_for_speech(s: &str) -> String {
    let mut kept = String::new();
    let mut fenced = false;
    for line in s.lines() {
        if line.trim_start().starts_with("```") {
            fenced = !fenced;
            continue;
        }
        if !fenced {
            kept.push_str(line);
            kept.push('\n');
        }
    }
    let mut t = kept;
    for tag in ["style", "script"] {
        loop {
            let low = t.to_ascii_lowercase();
            let Some(a) = low.find(&format!("<{tag}")) else { break };
            let end = match low[a..].find(&format!("</{tag}>")) {
                Some(b) => a + b + tag.len() + 3,
                None => t.len(),
            };
            t.replace_range(a..end, " ");
        }
    }
    let cs: Vec<char> = t.chars().collect();
    let mut notag = String::new();
    let mut in_tag = false;
    let mut block = false;
    let mut i = 0;
    while i < cs.len() {
        let c = cs[i];
        if in_tag {
            if c == '>' {
                in_tag = false;
                notag.push(if block { '\n' } else { ' ' });
            }
        } else if c == '<' && cs.get(i + 1).map_or(false, |n| n.is_ascii_alphabetic() || *n == '/' || *n == '!') {
            in_tag = true;
            let name: String = cs[i + 1..]
                .iter()
                .skip_while(|x| **x == '/')
                .take_while(|x| x.is_ascii_alphanumeric())
                .collect::<String>()
                .to_ascii_lowercase();
            block = matches!(
                name.as_str(),
                "div" | "p" | "li" | "br" | "h1" | "h2" | "h3" | "h4" | "h5" | "h6" | "tr" | "ul" | "ol" | "table" | "section" | "pre" | "blockquote"
            );
        } else {
            notag.push(c);
        }
        i += 1;
    }
    let mut lines: Vec<String> = Vec::new();
    for raw in notag.lines() {
        let mut l = raw.trim().to_string();
        if l.is_empty() || l.chars().all(|c| matches!(c, '-' | '|' | ':' | ' ' | '=' | '*' | '_')) {
            continue;
        }
        l = l.trim_start_matches('#').trim_start().to_string();
        l = l.trim_start_matches('>').trim_start().to_string();
        for p in ["- ", "* ", "+ "] {
            if let Some(r) = l.strip_prefix(p) {
                l = r.trim_start().to_string();
                break;
            }
        }
        l = strip_links(&l.replace('|', " "));
        for mk in ["**", "__", "~~", "`", "*"] {
            l = l.replace(mk, "");
        }
        l = l
            .replace("&nbsp;", " ")
            .replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&quot;", "\"")
            .replace("&#39;", "'")
            .replace("&amp;", "&");
        let l = l
            .split_whitespace()
            .filter(|w| !(w.starts_with("http://") || w.starts_with("https://")))
            .collect::<Vec<_>>()
            .join(" ");
        if !l.is_empty() {
            lines.push(l);
        }
    }
    lines.join("\n")
}

/// Per-choice streaming state: think-span filter plus the "only the FRAME is shown" gate.
#[derive(Default)]
struct ChoiceState {
    think: ThinkFilter,
    pre: String,
    framed: bool,
    tool: bool,
}

impl ChoiceState {
    fn gate(&mut self, c: String, frame_only: bool) -> String {
        if !frame_only || self.framed {
            return c;
        }
        self.pre.push_str(&c);
        if let Some(i) = self.pre.find("<div") {
            self.framed = true;
            let out = self.pre[i..].to_string();
            self.pre.clear();
            out
        } else {
            String::new()
        }
    }
    fn push(&mut self, text: &str, frame_only: bool) -> String {
        let c = self.think.push(text);
        self.gate(c, frame_only)
    }
    fn finish(&mut self, frame_only: bool) -> String {
        let rest = self.think.finish();
        let mut out = self.gate(rest, frame_only);
        if frame_only && !self.framed {
            // tool-call rounds: interstitial text is dropped. A reply with no frame at all is released
            // as-is so the user never gets an empty answer.
            if !self.tool {
                out.push_str(&self.pre);
            }
            self.pre.clear();
        }
        out
    }
}

#[derive(Default)]
pub struct SseFilter {
    filters: HashMap<u64, ChoiceState>,
    pending: String,
    frame_only: bool,
    /// Visible (already filtered) assistant text, kept for the Cage second path.
    spoken: String,
}

fn content_event(idx: u64, text: &str) -> String {
    let ev = json!({"choices":[{"index": idx, "delta": {"content": text}, "finish_reason": null}]});
    format!("data: {}\n\n", ev)
}

impl SseFilter {
    pub fn new(frame_only: bool) -> Self {
        Self { frame_only, ..Self::default() }
    }

    /// Feed text; returns complete SSE lines (each ending "\n") to forward.
    pub fn push(&mut self, chunk: &str) -> String {
        self.pending.push_str(chunk);
        let mut out = String::new();
        while let Some(i) = self.pending.find('\n') {
            let line: String = self.pending.drain(..=i).collect();
            out.push_str(&self.line(line.trim_end_matches(['\r', '\n'])));
        }
        out
    }

    pub fn finish(&mut self) -> String {
        let rest = std::mem::take(&mut self.pending);
        let mut out = String::new();
        if !rest.is_empty() {
            out.push_str(&self.line(rest.trim_end_matches(['\r', '\n'])));
        }
        out.push_str(&self.flush_held());
        out
    }

    /// Visible assistant text seen so far (no reasoning, no tool-call deltas).
    pub fn spoken_text(&self) -> &str {
        &self.spoken
    }

    /// True when any choice ended as (or contained) a tool-call round.
    pub fn is_tool_round(&self) -> bool {
        self.filters.values().any(|f| f.tool)
    }

    fn flush_held(&mut self) -> String {
        let mut out = String::new();
        let mut idxs: Vec<u64> = self.filters.keys().copied().collect();
        idxs.sort();
        for i in idxs {
            let fo = self.frame_only;
            let rest = self.filters.get_mut(&i).map(|f| f.finish(fo)).unwrap_or_default();
            if !rest.is_empty() {
                self.spoken.push_str(&rest);
                out.push_str(&content_event(i, &rest));
            }
        }
        out
    }

    fn line(&mut self, line: &str) -> String {
        let Some(data) = line.strip_prefix("data:") else {
            return format!("{}\n", line);
        };
        let data = data.trim_start();
        if data == "[DONE]" {
            let mut o = self.flush_held();
            o.push_str("data: [DONE]\n");
            return o;
        }
        let Ok(mut v) = serde_json::from_str::<Value>(data) else {
            // never forward unparsable payloads that could carry scratch text
            return String::new();
        };
        let mut prefix = String::new();
        if let Some(choices) = v.get_mut("choices").and_then(|c| c.as_array_mut()) {
            for ch in choices {
                let idx = ch.get("index").and_then(|i| i.as_u64()).unwrap_or(0);
                let finishing = ch.get("finish_reason").map_or(false, |f| !f.is_null());
                let fo = self.frame_only;
                if ch.get("finish_reason").and_then(|f| f.as_str()) == Some("tool_calls") {
                    self.filters.entry(idx).or_default().tool = true;
                }
                let mut held = String::new();
                for key in ["delta", "message"] {
                    let Some(d) = ch.get_mut(key).and_then(|d| d.as_object_mut()) else { continue };
                    d.remove("reasoning_content");
                    d.remove("reasoning");
                    if d.contains_key("tool_calls") {
                        self.filters.entry(idx).or_default().tool = true;
                    }
                    if let Some(Value::String(s)) = d.get_mut("content") {
                        let f = self.filters.entry(idx).or_default();
                        let mut cleaned = f.push(s, fo);
                        if finishing {
                            cleaned.push_str(&f.finish(fo));
                        }
                        self.spoken.push_str(&cleaned);
                        *s = cleaned;
                    } else if finishing {
                        if let Some(f) = self.filters.get_mut(&idx) {
                            held = f.finish(fo);
                        }
                    }
                }
                if !held.is_empty() {
                    self.spoken.push_str(&held);
                    prefix.push_str(&content_event(idx, &held));
                }
            }
        }
        format!("{}data: {}\n", prefix, v)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const P: &str = "SYS PROMPT";

    #[test]
    fn injects_when_missing_and_defaults() {
        let (b, inj) = prepare_request(json!({"messages":[{"role":"user","content":"hi"}]}), P, "M");
        assert!(inj);
        assert_eq!(b["messages"][0]["role"], "system");
        assert_eq!(b["messages"][0]["content"], P);
        assert_eq!(b["messages"].as_array().unwrap().len(), 2);
        assert_eq!(b["model"], "M");
        assert_eq!(b["chat_template_kwargs"]["enable_thinking"], false);
    }
    #[test]
    fn no_double_insert_and_keeps_explicit_thinking() {
        let (b, inj) = prepare_request(
            json!({"model":"X","messages":[{"role":"system","content":"mine"},{"role":"user","content":"hi"}],
                   "chat_template_kwargs":{"enable_thinking":true}}),
            P,
            "M",
        );
        assert!(!inj);
        assert_eq!(b["messages"].as_array().unwrap().len(), 2);
        assert_eq!(b["messages"][0]["content"], "mine");
        assert_eq!(b["model"], "X");
        assert_eq!(b["chat_template_kwargs"]["enable_thinking"], true);
    }
    #[test]
    fn empty_system_replaced() {
        let (b, inj) = prepare_request(json!({"messages":[{"role":"system","content":""},{"role":"user","content":"hi"}]}), P, "M");
        assert!(inj);
        assert_eq!(b["messages"].as_array().unwrap().len(), 2);
        assert_eq!(b["messages"][0]["content"], P);
    }
    #[test]
    fn nonstream_filtered() {
        let v = filter_response_t(json!({"choices":[{"message":{"content":"a<think>x</think>b","reasoning_content":"zzz","reasoning":"y"}}]}));
        assert_eq!(v["choices"][0]["message"]["content"], "ab");
        assert!(v["choices"][0]["message"].get("reasoning_content").is_none());
        assert!(v["choices"][0]["message"].get("reasoning").is_none());
    }
    fn filter_response_t(v: Value) -> Value {
        filter_response(v, false)
    }
    fn ev(content: &str) -> String {
        format!("data: {}\n\n", json!({"choices":[{"index":0,"delta":{"content":content}}]}))
    }
    fn collect(out: &str) -> String {
        out.lines()
            .filter_map(|l| l.strip_prefix("data: "))
            .filter(|d| *d != "[DONE]")
            .filter_map(|d| serde_json::from_str::<Value>(d).ok())
            .filter_map(|v| v["choices"][0]["delta"]["content"].as_str().map(|s| s.to_string()))
            .collect()
    }
    #[test]
    fn sse_split_markers_across_events() {
        let mut f = SseFilter::new(false);
        let mut out = String::new();
        for c in ["Hel", "lo <thi", "nk>secre", "t</thi", "nk> wor", "ld"] {
            out.push_str(&f.push(&ev(c)));
        }
        out.push_str(&f.push("data: [DONE]\n\n"));
        out.push_str(&f.finish());
        assert_eq!(collect(&out), "Hello  world");
        assert!(!out.contains("secre"));
        assert!(out.contains("[DONE]"));
    }
    #[test]
    fn sse_reasoning_fields_dropped() {
        let mut f = SseFilter::new(false);
        let line = format!("data: {}\n\n", json!({"choices":[{"index":0,"delta":{"reasoning_content":"SECRET","reasoning":"S2","content":"ok"}}]}));
        let out = f.push(&line);
        assert!(!out.contains("SECRET") && !out.contains("S2"));
        assert_eq!(collect(&out), "ok");
    }
    #[test]
    fn sse_event_split_mid_line_and_held_text_flushed() {
        let mut f = SseFilter::new(false);
        let full = ev("a <");
        let (x, y) = full.split_at(10);
        let mut out = f.push(x);
        out.push_str(&f.push(y));
        out.push_str(&f.push("data: [DONE]\n\n"));
        assert_eq!(collect(&out), "a <");
    }
    #[test]
    fn sse_content_thinking_marker_split() {
        let mut f = SseFilter::new(false);
        let mut out = String::new();
        for c in ["x<|content_", "thinking|>hid", "den<|content_thinking|>y"] {
            out.push_str(&f.push(&ev(c)));
        }
        out.push_str(&f.finish());
        assert_eq!(collect(&out), "xy");
    }
    #[test]
    fn frame_only_drops_preamble() {
        let mut f = SseFilter::new(true);
        let mut out = String::new();
        for c in ["The user wants AI news. Let me try", " again. <di", "v style=\"x\">Headlines</div>"] {
            out.push_str(&f.push(&ev(c)));
        }
        out.push_str(&f.push("data: [DONE]\n\n"));
        out.push_str(&f.finish());
        assert_eq!(collect(&out), "<div style=\"x\">Headlines</div>");
        assert!(!out.contains("Let me try"));
    }
    #[test]
    fn frame_only_drops_text_in_tool_rounds() {
        let mut f = SseFilter::new(true);
        let mut out = f.push(&ev("Let me search for that."));
        let fin = format!("data: {}\n\n", json!({"choices":[{"index":0,"delta":{"tool_calls":[{"index":0}]},"finish_reason":"tool_calls"}]}));
        out.push_str(&f.push(&fin));
        out.push_str(&f.push("data: [DONE]\n\n"));
        assert_eq!(collect(&out), "");
        assert!(out.contains("tool_calls"));
    }
    #[test]
    fn frame_only_unframed_reply_still_released() {
        let mut f = SseFilter::new(true);
        let mut out = f.push(&ev("plain error text"));
        out.push_str(&f.push("data: [DONE]\n\n"));
        assert_eq!(collect(&out), "plain error text");
    }
    #[test]
    fn frame_only_nonstream() {
        let v = filter_response(json!({"choices":[{"message":{"content":"thinking out loud <div>A</div>"}}]}), true);
        assert_eq!(v["choices"][0]["message"]["content"], "<div>A</div>");
    }
    #[test]
    fn spoken_text_and_tool_round() {
        let mut f = SseFilter::new(false);
        for ch in ["Hel", "lo <thi", "nk>x</thi", "nk> there"] {
            f.push(&ev(ch));
        }
        f.push("data: [DONE]\n\n");
        assert_eq!(f.spoken_text(), "Hello  there");
        assert!(!f.is_tool_round());
        let mut g = SseFilter::new(true);
        g.push(&ev("Let me search."));
        let fin = format!("data: {}\n\n", json!({"choices":[{"index":0,"delta":{"tool_calls":[{"index":0}]},"finish_reason":"tool_calls"}]}));
        g.push(&fin);
        g.push("data: [DONE]\n\n");
        assert!(g.is_tool_round());
        assert_eq!(g.spoken_text(), "");
    }
    #[test]
    fn plain_for_speech_strips_markup() {
        let s = "# Title\n- **bold** and [link](https://x.y/z)\n```rust\nlet a = 1;\n```\n<div style=\"a:b\"><p>Hi &amp; bye</p><style>.x{}</style></div>\nsee https://example.com now";
        assert_eq!(plain_for_speech(s), "Title\nbold and link\nHi & bye\nsee now");
    }
    #[test]
    fn response_speech_nonstream() {
        let (t, tool) = response_speech(&json!({"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]}));
        assert_eq!((t.as_str(), tool), ("ok", false));
        let (_, tool) = response_speech(&json!({"choices":[{"message":{"content":"","tool_calls":[{}]}}]}));
        assert!(tool);
    }
    #[test]
    fn image_parts_survive_prepare_request() {
        let body = json!({"messages":[{"role":"user","content":[
            {"type":"text","text":"read this"},
            {"type":"image_url","image_url":{"url":"data:image/png;base64,AAAA"}}
        ]}]});
        assert_eq!(count_image_parts(&body), 1);
        let (out, _inj) = prepare_request(body, "", "m");
        let parts = out["messages"][0]["content"].as_array().unwrap();
        assert_eq!(parts.len(), 2);
        assert_eq!(parts[1]["type"], "image_url");
        assert_eq!(parts[1]["image_url"]["url"], "data:image/png;base64,AAAA");
        assert_eq!(count_image_parts(&out), 1);
    }
    #[test]
    fn count_image_parts_ignores_plain_text() {
        let b = json!({"messages":[{"role":"user","content":"hello"}]});
        assert_eq!(count_image_parts(&b), 0);
    }
}
