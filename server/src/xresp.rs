//! xAI Responses API bridge. The chat page speaks OpenAI chat.completions; xAI's server-side tools
//! (web_search, x_search, code_interpreter) exist only on /v1/responses, which also accepts the page's
//! function tools (hz__*, localweb__*). Pure functions here translate request and response so they can be tested offline.
use serde_json::{json, Value};

pub const RESPONSES_URL: &str = "https://api.x.ai/v1/responses";

/// backends.xai.server_tools: names to enable. Unknown names are ignored. Empty list = plain chat.completions path.
pub fn server_tools(cfg: &Value) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    if let Some(a) = cfg.pointer("/backends/xai/server_tools").and_then(|v| v.as_array()) {
        for n in a.iter().filter_map(|v| v.as_str()) {
            let t = match n.trim() {
                "web_search" => "web_search",
                "x_search" => "x_search",
                "code_execution" | "code_interpreter" => "code_interpreter",
                _ => continue,
            };
            if !out.iter().any(|x| x == t) {
                out.push(t.to_string());
            }
        }
    }
    out
}

fn text_of(c: &Value) -> String {
    match c {
        Value::String(s) => s.clone(),
        Value::Array(a) => a
            .iter()
            .filter_map(|p| p.get("text").and_then(|t| t.as_str()))
            .collect::<Vec<_>>()
            .join("\n"),
        Value::Null => String::new(),
        other => other.to_string(),
    }
}

fn user_parts(c: &Value) -> Value {
    match c {
        Value::Array(a) => {
            let mut parts = Vec::new();
            for p in a {
                match p.get("type").and_then(|t| t.as_str()) {
                    Some("text") => {
                        if let Some(t) = p.get("text").and_then(|t| t.as_str()) {
                            parts.push(json!({"type": "input_text", "text": t}));
                        }
                    }
                    Some("image_url") => {
                        let u = p.get("image_url").and_then(|i| i.get("url").or(Some(i))).and_then(|u| u.as_str());
                        if let Some(u) = u {
                            parts.push(json!({"type": "input_image", "image_url": u, "detail": "auto"}));
                        }
                    }
                    _ => {}
                }
            }
            if parts.is_empty() {
                json!("")
            } else {
                Value::Array(parts)
            }
        }
        other => json!(text_of(other)),
    }
}

/// chat.completions body (already model-normalised by prepare_remote_with) -> /v1/responses body.
pub fn to_responses(chat: &Value, server: &[String]) -> Value {
    let mut input: Vec<Value> = Vec::new();
    for m in chat.get("messages").and_then(|m| m.as_array()).cloned().unwrap_or_default() {
        let content = m.get("content").cloned().unwrap_or(Value::Null);
        match m.get("role").and_then(|r| r.as_str()).unwrap_or("") {
            "system" | "developer" => input.push(json!({"role": "system", "content": text_of(&content)})),
            "user" => input.push(json!({"role": "user", "content": user_parts(&content)})),
            "assistant" => {
                let t = text_of(&content);
                if !t.trim().is_empty() {
                    input.push(json!({"role": "assistant", "content": t}));
                }
                for tc in m.get("tool_calls").and_then(|t| t.as_array()).cloned().unwrap_or_default() {
                    input.push(json!({
                        "type": "function_call",
                        "call_id": tc.get("id").cloned().unwrap_or(json!("")),
                        "name": tc.pointer("/function/name").cloned().unwrap_or(json!("")),
                        "arguments": tc.pointer("/function/arguments").cloned().unwrap_or(json!("{}")),
                    }));
                }
            }
            "tool" => input.push(json!({
                "type": "function_call_output",
                "call_id": m.get("tool_call_id").cloned().unwrap_or(json!("")),
                "output": text_of(&content),
            })),
            _ => {}
        }
    }
    let mut tools: Vec<Value> = server.iter().map(|t| json!({"type": t})).collect();
    for t in chat.get("tools").and_then(|t| t.as_array()).cloned().unwrap_or_default() {
        if let Some(f) = t.get("function") {
            let mut o = json!({"type": "function", "name": f.get("name").cloned().unwrap_or(json!(""))});
            if let Some(d) = f.get("description") {
                o["description"] = d.clone();
            }
            o["parameters"] = f.get("parameters").cloned().unwrap_or(json!({"type": "object", "properties": {}}));
            tools.push(o);
        }
    }
    let mut out = json!({"model": chat.get("model").cloned().unwrap_or(json!("grok-4.7")), "input": input, "store": false, "stream": false});
    if !tools.is_empty() {
        out["tools"] = Value::Array(tools);
        match chat.get("tool_choice") {
            Some(Value::String(s)) if matches!(s.as_str(), "auto" | "none" | "required") => out["tool_choice"] = json!(s),
            Some(o) if o.pointer("/function/name").is_some() => {
                out["tool_choice"] = json!({"type": "function", "name": o.pointer("/function/name")})
            }
            _ => {}
        }
    }
    for k in ["temperature", "top_p"] {
        if let Some(v) = chat.get(k).filter(|v| v.is_number()) {
            out[k] = v.clone();
        }
    }
    if let Some(v) = chat.get("max_tokens").or_else(|| chat.get("max_completion_tokens")).filter(|v| v.is_number()) {
        out["max_output_tokens"] = v.clone();
    }
    if let Some(e) = chat.get("reasoning_effort").and_then(|e| e.as_str()).filter(|e| !e.is_empty() && *e != "none") {
        out["reasoning"] = json!({"effort": e});
    }
    out
}

/// Remove xAI inline citation markers like `[[1]](https://...)` from model text.
pub fn strip_inline_cites(s: &str) -> String {
    let b = s.as_bytes();
    let mut out = String::with_capacity(s.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'[' && i + 2 < b.len() && b[i + 1] == b'[' {
            let mut j = i + 2;
            while j < b.len() && b[j].is_ascii_digit() {
                j += 1;
            }
            if j > i + 2 && s[j..].starts_with("]](") {
                if let Some(end) = s[j + 3..].find(')') {
                    i = j + 3 + end + 1;
                    continue;
                }
            }
        }
        let ch = s[i..].chars().next().unwrap();
        out.push(ch);
        i += ch.len_utf8();
    }
    out
}

fn esc(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

fn host_of(u: &str) -> String {
    u.split("://").nth(1).unwrap_or(u).split('/').next().unwrap_or(u).trim_start_matches("www.").to_string()
}

/// One-line SOURCES block (olive label + links), or "" when there are no http(s) urls.
pub fn sources_html(urls: &[String]) -> String {
    if urls.is_empty() {
        return String::new();
    }
    let links: Vec<String> = urls
        .iter()
        .take(12)
        .enumerate()
        .map(|(i, u)| format!("<a href=\"{}\" style=\"color:#8a9558;\">{} {}</a>", esc(u), i + 1, esc(&host_of(u))))
        .collect();
    format!(
        "<span style=\"color:#78824b;font-weight:700;font-style:normal;font-size:11px;\">SOURCES</span><br><span class=\"hz-detail\">{}</span><br><br>",
        links.join(" · ")
    )
}

const OPTIONS_MARK: &str = "<span style=\"color:#78824b;font-weight:700;font-style:normal;font-size:11px;\">OPTIONS</span>";

/// Put the sources block just before the OPTIONS label (inside the frame); append when there is no frame.
pub fn insert_sources(text: &str, urls: &[String]) -> String {
    let block = sources_html(urls);
    if block.is_empty() {
        return text.to_string();
    }
    match text.rfind(OPTIONS_MARK) {
        Some(i) => format!("{}{}{}", &text[..i], block, &text[i..]),
        None => format!("{text}<br><br>{block}"),
    }
}

/// /v1/responses result -> (chat.completion value, log summary). Never includes message text in the summary.
pub fn from_responses(r: &Value, model: &str) -> (Value, String) {
    let mut text = String::new();
    let mut urls: Vec<String> = Vec::new();
    let mut calls: Vec<Value> = Vec::new();
    let mut kinds: Vec<String> = Vec::new();
    for it in r.get("output").and_then(|o| o.as_array()).cloned().unwrap_or_default() {
        let ty = it.get("type").and_then(|t| t.as_str()).unwrap_or("?").to_string();
        kinds.push(ty.clone());
        match ty.as_str() {
            "message" => {
                for c in it.get("content").and_then(|c| c.as_array()).cloned().unwrap_or_default() {
                    if let Some(t) = c.get("text").and_then(|t| t.as_str()) {
                        text.push_str(t);
                    }
                    for a in c.get("annotations").and_then(|a| a.as_array()).cloned().unwrap_or_default() {
                        if let Some(u) = a.get("url").and_then(|u| u.as_str()) {
                            if u.starts_with("http") && !urls.iter().any(|x| x == u) {
                                urls.push(u.to_string());
                            }
                        }
                    }
                }
            }
            "function_call" => calls.push(json!({
                "index": calls.len(),
                "id": it.get("call_id").or(it.get("id")).cloned().unwrap_or(json!("")),
                "type": "function",
                "function": {"name": it.get("name").cloned().unwrap_or(json!("")), "arguments": it.get("arguments").cloned().unwrap_or(json!("{}"))},
            })),
            _ => {}
        }
    }
    if let Some(a) = r.get("citations").and_then(|c| c.as_array()) {
        for u in a.iter().filter_map(|u| u.as_str().or_else(|| u.get("url").and_then(|x| x.as_str()))) {
            if u.starts_with("http") && !urls.iter().any(|x| x == u) {
                urls.push(u.to_string());
            }
        }
    }
    let nsrc = urls.len();
    let mut msg = json!({"role": "assistant"});
    let finish;
    if calls.is_empty() {
        msg["content"] = json!(insert_sources(&strip_inline_cites(&text), &urls));
        finish = "stop";
    } else {
        msg["content"] = json!("");
        msg["tool_calls"] = Value::Array(calls);
        finish = "tool_calls";
    }
    let u = r.get("usage").cloned().unwrap_or(json!({}));
    let pt = u.get("input_tokens").and_then(|v| v.as_u64()).unwrap_or(0);
    let ct = u.get("output_tokens").and_then(|v| v.as_u64()).unwrap_or(0);
    let mut usage = json!({"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct});
    if let Some(c) = cached_tokens(&u) {
        usage["prompt_tokens_details"] = json!({"cached_tokens": c});
    }
    if let Some(t) = u.get("cost_in_usd_ticks").filter(|v| v.is_number()) {
        usage["cost_in_usd_ticks"] = t.clone();
    }
    let chat = json!({
        "id": r.get("id").cloned().unwrap_or(json!("xresp")),
        "object": "chat.completion",
        "created": r.get("created_at").cloned().unwrap_or(json!(0)),
        "model": model,
        "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
        "usage": usage,
    });
    let used = u.get("server_side_tool_usage_details").map(|d| d.to_string()).unwrap_or_default();
    (chat, format!("output={} sources={} finish={} tool_usage={}", kinds.join(","), nsrc, finish, used))
}

/// Cached prompt tokens from an xAI usage object, whichever spelling it uses (HD-67):
/// input_tokens_details.cached_tokens, prompt_tokens_details.cached_tokens or cached_prompt_text_tokens.
pub fn cached_tokens(u: &Value) -> Option<u64> {
    for p in ["/input_tokens_details/cached_tokens", "/prompt_tokens_details/cached_tokens", "/cached_prompt_text_tokens", "/input_tokens_details/cached_prompt_text_tokens", "/prompt_tokens_details/cached_prompt_text_tokens"] {
        if let Some(n) = u.pointer(p).and_then(|v| v.as_u64()) {
            return Some(n);
        }
    }
    None
}

/// One log line body for a Grok response: input, cached, output and cost_in_usd_ticks ("n/a" when xAI did not report it).
/// chat_usage is the translated chat usage; raw is xAI's own usage object (its key names are listed when cached is missing, so the log shows what xAI does send).
pub fn usage_line(chat_usage: &Value, raw: &Value) -> String {
    let n = |p: &str| chat_usage.pointer(p).map(|v| v.to_string()).unwrap_or_else(|| "n/a".to_string());
    let mut s = format!(
        "input={} cached={} output={} cost_in_usd_ticks={}",
        n("/prompt_tokens"),
        n("/prompt_tokens_details/cached_tokens"),
        n("/completion_tokens"),
        n("/cost_in_usd_ticks")
    );
    if chat_usage.pointer("/prompt_tokens_details/cached_tokens").is_none() {
        let keys: Vec<String> = raw.as_object().map(|o| o.keys().cloned().collect()).unwrap_or_default();
        s.push_str(&format!(" raw_usage_keys={}", keys.join(",")));
    }
    s
}

/// Synthesize a chat.completion.chunk stream from a finished chat.completion (one content or tool_calls chunk).
pub fn chat_to_sse(c: &Value) -> String {
    let id = c.get("id").cloned().unwrap_or(json!("xresp"));
    let model = c.get("model").cloned().unwrap_or(json!(""));
    let created = c.get("created").cloned().unwrap_or(json!(0));
    let m = c.pointer("/choices/0/message").cloned().unwrap_or(json!({}));
    let fin = c.pointer("/choices/0/finish_reason").cloned().unwrap_or(json!("stop"));
    let mk = |delta: Value, finish: Value| {
        format!(
            "data: {}\n\n",
            json!({"id": id, "object": "chat.completion.chunk", "created": created, "model": model,
                   "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})
        )
    };
    let mut out = String::new();
    if let Some(tc) = m.get("tool_calls").filter(|t| t.is_array()) {
        out.push_str(&mk(json!({"role": "assistant", "tool_calls": tc}), Value::Null));
    } else {
        out.push_str(&mk(json!({"role": "assistant", "content": m.get("content").cloned().unwrap_or(json!(""))}), Value::Null));
    }
    out.push_str(&mk(json!({}), fin));
    if let Some(u) = c.get("usage") {
        out.push_str(&format!(
            "data: {}\n\n",
            json!({"id": id, "object": "chat.completion.chunk", "created": created, "model": model, "choices": [], "usage": u})
        ));
    }
    out.push_str("data: [DONE]\n\n");
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn server_tool_names() {
        let c = json!({"backends": {"xai": {"server_tools": ["web_search", "code_execution", "bogus", "web_search", "x_search"]}}});
        assert_eq!(server_tools(&c), vec!["web_search", "code_interpreter", "x_search"]);
        assert!(server_tools(&json!({})).is_empty());
    }

    #[test]
    fn request_translation() {
        let chat = json!({
            "model": "grok-4.7", "max_tokens": 50, "tool_choice": "auto",
            "tools": [{"type": "function", "function": {"name": "hz__read", "description": "d", "parameters": {"type": "object"}}}],
            "messages": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": [{"type": "text", "text": "hi"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "hz__read", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "c1", "content": "res"}
            ]});
        let r = to_responses(&chat, &["web_search".to_string()]);
        assert_eq!(r["store"], false);
        assert_eq!(r["max_output_tokens"], 50);
        assert_eq!(r["tools"][0]["type"], "web_search");
        assert_eq!(r["tools"][1]["name"], "hz__read");
        assert_eq!(r["input"][1]["content"][1]["type"], "input_image");
        assert_eq!(r["input"][2]["type"], "function_call");
        assert_eq!(r["input"][3]["type"], "function_call_output");
        // Horizon's native archify__render is forwarded to Grok like any page tool.
        let chat2 = json!({"model": "grok-4.7", "messages": [{"role": "user", "content": "draw"}],
            "tools": [{"type": "function", "function": {"name": "archify__render", "description": "d", "parameters": {"type": "object", "properties": {"spec": {"type": "object"}}}}}]});
        let r2 = to_responses(&chat2, &[]);
        assert_eq!(r2["tools"][0]["name"], "archify__render");
        assert_eq!(r2["tools"][0]["parameters"]["properties"]["spec"]["type"], "object");
        assert_eq!(r["input"][3]["call_id"], "c1");
    }

    #[test]
    fn cites_stripped_and_sources_inserted() {
        assert_eq!(strip_inline_cites("a [[1]](https://x.com/a) b [c](d)"), "a  b [c](d)");
        let t = format!("body{OPTIONS_MARK}<br>x</div>");
        let s = insert_sources(&t, &["https://www.example.com/p?a=1&b=2".to_string()]);
        assert!(s.contains("SOURCES") && s.contains("href=\"https://www.example.com/p?a=1&amp;b=2\"") && s.contains("1 example.com"));
        assert!(s.find("SOURCES").unwrap() < s.find("OPTIONS").unwrap());
        assert_eq!(insert_sources("x", &[]), "x");
    }

    #[test]
    fn usage_cached_and_cost_are_carried_over() {
        for (raw, want) in [
            (json!({"input_tokens": 100, "output_tokens": 5, "input_tokens_details": {"cached_tokens": 64}, "cost_in_usd_ticks": 4200}), Some(64)),
            (json!({"input_tokens": 100, "output_tokens": 5, "prompt_tokens_details": {"cached_tokens": 32}}), Some(32)),
            (json!({"input_tokens": 100, "output_tokens": 5, "cached_prompt_text_tokens": 16}), Some(16)),
            (json!({"input_tokens": 100, "output_tokens": 5}), None),
        ] {
            let r = json!({"id": "r", "usage": raw, "output": [{"type": "message", "content": [{"type": "output_text", "text": "hi"}]}]});
            let (c, _) = from_responses(&r, "grok-4.7");
            assert_eq!(c["usage"]["prompt_tokens"], 100);
            assert_eq!(c["usage"]["total_tokens"], 105);
            assert_eq!(c["usage"]["prompt_tokens_details"]["cached_tokens"].as_u64(), want);
            let line = usage_line(&c["usage"], &r["usage"]);
            match want {
                Some(w) => assert!(line.starts_with(&format!("input=100 cached={w} output=5 cost_in_usd_ticks=")) && !line.contains("raw_usage_keys")),
                None => assert!(line.contains("cached=n/a") && line.contains("raw_usage_keys=input_tokens,output_tokens"), "{line}"),
            }
        }
        let r = json!({"id": "r", "usage": {"input_tokens": 1, "output_tokens": 1, "cost_in_usd_ticks": 4200}, "output": []});
        let (c, _) = from_responses(&r, "grok-4.7");
        assert_eq!(c["usage"]["cost_in_usd_ticks"], 4200);
        assert!(usage_line(&c["usage"], &r["usage"]).contains("cost_in_usd_ticks=4200"));
        assert!(chat_to_sse(&c).contains("cost_in_usd_ticks"));
    }

    #[test]
    fn response_translation() {
        let r = json!({"id": "r1", "usage": {"input_tokens": 3, "output_tokens": 4}, "output": [
            {"type": "web_search_call"},
            {"type": "message", "content": [{"type": "output_text", "text": "hello [[1]](https://a.com/x)", "annotations": [{"type": "url_citation", "url": "https://a.com/x"}]}]}]});
        let (c, sum) = from_responses(&r, "grok-4.7");
        assert_eq!(c["choices"][0]["finish_reason"], "stop");
        assert!(c["choices"][0]["message"]["content"].as_str().unwrap().starts_with("hello "));
        assert!(c["choices"][0]["message"]["content"].as_str().unwrap().contains("a.com"));
        assert_eq!(c["usage"]["total_tokens"], 7);
        assert!(sum.contains("web_search_call"));
        let t = json!({"id": "r2", "output": [{"type": "function_call", "call_id": "k", "name": "hz__status", "arguments": "{}"}]});
        let (c2, _) = from_responses(&t, "grok-4.7");
        assert_eq!(c2["choices"][0]["finish_reason"], "tool_calls");
        assert_eq!(c2["choices"][0]["message"]["tool_calls"][0]["function"]["name"], "hz__status");
        let sse = chat_to_sse(&c2);
        assert!(sse.contains("tool_calls") && sse.ends_with("data: [DONE]\n\n"));
    }
}
