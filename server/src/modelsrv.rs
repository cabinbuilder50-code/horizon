//! "Add new model": local LLM server presets, the LAN port probe, and the saved-server list.
//! Every preset speaks the OpenAI chat format (POST /v1/chat/completions, GET /v1/models); only host and port differ.
//! Saved entries live in horizon.json under "model_servers" (edited as text so the rest of the file stays byte-identical).
//! A typed key goes to <home>/.secrets/modelsrv-<id>.key (mode 0600) and the entry stores only api_key_file, like backends.xai.
//! A key is never logged and never returned.
use serde_json::{json, Map, Value};
use std::fs;
use std::io::{Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, Instant};

/// (id, label, default port). Custom has no default port.
pub const PRESETS: &[(&str, &str, u16)] = &[
    ("ollama", "Ollama", 11434),
    ("lmstudio", "LM Studio", 1234),
    ("llamacpp", "llama.cpp server", 8080),
    ("omlx", "oMLX / MLX (Apple Silicon)", 8000),
    ("vllm", "vLLM", 8000),
    ("custom", "Custom OpenAI-compatible", 0),
];

const CONNECT_MS: u64 = 1500;
const READ_MS: u64 = 3000;
const MAX_BODY: u64 = 262_144;
const MAX_MODELS: usize = 50;
pub const MODELS_PATH: &str = "/v1/models";
pub const CHAT_PATH: &str = "/v1/chat/completions";

pub fn preset_label(id: &str) -> Option<&'static str> {
    PRESETS.iter().find(|p| p.0 == id).map(|p| p.1)
}

/// Loopback and private LAN IPv4 only (127/8, 10/8, 172.16/12, 192.168/16). "localhost" means 127.0.0.1.
/// Hostnames are refused so a name can never resolve somewhere public.
pub fn parse_host(host: &str) -> Result<Ipv4Addr, String> {
    let h = host.trim();
    if h.eq_ignore_ascii_case("localhost") {
        return Ok(Ipv4Addr::new(127, 0, 0, 1));
    }
    let ip: Ipv4Addr = h.parse().map_err(|_| "host must be an IPv4 address on this machine or the LAN (127/8, 10/8, 172.16/12, 192.168/16); hostnames are not accepted".to_string())?;
    let o = ip.octets();
    let ok = o[0] == 127 || o[0] == 10 || (o[0] == 172 && (16..=31).contains(&o[1])) || (o[0] == 192 && o[1] == 168);
    if ok {
        Ok(ip)
    } else {
        Err("refused: only loopback and private LAN addresses are allowed (127/8, 10/8, 172.16/12, 192.168/16); nothing leaves the LAN".to_string())
    }
}

pub fn parse_port(p: &str) -> Result<u16, String> {
    match p.trim().parse::<u32>() {
        Ok(n) if (1..=65535).contains(&n) => Ok(n as u16),
        _ => Err("port must be a number from 1 to 65535".to_string()),
    }
}

/// Query value for a plain token (letters, digits, . : - _ only), never percent-decoded.
pub fn query_param(path: &str, key: &str) -> Option<String> {
    let q = path.split_once('?')?.1;
    for kv in q.split('&') {
        if let Some((k, v)) = kv.split_once('=') {
            if k == key {
                return Some(v.to_string());
            }
        }
    }
    None
}

fn token_ok(s: &str) -> bool {
    !s.is_empty() && s.len() <= 64 && s.chars().all(|c| c.is_ascii_alphanumeric() || ".:-_".contains(c))
}

fn decode_chunked(mut b: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    loop {
        let Some(nl) = b.windows(2).position(|w| w == b"\r\n") else { break };
        let size_line = String::from_utf8_lossy(&b[..nl]).to_string();
        let n = usize::from_str_radix(size_line.split(';').next().unwrap_or("0").trim(), 16).unwrap_or(0);
        b = &b[nl + 2..];
        if n == 0 || b.len() < n {
            out.extend_from_slice(&b[..b.len().min(n)]);
            break;
        }
        out.extend_from_slice(&b[..n]);
        b = &b[n..];
        if b.starts_with(b"\r\n") {
            b = &b[2..];
        }
    }
    out
}

/// (status, lowercase header block, body) from a raw HTTP/1.x response; None if it is not HTTP.
pub fn parse_response(raw: &[u8]) -> Option<(u16, String, Vec<u8>)> {
    let split = raw.windows(4).position(|w| w == b"\r\n\r\n")?;
    let head = String::from_utf8_lossy(&raw[..split]).to_string();
    let first = head.lines().next()?;
    if !first.starts_with("HTTP/") {
        return None;
    }
    let status: u16 = first.split_whitespace().nth(1)?.parse().ok()?;
    let headers = head.to_ascii_lowercase();
    let body = &raw[split + 4..];
    let body = if headers.contains("transfer-encoding: chunked") { decode_chunked(body) } else { body.to_vec() };
    Some((status, headers, body))
}

enum Get {
    Refused(String),
    NotHttp,
    Resp(u16, Vec<u8>),
}

fn http_get(ip: Ipv4Addr, port: u16, path: &str, key: Option<&str>) -> Get {
    let addr = SocketAddr::from((ip, port));
    let mut s = match TcpStream::connect_timeout(&addr, Duration::from_millis(CONNECT_MS)) {
        Ok(s) => s,
        Err(e) => return Get::Refused(e.kind().to_string()),
    };
    let _ = s.set_read_timeout(Some(Duration::from_millis(READ_MS)));
    let _ = s.set_write_timeout(Some(Duration::from_millis(READ_MS)));
    let auth = key.filter(|k| !k.is_empty()).map(|k| format!("Authorization: Bearer {k}\r\n")).unwrap_or_default();
    let req = format!("GET {path} HTTP/1.1\r\nHost: {ip}:{port}\r\nAccept: application/json\r\nConnection: close\r\n{auth}\r\n");
    if s.write_all(req.as_bytes()).is_err() {
        return Get::NotHttp;
    }
    let mut raw = Vec::new();
    let _ = (&mut s).take(MAX_BODY).read_to_end(&mut raw); // a read timeout after partial data still leaves usable bytes
    match parse_response(&raw) {
        Some((st, _, body)) => Get::Resp(st, body),
        None => Get::NotHttp,
    }
}

fn clip(s: &str, n: usize) -> String {
    s.chars().filter(|c| !c.is_control()).take(n).collect()
}

/// Guess the server type from what /v1/models says about itself. None when unknown.
fn fingerprint(models: &Value, ip: Ipv4Addr, port: u16) -> Option<&'static str> {
    if models.get("horizon_context_meter").is_some() {
        return Some("horizon");
    }
    let owners: Vec<String> = models["data"].as_array().map(|a| a.iter().filter_map(|m| m["owned_by"].as_str().map(|s| s.to_ascii_lowercase())).collect()).unwrap_or_default();
    let has = |w: &str| owners.iter().any(|o| o.contains(w));
    if has("omlx") {
        Some("omlx")
    } else if has("llamacpp") || has("llama.cpp") {
        Some("llamacpp")
    } else if has("vllm") {
        Some("vllm")
    } else if has("ollama") {
        Some("ollama")
    } else if matches!(http_get(ip, port, "/api/tags", None), Get::Resp(200, ref b) if serde_json::from_slice::<Value>(b).map(|v| v["models"].is_array()).unwrap_or(false)) {
        Some("ollama")
    } else if matches!(http_get(ip, port, "/api/v0/models", None), Get::Resp(200, ref b) if serde_json::from_slice::<Value>(b).is_ok()) {
        Some("lmstudio")
    } else {
        None
    }
}

fn kind_name(k: &str) -> &str {
    match k {
        "horizon" => "Horizon itself",
        "omlx" => "oMLX",
        "llamacpp" => "llama.cpp",
        "vllm" => "vLLM",
        "ollama" => "Ollama",
        "lmstudio" => "LM Studio",
        other => other,
    }
}

/// TCP connect, then GET /v1/models. The key (if any) is only sent as a header and is never part of the result.
pub fn probe(ip: Ipv4Addr, port: u16, key: Option<&str>) -> Value {
    let t0 = Instant::now();
    let host = ip.to_string();
    let done = |mut v: Value| {
        v["ms"] = json!(t0.elapsed().as_millis() as u64);
        v["host"] = json!(host);
        v["port"] = json!(port);
        v
    };
    let base = json!({"ok": true, "listening": false, "openai_compatible": false, "auth_required": false, "models": [], "model_count": 0, "server_hint": null, "http_status": null});
    let merge = |extra: Value| {
        let mut b = base.clone();
        for (k, v) in extra.as_object().cloned().unwrap_or_default() {
            b[k] = v;
        }
        b
    };
    match http_get(ip, port, MODELS_PATH, key) {
        Get::Refused(why) => done(merge(json!({"hint": format!("nothing is listening on {host}:{port} ({why})")}))),
        Get::NotHttp => done(merge(json!({"listening": true, "hint": format!("something accepts connections on {host}:{port} but does not answer HTTP")}))),
        Get::Resp(st, body) => {
            if st == 401 || st == 403 {
                let hint = if key.map(|k| !k.is_empty()).unwrap_or(false) { "listening, but it rejected the key you typed" } else { "listening, and it wants an API key (HTTP 401/403); type one for Custom" };
                return done(merge(json!({"listening": true, "http_status": st, "auth_required": true, "hint": hint})));
            }
            let parsed = serde_json::from_slice::<Value>(&body).ok();
            match parsed {
                Some(v) if st == 200 && v["data"].is_array() => {
                    let ids: Vec<String> = v["data"].as_array().unwrap().iter().filter_map(|m| m["id"].as_str()).map(|s| clip(s, 120)).take(MAX_MODELS).collect();
                    let count = v["data"].as_array().unwrap().len();
                    let fp = fingerprint(&v, ip, port);
                    let hint = match fp {
                        Some("horizon") => format!("this is Horizon itself ({count} models listed), not a separate model server"),
                        Some(k) => format!("OpenAI-compatible; looks like {}; {count} model(s) listed", kind_name(k)),
                        None => format!("OpenAI-compatible; {count} model(s) listed; server type not recognised"),
                    };
                    done(merge(json!({"listening": true, "http_status": st, "openai_compatible": true, "models": ids, "model_count": count, "server_hint": fp, "hint": hint})))
                }
                _ => done(merge(json!({
                    "listening": true, "http_status": st,
                    "hint": format!("something is listening on {host}:{port}, but GET /v1/models answered HTTP {st} without an OpenAI model list (not an OpenAI-compatible server)")
                }))),
            }
        }
    }
}

fn id_for(preset: &str, host: &str, port: u16) -> String {
    format!("{preset}-{}-{port}", host.replace('.', "-"))
}

/// Warnings for the chosen preset. Each is {code, message}; any warning needs an explicit confirm before saving.
pub fn warnings(preset: &str, host: &str, port: u16, pr: &Value, saved: &Value, own_port: u16) -> Vec<Value> {
    let mut w = Vec::new();
    let mut add = |code: &str, msg: String| w.push(json!({"code": code, "message": msg}));
    let hint = pr["server_hint"].as_str();
    if pr["listening"] != json!(true) {
        add("nothing_listening", format!("Nothing is listening on {host}:{port}. The server may not be started yet."));
    } else if pr["auth_required"] == json!(true) {
        let msg = if pr["http_status"].as_u64().is_some() && pr["hint"].as_str().unwrap_or("").contains("rejected") { "The server rejected the key you typed." } else { "The server wants an API key and none was accepted." };
        add("auth_required", msg.to_string());
    } else if pr["openai_compatible"] != json!(true) {
        add("not_openai", format!("Something is listening on {host}:{port}, but it did not return an OpenAI model list at /v1/models."));
    }
    if hint == Some("horizon") {
        add("is_horizon", format!("{host}:{port} is Horizon itself{}.", if port == own_port { " (its own port)" } else { "" }));
    } else if let Some(k) = hint {
        if preset != "custom" && k != preset {
            add("kind_mismatch", format!("That port looks like {}, not {}.", kind_name(k), preset_label(preset).unwrap_or(preset)));
        }
    }
    let me = id_for(preset, host, port);
    if let Some(o) = saved.as_object() {
        for (id, e) in o {
            if id != &me && e["host"].as_str() == Some(host) && e["port"].as_u64() == Some(port as u64) {
                add("port_in_use_by_saved", format!("{host}:{port} is already used by the saved entry \"{}\".", e["label"].as_str().unwrap_or(id)));
            }
        }
    }
    w
}

/// GET /horizon/probe?host=&port=[&preset=] -> (status, json). Key never accepted here.
pub fn probe_http(path: &str, cfg: &Value, own_port: u16) -> (u16, Value) {
    let (Some(h), Some(p)) = (query_param(path, "host"), query_param(path, "port")) else {
        return (400, json!({"ok": false, "error": "host and port are required"}));
    };
    if !token_ok(&h) || !token_ok(&p) {
        return (400, json!({"ok": false, "error": "host or port has characters that are not allowed"}));
    }
    let ip = match parse_host(&h) {
        Ok(ip) => ip,
        Err(e) => {
            crate::log(&format!("MODELSRV probe refused host={}", clip(&h, 40)));
            return (403, json!({"ok": false, "error": e}));
        }
    };
    let port = match parse_port(&p) {
        Ok(p) => p,
        Err(e) => return (400, json!({"ok": false, "error": e})),
    };
    let t0 = Instant::now();
    let mut v = probe(ip, port, None);
    if let Some(preset) = query_param(path, "preset").filter(|s| preset_label(s).is_some()) {
        let w = warnings(&preset, &ip.to_string(), port, &v, &cfg["model_servers"], own_port);
        v["needs_confirm"] = json!(!w.is_empty());
        v["warnings"] = Value::Array(w);
    }
    crate::log(&format!("MODELSRV probe host={ip} port={port} listening={} openai={} us={}", v["listening"], v["openai_compatible"], t0.elapsed().as_micros()));
    (200, v)
}

// ---------- horizon.json text edit ----------

/// Byte span of the value of top-level key "key" in a JSON object text, plus the start of the key's opening quote.
fn top_level_span(raw: &str, key: &str) -> Option<(usize, usize, usize)> {
    let b = raw.as_bytes();
    let (mut i, mut depth) = (0usize, 0i32);
    while i < b.len() {
        match b[i] {
            b'"' => {
                let start = i;
                i += 1;
                while i < b.len() && b[i] != b'"' {
                    if b[i] == b'\\' {
                        i += 1;
                    }
                    i += 1;
                }
                let s = &raw[start + 1..i.min(raw.len())];
                i += 1;
                if depth == 1 && s == key {
                    let mut j = i;
                    while j < b.len() && (b[j] as char).is_whitespace() {
                        j += 1;
                    }
                    if j < b.len() && b[j] == b':' {
                        j += 1;
                        while j < b.len() && (b[j] as char).is_whitespace() {
                            j += 1;
                        }
                        let vstart = j;
                        let (mut d, mut k, mut instr) = (0i32, j, false);
                        while k < b.len() {
                            let c = b[k];
                            if instr {
                                if c == b'\\' {
                                    k += 1;
                                } else if c == b'"' {
                                    instr = false;
                                    if d == 0 {
                                        return Some((start, vstart, k + 1));
                                    }
                                }
                            } else if c == b'"' {
                                instr = true;
                            } else if c == b'{' || c == b'[' {
                                d += 1;
                            } else if c == b'}' || c == b']' {
                                d -= 1;
                                if d == 0 {
                                    return Some((start, vstart, k + 1));
                                }
                            } else if d == 0 && (c == b',' || c == b'\n') && k > vstart {
                                return Some((start, vstart, k));
                            }
                            k += 1;
                        }
                    }
                }
                continue;
            }
            b'{' | b'[' => depth += 1,
            b'}' | b']' => depth -= 1,
            _ => {}
        }
        i += 1;
    }
    None
}

/// Set (or, when empty, remove) top-level "model_servers" in horizon.json text; everything else stays byte-identical.
pub fn set_model_servers(raw: &str, map: &Map<String, Value>) -> Result<String, String> {
    let old: Value = serde_json::from_str(raw).map_err(|e| format!("horizon.json does not parse: {e}"))?;
    let obj = old.as_object().ok_or("horizon.json is not an object")?;
    let span = top_level_span(raw, "model_servers");
    let out = if map.is_empty() {
        match span {
            None => raw.to_string(),
            Some((kstart, _, vend)) => {
                let before = raw[..kstart].trim_end();
                if before.ends_with(',') {
                    format!("{}{}", &before[..before.len() - 1], &raw[vend..])
                } else {
                    // first key in the object: drop the comma that follows, if any
                    let rest = &raw[vend..];
                    match rest.trim_start().strip_prefix(',') {
                        Some(r) => format!("{}{}", &raw[..kstart], r.trim_start()),
                        None => format!("{}{}", &raw[..kstart], rest),
                    }
                }
            }
        }
    } else {
        let pretty = serde_json::to_string_pretty(&Value::Object(map.clone())).map_err(|e| e.to_string())?.replace('\n', "\n  ");
        match span {
            Some((_, vstart, vend)) => format!("{}{}{}", &raw[..vstart], pretty, &raw[vend..]),
            None => {
                let end = raw.rfind('}').ok_or("horizon.json missing closing '}'")?;
                let before = raw[..end].trim_end();
                let sep = if before.ends_with('{') || before.ends_with(',') { "" } else { "," };
                format!("{before}{sep}\n  \"model_servers\": {pretty}\n{}", &raw[end..])
            }
        }
    };
    let new: Value = serde_json::from_str(&out).map_err(|e| format!("edited horizon.json is invalid: {e}"))?;
    let no = new.as_object().ok_or("edited horizon.json is not an object")?;
    if obj.iter().any(|(k, v)| k != "model_servers" && no.get(k) != Some(v)) || no.iter().any(|(k, _)| k != "model_servers" && !obj.contains_key(k)) {
        return Err("edit would change other horizon.json keys; nothing written".into());
    }
    let want = if map.is_empty() { None } else { Some(Value::Object(map.clone())) };
    if no.get("model_servers").cloned() != want {
        return Err("model_servers edit did not land as intended; nothing written".into());
    }
    Ok(out)
}

fn write_atomic(p: &Path, bytes: &[u8]) -> std::io::Result<()> {
    let tmp = p.with_extension("tmp-modelsrv");
    {
        let mut f = fs::File::create(&tmp)?;
        f.write_all(bytes)?;
        f.sync_all()?;
    }
    fs::rename(&tmp, p)
}

fn key_path(home: &Path, id: &str) -> PathBuf {
    home.join(".secrets").join(format!("modelsrv-{id}.key"))
}

fn write_key(home: &Path, id: &str, key: &str) -> std::io::Result<PathBuf> {
    use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
    let dir = home.join(".secrets");
    fs::create_dir_all(&dir)?;
    let _ = fs::set_permissions(&dir, fs::Permissions::from_mode(0o700));
    let p = key_path(home, id);
    let mut f = fs::OpenOptions::new().write(true).create(true).truncate(true).mode(0o600).open(&p)?;
    f.write_all(key.as_bytes())?;
    f.sync_all()?;
    Ok(p)
}

fn tilde(p: &Path) -> String {
    match std::env::var("HOME") {
        Ok(h) if !h.is_empty() && p.starts_with(&h) => format!("~{}", &p.to_string_lossy()[h.len()..]),
        _ => p.to_string_lossy().to_string(),
    }
}

fn read_cfg(home: &Path) -> Result<(String, Value), (u16, Value)> {
    let raw = fs::read_to_string(home.join("horizon.json")).map_err(|e| (500, json!({"error": format!("read horizon.json: {e}")})))?;
    let cfg: Value = serde_json::from_str(&raw).map_err(|e| (500, json!({"error": format!("parse horizon.json: {e}")})))?;
    Ok((raw, cfg))
}

/// What the UI may see: no key, no key path. has_key says whether one is stored.
pub fn public_list(cfg: &Value) -> Value {
    let mut out = Vec::new();
    if let Some(o) = cfg["model_servers"].as_object() {
        for (id, e) in o {
            out.push(json!({
                "id": id, "preset": e["preset"], "label": e["label"], "host": e["host"], "port": e["port"],
                "has_key": e["api_key_file"].as_str().map(|s| !s.is_empty()).unwrap_or(false),
                "key": if e["api_key_file"].as_str().map(|s| !s.is_empty()).unwrap_or(false) { "\u{2022}\u{2022}\u{2022}\u{2022}\u{2022}\u{2022}\u{2022}\u{2022}" } else { "" },
                "chat_path": CHAT_PATH, "models_path": MODELS_PATH
            }));
        }
    }
    json!({"servers": out, "presets": PRESETS.iter().map(|p| json!({"id": p.0, "label": p.1, "port": p.2})).collect::<Vec<_>>()})
}

fn err(code: u16, msg: impl Into<String>) -> (u16, Value) {
    (code, json!({"ok": false, "error": msg.into()}))
}

/// POST /horizon/model-servers {preset, host, port, label?, key?, confirm?}. Probes first (with the key), refuses to save
/// after any warning unless confirm is true.
pub fn save(home: &Path, lock: &Mutex<()>, body: &Value, own_port: u16) -> Result<Value, (u16, Value)> {
    let preset = body["preset"].as_str().unwrap_or("");
    let Some(plabel) = preset_label(preset) else { return Err(err(400, "unknown preset")) };
    let ip = parse_host(body["host"].as_str().unwrap_or("127.0.0.1")).map_err(|e| err(403, e))?;
    let port = match &body["port"] {
        Value::Number(n) => parse_port(&n.to_string()).map_err(|e| err(400, e))?,
        Value::String(s) => parse_port(s).map_err(|e| err(400, e))?,
        _ => return Err(err(400, "port is required")),
    };
    let label = clip(body["label"].as_str().unwrap_or("").trim(), 60);
    let label = if label.is_empty() { format!("{plabel} {ip}:{port}") } else { label };
    let key = body["key"].as_str().unwrap_or("");
    if key.len() > 512 || key.chars().any(|c| c.is_control()) {
        return Err(err(400, "key must be at most 512 characters with no control characters"));
    }
    if !key.is_empty() && preset != "custom" {
        return Err(err(400, "a key is only for the Custom preset"));
    }
    let confirm = body["confirm"] == json!(true);
    let _g = lock.lock().unwrap_or_else(|p| p.into_inner());
    let (raw, cfg) = read_cfg(home)?;
    let host = ip.to_string();
    let id = id_for(preset, &host, port);
    if cfg["model_servers"].get(&id).is_some() {
        return Err((409, json!({"ok": false, "error": format!("already saved as {id}")})));
    }
    let pr = probe(ip, port, if key.is_empty() { None } else { Some(key) });
    let w = warnings(preset, &host, port, &pr, &cfg["model_servers"], own_port);
    if !w.is_empty() && !confirm {
        return Err((409, json!({"ok": false, "needs_confirm": true, "error": "warnings need an explicit confirm", "warnings": w, "probe": pr})));
    }
    let mut entry = Map::new();
    entry.insert("preset".into(), json!(preset));
    entry.insert("label".into(), json!(label));
    entry.insert("host".into(), json!(host));
    entry.insert("port".into(), json!(port));
    entry.insert("base_url".into(), json!(format!("http://{host}:{port}/v1")));
    let mut kp: Option<PathBuf> = None;
    if !key.is_empty() {
        let p = write_key(home, &id, key).map_err(|e| err(500, format!("could not store the key: {}", e.kind())))?;
        entry.insert("api_key_file".into(), json!(tilde(&p)));
        kp = Some(p);
    }
    let mut map = cfg["model_servers"].as_object().cloned().unwrap_or_default();
    map.insert(id.clone(), Value::Object(entry));
    let undo = |kp: &Option<PathBuf>| {
        if let Some(p) = kp {
            let _ = fs::remove_file(p);
        }
    };
    let new_raw = match set_model_servers(&raw, &map) {
        Ok(r) => r,
        Err(e) => {
            undo(&kp);
            return Err(err(500, e));
        }
    };
    if let Err(e) = write_atomic(&home.join("horizon.json"), new_raw.as_bytes()) {
        undo(&kp);
        return Err(err(500, format!("write horizon.json: {}", e.kind())));
    }
    crate::log(&format!("MODELSRV saved id={id} preset={preset} key_stored={} warnings_confirmed={}", kp.is_some(), !w.is_empty()));
    let (_, cfg2) = read_cfg(home)?;
    Ok(json!({"ok": true, "id": id, "saved": public_list(&cfg2)["servers"], "probe": pr}))
}

/// POST /horizon/model-servers/remove {id}: drops the entry and its key file.
pub fn remove(home: &Path, lock: &Mutex<()>, body: &Value) -> Result<Value, (u16, Value)> {
    let id = body["id"].as_str().unwrap_or("");
    if !token_ok(id) {
        return Err(err(400, "bad id"));
    }
    let _g = lock.lock().unwrap_or_else(|p| p.into_inner());
    let (raw, cfg) = read_cfg(home)?;
    let mut map = cfg["model_servers"].as_object().cloned().unwrap_or_default();
    if map.remove(id).is_none() {
        return Err(err(404, "no such saved model server"));
    }
    let new_raw = set_model_servers(&raw, &map).map_err(|e| err(500, e))?;
    write_atomic(&home.join("horizon.json"), new_raw.as_bytes()).map_err(|e| err(500, format!("write horizon.json: {}", e.kind())))?;
    let _ = fs::remove_file(key_path(home, id));
    crate::log(&format!("MODELSRV removed id={id}"));
    let (_, cfg2) = read_cfg(home)?;
    Ok(json!({"ok": true, "removed": id, "saved": public_list(&cfg2)["servers"]}))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;

    #[test]
    fn host_guard() {
        assert!(parse_host("127.0.0.1").is_ok() && parse_host("localhost").is_ok() && parse_host("127.5.5.5").is_ok());
        assert!(parse_host("10.1.2.3").is_ok() && parse_host("172.16.0.1").is_ok() && parse_host("172.31.255.255").is_ok() && parse_host("192.168.1.9").is_ok());
        assert!(parse_host("<STUDIO_LAN_IP>").is_ok());
        for bad in ["8.8.8.8", "172.32.0.1", "172.15.0.1", "192.169.0.1", "169.254.1.1", "0.0.0.0", "example.com", "1.1.1.1", "::1", "", "127.0.0.1.evil.com"] {
            assert!(parse_host(bad).is_err(), "{bad}");
        }
        assert!(parse_port("0").is_err() && parse_port("65536").is_err() && parse_port("x").is_err() && parse_port("8091").is_ok());
    }

    #[test]
    fn chunked_and_response_parse() {
        let raw = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n";
        let (st, _, b) = parse_response(raw).unwrap();
        assert_eq!((st, b.as_slice()), (200, &b"hello world"[..]));
        assert!(parse_response(b"garbage").is_none());
    }

    fn serve(resp: &'static str) -> u16 {
        let l = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = l.local_addr().unwrap().port();
        std::thread::spawn(move || {
            for c in l.incoming().flatten().take(8) {
                let mut c = c;
                let mut buf = [0u8; 2048];
                let n = c.read(&mut buf).unwrap_or(0);
                let req = String::from_utf8_lossy(&buf[..n]).to_string();
                let body = if req.starts_with("GET /v1/models") { resp } else { "{}" };
                let status = if req.starts_with("GET /v1/models") { "200 OK" } else { "404 Not Found" };
                let _ = c.write_all(format!("HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len()).as_bytes());
            }
        });
        port
    }

    #[test]
    fn probe_listening_openai_and_closed() {
        let port = serve(r#"{"object":"list","data":[{"id":"m1","owned_by":"vllm"},{"id":"m2","owned_by":"vllm"}]}"#);
        let v = probe(Ipv4Addr::LOCALHOST, port, None);
        assert_eq!((v["listening"].clone(), v["openai_compatible"].clone(), v["model_count"].clone(), v["server_hint"].clone()), (json!(true), json!(true), json!(2), json!("vllm")));
        assert_eq!(v["models"], json!(["m1", "m2"]));
        let w = warnings("ollama", "127.0.0.1", port, &v, &json!({}), 8091);
        assert!(w.iter().any(|x| x["code"] == "kind_mismatch"), "{w:?}");
        assert!(warnings("vllm", "127.0.0.1", port, &v, &json!({}), 8091).is_empty());
        assert!(warnings("custom", "127.0.0.1", port, &v, &json!({}), 8091).is_empty());
        let free = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        let c = probe(Ipv4Addr::LOCALHOST, free, None);
        assert_eq!((c["listening"].clone(), c["openai_compatible"].clone()), (json!(false), json!(false)));
        assert!(warnings("vllm", "127.0.0.1", free, &c, &json!({}), 8091).iter().any(|x| x["code"] == "nothing_listening"));
        let saved = json!({"a": {"host": "127.0.0.1", "port": port, "label": "Other"}});
        assert!(warnings("vllm", "127.0.0.1", port, &v, &saved, 8091).iter().any(|x| x["code"] == "port_in_use_by_saved"));
    }

    #[test]
    fn probe_non_openai_and_horizon() {
        let p = serve(r#"{"hello":"world"}"#);
        let v = probe(Ipv4Addr::LOCALHOST, p, None);
        assert_eq!((v["listening"].clone(), v["openai_compatible"].clone()), (json!(true), json!(false)));
        assert!(warnings("vllm", "127.0.0.1", p, &v, &json!({}), 8091).iter().any(|x| x["code"] == "not_openai"));
        let h = serve(r#"{"data":[{"id":"x","owned_by":"omlx"}],"horizon_context_meter":{}}"#);
        let v = probe(Ipv4Addr::LOCALHOST, h, None);
        assert_eq!(v["server_hint"], "horizon");
        assert!(warnings("custom", "127.0.0.1", h, &v, &json!({}), h).iter().any(|x| x["code"] == "is_horizon"));
    }

    #[test]
    fn probe_http_refuses_public_and_bad_input() {
        let cfg = json!({});
        assert_eq!(probe_http("/horizon/probe?host=8.8.8.8&port=53", &cfg, 8091).0, 403);
        assert_eq!(probe_http("/horizon/probe?host=example.com&port=80", &cfg, 8091).0, 403);
        assert_eq!(probe_http("/horizon/probe?host=127.0.0.1&port=0", &cfg, 8091).0, 400);
        assert_eq!(probe_http("/horizon/probe?host=127.0.0.1", &cfg, 8091).0, 400);
        assert_eq!(probe_http("/horizon/probe?host=127.0.0.1%0d&port=1", &cfg, 8091).0, 400);
        let (c, v) = probe_http("/horizon/probe?host=127.0.0.1&port=1", &cfg, 8091);
        assert_eq!((c, v["listening"].clone()), (200, json!(false)));
    }

    #[test]
    fn json_text_edit_roundtrip() {
        let raw = "{\n  \"a\": 1,\n  \"b\": {\"x\": [1, 2]}\n}\n";
        let mut m = Map::new();
        m.insert("k1".into(), json!({"host": "127.0.0.1", "port": 11434}));
        let added = set_model_servers(raw, &m).unwrap();
        assert!(added.starts_with("{\n  \"a\": 1,\n  \"b\": {\"x\": [1, 2]},\n  \"model_servers\": {"), "{added}");
        let v: Value = serde_json::from_str(&added).unwrap();
        assert_eq!(v["model_servers"]["k1"]["port"], 11434);
        m.insert("k2".into(), json!({"host": "10.0.0.2", "port": 1234}));
        let two = set_model_servers(&added, &m).unwrap();
        assert_eq!(serde_json::from_str::<Value>(&two).unwrap()["model_servers"].as_object().unwrap().len(), 2);
        m.remove("k1");
        let one = set_model_servers(&two, &m).unwrap();
        assert!(one.contains("k2") && !one.contains("k1"));
        let none = set_model_servers(&one, &Map::new()).unwrap();
        assert_eq!(none, raw, "removing the last entry restores the file byte for byte");
        // key in the middle and first
        let mid = "{\n  \"a\": 1,\n  \"model_servers\": {\"z\": {}},\n  \"c\": 2\n}\n";
        let r = set_model_servers(mid, &Map::new()).unwrap();
        assert_eq!(serde_json::from_str::<Value>(&r).unwrap(), json!({"a": 1, "c": 2}));
        let first = "{\n  \"model_servers\": {\"z\": {}},\n  \"c\": 2\n}\n";
        let r = set_model_servers(first, &Map::new()).unwrap();
        assert_eq!(serde_json::from_str::<Value>(&r).unwrap(), json!({"c": 2}));
    }

    fn temp_home(tag: &str) -> PathBuf {
        let h = std::env::temp_dir().join(format!("hz-modelsrv-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&h);
        fs::create_dir_all(h.join(".secrets")).unwrap();
        h
    }

    #[test]
    fn save_needs_confirm_stores_key_masked_and_removes() {
        let h = temp_home("save");
        let raw = "{\n  \"default_model\": \"q\"\n}\n";
        fs::write(h.join("horizon.json"), raw).unwrap();
        let lock = Mutex::new(());
        let free = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        let b = json!({"preset": "custom", "host": "127.0.0.1", "port": free, "key": "sk-SECRET-VALUE-123"});
        let (code, v) = save(&h, &lock, &b, 8091).unwrap_err();
        assert_eq!(code, 409);
        assert_eq!(v["needs_confirm"], true);
        assert!(!v.to_string().contains("SECRET-VALUE"), "key echoed in warning response");
        assert_eq!(fs::read_to_string(h.join("horizon.json")).unwrap(), raw, "nothing written before confirm");
        let mut b2 = b.clone();
        b2["confirm"] = json!(true);
        let ok = save(&h, &lock, &b2, 8091).unwrap();
        assert!(!ok.to_string().contains("SECRET-VALUE"), "key echoed in save response");
        let after = fs::read_to_string(h.join("horizon.json")).unwrap();
        assert!(!after.contains("SECRET-VALUE"), "key must not be stored in horizon.json itself");
        assert!(after.contains("api_key_file"));
        let id = ok["id"].as_str().unwrap().to_string();
        assert_eq!(fs::read_to_string(key_path(&h, &id)).unwrap(), "sk-SECRET-VALUE-123");
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(fs::metadata(key_path(&h, &id)).unwrap().permissions().mode() & 0o777, 0o600);
        let cfg: Value = serde_json::from_str(&after).unwrap();
        let pl = public_list(&cfg).to_string();
        assert!(!pl.contains("SECRET-VALUE") && !pl.contains("modelsrv-") && pl.contains("has_key"));
        assert_eq!(save(&h, &lock, &b2, 8091).unwrap_err().0, 409, "duplicate refused");
        let r = remove(&h, &lock, &json!({"id": id})).unwrap();
        assert_eq!(r["removed"], id.as_str());
        assert_eq!(fs::read_to_string(h.join("horizon.json")).unwrap(), raw, "removed: horizon.json is byte-identical again");
        assert!(!key_path(&h, &id).exists());
        assert_eq!(save(&h, &lock, &json!({"preset": "ollama", "host": "8.8.8.8", "port": 11434}), 8091).unwrap_err().0, 403);
        assert_eq!(save(&h, &lock, &json!({"preset": "ollama", "host": "127.0.0.1", "port": 1, "key": "x"}), 8091).unwrap_err().0, 400);
        let _ = fs::remove_dir_all(&h);
    }
}
