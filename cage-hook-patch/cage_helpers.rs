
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
