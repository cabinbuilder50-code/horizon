#!/usr/bin/env python3
"""Horizon lazy tools ("Leia"): Qwen gets a one-line tool catalog in its prompt plus full schemas only for
horizon__leia, localweb__search and tools it has loaded or used in the chat. One run does everything:
backups (.bak.<ts>-lazytools), patch, cargo test, release build, install, restart, measure, verify, rollback on breakage.
Never deletes anything. Output is mirrored to tools/hd-lazytools.out."""
import json, os, re, subprocess, sys, time, urllib.request

H = "/home/USER/horizon/"
URL = "http://127.0.0.1:8091"
TS = time.strftime("%Y%m%d-%H%M%S") + "-lazytools"
FILES = ["horizon.json", "prompts/horizon-system.txt", "server/src/main.rs", "bin/horizon-server"]
OUT = open(H + "tools/hd-lazytools.out", "w")
QWEN = "Qwen4-35B-A3B-oQ4e-mtp"


def say(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    OUT.write(s + "\n")
    OUT.flush()


def now():
    return time.strftime("%H:%M:%S %Z")


def sh(cmd, cwd=H, timeout=900):
    p = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)


def restore(which):
    for f in which:
        sh(f"cp -a {f}.bak.{TS} {f}")
    say("RESTORED", which)


def once(text, old, new, what):
    n = text.count(old)
    if n != 1:
        raise SystemExit(f"ABORT {what}: anchor found {n} times")
    return text.replace(old, new)


LAZY_RS = r'''//! Leia: on-demand tool schemas for the local model (Qwen). Not the Laya scorer.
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
        "description": "Leia tool router: load the full schema of one tool from the TOOLS catalog in your instructions. Call it before using a tool for the first time; that tool is then callable on your next step.",
        "parameters": {"type": "object", "properties": {"name": {"type": "string", "enum": names, "description": "Tool name from the catalog"}}, "required": ["name"]}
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

/// horizon__leia result: one tool's full schema, looked up in the allowed listing (GET /v1/mcp/tools shape).
pub fn lookup(listing: &Value, args: &Value) -> Value {
    let name = args.get("name").or_else(|| args.get("tool")).and_then(|n| n.as_str()).unwrap_or("");
    let tools = listing.get("tools").and_then(|t| t.as_array()).cloned().unwrap_or_default();
    match tools.iter().find(|t| t.get("name").and_then(|n| n.as_str()) == Some(name)) {
        Some(t) => {
            let schema = t.get("parameters").or_else(|| t.get("inputSchema")).cloned().unwrap_or(json!({"type": "object"}));
            let desc = t.get("description").and_then(|d| d.as_str()).unwrap_or("");
            json!({"content": [{"type": "text", "text": format!(
                "Loaded {name}. It is attached with its full schema on your next step; call it directly then.\nDescription: {desc}\nParameters: {schema}")}],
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
}
'''

TOOLS_SECTION = """<TOOLS>
Your tools, one line each. Full schemas are attached only for horizon__leia and localweb__search. To use any other tool, first call horizon__leia with its name; Leia returns that tool's schema and the tool is callable on your next step. A tool you loaded or used earlier in this chat stays loaded. Call tools with no frame text.
horizon__leia: load one tool's full schema by name.
localweb__search: web search (query, limit, time_range).
localweb__scrape: read one web page as text.
playwright__scrape_url: render a page in headless Chromium and return its text.
playwright__screenshot_url: PNG screenshot of a page.
playwright__get_page_metadata: a page's title, description and links.
hz__list: list one folder inside ~/horizon.
hz__read: read a ~/horizon file with line numbers.
hz__grep: regex search across ~/horizon files.
hz__replace: replace one unique snippet in a file (saves a .bak).
hz__write: replace or create a whole file (saves a .bak).
hz__check: cargo check the server (no build, no restart).
hz__status: service state, /health and recent log lines.
archify__render: render an interactive diagram from an Archify spec and return its link.
</TOOLS>
"""


def patch():
    p = H + "server/src/lazytools.rs"
    if os.path.exists(p):
        bak = p + ".bak." + TS
        # Our unused leftover (or a prior copy): keep a suffix backup, then overwrite. Never delete.
        rc, o = sh(f"cp -a {p} {bak}")
        if rc:
            raise SystemExit(f"ABORT backup lazytools.rs: {o}")
        say("backed up existing lazytools.rs to", bak)
    open(p, "w").write(LAZY_RS)

    t = open(H + "server/src/main.rs").read()
    if "lazytools" in t:
        raise SystemExit("ABORT main.rs already patched")
    t = once(t, "mod help;\n", "mod help;\nmod lazytools;\n", "mod decl")
    t = once(t, "fn mcp_tools(ctx: &Ctx, s: &mut TcpStream) {\n    if !mcp_on(ctx) {\n        return json_resp(s, 200, &json!({\"tools\": []}));\n    }\n",
             "fn mcp_tools(ctx: &Ctx, s: &mut TcpStream) {\n    json_resp(s, 200, &tools_listing(ctx));\n}\n\n/// The filtered tool listing (Studio passthrough + local + native), as GET /v1/mcp/tools returns it.\nfn tools_listing(ctx: &Ctx) -> Value {\n    if !mcp_on(ctx) {\n        return json!({\"tools\": []});\n    }\n", "mcp_tools head")
    t = once(t, "    let v = mcp::list_with_openai_parameters(v);\n    json_resp(s, 200, &v);\n}",
             "    mcp::list_with_openai_parameters(v)\n}", "mcp_tools tail")
    t = once(t, "        if name == diagram::TOOL_NAME {\n",
             """        if name == lazytools::LEIA {
            if !mcp::local_permitted(name, mcp_narrow(ctx).as_deref()) {
                log(&format!("MCP BLOCKED native tool not allowed: {name}"));
                return json_resp(s, 403, &json!({"error": format!("tool not allowed: {name} (add it to horizon.json mcp_allowed_tools to enable)")}));
            }
            let mut args = v.get("arguments").cloned().unwrap_or(json!({}));
            if let Some(txt) = args.as_str() {
                args = serde_json::from_str(txt).unwrap_or(json!({}));
            }
            let res = lazytools::lookup(&tools_listing(ctx), &args);
            log(&format!("LEIA lookup name={} ok={}", args.get("name").and_then(|n| n.as_str()).unwrap_or("?"), res["isError"] == json!(false)));
            return json_resp(s, 200, &json!({"tool_name": name, "result": res}));
        }
        if name == diagram::TOOL_NAME {
""", "mcp_execute leia")
    t = once(t, "    let pr = prompt(ctx);\n    let (out, injected) = chat::prepare_request(body, &pr, &default_model(ctx));\n",
             """    let pr = prompt(ctx);
    let (mut out, injected) = chat::prepare_request(body, &pr, &default_model(ctx));
    // Leia: Qwen sees the prompt's tool catalog plus full schemas only for Leia, always-on and loaded tools.
    if mcp::local_permitted(lazytools::LEIA, mcp_narrow(ctx).as_deref()) {
        if let Some((full, sent, exp)) = lazytools::trim(&mut out) {
            log(&format!("LEIA tools full_bytes={full} sent_bytes={sent} expanded={exp:?}"));
        }
    }
""", "qwen path")
    open(H + "server/src/main.rs", "w").write(t)

    t = open(H + "horizon.json").read()
    if "horizon__leia" not in t:
        m = re.search(r'^([ \t]*)"archify__render"', t, re.M)
        if not m:
            raise SystemExit("ABORT horizon.json: archify__render not found")
        t = t[:m.end()] + ',\n' + m.group(1) + '"horizon__leia"' + t[m.end():]
        json.loads(t)
    open(H + "horizon.json", "w").write(t)

    t = open(H + "prompts/horizon-system.txt").read()
    t = once(t, "For search use localweb__search (and localweb__scrape on one or two urls when snippets fall short). Your other tools are the hz__ tools under HORIZON DEV FILE MAP and archify__render under DIAGRAM; never call a tool the page did not list.",
             "For search use localweb__search (and localweb__scrape on one or two urls when snippets fall short). Pick any other tool from TOOLS; never call a tool that is not in TOOLS.", "prompt search line")
    t = once(t, "<SEARCH>\n", TOOLS_SECTION + "<SEARCH>\n", "prompt tools section")
    t = once(t, "call archify__render with a full Archify spec: architecture by default, sequence for ordered messages between participants; the tool description lists the fields.",
             "load archify__render with horizon__leia, then call it with a full Archify spec: architecture by default, sequence for ordered messages between participants; its schema description lists the fields.", "prompt diagram line")
    open(H + "prompts/horizon-system.txt", "w").write(t)
    say("PATCHED lazytools.rs main.rs horizon.json horizon-system.txt", now())


def get(path, t=60):
    with urllib.request.urlopen(URL + path, timeout=t) as f:
        return f.status, f.read()


def post(path, body, t=300):
    r = urllib.request.Request(URL + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=t) as f:
        return json.load(f)


def defs():
    listed = json.loads(get("/v1/mcp/tools")[1])["tools"]
    return [{"type": "function", "function": {"name": x["name"], "description": x.get("description", ""), "parameters": x.get("parameters")}} for x in listed]


def tokens(tools):
    b = {"model": QWEN, "messages": [{"role": "user", "content": "Say hi."}], "stream": False, "max_tokens": 8}
    if tools:
        b["tools"] = tools
    return post("/v1/chat/completions", b).get("usage", {}).get("prompt_tokens")


def loop(q, target, rounds=6):
    d = defs()
    msgs = [{"role": "user", "content": q}]
    calls = []
    for _ in range(rounds):
        m = post("/v1/chat/completions", {"model": QWEN, "messages": msgs, "tools": d, "stream": False})["choices"][0]["message"]
        tcs = m.get("tool_calls") or []
        if not tcs:
            break
        msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": tcs})
        for tc in tcs:
            n = tc["function"]["name"]
            try:
                a = json.loads(tc["function"].get("arguments") or "{}")
            except ValueError:
                a = {}
            try:
                res = post("/v1/mcp/execute", {"tool_name": n, "arguments": a}, 90).get("result", {})
                err = bool(res.get("isError")) if isinstance(res, dict) else False
            except Exception as e:
                res, err = {"error": str(e)}, True
            calls.append(f"{n}{'!ERR' if err else ''}")
            msgs.append({"role": "tool", "tool_call_id": tc.get("id", ""), "content": json.dumps(res)[:6000]})
    ok = target in calls
    return ok, calls


def main():
    say("START", now(), "suffix", TS)
    for f in FILES:
        rc, o = sh(f"cp -a {f} {f}.bak.{TS}")
        if rc:
            raise SystemExit(f"ABORT backup {f}: {o}")
    say("BACKUPS ok:", ", ".join(f + ".bak." + TS for f in FILES))
    src = FILES[:3]
    try:
        patch()
    except SystemExit as e:
        say(str(e)); restore(src); return
    rc, o = sh("cargo test --offline 2>&1 | grep -E '^error|test result|FAILED|panicked'", cwd=H + "server")
    say("CARGO TEST", now(), "\n" + o.strip())
    if "FAILED" in o or "error" in o or "test result: ok" not in o:
        restore(src); say("STOP: tests failed; sources restored (lazytools.rs left unused, not deleted)"); return
    rc, o = sh("cargo build --release --offline 2>&1 | grep -E '^(error|warning)|Finished'", cwd=H + "server")
    say("CARGO BUILD", now(), o.strip())
    if "Finished" not in o:
        restore(src); say("STOP: build failed; sources restored"); return
    log_before = sum(1 for _ in open(H + "horizon.log", errors="replace"))
    sh("cp -f server/target/release/horizon-server bin/horizon-server && systemctl --user restart horizon.service && sleep 1.5")
    rc, act = sh("systemctl --user is-active horizon.service")
    try:
        st, _ = get("/health", 10)
    except Exception as e:
        st = str(e)
    say("INSTALLED+RESTARTED", now(), act.strip(), "health", st)
    if act.strip() != "active" or st != 200:
        restore(FILES); sh("systemctl --user restart horizon.service"); say("ROLLED BACK: service unhealthy"); return

    d = defs()
    names = [x["function"]["name"] for x in d]
    say("LISTING", len(d), "tools; full schema bytes", len(json.dumps(d)), "; leia listed to page:", "horizon__leia" in names)
    say("TOKENS after: with tools", tokens(d), "| no tools", tokens(None), "| before (11:04): with 6152, no tools 4507")
    checks = [("Search the web for the latest oMLX release and tell me in one line.", "localweb__search"),
              ("Use your Horizon tools to read the first 5 lines of server/src/help.rs and tell me what the file is for.", "hz__read"),
              ("Draw me a tiny diagram: my browser talks to the Horizon server, which talks to Qwen on the Studio.", "archify__render")]
    bad = []
    for q, target in checks:
        ok, calls = loop(q, target)
        if not ok:
            ok, calls2 = loop(q, target)
            calls = calls + ["| retry:"] + calls2
        say("QWEN", target, "OK" if ok else "MISSED", calls, now())
        if not ok:
            bad.append(target)
    try:
        g = post("/v1/chat/completions", {"model": "xai/grok-4.7", "messages": [{"role": "user", "content": "Reply with just the word ready."}], "stream": False})
        say("GROK", re.sub(r"<[^>]+>", " ", g["choices"][0]["message"].get("content") or "").split()[:12], now())
    except Exception as e:
        say("GROK FAIL", e)
    lines = open(H + "horizon.log", errors="replace").read().splitlines()[log_before:]
    hits = [l for l in lines if re.search(r"\b403\b|BLOCKED|refused|bad origin|bad host", l)]
    leia = [l for l in lines if "LEIA" in l]
    say("LOG since restart:", len(lines), "lines;", len(hits), "403/BLOCKED/refused")
    for l in hits[:10]:
        say("  ", l[:220])
    for l in leia[:12]:
        say("  ", l[:220])
    if bad:
        restore(["horizon.json", "prompts/horizon-system.txt"])
        say("TRIM DISABLED: Qwen missed", bad, "-> restored horizon.json (no horizon__leia, so no trim) and the prompt; new binary kept")
    say("DONE", now())


main()
