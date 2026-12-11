//! Horizon server: std + serde_json only. Serves the standalone oMLX chat page on 127.0.0.1,
//! proxies chat to the Studio's oMLX, enforces the Horizon prompt and the never-leak-thinking filter.
mod chat;
mod filter;
mod mcp;
mod xresp;
mod grok;
mod mediactx;
mod diagram;
mod benchmark;
mod help;
mod lazytools;
mod ctxmeter;
mod promptpick;
mod workflow;
mod newprompt;
mod promptindex;
mod leiastat;
mod modelsrv;
mod skills;
mod agents;
mod keeper;

use serde_json::{json, Value};
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

struct Ctx {
    home: PathBuf,
    port: u16,
    upstream: String,
    cage_enabled: AtomicBool,
    config_lock: Mutex<()>,
}

struct Req {
    method: String,
    path: String,
    headers: Vec<(String, String)>,
    body: Vec<u8>,
}

impl Req {
    fn header(&self, k: &str) -> Option<&str> {
        self.headers.iter().find(|(n, _)| n.eq_ignore_ascii_case(k)).map(|(_, v)| v.as_str())
    }
}

fn sanitize_log(msg: &str) -> String {
    msg.replace("Bearer", "[redacted]").replace("xai-", "[id]-")
}

fn log(msg: &str) {
    let msg = sanitize_log(msg);
    let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    println!("[{t}] {msg}");
}

fn read_req(s: &mut TcpStream) -> Option<Req> {
    let mut r = BufReader::new(s.try_clone().ok()?);
    let mut line = String::new();
    r.read_line(&mut line).ok()?;
    let mut it = line.split_whitespace();
    let method = it.next()?.to_string();
    let path = it.next()?.to_string();
    let mut headers = Vec::new();
    loop {
        let mut h = String::new();
        if r.read_line(&mut h).ok()? == 0 {
            return None;
        }
        let h = h.trim_end();
        if h.is_empty() {
            break;
        }
        if let Some((k, v)) = h.split_once(':') {
            headers.push((k.trim().to_string(), v.trim().to_string()));
        }
    }
    let len: usize = headers
        .iter()
        .find(|(k, _)| k.eq_ignore_ascii_case("content-length"))
        .and_then(|(_, v)| v.parse().ok())
        .unwrap_or(0);
    if len > 64 * 1024 * 1024 {
        return None;
    }
    let mut body = vec![0u8; len];
    r.read_exact(&mut body).ok()?;
    Some(Req { method, path, headers, body })
}

thread_local! {
    static REQINFO: std::cell::RefCell<String> = std::cell::RefCell::new(String::new());
}

fn respond(s: &mut TcpStream, code: u16, ctype: &str, body: &[u8]) {
    respond_h(s, code, ctype, "", body)
}

/// `extra` is zero or more complete header lines, each ending in CRLF.
fn respond_h(s: &mut TcpStream, code: u16, ctype: &str, extra: &str, body: &[u8]) {
    if code >= 400 {
        let info = REQINFO.with(|r| r.borrow().clone());
        let why = String::from_utf8_lossy(&body[..body.len().min(120)]).replace('\n', " ");
        log(&format!("NON-2XX {code} {info} reason={why}"));
    }
    let reason = match code {
        200 => "OK",
        302 => "Found",
        400 => "Bad Request",
        403 => "Forbidden",
        409 => "Conflict",
        413 => "Payload Too Large",
        415 => "Unsupported Media Type",
        404 => "Not Found",
        500 => "Internal Server Error",
        501 => "Not Implemented",
        502 => "Bad Gateway",
        503 => "Service Unavailable",
        _ => "OK",
    };
    let extra = format!("{extra}{}", promptpick::header_line());
    let head = format!(
        "HTTP/1.1 {code} {reason}\r\nContent-Type: {ctype}\r\nContent-Length: {}\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n{extra}\r\n",
        body.len()
    );
    let _ = s.write_all(head.as_bytes());
    let _ = s.write_all(body);
}

fn json_resp(s: &mut TcpStream, code: u16, v: &Value) {
    respond(s, code, "application/json", v.to_string().as_bytes());
}

fn ctype_for(p: &Path) -> &'static str {
    match p.extension().and_then(|e| e.to_str()).unwrap_or("") {
        "html" => "text/html; charset=utf-8",
        "css" => "text/css; charset=utf-8",
        "js" => "application/javascript; charset=utf-8",
        "json" => "application/json",
        "svg" => "image/svg+xml",
        "woff2" => "font/woff2",
        "woff" => "font/woff",
        "ttf" => "font/ttf",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "webp" => "image/webp",
        "mp4" => "video/mp4",
        _ => "application/octet-stream",
    }
}

fn config(ctx: &Ctx) -> Value {
    fs::read_to_string(ctx.home.join("horizon.json")).ok().and_then(|s| serde_json::from_str(&s).ok()).unwrap_or(json!({}))
}

fn default_model(ctx: &Ctx) -> String {
    config(ctx).get("default_model").and_then(|m| m.as_str()).unwrap_or("Qwen4-35B-A3B-oQ4e-mtp").to_string()
}

fn frame_only(ctx: &Ctx) -> bool {
    config(ctx).get("frame_only").and_then(|m| m.as_bool()).unwrap_or(true)
}

fn cage_on(ctx: &Ctx) -> bool {
    ctx.cage_enabled.load(Ordering::Relaxed)
}

fn load_cage_enabled(home: &Path) -> bool {
    fs::read_to_string(home.join("horizon.json"))
        .ok()
        .and_then(|s| serde_json::from_str::<Value>(&s).ok())
        .and_then(|v| v.get("cage_enabled").and_then(|m| m.as_bool()))
        .unwrap_or(true)
}

/// Replace or insert only the top-level cage_enabled boolean, leaving every other byte of horizon.json alone.
fn upsert_cage_enabled_key(raw: &str, enabled: bool) -> Result<String, String> {
    let v: Value = serde_json::from_str(raw).map_err(|e| format!("parse horizon.json: {e}"))?;
    if !v.is_object() {
        return Err("horizon.json is not an object".into());
    }
    let lit = if enabled { "true" } else { "false" };
    const KEY: &str = "\"cage_enabled\"";
    if let Some(kpos) = raw.find(KEY) {
        let after = &raw[kpos + KEY.len()..];
        let colon = after.find(':').ok_or_else(|| "cage_enabled missing ':'".to_string())?;
        let rest = &after[colon + 1..];
        let trim_off = rest.len() - rest.trim_start().len();
        let val = rest.trim_start();
        let vlen = if val.starts_with("true") {
            4
        } else if val.starts_with("false") {
            5
        } else {
            return Err("cage_enabled is not a boolean".into());
        };
        let start = kpos + KEY.len() + colon + 1 + trim_off;
        let mut out = String::with_capacity(raw.len() + 1);
        out.push_str(&raw[..start]);
        out.push_str(lit);
        out.push_str(&raw[start + vlen..]);
        let _: Value = serde_json::from_str(&out).map_err(|e| format!("rewrite invalid: {e}"))?;
        return Ok(out);
    }
    let end = raw.rfind('}').ok_or_else(|| "horizon.json missing closing '}'".to_string())?;
    let before = raw[..end].trim_end();
    let after = &raw[end..];
    let mut out = String::new();
    if before.ends_with('{') {
        out.push_str(before);
        out.push_str("\n  \"cage_enabled\": ");
        out.push_str(lit);
        out.push('\n');
        out.push_str(after);
    } else {
        out.push_str(before);
        if !before.ends_with(',') {
            out.push(',');
        }
        out.push_str("\n  \"cage_enabled\": ");
        out.push_str(lit);
        out.push('\n');
        out.push_str(after);
    }
    if !out.ends_with('\n') {
        out.push('\n');
    }
    let _: Value = serde_json::from_str(&out).map_err(|e| format!("insert invalid: {e}"))?;
    Ok(out)
}

fn set_cage_enabled(ctx: &Ctx, enabled: bool) -> Result<(), String> {
    let _g = ctx.config_lock.lock().unwrap_or_else(|e| e.into_inner());
    let path = ctx.home.join("horizon.json");
    let raw = fs::read_to_string(&path).unwrap_or_else(|_| "{\n}\n".to_string());
    let new = upsert_cage_enabled_key(&raw, enabled)?;
    let tmp = ctx.home.join("horizon.json.tmp");
    fs::write(&tmp, &new).map_err(|e| e.to_string())?;
    fs::rename(&tmp, &path).map_err(|e| e.to_string())?;
    ctx.cage_enabled.store(enabled, Ordering::Relaxed);
    Ok(())
}

fn horizon_cage(ctx: &Ctx, s: &mut TcpStream, req: &Req) {
    match req.method.as_str() {
        "GET" => json_resp(s, 200, &json!({"enabled": cage_on(ctx)})),
        "POST" => {
            let Ok(body) = serde_json::from_slice::<Value>(&req.body) else {
                return json_resp(s, 400, &json!({"error": "invalid json"}));
            };
            let Some(enabled) = body.get("enabled").and_then(|v| v.as_bool()) else {
                return json_resp(s, 400, &json!({"error": "missing enabled bool"}));
            };
            match set_cage_enabled(ctx, enabled) {
                Ok(()) => {
                    // The live flag is already stored (new replies see it at once). Turning off also stops speech in progress.
                    let interrupted = if enabled { Vec::new() } else { cage_interrupt() };
                    if enabled {
                        log("cage: on");
                    } else if interrupted.is_empty() {
                        log("cage: off");
                    } else {
                        log(&format!("cage: off (interrupted pid={})", interrupted.iter().map(|p| p.to_string()).collect::<Vec<_>>().join(",")));
                    }
                    json_resp(s, 200, &json!({"enabled": enabled, "interrupted": interrupted}));
                }
                Err(e) => json_resp(s, 500, &json!({"error": format!("write failed: {e}")})),
            }
        }
        _ => respond(s, 405, "text/plain", b"method not allowed"),
    }
}

/// Pids of the speak processes Horizon itself spawned and that have not exited yet. Each is started as its own process group
/// leader (pgid == pid), so one group kill also reaches its pw-play / piper children. Only these are ever signalled.
static CAGE_PIDS: std::sync::Mutex<Vec<u32>> = std::sync::Mutex::new(Vec::new());

/// (parent pid, state letter) from /proc/<pid>/stat.
fn proc_ppid_state(pid: u32) -> Option<(u32, char)> {
    let s = fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    let r = s.rfind(')')?;
    let mut it = s[r + 1..].split_whitespace();
    let st = it.next()?.chars().next()?;
    let pp = it.next()?.parse().ok()?;
    Some((pp, st))
}

fn pid_alive(pid: u32) -> bool {
    matches!(proc_ppid_state(pid), Some((_, st)) if st != 'Z')
}

/// Every descendant of root, from a /proc scan (catches children that left the process group).
fn descendants(root: u32) -> Vec<u32> {
    let mut parent_of: Vec<(u32, u32)> = Vec::new();
    if let Ok(rd) = fs::read_dir("/proc") {
        for e in rd.flatten() {
            if let Some(pid) = e.file_name().to_str().and_then(|n| n.parse::<u32>().ok()) {
                if let Some((pp, _)) = proc_ppid_state(pid) {
                    parent_of.push((pid, pp));
                }
            }
        }
    }
    let mut out = vec![];
    let mut frontier = vec![root];
    while let Some(p) = frontier.pop() {
        for (c, pp) in &parent_of {
            if *pp == p && *c != root && !out.contains(c) {
                out.push(*c);
                frontier.push(*c);
            }
        }
    }
    out
}

fn send_sig(sig: &str, target: &str) {
    use std::process::{Command, Stdio};
    let _ = Command::new("kill").args(["-s", sig, "--", target]).stdout(Stdio::null()).stderr(Stdio::null()).status();
}

/// Stop Horizon's own speech now: SIGTERM to each tracked speak's process group and its descendants (lets the speak script's
/// own cleanup restore ducked media), then SIGKILL for whatever is still alive after 1.5 s. Returns the speak pids it signalled.
fn cage_interrupt() -> Vec<u32> {
    let pids: Vec<u32> = CAGE_PIDS.lock().unwrap_or_else(|e| e.into_inner()).clone();
    if pids.is_empty() {
        return pids;
    }
    let mut all: Vec<u32> = Vec::new();
    for p in &pids {
        all.extend(descendants(*p));
        all.push(*p);
    }
    for p in &pids {
        send_sig("TERM", &format!("-{p}"));
    }
    for p in &all {
        send_sig("TERM", &p.to_string());
    }
    let (g, a) = (pids.clone(), all);
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_millis(1500));
        for p in &a {
            if pid_alive(*p) {
                send_sig("KILL", &p.to_string());
            }
        }
        for p in &g {
            send_sig("KILL", &format!("-{p}"));
        }
    });
    pids
}

/// Cage second path: hand a finished (non-tool) answer to the Desktop ear. Never blocks or fails the chat.
fn cage_speak(ctx: &Ctx, text: &str, tool_round: bool) {
    if !cage_on(ctx) {
        log("cage: skipped (off)");
        return;
    }
    if tool_round {
        log("CAGE skip tool-round");
        return;
    }
    let plain = chat::plain_for_speech(text);
    if plain.is_empty() {
        log("CAGE skip empty");
        return;
    }
    let home = std::env::var("HOME").unwrap_or_else(|_| "/home/USER".into());
    let bin = format!("{home}/.local/bin/alba-omlx-speak");
    let chars = plain.chars().count();
    use std::os::unix::process::CommandExt;
    use std::process::{Command, Stdio};
    match Command::new(&bin).args(["--seat", "horizon"]).process_group(0).stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::null()).spawn() {
        Ok(mut child) => {
            let pid = child.id();
            CAGE_PIDS.lock().unwrap_or_else(|e| e.into_inner()).push(pid);
            log(&format!("CAGE speak spawned seat=horizon chars={chars} pid={pid}"));
            if !cage_on(ctx) {
                let _ = cage_interrupt(); // toggled off while this speak was starting
            }
            std::thread::spawn(move || {
                if let Some(mut si) = child.stdin.take() {
                    if let Err(e) = si.write_all(plain.as_bytes()) {
                        log(&format!("CAGE stdin write error: {e}"));
                    }
                }
                let _ = child.wait();
                CAGE_PIDS.lock().unwrap_or_else(|e| e.into_inner()).retain(|p| *p != pid);
            });
        }
        Err(e) => log(&format!("CAGE spawn error {bin}: {e}")),
    }
}

fn mcp_on(ctx: &Ctx) -> bool {
    config(ctx).get("mcp_passthrough").and_then(|m| m.as_bool()).unwrap_or(false)
}

fn mcp_narrow(ctx: &Ctx) -> Option<Vec<String>> {
    config(ctx).get("mcp_allowed_tools").and_then(|a| a.as_array()).map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
}

fn prompt(ctx: &Ctx) -> String {
    fs::read_to_string(ctx.home.join("prompts/horizon-system.txt")).unwrap_or_default()
}

// ---------- upstream HTTP/1.1 client (plain TCP, LAN only) ----------

struct ChunkedReader<R: BufRead> {
    inner: R,
    left: usize,
    done: bool,
}

impl<R: BufRead> Read for ChunkedReader<R> {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        if self.done {
            return Ok(0);
        }
        if self.left == 0 {
            let mut l = String::new();
            self.inner.read_line(&mut l)?;
            let n = usize::from_str_radix(l.trim().split(';').next().unwrap_or("0"), 16).unwrap_or(0);
            if n == 0 {
                self.done = true;
                return Ok(0);
            }
            self.left = n;
        }
        let want = buf.len().min(self.left);
        let got = self.inner.read(&mut buf[..want])?;
        self.left -= got;
        if self.left == 0 {
            let mut crlf = String::new();
            self.inner.read_line(&mut crlf)?;
        }
        Ok(got)
    }
}

struct UpResp {
    status: u16,
    ctype: String,
    body: Box<dyn Read>,
}

fn upstream(ctx: &Ctx, method: &str, path: &str, body: Option<&[u8]>) -> std::io::Result<UpResp> {
    let mut s = TcpStream::connect_timeout(
        &std::net::ToSocketAddrs::to_socket_addrs(&ctx.upstream)?.next().ok_or(std::io::ErrorKind::NotFound)?,
        Duration::from_secs(8),
    )?;
    s.set_read_timeout(Some(Duration::from_secs(600)))?;
    let b = body.unwrap_or(&[]);
    let head = format!(
        "{method} {path} HTTP/1.1\r\nHost: {}\r\nAccept: */*\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        ctx.upstream,
        b.len()
    );
    s.write_all(head.as_bytes())?;
    s.write_all(b)?;
    let mut r = BufReader::new(s);
    let mut line = String::new();
    r.read_line(&mut line)?;
    let status: u16 = line.split_whitespace().nth(1).and_then(|c| c.parse().ok()).unwrap_or(502);
    let (mut ctype, mut chunked, mut len) = (String::new(), false, None::<u64>);
    loop {
        let mut h = String::new();
        if r.read_line(&mut h)? == 0 {
            break;
        }
        let h = h.trim_end().to_string();
        if h.is_empty() {
            break;
        }
        if let Some((k, v)) = h.split_once(':') {
            let (k, v) = (k.trim().to_ascii_lowercase(), v.trim());
            match k.as_str() {
                "content-type" => ctype = v.to_string(),
                "transfer-encoding" => chunked = v.to_ascii_lowercase().contains("chunked"),
                "content-length" => len = v.parse().ok(),
                _ => {}
            }
        }
    }
    let body: Box<dyn Read> = if chunked {
        Box::new(ChunkedReader { inner: r, left: 0, done: false })
    } else if let Some(n) = len {
        Box::new(r.take(n))
    } else {
        Box::new(r)
    };
    Ok(UpResp { status, ctype, body })
}

fn read_all(mut r: Box<dyn Read>) -> Vec<u8> {
    let mut v = Vec::new();
    let _ = r.read_to_end(&mut v);
    v
}

// ---------- handlers ----------

/// Horizon version: server/Cargo.toml [package] version, compiled in. Single source of truth.
const HZ_VERSION: &str = env!("CARGO_PKG_VERSION");

/// GET /horizon/version -> {"name":"horizon","version":"X.Y.Z"}
fn serve_version(s: &mut TcpStream) {
    let body = format!("{{\"name\":\"horizon\",\"version\":\"{HZ_VERSION}\"}}\n");
    respond(s, 200, "application/json; charset=utf-8", body.as_bytes())
}

/// Chat page, read from disk on every request; every {{HZ_VERSION}} placeholder becomes the compiled-in version.
fn serve_chat(ctx: &Ctx, s: &mut TcpStream) {
    let p = ctx.home.join("rendered").join("chat.html");
    match fs::read_to_string(&p) {
        Ok(t) => {
            let t = t.replace("{{HZ_VERSION}}", HZ_VERSION);
            respond(s, 200, "text/html; charset=utf-8", t.as_bytes())
        }
        Err(_) => respond(s, 404, "text/plain", b"not found"),
    }
}

fn serve_file(s: &mut TcpStream, root: &Path, rel: &str) {
    let rel = rel.split('?').next().unwrap_or("");
    if rel.split('/').any(|c| c == ".." || c.contains('\\')) {
        return respond(s, 403, "text/plain", b"forbidden");
    }
    let p = root.join(rel.trim_start_matches('/'));
    match fs::read(&p) {
        Ok(b) => respond(s, 200, ctype_for(&p), &b),
        Err(_) => respond(s, 404, "text/plain", b"not found"),
    }
}


fn grok_chat(ctx: &Ctx, s: &mut TcpStream, cfg: &Value, out: Value, injected: bool, stream: bool, prompt_file: &str, page_system_replaced: bool) {
    grok::ensure_key_dir();
    let key = match grok::load_key_from(cfg) {
        Ok(k) => k,
        Err(grok::Error::MissingKey) => {
            return json_resp(
                s,
                503,
                &json!({
                    "error": {
                        "message": grok::Error::MissingKey.public_msg(),
                        "type": "grok_key_missing"
                    }
                }),
            );
        }
        Err(e) => return json_resp(s, 502, &json!({"error": e.public_msg()})),
    };
    let mut out = grok::prepare_remote_with(out, &grok::xai_default_model(cfg));
    if stream && out.get("stream_options").is_none() {
        // plain chat.completions stream: ask xAI for the usage chunk (the /v1/responses path always returns usage)
        out["stream_options"] = json!({"include_usage": true});
    }
    log(&format!(
        "CHAT remote=grok model={} stream={} prompt_file={} page_system_replaced={} system_injected={} messages={}",
        out["model"].as_str().unwrap_or("?"),
        stream,
        prompt_file,
        page_system_replaced,
        injected,
        out["messages"].as_array().map(|a| a.len()).unwrap_or(0)
    ));
    let t0 = std::time::Instant::now();
    let server = xresp::server_tools(cfg);
    if !server.is_empty() && xresp_try(ctx, s, &key, &out, &server, stream) {
        return;
    }
    let mut up = match grok::proxy_chat(&out, &key) {
        Ok(u) => u,
        Err(e) => return json_resp(s, 502, &json!({"error": e.public_msg()})),
    };
    drop(key);
    pipe_chat(ctx, s, up.status, &up.ctype.clone(), &mut *up.body, t0);
}

/// Grok with xAI server-side tools (backends.xai.server_tools) goes through /v1/responses, answered as chat.completions.
/// Returns false (nothing written to the client) when xAI refuses, so the caller falls back to plain chat.completions.
fn xresp_try(ctx: &Ctx, s: &mut TcpStream, key: &str, out: &Value, server: &[String], stream: bool) -> bool {
    let req = xresp::to_responses(out, server);
    let ntools = req["tools"].as_array().map(|a| a.len()).unwrap_or(0);
    let nin = req["input"].as_array().map(|a| a.len()).unwrap_or(0);
    log(&format!("CHAT remote=grok-responses model={} stream={} server_tools={:?} tools_total={} input_items={}", out["model"].as_str().unwrap_or("?"), stream, server, ntools, nin));
    let t0 = std::time::Instant::now();
    let mut up = match grok::proxy_post(xresp::RESPONSES_URL, &req, key, Duration::from_secs(300)) {
        Ok(u) => u,
        Err(_) => {
            log("XRESP request failed; falling back to chat.completions");
            return false;
        }
    };
    let mut raw = Vec::new();
    let _ = up.body.read_to_end(&mut raw);
    let status = up.status;
    drop(up);
    let v: Value = serde_json::from_slice(&raw).unwrap_or(Value::Null);
    if status != 200 || v.is_null() {
        let snip: String = String::from_utf8_lossy(&raw).chars().take(200).collect();
        log(&format!("XRESP status={status}; falling back to chat.completions: {}", snip.replace('\n', " ")));
        return false;
    }
    let (chat_v, summary) = xresp::from_responses(&v, out["model"].as_str().unwrap_or("grok-4.7"));
    log(&format!("XRESP ok {:.1}s {summary}", t0.elapsed().as_secs_f32()));
    log(&format!("GROK usage {} model={} conv={}", xresp::usage_line(&chat_v["usage"], &v["usage"]), out["model"].as_str().unwrap_or("?"), grok::conv_id()));
    let (ctype, bytes) = if stream {
        ("text/event-stream", xresp::chat_to_sse(&chat_v).into_bytes())
    } else {
        ("application/json", chat_v.to_string().into_bytes())
    };
    let mut cur = std::io::Cursor::new(bytes);
    pipe_chat(ctx, s, 200, ctype, &mut cur, t0);
    true
}

fn pipe_chat(ctx: &Ctx, s: &mut TcpStream, status: u16, ctype: &str, body: &mut dyn Read, t0: std::time::Instant) {
    if !ctype.starts_with("text/event-stream") {
        let mut raw = Vec::new();
        let _ = body.read_to_end(&mut raw);
        return match serde_json::from_slice::<Value>(&raw) {
            Ok(v) if status == 200 => {
                let fv = chat::filter_response(v, frame_only(ctx));
                let (spoken, tool_round) = chat::response_speech(&fv);
                json_resp(s, 200, &fv);
                cage_speak(ctx, &spoken, tool_round);
            }
            _ => respond(s, status, "application/json", &raw),
        };
    }
    let head = &format!("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-store\r\nX-Accel-Buffering: no\r\nConnection: close\r\n{}\r\n", promptpick::header_line());
    if s.write_all(head.as_bytes()).is_err() {
        return;
    }
    let _ = s.set_nodelay(true);
    let mut f = chat::SseFilter::new(frame_only(ctx));
    let mut buf = [0u8; 4096];
    let mut carry: Vec<u8> = Vec::new();
    let mut first = true;
    loop {
        let n = match body.read(&mut buf) {
            Ok(0) | Err(_) => break,
            Ok(n) => n,
        };
        carry.extend_from_slice(&buf[..n]);
        let valid = match std::str::from_utf8(&carry) {
            Ok(_) => carry.len(),
            Err(e) => e.valid_up_to(),
        };
        let text = String::from_utf8_lossy(&carry[..valid]).to_string();
        carry.drain(..valid);
        let out = f.push(&text);
        if !out.is_empty() {
            if first {
                first = false;
                log(&format!("CHAT first-bytes ttfb={:.2}s", t0.elapsed().as_secs_f32()));
            }
            if s.write_all(out.as_bytes()).is_err() || s.flush().is_err() {
                return;
            }
        }
    }
    let tail = f.finish();
    let _ = s.write_all(tail.as_bytes());
    log(&format!("CHAT done total={:.2}s", t0.elapsed().as_secs_f32()));
    cage_speak(ctx, f.spoken_text(), f.is_tool_round());
}

// ---------- per-model prompt (xai backend gets backends.xai.system_prompt_file) ----------

/// (prompt text, file name for the log). Read fresh every request; falls back to the shared prompt.
fn xai_prompt(ctx: &Ctx, cfg: &Value) -> (String, String) {
    let rel = grok::xai_str(cfg, "system_prompt_file", "prompts/grok-system.txt");
    let safe = !rel.split('/').any(|c| c == "..");
    if safe {
        if let Ok(t) = fs::read_to_string(ctx.home.join(rel.trim_start_matches('/'))) {
            if !t.trim().is_empty() {
                let name = Path::new(&rel).file_name().and_then(|n| n.to_str()).unwrap_or(&rel).to_string();
                let models = grok::xai_model_ids(cfg);
                let (caps, n) = mediactx::caps_block(cfg, &|k, d| grok::xai_str(cfg, k, d), &models);
                return (format!("{}{}", t.trim_end(), caps), format!("{name}+caps={n}"));
            }
        }
    }
    (prompt(ctx), "horizon-system.txt(fallback)".to_string())
}

/// Drop every system message the page sent (its saved profile is the shared Qwen prompt). Returns whether any was dropped.
fn strip_system(body: &mut Value) -> bool {
    if let Some(Value::Array(msgs)) = body.get_mut("messages") {
        let before = msgs.len();
        msgs.retain(|m| m.get("role").and_then(|r| r.as_str()) != Some("system"));
        return msgs.len() != before;
    }
    false
}

// ---------- Grok media: /image and /video (server-side only) ----------

fn html_esc(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;").replace('\'', "&#39;")
}

const MIASMA_BOX: &str = "border:2px solid #78824b;border-radius:2px;background:#222222;color:#c2c2b0;padding:8px;max-width:640px;";
const MIASMA_CAP: &str = "font-family:'JetBrains Mono',ui-monospace,monospace;font-size:11px;line-height:1.4;color:#c2c2b0;margin-top:6px;";

fn media_html(kind: &str, m: &grok::Media, prompt: &str) -> String {
    let url = format!("/horizon/media/{}", m.file);
    let media = if kind == "image" {
        format!("<img src=\"{url}\" alt=\"{}\" style=\"display:block;max-width:100%;height:auto;border:2px solid #c2c2b0;border-radius:2px;\">", html_esc(prompt))
    } else {
        format!("<video src=\"{url}\" controls loop muted playsinline preload=\"metadata\" style=\"display:block;max-width:100%;border:2px solid #c2c2b0;border-radius:2px;background:#222222;\"></video>")
    };
    format!(
        "<div class=\"hz-media\" style=\"{MIASMA_BOX}\">{media}<div style=\"{MIASMA_CAP}\">{} · {} · {:.0}s · xAI cloud → saved locally: <a href=\"{url}\" target=\"_blank\" style=\"color:#78824b;\">media/{}</a></div><div style=\"{MIASMA_CAP}opacity:0.8;\">{}</div></div>",
        kind,
        html_esc(&m.model),
        m.secs,
        html_esc(&m.file),
        html_esc(prompt)
    )
}

fn media_error_html(kind: &str, err: &str) -> String {
    format!("<div class=\"hz-media\" style=\"{MIASMA_BOX}\"><div style=\"{MIASMA_CAP}margin-top:0;\">Grok {kind} failed: {}</div></div>", html_esc(err))
}

fn video_params(cfg: &Value, req: &Value) -> (String, u64, String, Duration) {
    let model = req.get("model").and_then(|m| m.as_str()).filter(|m| m.starts_with("grok-imagine-video")).map(String::from)
        .unwrap_or_else(|| grok::xai_str(cfg, "video_model", "grok-imagine-video-1.5-lite"));
    let dflt = cfg.pointer("/backends/xai/video_duration").and_then(|v| v.as_u64()).unwrap_or(3);
    let duration = req.get("duration").and_then(|v| v.as_u64()).unwrap_or(dflt).clamp(1, 8);
    let res = req.get("resolution").and_then(|v| v.as_str()).filter(|r| *r == "480p" || *r == "720p").map(String::from)
        .unwrap_or_else(|| grok::xai_str(cfg, "video_resolution", "480p"));
    let secs = cfg.pointer("/backends/xai/video_timeout_secs").and_then(|v| v.as_u64()).unwrap_or(300).clamp(30, 900);
    (model, duration, res, Duration::from_secs(secs))
}

/// Runs one media job. `tick` is called while a video is pending.
fn run_media(ctx: &Ctx, cfg: &Value, kind: &str, prompt: &str, req: &Value, tick: &mut dyn FnMut(&str), image: Option<&Path>) -> Result<grok::Media, String> {
    if prompt.trim().is_empty() {
        return Err(format!("usage: /{kind} <what to make>"));
    }
    if prompt.len() > 4000 {
        return Err("prompt too long (max 4000 chars)".into());
    }
    let key = grok::load_key_from(cfg).map_err(|e| e.public_msg().to_string())?;
    let dir = ctx.home.join("media");
    if kind == "image" {
        let model = grok::xai_str(cfg, "image_model", "grok-imagine-image-2.0");
        log(&format!("GROK image start model={model} prompt_chars={}", prompt.chars().count()));
        let r = grok::generate_image(&key, &model, prompt, &dir);
        drop(key);
        match &r {
            Ok(m) => log(&format!("GROK image done file=media/{} secs={:.1}", m.file, m.secs)),
            Err(e) => log(&format!("GROK image failed: {e}")),
        }
        r
    } else {
        let (model, duration, res, timeout) = video_params(cfg, req);
        let data_uri = image.and_then(|p| {
            let bytes = fs::read(p).ok()?;
            let ext = p.extension().and_then(|e| e.to_str()).unwrap_or("jpg").to_ascii_lowercase();
            let mime = match ext.as_str() { "png" => "image/png", "webp" => "image/webp", _ => "image/jpeg" };
            Some(format!("data:{mime};base64,{}", grok::b64_encode(&bytes)))
        });
        if image.is_some() && data_uri.is_none() {
            return Err("source image could not be read".into());
        }
        log(&format!("GROK video start model={model} duration={duration}s resolution={res} image_to_video={} prompt_chars={}", data_uri.is_some(), prompt.chars().count()));
        let r = grok::generate_video(&key, &model, prompt, duration, &res, &dir, timeout, tick, &|m: &str| log(m), data_uri.as_deref());
        drop(key);
        match &r {
            Ok(m) => log(&format!("GROK video done file=media/{} secs={:.1}", m.file, m.secs)),
            Err(e) => log(&format!("GROK video failed: {e}")),
        }
        r
    }
}

/// POST /horizon/grok/image | /horizon/grok/video  {"prompt": "...", ["duration", "resolution"]}
fn grok_media_endpoint(ctx: &Ctx, s: &mut TcpStream, req: &Req, kind: &str) {
    let Ok(body) = serde_json::from_slice::<Value>(&req.body) else {
        return json_resp(s, 400, &json!({"error": "invalid json"}));
    };
    let prompt = body.get("prompt").and_then(|p| p.as_str()).unwrap_or("").trim().to_string();
    let cfg = config(ctx);
    let img = body.get("image_file").and_then(|f| f.as_str()).and_then(|f| mediactx::resolve_image(&ctx.home.join("media"), f));
    match run_media(ctx, &cfg, kind, &prompt, &body, &mut |_| {}, img.as_deref()) {
        Ok(m) => json_resp(
            s,
            200,
            &json!({"ok": true, "kind": kind, "url": format!("/horizon/media/{}", m.file), "file": m.file, "model": m.model, "seconds": m.secs, "html": media_html(kind, &m, &prompt)}),
        ),
        Err(e) => json_resp(s, 502, &json!({"ok": false, "error": e})),
    }
}

fn sse_chunk(model: &str, content: Option<&str>, finish: Option<&str>) -> String {
    let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    let delta = match content {
        Some(c) => json!({"role": "assistant", "content": c}),
        None => json!({}),
    };
    format!(
        "data: {}\n\n",
        json!({"id": format!("hz-media-{t}"), "object": "chat.completion.chunk", "created": t, "model": model, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})
    )
}

/// /image or /video typed in the chat with a Grok model selected: answer with the media inline.
fn grok_media_chat(ctx: &Ctx, s: &mut TcpStream, cfg: &Value, route: mediactx::Route, stream: bool, model: &str) {
    let kind = route.kind;
    log(&format!("CHAT remote=grok media={kind} stream={stream}"));
    log(&format!(
        "GROK media kind={kind} intent={} src_image={} context_from={} context_prepended={}",
        route.intent.unwrap_or("none"),
        route.image.as_ref().map(|(n, _)| n.as_str()).unwrap_or("none"),
        route.context_from.as_deref().unwrap_or("none"),
        route.context_from.is_some()
    ));
    let prompt = route.raw_prompt.clone();
    let send = route.prompt.clone();
    let img = route.image.as_ref().map(|(_, p)| p.clone());
    if stream {
        let head = &format!("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-store\r\nX-Accel-Buffering: no\r\nConnection: close\r\n{}\r\n", promptpick::header_line());
        if s.write_all(head.as_bytes()).is_err() {
            return;
        }
        let _ = s.set_nodelay(true);
        let _ = s.write_all(b": horizon media job started\n\n");
        let mut sc = s.try_clone().ok();
        let mut tick = |st: &str| {
            if let Some(w) = sc.as_mut() {
                let _ = w.write_all(format!(": {st}\n\n").as_bytes());
                let _ = w.flush();
            }
        };
        let html = match run_media(ctx, cfg, kind, &send, &json!({}), &mut tick, img.as_deref()) {
            Ok(m) => media_html(kind, &m, &prompt),
            Err(e) => media_error_html(kind, &e),
        };
        let _ = s.write_all(sse_chunk(model, Some(&html), None).as_bytes());
        let _ = s.write_all(sse_chunk(model, None, Some("stop")).as_bytes());
        let _ = s.write_all(b"data: [DONE]\n\n");
        let _ = s.flush();
    } else {
        let html = match run_media(ctx, cfg, kind, &send, &json!({}), &mut |_| {}, img.as_deref()) {
            Ok(m) => media_html(kind, &m, &prompt),
            Err(e) => media_error_html(kind, &e),
        };
        json_resp(
            s,
            200,
            &json!({"id": "hz-media", "object": "chat.completion", "model": model, "choices": [{"index": 0, "message": {"role": "assistant", "content": html}, "finish_reason": "stop"}]}),
        );
    }
}

// ---------- /diagram: Archify (see diagram.rs) ----------

/// Accumulate the text of an OpenAI-style reply (SSE deltas, or one JSON body).
fn read_sse(status: u16, ctype: &str, body: &mut dyn Read, tick: &mut dyn FnMut()) -> Result<String, String> {
    if status != 200 {
        let mut raw = Vec::new();
        let _ = Read::take(&mut *body, 2000).read_to_end(&mut raw);
        let why = String::from_utf8_lossy(&raw).replace('\n', " ");
        return Err(format!("model returned HTTP {status}: {}", why.chars().take(160).collect::<String>()));
    }
    if !ctype.starts_with("text/event-stream") {
        let mut raw = Vec::new();
        let _ = Read::take(&mut *body, 4 << 20).read_to_end(&mut raw);
        let v: Value = serde_json::from_slice(&raw).map_err(|_| "model reply was not JSON".to_string())?;
        return v.pointer("/choices/0/message/content").and_then(|c| c.as_str()).map(String::from).ok_or_else(|| "model reply had no text".to_string());
    }
    let t0 = std::time::Instant::now();
    let mut r = BufReader::new(body);
    let (mut out, mut line) = (String::new(), String::new());
    loop {
        line.clear();
        match r.read_line(&mut line) {
            Ok(0) | Err(_) => break,
            Ok(_) => {}
        }
        tick();
        if t0.elapsed() > Duration::from_secs(300) {
            return Err("model took longer than 300 s".into());
        }
        let Some(d) = line.trim().strip_prefix("data:") else { continue };
        let d = d.trim();
        if d == "[DONE]" {
            break;
        }
        if let Ok(v) = serde_json::from_str::<Value>(d) {
            if let Some(c) = v.pointer("/choices/0/delta/content").and_then(|c| c.as_str()) {
                out.push_str(c);
                if out.len() > 400_000 {
                    break;
                }
            }
        }
    }
    if out.trim().is_empty() {
        Err("the model returned no text".into())
    } else {
        Ok(out)
    }
}

/// One chat round to the model the request targets: Grok through grok.rs (key never leaves grok.rs), anything else
/// to the Qwen upstream with thinking off. Streams so the headers arrive at once.
fn llm_collect(ctx: &Ctx, cfg: &Value, model: &str, msgs: &[Value], tick: &mut dyn FnMut()) -> Result<String, String> {
    if grok::is_xai(model) {
        grok::ensure_key_dir();
        let key = grok::load_key_from(cfg).map_err(|e| e.public_msg().to_string())?;
        let body = grok::prepare_remote_with(json!({"model": model, "messages": msgs, "stream": true, "temperature": 0.2}), &grok::xai_default_model(cfg));
        let mut up = grok::proxy_chat(&body, &key).map_err(|e| e.public_msg().to_string())?;
        drop(key);
        let ct = up.ctype.clone();
        read_sse(up.status, &ct, &mut *up.body, tick)
    } else {
        let body = json!({"model": model, "messages": msgs, "stream": true, "temperature": 0.2, "max_tokens": 6000, "chat_template_kwargs": {"enable_thinking": false}});
        let mut up = upstream(ctx, "POST", "/v1/chat/completions", Some(body.to_string().as_bytes())).map_err(|e| format!("upstream: {e}"))?;
        let ct = up.ctype.clone();
        read_sse(up.status, &ct, &mut *up.body, tick)
    }
}

fn diagram_html(o: &diagram::Outcome, model: &str, secs: f32) -> String {
    let url = format!("/horizon/media/{}", o.file);
    format!(
        "<div class=\"hz-media hz-diagram\" style=\"{MIASMA_BOX}\"><div style=\"{MIASMA_CAP}margin-top:0;\"><strong>{}</strong></div><div style=\"{MIASMA_CAP}\">{}</div><div style=\"{MIASMA_CAP}\"><a href=\"{url}\" target=\"_blank\" rel=\"noopener\" style=\"color:#78824b;\">Open interactive diagram &#8599;</a></div><div style=\"{MIASMA_CAP}opacity:0.8;\">diagram &middot; {} &middot; {} &middot; {:.0}s &middot; Archify, rendered on this machine &middot; saved locally: media/{}</div></div>",
        html_esc(&o.title),
        html_esc(&o.summary),
        o.kind,
        html_esc(model),
        secs,
        html_esc(&o.file)
    )
}

fn diagram_error_html(err: &str) -> String {
    format!("<div class=\"hz-media\" style=\"{MIASMA_BOX}\"><div style=\"{MIASMA_CAP}margin-top:0;\">Diagram failed: {}</div></div>", html_esc(err))
}

/// /diagram typed in the chat (any model): the selected model writes the Archify spec, Archify renders it.
fn diagram_chat(ctx: &Ctx, s: &mut TcpStream, cfg: &Value, desc: &str, stream: bool, model: &str) {
    log(&format!("CHAT model={model} diagram stream={stream} desc_chars={}", desc.chars().count()));
    let t0 = std::time::Instant::now();
    let mut sc = if stream { s.try_clone().ok() } else { None };
    if stream {
        let head = &format!("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-store\r\nX-Accel-Buffering: no\r\nConnection: close\r\n{}\r\n", promptpick::header_line());
        if s.write_all(head.as_bytes()).is_err() {
            return;
        }
        let _ = s.set_nodelay(true);
        let _ = s.write_all(b": horizon diagram job started\n\n");
    }
    let mut last = std::time::Instant::now();
    let mut tick = || {
        if last.elapsed() > Duration::from_secs(3) {
            last = std::time::Instant::now();
            if let Some(w) = sc.as_mut() {
                let _ = w.write_all(b": working\n\n");
                let _ = w.flush();
            }
        }
    };
    let res = {
        let mut ask = |msgs: &[Value]| llm_collect(ctx, cfg, model, msgs, &mut tick);
        diagram::generate(&ctx.home, cfg, desc, &mut ask)
    };
    let ms = t0.elapsed().as_millis();
    let html = match res {
        Ok(o) => {
            log(&format!("ARCHIFY diagram ok ms={ms} file=media/{} err=none", o.file));
            diagram_html(&o, model, ms as f32 / 1000.0)
        }
        Err(e) => {
            log(&format!("ARCHIFY diagram fail ms={ms} file=none err={}", e.replace('\n', " ").chars().take(200).collect::<String>()));
            diagram_error_html(&e)
        }
    };
    if stream {
        let _ = s.write_all(sse_chunk(model, Some(&html), None).as_bytes());
        let _ = s.write_all(sse_chunk(model, None, Some("stop")).as_bytes());
        let _ = s.write_all(b"data: [DONE]\n\n");
        let _ = s.flush();
    } else {
        json_resp(
            s,
            200,
            &json!({"id": "hz-diagram", "object": "chat.completion", "model": model, "choices": [{"index": 0, "message": {"role": "assistant", "content": html}, "finish_reason": "stop"}]}),
        );
    }
}

fn help_html(populated: bool) -> String {
    let link = |href: &str, text: &str| format!("<div style=\"{MIASMA_CAP}\"><a href=\"{href}\" target=\"_blank\" rel=\"noopener\" style=\"color:#78824b;\">{text} &#8599;</a></div>");
    if populated {
        format!(
            "<div class=\"hz-media hz-help\" style=\"{MIASMA_BOX}\"><div style=\"{MIASMA_CAP}margin-top:0;\"><strong>Horizon help</strong></div><div style=\"{MIASMA_CAP}\">Horizon help is ready: the reference wiki and the architecture diagram.</div>{}{}</div>",
            link("/horizon/help", "Open reference wiki"),
            link("/horizon/media/horizon-help-arch.html", "Open architecture diagram")
        )
    } else {
        format!(
            "<div class=\"hz-media hz-help\" style=\"{MIASMA_BOX}\"><div style=\"{MIASMA_CAP}margin-top:0;\"><strong>Horizon help</strong></div><div style=\"{MIASMA_CAP}\">Horizon help isn't populated yet. The reference wiki and architecture diagram will appear here once they're generated.</div>{}</div>",
            link("/horizon/help", "Open Horizon help")
        )
    }
}

/// Buttons for the /help card, read on every /help from media/help-links.json: {"links":[{"label":..,"href":..}]}.
/// Falls back to the original two links if the file is missing, unreadable or has no valid entry.
fn help_links(home: &std::path::Path) -> Vec<(String, String)> {
    let default = vec![
        ("Open reference wiki".to_string(), "/horizon/help".to_string()),
        ("Open architecture diagram".to_string(), "/horizon/media/horizon-help-arch.html".to_string()),
    ];
    let raw = match fs::read_to_string(home.join("media").join("help-links.json")) {
        Ok(r) => r,
        Err(_) => return default,
    };
    let v: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(e) => {
            log(&format!("HELP links parse error: {e}"));
            return default;
        }
    };
    let bad = |t: &str| t.is_empty() || t.len() > 300 || t.chars().any(|c| matches!(c, '"' | '<' | '>' | '\'' | '`' | '\\'));
    let mut out = Vec::new();
    if let Some(arr) = v.get("links").and_then(|a| a.as_array()) {
        for it in arr.iter().take(12) {
            let label = it.get("label").and_then(|x| x.as_str()).unwrap_or("").trim();
            let href = it.get("href").and_then(|x| x.as_str()).unwrap_or("").trim();
            let ok_href = href.starts_with('/') || href.starts_with("http://") || href.starts_with("https://");
            if bad(label) || label.len() > 80 || bad(href) || !ok_href {
                log(&format!("HELP links skipped an entry label_len={} href_len={}", label.len(), href.len()));
                continue;
            }
            out.push((label.to_string(), href.to_string()));
        }
    }
    if out.is_empty() { default } else { out }
}

fn help_html_links(populated: bool, links: &[(String, String)]) -> String {
    if !populated {
        return help_html(false);
    }
    let link = |href: &str, text: &str| format!("<div style=\"{MIASMA_CAP}\"><a href=\"{href}\" target=\"_blank\" rel=\"noopener\" style=\"color:#78824b;\">{text} &#8599;</a></div>");
    let buttons: String = links.iter().map(|(t, h)| link(h, t)).collect();
    format!(
        "<div class=\"hz-media hz-help\" style=\"{MIASMA_BOX}\"><div style=\"{MIASMA_CAP}margin-top:0;\"><strong>Horizon help</strong></div><div style=\"{MIASMA_CAP}\">Horizon help is ready.</div>{buttons}</div>"
    )
}

/// /help typed in the chat (any model): no model call; reply with a Horizon frame card and an Open link.
fn help_chat(ctx: &Ctx, s: &mut TcpStream, stream: bool, model: &str) {
    let placeholder = !help::populated(&ctx.home);
    log(&format!("HELP served placeholder={placeholder}"));
    let html = help_html_links(!placeholder, &help_links(&ctx.home));
    if stream {
        let head = &format!("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-store\r\nX-Accel-Buffering: no\r\nConnection: close\r\n{}\r\n", promptpick::header_line());
        if s.write_all(head.as_bytes()).is_err() {
            return;
        }
        let _ = s.set_nodelay(true);
        let _ = s.write_all(sse_chunk(model, Some(&html), None).as_bytes());
        let _ = s.write_all(sse_chunk(model, None, Some("stop")).as_bytes());
        let _ = s.write_all(b"data: [DONE]\n\n");
        let _ = s.flush();
    } else {
        json_resp(
            s,
            200,
            &json!({"id": "hz-help", "object": "chat.completion", "model": model, "choices": [{"index": 0, "message": {"role": "assistant", "content": html}, "finish_reason": "stop"}]}),
        );
    }
}

fn serve_help(ctx: &Ctx, s: &mut TcpStream) {
    let path = ctx.home.join("media").join("horizon-help.html");
    let body = match fs::read(&path) {
        Ok(b) if !b.is_empty() => b,
        _ => help::placeholder_page().into_bytes(),
    };
    respond_h(s, 200, "text/html; charset=utf-8", &format!("Content-Security-Policy: {}\r\n", diagram::CSP), &body)
}

fn serve_media(ctx: &Ctx, s: &mut TcpStream, rel: &str) {
    if rel.is_empty() || rel.starts_with('.') || rel.contains('/') {
        return respond(s, 404, "text/plain", b"not found");
    }
    let clean = rel.split('?').next().unwrap_or("");
    if clean.ends_with(".html") && !clean.contains('\\') && !clean.contains("..") {
        // Generated viewers (Archify) need inline scripts but nothing else: pin that with a CSP header.
        return match fs::read(ctx.home.join("media").join(clean)) {
            Ok(b) => respond_h(s, 200, "text/html; charset=utf-8", &format!("Content-Security-Policy: {}\r\n", diagram::CSP), &b),
            Err(_) => respond(s, 404, "text/plain", b"not found"),
        };
    }
    serve_file(s, &ctx.home.join("media"), rel)
}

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
    let files = promptpick::list(&ctx.home);
    let descriptions = prompt_descriptions(&cfg, &files);
    let emojis = newprompt::prompt_emojis(&cfg, &files);
    let names = promptpick::names(&cfg, &files);
    let models = newprompt::prompt_models(&cfg, &files);
    json_resp(s, 200, &json!({"files": files, "defaults": {"local": "horizon-system.txt", "xai": xai}, "descriptions": descriptions, "emojis": emojis, "names": names, "default_model": default_model(ctx), "models": models}));
}

/// horizon.json "prompt_descriptions": {"<prompt file>": "<description>"}; only entries for offered files with a non-empty string.
fn prompt_descriptions(cfg: &Value, files: &[String]) -> Value {
    let mut out = serde_json::Map::new();
    if let Some(obj) = cfg.get("prompt_descriptions").and_then(|v| v.as_object()) {
        for f in files {
            if let Some(d) = obj.get(f).and_then(|v| v.as_str()).map(str::trim).filter(|d| !d.is_empty()) {
                out.insert(f.clone(), Value::String(d.to_string()));
            }
        }
    }
    Value::Object(out)
}

#[cfg(test)]
mod prompt_description_tests {
    use super::*;
    #[test]
    fn prompt_description_lookup() {
        let cfg = json!({"prompt_descriptions": {"horizon-system.txt": "general chat", "grok-system.txt": "general chat",
                                                 "gone.txt": "old", "blank.txt": "  ", "num.txt": 3}});
        let files: Vec<String> = ["horizon-system.txt", "grok-system.txt", "blank.txt", "num.txt", "horizon-docs-rules.txt"].iter().map(|s| s.to_string()).collect();
        let d = prompt_descriptions(&cfg, &files);
        assert_eq!(d["horizon-system.txt"], "general chat");
        assert_eq!(d["grok-system.txt"], "general chat");
        assert!(d.get("gone.txt").is_none(), "not an offered file");
        assert!(d.get("blank.txt").is_none(), "blank description ignored");
        assert!(d.get("num.txt").is_none(), "non-string ignored");
        assert!(d.get("horizon-docs-rules.txt").is_none(), "no description configured");
        assert_eq!(prompt_descriptions(&json!({}), &files), json!({}));
    }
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

fn chat_completions(ctx: &Ctx, s: &mut TcpStream, req: &Req) {
    let Ok(body) = serde_json::from_slice::<Value>(&req.body) else {
        return json_resp(s, 400, &json!({"error":"invalid json"}));
    };
    // Body size guard: base64 screenshots can be tens of MB; reject early with a clean 413.
    const CHAT_MAX_BODY: usize = 32 * 1024 * 1024;
    if req.body.len() > CHAT_MAX_BODY {
        log(&format!("CHAT 413 body={} bytes limit={CHAT_MAX_BODY}", req.body.len()));
        return json_resp(s, 413, &json!({"error": format!("request body too large: {} bytes, limit {}", req.body.len(), CHAT_MAX_BODY)}));
    }
    let stream = body.get("stream").and_then(|v| v.as_bool()).unwrap_or(false);
    let req_model = body.get("model").and_then(|m| m.as_str()).filter(|m| !m.is_empty()).map(String::from).unwrap_or_else(|| default_model(ctx));
    let mut body = body;
    let hp = body.as_object_mut().and_then(|o| o.remove("horizon_prompt"));
    let hw = body.as_object_mut().and_then(|o| o.remove("horizon_workflow"));
    // HD-79: horizon_agent (agents/<slug>/agent.md) wins over horizon_prompt; unknown or invalid falls back to the prompt files.
    let ha = body.as_object_mut().and_then(|o| o.remove("horizon_agent"));
    let agent = agents::requested(ha.as_ref()).and_then(|slug| {
        let a = agents::find(&ctx.home, &slug);
        if a.is_none() {
            log(&format!("AGENT {slug:?} not found or invalid in agents/; using the prompt files"));
        }
        a
    });
    // Leia router: remember which conversation this tool-carrying request belongs to and what Leia loaded in it so far.
    if body.get("tools").and_then(|t| t.as_array()).map(|a| !a.is_empty()).unwrap_or(false) {
        lazytools::note_conversation(&body["messages"]);
    }
    // HD-70: /newbot and /deletebot (server cards, no model call); checked before /newprompt so the two never overlap.
    if let Some((kind, html)) = skills::route(&body, &ctx.home, &|m| skills_model(ctx, m)) {
        log(&format!("SKILLS chat {kind}"));
        return newprompt_reply(s, stream, &req_model, &html);
    }
    if let Some(step) = newprompt::route(&body, &ctx.home) {
        return newprompt_chat(ctx, s, step, stream, &req_model);
    }
    if help::route(&body).is_some() {
        return help_chat(ctx, s, stream, &req_model);
    }
    if let Some(desc) = diagram::route(&body) {
        let cfg = config(ctx);
        return diagram_chat(ctx, s, &cfg, &desc, stream, &req_model);
    }
    if grok::is_xai(&req_model) {
        // Grok gets its own prompt file (read fresh each request), replacing the page's shared Qwen system prompt.
        let cfg = config(ctx);
        let mut body = body;
        if let Some(route) = mediactx::route(&body, &ctx.home.join("media")) {
            return grok_media_chat(ctx, s, &cfg, route, stream, &req_model);
        }
        let (gpr, gfile, gname) = match &agent {
            Some(a) => {
                let models = grok::xai_model_ids(&cfg);
                let (caps, n) = mediactx::caps_block(&cfg, &|k, d| grok::xai_str(&cfg, k, d), &models);
                agents::set_used(a);
                let text = format!("{}{}", a.body.trim_end(), caps);
                (promptpick::apply_label_named(&cfg, &text, &a.display(), &a.slug), format!("agent:{}+caps={n}", a.slug), format!("agent:{}", a.slug))
            }
            None => {
                let (p, f, n) = xai_prompt_choice(ctx, &cfg, hp.as_ref());
                promptpick::set_used(&n);
                (promptpick::apply_label(&cfg, &p, &n), f, n)
            }
        };
        log(&format!("PROMPT used={gname} backend=xai requested={:?} workflow_ignored={}", promptpick::requested(hp.as_ref()).0, hw.is_some()));
        let replaced = strip_system(&mut body);
        let (mut out, injected) = chat::prepare_request(body, &gpr, &req_model);
        let conv = leia_shape_grok(ctx, &cfg, &mut out);
        grok::set_conv_id(&conv);
        return grok_chat(ctx, s, &cfg, out, injected, stream, &gfile, replaced);
    }
    let (pr, pname) = match &agent {
        Some(a) => {
            agents::set_used(a);
            (promptpick::apply_label_named(&config(ctx), &a.body, &a.display(), &a.slug), format!("agent:{}", a.slug))
        }
        None => {
            let (p, n) = qwen_prompt_choice(ctx, hp.as_ref());
            promptpick::set_used(&n);
            (promptpick::apply_label(&config(ctx), &p, &n), n)
        }
    };
    log(&format!("PROMPT used={pname} backend=local requested={:?}", promptpick::requested(hp.as_ref()).0));
    let (pr, wname) = attach_workflow(ctx, pr, hw.as_ref());
    let mut body = body;
    strip_system(&mut body);
    let (mut out, injected) = chat::prepare_request(body, &pr, &default_model(ctx));
    // Leia: Qwen sees the prompt's tool catalog plus full schemas only for Leia, always-on and loaded tools.
    if mcp::local_permitted(lazytools::LEIA, mcp_narrow(ctx).as_deref()) {
        let t_cat = std::time::Instant::now();
        let (blk, srcs) = lazytools::catalog_block(&out["tools"], &pr);
        if lazytools::inject_catalog(&mut out, &blk) {
            log(&format!("LEIA catalog auto_lines={} prompt_lines={} us={}", srcs.iter().filter(|x| x.1 == "auto").count(), srcs.iter().filter(|x| x.1 == "prompt").count(), t_cat.elapsed().as_micros()));
        }
        // HD-70: SKILLS catalog (media/leia/skill-index.md) for Leia's skill mode; only when the request carries tools.
        if out.get("tools").and_then(|t| t.as_array()).map(|a| !a.is_empty()).unwrap_or(false) {
            let (sblk, sn) = skills::catalog_block(&ctx.home);
            if lazytools::inject_catalog(&mut out, &sblk) {
                log(&format!("LEIA skills catalog lines={sn}"));
            }
        }
        if let Some((full, sent, exp)) = lazytools::trim(&mut out) {
            log(&format!("LEIA tools full_bytes={full} sent_bytes={sent} expanded={exp:?}"));
        }
    }
    if let Some(w) = &wname {
        workflow::leia_note(&mut out, lazytools::LEIA);
        log(&format!("WORKFLOW routing note on Leia for {w}"));
    }
    let roles: Vec<String> = out["messages"]
        .as_array()
        .map(|a| {
            a.iter()
                .map(|m| {
                    let c = match &m["content"] {
                        Value::String(s) => s.len(),
                        other => other.to_string().len(),
                    };
                    format!("{}:{}", m["role"].as_str().unwrap_or("?"), c)
                })
                .collect()
        })
        .unwrap_or_default();
    let sys0 = out["messages"][0]["content"].as_str().unwrap_or("");
    log(&format!(
        "CHAT model={} stream={} thinking={} images={} prompt_file=horizon-system.txt system_injected={} system_matches_horizon_prompt={} messages=[{}]",
        out["model"].as_str().unwrap_or("?"),
        stream,
        out["chat_template_kwargs"]["enable_thinking"],
        chat::count_image_parts(&out),
        injected,
        !pr.is_empty() && sys0 == pr,
        roles.join(",")
    ));
    let t0 = std::time::Instant::now();
    let mut up = match upstream(ctx, "POST", "/v1/chat/completions", Some(out.to_string().as_bytes())) {
        Ok(u) => u,
        Err(e) => return json_resp(s, 502, &json!({"error": format!("upstream: {e}")})),
    };
    pipe_chat(ctx, s, up.status, &up.ctype.clone(), &mut *up.body, t0);
}

// ---------- local stdio MCP servers (horizon.json mcp_local_servers) ----------
// Each call spawns the server, does initialize + one request over newline-delimited JSON-RPC, then ends it.
static LOCAL_TOOLS: Mutex<Option<Vec<(String, Value)>>> = Mutex::new(None);

fn local_servers(ctx: &Ctx) -> Vec<(String, Value)> {
    config(ctx)
        .get("mcp_local_servers")
        .and_then(|v| v.as_object())
        .map(|o| {
            o.iter()
                .filter(|(k, v)| !k.is_empty() && !k.contains("__") && v.get("command").and_then(|c| c.as_str()).is_some())
                .map(|(k, v)| (k.clone(), v.clone()))
                .collect()
        })
        .unwrap_or_default()
}

fn local_rpc(ctx: &Ctx, spec: &Value, method: &str, params: Value, timeout: Duration) -> Result<Value, String> {
    use std::process::{Command, Stdio};
    use std::sync::mpsc;
    let cmd = spec["command"].as_str().ok_or_else(|| "no command".to_string())?;
    let args: Vec<String> = spec
        .get("args")
        .and_then(|a| a.as_array())
        .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
        .unwrap_or_default();
    let mut c = Command::new(cmd);
    c.args(&args).current_dir(&ctx.home).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::inherit());
    if let Some(env) = spec.get("env").and_then(|e| e.as_object()) {
        for (k, v) in env {
            if let Some(v) = v.as_str() {
                c.env(k, v);
            }
        }
    }
    let mut child = c.spawn().map_err(|e| format!("spawn {cmd}: {e}"))?;
    let mut stdin = child.stdin.take().ok_or_else(|| "no stdin".to_string())?;
    let stdout = child.stdout.take().ok_or_else(|| "no stdout".to_string())?;
    let (tx, rx) = mpsc::channel::<String>();
    std::thread::spawn(move || {
        for line in BufReader::new(stdout).lines() {
            match line {
                Ok(l) => {
                    if tx.send(l).is_err() {
                        break;
                    }
                }
                Err(_) => break,
            }
        }
    });
    let init = json!({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"horizon","version":"0.1"}}});
    let notif = json!({"jsonrpc":"2.0","method":"notifications/initialized"});
    let req = json!({"jsonrpc":"2.0","id":2,"method":method,"params":params});
    let payload = format!("{init}\n{notif}\n{req}\n");
    let res = (|| {
        stdin.write_all(payload.as_bytes()).map_err(|e| format!("write: {e}"))?;
        let _ = stdin.flush();
        let deadline = std::time::Instant::now() + timeout;
        loop {
            let left = deadline.saturating_duration_since(std::time::Instant::now());
            if left.is_zero() {
                return Err("local MCP timed out".to_string());
            }
            let line = rx.recv_timeout(left).map_err(|_| "local MCP timed out or exited".to_string())?;
            let Ok(v) = serde_json::from_str::<Value>(&line) else { continue };
            if v.get("id") == Some(&json!(2)) {
                if let Some(e) = v.get("error") {
                    return Err(format!("local MCP error: {e}"));
                }
                return Ok(v.get("result").cloned().unwrap_or(Value::Null));
            }
        }
    })();
    drop(stdin);
    let end = std::time::Instant::now() + Duration::from_secs(3);
    loop {
        match child.try_wait() {
            Ok(Some(_)) => break,
            _ if std::time::Instant::now() >= end => {
                let _ = child.kill();
                let _ = child.wait();
                break;
            }
            _ => std::thread::sleep(Duration::from_millis(50)),
        }
    }
    res
}

/// (server, tool) pairs from every configured local server; cached after the first complete listing.
fn local_tools(ctx: &Ctx) -> Vec<(String, Value)> {
    if let Some(v) = LOCAL_TOOLS.lock().unwrap_or_else(|e| e.into_inner()).as_ref() {
        return v.clone();
    }
    let mut out = Vec::new();
    let mut ok = true;
    for (name, spec) in local_servers(ctx) {
        match local_rpc(ctx, &spec, "tools/list", json!({}), Duration::from_secs(20)) {
            Ok(r) => {
                for t in r.get("tools").and_then(|t| t.as_array()).cloned().unwrap_or_default() {
                    if t.is_object() {
                        out.push((name.clone(), t));
                    }
                }
            }
            Err(e) => {
                ok = false;
                log(&format!("MCP local {name} tools/list failed: {e}"));
            }
        }
    }
    if ok {
        *LOCAL_TOOLS.lock().unwrap_or_else(|e| e.into_inner()) = Some(out.clone());
    }
    out
}

fn mcp_tools(ctx: &Ctx, s: &mut TcpStream) {
    json_resp(s, 200, &tools_listing(ctx));
}

/// The filtered tool listing (Studio passthrough + local + native), as GET /v1/mcp/tools returns it.
fn tools_listing(ctx: &Ctx) -> Value {
    if !mcp_on(ctx) {
        return json!({"tools": []});
    }
    let narrow = mcp_narrow(ctx);
    let mut v = match upstream(ctx, "GET", "/v1/mcp/tools", None) {
        Ok(u) if u.status == 200 => {
            let raw: Value = serde_json::from_slice(&read_all(u.body)).unwrap_or(json!({}));
            mcp::filter_tools_list(&raw, narrow.as_deref())
        }
        _ => json!({"tools": []}),
    };
    // Local tools: allowed ones join "tools"; the rest are listed separately so clients never offer them.
    let mut disabled = Vec::new();
    for (server, t) in local_tools(ctx) {
        let Some(n) = t.get("name").and_then(|n| n.as_str()) else { continue };
        let full = format!("{server}__{n}");
        let allowed = mcp::local_permitted(&full, narrow.as_deref());
        let mut t2 = t.clone();
        t2["name"] = json!(full);
        t2["horizon_source"] = json!(format!("local:{server}"));
        t2["horizon_allowed"] = json!(allowed);
        if allowed {
            if let Some(a) = v["tools"].as_array_mut() {
                a.push(t2);
            }
        } else {
            disabled.push(t2);
        }
    }
    // Native tools served by Horizon itself (no process), gated by mcp_allowed_tools like local tools.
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
    // HD-99: horizon__benchmark, native like archify__render, gated by mcp_allowed_tools.
    {
        let mut t2 = benchmark::tool_def();
        let allowed = mcp::local_permitted(benchmark::TOOL_NAME, narrow.as_deref());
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
    mcp::list_with_openai_parameters(v)
}

/// Leia as the mandatory MCP router: refuse (403, with a message the model can act on) a tool Leia has not loaded in this
/// conversation. Runs after the mcp_allowed_tools check, which is unchanged. Exempt: Leia and the ALWAYS tools. Inactive when
/// Leia herself is not permitted (otherwise nothing could ever be loaded). Returns true when it answered with the refusal.
fn leia_gate(ctx: &Ctx, s: &mut TcpStream, name: &str) -> bool {
    if !mcp::local_permitted(lazytools::LEIA, mcp_narrow(ctx).as_deref()) {
        return false;
    }
    let t0 = std::time::Instant::now();
    match lazytools::gate(name) {
        Ok(()) => false,
        Err(msg) => {
            let us = t0.elapsed().as_micros();
            let line = format!("LEIA REFUSED name={name} reason=not loaded through {} (model told to call it first) us={us}", lazytools::LEIA);
            leiastat::record_from_log(&line, us);
            log(&line);
            json_resp(s, 403, &json!({"error": msg}));
            true
        }
    }
}

/// Grok request shape: catalog lines in the system text, tools array trimmed to Leia + ALWAYS and kept byte-stable.
/// Returns the stable conversation id for x-grok-conv-id. horizon.json backends.xai.leia_stable_tools=false turns it off.
fn leia_shape_grok(ctx: &Ctx, cfg: &Value, out: &mut Value) -> String {
    let t0 = std::time::Instant::now();
    let conv = format!("hz-{}", lazytools::conv_key(&out["messages"]));
    let stable = cfg.pointer("/backends/xai/leia_stable_tools").and_then(|v| v.as_bool()).unwrap_or(true);
    let has_tools = out.get("tools").and_then(|t| t.as_array()).map(|a| !a.is_empty()).unwrap_or(false);
    if stable && has_tools && mcp::local_permitted(lazytools::LEIA, mcp_narrow(ctx).as_deref()) {
        let sys = out["messages"][0]["content"].as_str().unwrap_or("").to_string();
        let (blk, srcs) = lazytools::catalog_block(&out["tools"], &sys);
        lazytools::inject_catalog(out, &blk);
        lazytools::inject_catalog(out, &skills::catalog_block(&ctx.home).0);
        if let Some((full, sent)) = lazytools::trim_stable(out) {
            log(&format!("LEIA grok tools stable full_bytes={full} sent_bytes={sent} auto_lines={} conv={conv} us={}", srcs.iter().filter(|x| x.1 == "auto").count(), t0.elapsed().as_micros()));
        }
    } else if !stable && has_tools && mcp::local_permitted(lazytools::LEIA, mcp_narrow(ctx).as_deref()) {
        // HD-67: the trimmed array made Grok load tools through Leia and then never call them, so Grok gets the page's full tool list.
        // Still byte-stable for the whole chat (Leia first, then the page's own order), and a routing note in the system text.
        lazytools::with_leia(out);
        lazytools::inject_catalog(out, lazytools::ROUTE_NOTE);
        lazytools::inject_catalog(out, &skills::catalog_block(&ctx.home).0);
        let tj = out["tools"].to_string();
        log(&format!("LEIA grok tools full-stable bytes={} fnv={} conv={conv} us={}", tj.len(), lazytools::fnv_hex(&tj), t0.elapsed().as_micros()));
    }
    conv
}

/// POST /horizon/preview/grok: build the request body the Grok path would send, without sending it (no key, no network).
fn grok_preview(ctx: &Ctx, s: &mut TcpStream, req: &Req) {
    let Ok(mut body) = serde_json::from_slice::<Value>(&req.body) else {
        return json_resp(s, 400, &json!({"error": "invalid json"}));
    };
    let hp = body.as_object_mut().and_then(|o| o.remove("horizon_prompt"));
    let cfg = config(ctx);
    let req_model = body.get("model").and_then(|m| m.as_str()).filter(|m| !m.is_empty()).map(String::from).unwrap_or_else(|| "xai/grok-4.7".to_string());
    let (gpr, _gfile, gname) = xai_prompt_choice(ctx, &cfg, hp.as_ref());
    strip_system(&mut body);
    let (mut out, _inj) = chat::prepare_request(body, &gpr, &req_model);
    let conv = leia_shape_grok(ctx, &cfg, &mut out);
    let out = grok::prepare_remote_with(out, &grok::xai_default_model(&cfg));
    let tools = out.get("tools").cloned().unwrap_or(Value::Null);
    json_resp(s, 200, &json!({
        "prompt": gname,
        "conv_id": conv,
        "tool_names": tools.as_array().map(|a| a.iter().filter_map(|t| t.pointer("/function/name").and_then(|n| n.as_str()).map(String::from)).collect::<Vec<_>>()).unwrap_or_default(),
        "tools_json": tools.to_string(),
        "system": out["messages"][0]["content"].clone(),
        "body_bytes": out.to_string().len()
    }));
}

/// GET /horizon/leia/catalog: the auto catalog (one line per allowed MCP tool) against each prompt's TOOLS override lines.
fn leia_catalog(ctx: &Ctx, s: &mut TcpStream) {
    let listing = tools_listing(ctx);
    let tools = lazytools::listing_to_openai(&listing);
    let names: Vec<String> = tools.as_array().into_iter().flatten().filter_map(|t| t.pointer("/function/name").and_then(|n| n.as_str()).map(String::from)).collect();
    let mut per = serde_json::Map::new();
    for f in ["horizon-system.txt", "grok-system.txt"] {
        let text = fs::read_to_string(ctx.home.join("prompts").join(f)).unwrap_or_default();
        let (block, srcs) = lazytools::catalog_block(&tools, &text);
        per.insert(f.to_string(), json!({
            "prompt_lines": srcs.iter().filter(|x| x.1 == "prompt").map(|x| x.0.clone()).collect::<Vec<_>>(),
            "auto_lines": srcs.iter().filter(|x| x.1 == "auto").map(|x| x.0.clone()).collect::<Vec<_>>(),
            "block": block
        }));
    }
    json_resp(s, 200, &json!({"tools": names, "prompts": Value::Object(per)}));
}

fn mcp_execute(ctx: &Ctx, s: &mut TcpStream, req: &Req) {
    if !mcp_on(ctx) {
        log("MCP execute refused: passthrough off");
        return json_resp(s, 403, &json!({"error":"MCP passthrough is off (horizon.json mcp_passthrough=false)"}));
    }
    let v: Value = serde_json::from_slice(&req.body).unwrap_or(Value::Null);
    if let Some(name) = v.get("tool_name").and_then(|n| n.as_str()) {
        if name == lazytools::LEIA {
            if !mcp::local_permitted(name, mcp_narrow(ctx).as_deref()) {
                log(&format!("MCP BLOCKED native tool not allowed: {name}"));
                return json_resp(s, 403, &json!({"error": format!("tool not allowed: {name} (add it to horizon.json mcp_allowed_tools to enable)")}));
            }
            let mut args = v.get("arguments").cloned().unwrap_or(json!({}));
            if let Some(txt) = args.as_str() {
                args = serde_json::from_str(txt).unwrap_or(json!({}));
            }
            let leia_req = args.get("name").or_else(|| args.get("tool")).and_then(|n| n.as_str()).unwrap_or("").to_string();
            let leia_permitted = !leia_req.is_empty() && mcp::local_permitted(&leia_req, mcp_narrow(ctx).as_deref());
            let (res, leia_line) = lazytools::lookup_gated(&tools_listing(ctx), &args, leia_permitted, None);
            log(&leia_line);
            if leia_line.starts_with("LEIA ok ") {
                lazytools::note_load(&leia_req);
            }
            if let Some(sk) = skills::loaded_name(&leia_line) {
                lazytools::note_load(&format!("skill:{sk}"));
            }
            return json_resp(s, 200, &json!({"tool_name": name, "result": res}));
        }
        if name == benchmark::TOOL_NAME {
            if !mcp::local_permitted(name, mcp_narrow(ctx).as_deref()) {
                log(&format!("MCP BLOCKED native tool not allowed: {name}"));
                return json_resp(s, 403, &json!({"error": format!("tool not allowed: {name} (native tool is disabled; add it to horizon.json mcp_allowed_tools to enable)")}));
            }
            let mut args = v.get("arguments").cloned().unwrap_or(json!({}));
            if let Some(txt) = args.as_str() {
                args = serde_json::from_str(txt).unwrap_or(json!({}));
            }
            if leia_gate(ctx, s, name) {
                return;
            }
            let res = benchmark::run_tool(&ctx.home, &config(ctx), ctx.port, &args, &|m: &str| log(m));
            return json_resp(s, 200, &json!({"tool_name": name, "result": res}));
        }
        if name == diagram::TOOL_NAME {
            if !mcp::local_permitted(name, mcp_narrow(ctx).as_deref()) {
                log(&format!("MCP BLOCKED native tool not allowed: {name}"));
                return json_resp(s, 403, &json!({"error": format!("tool not allowed: {name} (native tool is disabled; add it to horizon.json mcp_allowed_tools to enable)")}));
            }
            let mut args = v.get("arguments").cloned().unwrap_or(json!({}));
            if let Some(txt) = args.as_str() {
                args = serde_json::from_str(txt).unwrap_or(json!({}));
            }
            if leia_gate(ctx, s, name) {
                return;
            }
            let t0 = std::time::Instant::now();
            let res = diagram::render_tool(&ctx.home, &config(ctx), &args);
            let ms = t0.elapsed().as_millis();
            match &res {
                Ok(o) => {
                    log(&format!("ARCHIFY tool ok ms={ms} file=media/{} err=none", o.file));
                    let spec = format!("{}.json", o.file.trim_end_matches(".html"));
                    let md = workflow::ensure_md(&ctx.home, &spec).map(|m| m.len());
                    log(&format!("ARCHIFY md for media/{spec}: bytes={md:?}"));
                }
                Err(e) => log(&format!("ARCHIFY tool fail ms={ms} file=none err={}", e.replace('\n', " ").chars().take(200).collect::<String>())),
            }
            return json_resp(s, 200, &json!({"tool_name": name, "result": diagram::tool_result(&res)}));
        }
        let hit = local_servers(ctx).into_iter().find_map(|(k, spec)| {
            let p = format!("{k}__");
            name.strip_prefix(p.as_str()).map(|t| (k.clone(), spec.clone(), t.to_string()))
        });
        if let Some((server, spec, tool)) = hit {
            if !mcp::local_permitted(name, mcp_narrow(ctx).as_deref()) {
                log(&format!("MCP BLOCKED local tool not allowed: {name}"));
                return json_resp(
                    s,
                    403,
                    &json!({"error": format!("tool not allowed: {name} (local:{server} tools are disabled; add it to horizon.json mcp_allowed_tools to enable)")}),
                );
            }
            if leia_gate(ctx, s, name) {
                return;
            }
            log(&format!("MCP execute local {name}"));
            let args = v.get("arguments").cloned().unwrap_or(json!({}));
            return match local_rpc(ctx, &spec, "tools/call", json!({"name": tool, "arguments": args}), Duration::from_secs(60)) {
                Ok(r) => json_resp(s, 200, &json!({"tool_name": name, "result": r})),
                Err(e) => json_resp(s, 502, &json!({"error": e})),
            };
        }
    }
    if let Err(e) = mcp::check_execute(&v, mcp_narrow(ctx).as_deref()) {
        log(&format!("MCP BLOCKED {e}"));
        return json_resp(s, 403, &json!({"error": e}));
    }
    if let Some(n) = v.get("tool_name").and_then(|n| n.as_str()) {
        if leia_gate(ctx, s, n) {
            return;
        }
    }
    log(&format!("MCP execute {}", v["tool_name"].as_str().unwrap_or("?")));
    match upstream(ctx, "POST", "/v1/mcp/execute", Some(&req.body)) {
        Ok(u) => {
            let st = u.status;
            respond(s, st, "application/json", &read_all(u.body));
        }
        Err(e) => json_resp(s, 502, &json!({"error": format!("upstream: {e}")})),
    }
}

fn stub(s: &mut TcpStream, ctx: &Ctx, path: &str) -> bool {
    let p = path.split('?').next().unwrap_or("");
    let model = default_model(ctx);
    let (code, v) = match p {
        "/health" => (200, json!({"status":"ok","default_model": model})),
        "/v1/models/status" => (200, json!({"models":[{"id": model, "model_type":"vlm", "realtime_stt": false}]})),
        "/admin/api/models" => (200, json!({"models": []})),
        "/admin/api/stats" => (200, json!({})),
        "/admin/api/cluster/deployments" => (200, json!({"deployments": []})),
        // brave provider with no key => the page's web toggle reports "not ready"
        "/admin/api/global-settings" => (200, json!({"integrations":{"web_search_provider":"brave"}})),
        "/admin/api/update-check" => (200, json!({"update_available": false})),
        "/v1/web/search" | "/v1/web/fetch" => (503, json!({"ok": false, "error": {"message": "web tools disabled in Horizon"}})),
        "/v1/audio/transcriptions" => (501, json!({"error": "speech-to-text not available in Horizon"})),
        _ if p.starts_with("/admin/api/") => (404, json!({"error":"not available in Horizon"})),
        _ => return false,
    };
    if p != "/admin/api/stats" {
        log(&format!("STUB {p} -> {code}"));
    }
    json_resp(s, code, &v);
    true
}


fn list_models(ctx: &Ctx, s: &mut TcpStream) {
    let cfg = config(ctx);
    let mut merged = match upstream(ctx, "GET", "/v1/models", None) {
        Ok(u) if u.status == 200 => {
            let raw = read_all(u.body);
            let v = serde_json::from_slice::<Value>(&raw).unwrap_or(json!({"object":"list","data":[]}));
            grok::append_models(v, &cfg)
        }
        _ => grok::append_models(json!({"object":"list","data":[]}), &cfg),
    };
    // HD-107: model keepers for any new local model id (oMLX list, horizon.json, agent model fields); background thread, never blocks or fails this list.
    let omlx_ids: Vec<String> = keeper::list_ids(&merged).into_iter().filter(|i| !i.starts_with("xai/")).collect();
    keeper::spawn_detect(ctx.home.clone(), cfg.clone(), omlx_ids, "list_models");
    if let Some(o) = merged.as_object_mut() {
        o.insert("horizon_context_meter".into(), ctxmeter::resolve(&cfg));
    }
    json_resp(s, 200, &merged);
}

fn handle(ctx: &Ctx, mut s: TcpStream) {
    let _ = s.set_read_timeout(Some(Duration::from_secs(30)));
    let Some(req) = read_req(&mut s) else { return };
    promptpick::clear();
    REQINFO.with(|r| {
        *r.borrow_mut() = format!(
            "{} {} host={} origin={}",
            req.method,
            req.path.split('?').next().unwrap_or(""),
            req.header("host").unwrap_or("-"),
            req.header("origin").unwrap_or("-")
        )
    });
    // DNS-rebinding / cross-site guard: this machine's own names only, on our port.
    let own = ["127.0.0.1", "localhost", "<DESKTOP_LAN_IP>"];
    let host_ok = req.header("host").map_or(false, |h| own.iter().any(|n| h == format!("{n}:{}", ctx.port)));
    if !host_ok {
        return respond(&mut s, 403, "text/plain", b"refused: bad host");
    }
    if let Some(o) = req.header("origin") {
        if !own.iter().any(|n| o == format!("http://{n}:{}", ctx.port)) {
            return respond(&mut s, 403, "text/plain", b"refused: bad origin");
        }
    }
    let path = req.path.split('?').next().unwrap_or("").to_string();
    match (req.method.as_str(), path.as_str()) {
        ("GET", "/") | ("GET", "/admin") | ("GET", "/admin/dashboard") => {
            let _ = s.write_all(b"HTTP/1.1 302 Found\r\nLocation: /admin/chat\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
        }
        ("GET", "/admin/chat") => serve_chat(ctx, &mut s),
        ("GET", p) if p.starts_with("/admin/static/") => {
            serve_file(&mut s, &ctx.home.join("static"), &p["/admin/static/".len()..])
        }
        ("GET", "/horizon/prompts") => prompts_list(ctx, &mut s),
        ("POST", "/horizon/prompts/new") => prompts_new(ctx, &mut s, &req),
        ("POST", "/horizon/leia") => leia_http(ctx, &mut s, &req),
        ("GET", "/horizon/skills") => json_resp(&mut s, 200, &skills::list_json(&ctx.home)),
        ("GET", "/horizon/agents") => json_resp(&mut s, 200, &agents::list_json(&ctx.home)),
        ("GET", p) if p.starts_with("/horizon/agents/") => { let (code, v) = agents::detail_json(&ctx.home, &p["/horizon/agents/".len()..]); json_resp(&mut s, code, &v) },
        ("POST", "/horizon/skills/new") | ("POST", "/horizon/skills/delete") => skills_http(&mut s, ctx, &req, &path),
        ("GET", "/horizon/workflows") => workflows_list(ctx, &mut s),
        ("GET", "/horizon/probe") => {
            let (code, v) = modelsrv::probe_http(&req.path, &config(ctx), ctx.port);
            json_resp(&mut s, code, &v)
        }
        ("GET", "/horizon/model-servers") => json_resp(&mut s, 200, &modelsrv::public_list(&config(ctx))),
        ("POST", "/horizon/model-servers") | ("POST", "/horizon/model-servers/remove") => {
            let v = match serde_json::from_slice::<Value>(&req.body) {
                Ok(v) if req.body.len() <= 4096 => v,
                _ => return json_resp(&mut s, 400, &json!({"ok": false, "error": "invalid json or body over 4096 bytes"})),
            };
            let r = if path.ends_with("/remove") { modelsrv::remove(&ctx.home, &ctx.config_lock, &v) } else { modelsrv::save(&ctx.home, &ctx.config_lock, &v, ctx.port) };
            match r {
                Ok(v) => json_resp(&mut s, 200, &v),
                Err((c, v)) => json_resp(&mut s, c, &v),
            }
        }
        ("GET", "/horizon/leia/catalog") => leia_catalog(ctx, &mut s),
        ("POST", "/horizon/preview/grok") => grok_preview(ctx, &mut s, &req),
        ("GET", "/horizon/leia/status") => json_resp(&mut s, 200, &leiastat::status(&ctx.home)),
        ("GET", "/horizon/system-prompt") => respond(&mut s, 200, "text/plain; charset=utf-8", prompt(ctx).as_bytes()),
        ("GET", "/horizon/cage") | ("POST", "/horizon/cage") => horizon_cage(ctx, &mut s, &req),
        ("GET", "/v1/models") => list_models(ctx, &mut s),
        ("POST", "/horizon/grok/image") => grok_media_endpoint(ctx, &mut s, &req, "image"),
        ("POST", "/horizon/grok/video") => grok_media_endpoint(ctx, &mut s, &req, "video"),
        ("GET", "/horizon/help") => serve_help(ctx, &mut s),
        ("GET", "/horizon/version") => serve_version(&mut s),
        ("GET", p) if p.starts_with("/horizon/media/") => serve_media(ctx, &mut s, &p["/horizon/media/".len()..]),
        ("POST", "/v1/chat/completions") => chat_completions(ctx, &mut s, &req),
        ("GET", "/v1/mcp/tools") => mcp_tools(ctx, &mut s),
        ("POST", "/v1/mcp/execute") => mcp_execute(ctx, &mut s, &req),
        _ => {
            if !stub(&mut s, ctx, &path) {
                log(&format!("404 {} {}", req.method, path));
                respond(&mut s, 404, "text/plain", b"not found");
            }
        }
    }
}

// ---------- /newprompt and POST /horizon/prompts/new (see newprompt.rs) ----------
/// A server-made card as the assistant reply (streamed or not), the same shape /help uses.
fn newprompt_reply(s: &mut TcpStream, stream: bool, model: &str, html: &str) {
    if stream {
        let head = &format!("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-store\r\nX-Accel-Buffering: no\r\nConnection: close\r\n{}\r\n", promptpick::header_line());
        if s.write_all(head.as_bytes()).is_err() {
            return;
        }
        let _ = s.set_nodelay(true);
        let _ = s.write_all(sse_chunk(model, Some(html), None).as_bytes());
        let _ = s.write_all(sse_chunk(model, None, Some("stop")).as_bytes());
        let _ = s.write_all(b"data: [DONE]\n\n");
        let _ = s.flush();
    } else {
        json_resp(
            s,
            200,
            &json!({"id": "hz-newprompt", "object": "chat.completion", "model": model, "choices": [{"index": 0, "message": {"role": "assistant", "content": html}, "finish_reason": "stop"}]}),
        );
    }
}

/// /newprompt typed in the chat (any model): no model call; the questionnaire is replayed from the user messages.
fn newprompt_chat(ctx: &Ctx, s: &mut TcpStream, step: newprompt::Step, stream: bool, model: &str) {
    let kind = match &step {
        newprompt::Step::Ask { idx, .. } => format!("ask{}", idx + 1),
        newprompt::Step::Summary { .. } => "summary".to_string(),
        newprompt::Step::Save(_) => "save".to_string(),
        newprompt::Step::Cancelled => "cancel".to_string(),
    };
    log(&format!("NEWPROMPT chat step={kind}"));
    let html = newprompt::render(&ctx.home, &ctx.config_lock, step);
    newprompt_reply(s, stream, model, &html)
}

/// POST /horizon/prompts/new {name, emoji?, description, model, purpose, audience, tone_constraints, domain_rules}.
/// Same-machine Host/Origin is enforced by handle(); JSON content type only (no form posts).
fn prompts_new(ctx: &Ctx, s: &mut TcpStream, req: &Req) {
    if req.body.len() > newprompt::MAX_REQUEST {
        return json_resp(s, 413, &json!({"error": format!("request body over {} bytes", newprompt::MAX_REQUEST), "verified": false}));
    }
    let ct = req.header("content-type").unwrap_or("").to_ascii_lowercase();
    if !ct.starts_with("application/json") {
        return json_resp(s, 415, &json!({"error": "Content-Type must be application/json", "verified": false}));
    }
    let Ok(v) = serde_json::from_slice::<Value>(&req.body) else {
        return json_resp(s, 400, &json!({"error": "invalid json", "verified": false}));
    };
    let a = match newprompt::from_json(&v) {
        Ok(a) => a,
        Err(e) => return json_resp(s, 400, &json!({"error": e, "verified": false})),
    };
    match newprompt::create(&ctx.home, &ctx.config_lock, &a, "api") {
        Ok(c) => json_resp(s, 200, &c.to_json()),
        Err((code, v)) => json_resp(s, code, &v),
    }
}

/// POST /horizon/leia {"name": "<tool>"} (exact-name schema lookup) or {"prompt": "<description>", "model"?: "qwen"|"grok"}
/// (prompt-index match): the same horizon__leia call the chat loop makes, for local tests. No model call.
fn leia_http(ctx: &Ctx, s: &mut TcpStream, req: &Req) {
    if req.body.len() > 16 * 1024 {
        return json_resp(s, 413, &json!({"error": "request body over 16384 bytes"}));
    }
    let Ok(args) = serde_json::from_slice::<Value>(&req.body) else {
        return json_resp(s, 400, &json!({"error": "invalid json"}));
    };
    let leia_req = args.get("name").or_else(|| args.get("tool")).and_then(|n| n.as_str()).unwrap_or("").to_string();
    let (res, leia_line) = match args.get("prompt").and_then(|q| q.as_str()) {
        Some(q) if leia_req.is_empty() => promptindex::leia_prompt_mode(Some(&ctx.home), q, args.get("model").and_then(|m| m.as_str()).unwrap_or("")),
        _ => {
            let leia_permitted = !leia_req.is_empty() && mcp::local_permitted(&leia_req, mcp_narrow(ctx).as_deref());
            lazytools::lookup_gated(&tools_listing(ctx), &args, leia_permitted, None)
        }
    };
    if leia_line.starts_with("LEIA ok ") {
        lazytools::note_load(&leia_req);
    }
    if let Some(sk) = skills::loaded_name(&leia_line) {
        lazytools::note_load(&format!("skill:{sk}"));
    }
    log(&format!("{leia_line} via=http"));
    json_resp(s, 200, &res)
}

/// HD-71: one non-streamed call to the local model (default_model, the same oMLX upstream the chat path uses), thinking off.
/// Used by the agentic /newbot wizard for follow-up questions and the bot draft. Returns the assistant text.
fn skills_model(ctx: &Ctx, messages: &Value) -> Result<String, String> {
    let t0 = std::time::Instant::now();
    let body = json!({"model": default_model(ctx), "messages": messages, "stream": false, "temperature": 0.4, "max_tokens": 3000, "chat_template_kwargs": {"enable_thinking": false}});
    let up = upstream(ctx, "POST", "/v1/chat/completions", Some(body.to_string().as_bytes())).map_err(|e| format!("upstream: {e}"))?;
    let status = up.status;
    let raw = read_all(up.body);
    log(&format!("SKILLS model call status={status} bytes={} ms={}", raw.len(), t0.elapsed().as_millis()));
    if status != 200 {
        return Err(format!("local model http {status}"));
    }
    let v: Value = serde_json::from_slice(&raw).map_err(|e| format!("local model json: {e}"))?;
    v.pointer("/choices/0/message/content").and_then(|c| c.as_str()).map(String::from).ok_or_else(|| "local model gave no content".to_string())
}

/// POST /horizon/skills/new {name, emoji, description, body} or /horizon/skills/delete {name} (HD-70). JSON only;
/// same-machine Host/Origin is enforced by handle(). Delete never touches prompts/ (see skills.rs).
fn skills_http(s: &mut TcpStream, ctx: &Ctx, req: &Req, path: &str) {
    if req.body.len() > skills::MAX_REQUEST {
        return json_resp(s, 413, &json!({"ok": false, "error": format!("request body over {} bytes", skills::MAX_REQUEST)}));
    }
    let ct = req.header("content-type").unwrap_or("").to_ascii_lowercase();
    if !ct.starts_with("application/json") {
        return json_resp(s, 415, &json!({"ok": false, "error": "Content-Type must be application/json"}));
    }
    let Ok(v) = serde_json::from_slice::<Value>(&req.body) else {
        return json_resp(s, 400, &json!({"ok": false, "error": "invalid json"}));
    };
    let del = path.ends_with("/delete");
    let r = if del { skills::delete_json(&ctx.home, &v) } else { skills::create_json(&ctx.home, &v) };
    let name = v.get("name").and_then(|n| n.as_str()).unwrap_or("").split_whitespace().collect::<Vec<_>>().join("_");
    match r {
        Ok(out) => {
            log(&format!("SKILLS {} ok name={name} {}", if del { "delete" } else { "new" }, out.get("backup").and_then(|b| b.as_str()).map(|b| format!("backup={b}")).unwrap_or_default()));
            json_resp(s, 200, &out)
        }
        Err((code, out)) => {
            log(&format!("SKILLS {} refused name={name} code={code}", if del { "delete" } else { "new" }));
            json_resp(s, code, &out)
        }
    }
}

fn main() {
    let home = std::env::var("HORIZON_HOME").map(PathBuf::from).unwrap_or_else(|_| {
        std::env::current_exe().ok().and_then(|e| e.parent().and_then(|p| p.parent()).map(|p| p.to_path_buf())).unwrap_or(PathBuf::from("."))
    });
    let port: u16 = std::env::var("HORIZON_PORT").ok().and_then(|p| p.parse().ok()).unwrap_or(8091);
    // single config point for the upstream (the real oMLX API; 8020 on the Studio is Laya, not oMLX)
    let upstream = std::env::var("HORIZON_UPSTREAM").unwrap_or_else(|_| "<STUDIO_LAN_IP>:8000".to_string());
    let cage_enabled = AtomicBool::new(load_cage_enabled(&home));
    let ctx = Arc::new(Ctx {
        home,
        port,
        upstream,
        cage_enabled,
        config_lock: Mutex::new(()),
    });
    let l = TcpListener::bind(("0.0.0.0", port)).expect("bind 0.0.0.0");
    log(&format!(
        "horizon-server listening on 127.0.0.1:{port} upstream={} home={} cage_enabled={}",
        ctx.upstream,
        ctx.home.display(),
        ctx.cage_enabled.load(Ordering::Relaxed)
    ));
    // HD-107: model keepers at startup (horizon.json + agent model fields at once; oMLX /v1/models in the same background thread).
    {
        let c2 = ctx.clone();
        let _ = std::thread::Builder::new().name("keeper-startup".into()).spawn(move || {
            let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                let cfg = config(&c2);
                keeper::detect(&c2.home, &cfg, &[], &[], true, "startup", &|m: &str| log(m));
                let omlx: Vec<String> = match crate::upstream(&c2, "GET", "/v1/models", None) {
                    Ok(u) if u.status == 200 => serde_json::from_slice::<Value>(&read_all(u.body)).map(|v| keeper::list_ids(&v)).unwrap_or_default(),
                    _ => Vec::new(),
                };
                if !omlx.is_empty() { keeper::detect(&c2.home, &cfg, &omlx, &[], false, "startup oMLX", &|m: &str| log(m)); }
                log(&format!("KEEPER startup scan done omlx_ids={}", omlx.len()));
            }));
            if r.is_err() { log("KEEPER error source=startup detection panicked (server unaffected)"); }
        });
    }
    for conn in l.incoming().flatten() {
        let ctx = ctx.clone();
        std::thread::spawn(move || handle(&ctx, conn));
    }
}

#[cfg(test)]
mod cage_interrupt_tests {
    use super::*;

    #[test]
    fn interrupt_kills_only_the_tracked_group_and_its_children() {
        use std::os::unix::process::CommandExt;
        use std::process::{Command, Stdio};
        // a speak stand-in: a shell with a child (like alba-omlx-speak with pw-play), in its own process group
        let mut speak = Command::new("sh").args(["-c", "sleep 60 & sleep 60; wait"]).process_group(0).stdout(Stdio::null()).stderr(Stdio::null()).spawn().unwrap();
        // an unrelated process (another bot's speech) that must survive
        let mut other = Command::new("sleep").arg("60").process_group(0).stdout(Stdio::null()).stderr(Stdio::null()).spawn().unwrap();
        let pid = speak.id();
        std::thread::sleep(Duration::from_millis(300));
        let kids = descendants(pid);
        assert!(!kids.is_empty(), "the stand-in has children");
        CAGE_PIDS.lock().unwrap().push(pid);
        let hit = cage_interrupt();
        assert_eq!(hit, vec![pid]);
        let _ = speak.wait();
        std::thread::sleep(Duration::from_millis(300));
        for k in &kids {
            assert!(!pid_alive(*k), "child {k} still alive");
        }
        assert!(pid_alive(other.id()), "an untracked process must not be touched");
        CAGE_PIDS.lock().unwrap().retain(|p| *p != pid);
        let _ = other.kill();
        let _ = other.wait();
    }
}
