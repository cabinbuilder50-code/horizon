//! Optional xAI Grok backend: OpenAI-compatible chat completions over HTTPS via system curl.
//! The API key is never placed on argv or in the child environment.

use serde_json::{json, Value};
use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

const DEFAULT_MODEL: &str = "grok-4.7";
const CHAT_URL: &str = "https://api.x.ai/v1/chat/completions";
const STRIP_KEYS: &[&str] = &[
    "chat_template_kwargs",
    "enable_thinking",
    "return_progress",
    "chat_template",
];

pub enum Error {
    MissingKey,
    Remote,
}

impl Error {
    pub fn public_msg(&self) -> &'static str {
        match self {
            Error::MissingKey => "Grok key missing: put it in ~/.horizon/grok.key (chmod 600)",
            Error::Remote => "remote chat failed",
        }
    }
}

pub struct Up {
    pub status: u16,
    pub ctype: String,
    pub body: Box<dyn Read>,
    _child: Option<Child>,
    _temps: Vec<PathBuf>,
}

impl Drop for Up {
    fn drop(&mut self) {
        if let Some(mut c) = self._child.take() {
            let _ = c.kill();
            let _ = c.wait();
        }
        for p in self._temps.drain(..) {
            let _ = fs::remove_file(p);
        }
    }
}

pub fn key_dir() -> PathBuf {
    PathBuf::from(std::env::var_os("HOME").unwrap_or_else(|| "/".into())).join(".horizon")
}

pub fn key_path() -> PathBuf {
    key_dir().join("grok.key")
}

pub fn ensure_key_dir() {
    let dir = key_dir();
    if !dir.exists() {
        let _ = fs::DirBuilder::new().mode(0o700).create(&dir);
    }
}

pub fn is_xai(model: &str) -> bool {
    let m = model.trim();
    m.eq_ignore_ascii_case("xai")
        || m.split_once('/').is_some_and(|(p, _)| p.eq_ignore_ascii_case("xai"))
}

pub fn upstream_model(model: &str) -> String {
    let m = model.trim();
    if let Some((_, rest)) = m.split_once('/') {
        let rest = rest.trim();
        if !rest.is_empty() {
            return rest.to_string();
        }
    }
    DEFAULT_MODEL.to_string()
}

pub fn xai_model_ids(cfg: &Value) -> Vec<String> {
    cfg.get("backends")
        .and_then(|b| b.get("xai"))
        .and_then(|x| x.get("models"))
        .and_then(|m| m.as_array())
        .map(|a| {
            a.iter()
                .filter_map(|v| v.as_str())
                .map(|s| s.trim().to_string())
                .filter(|s| !s.is_empty() && !s.contains('/'))
                .collect()
        })
        .filter(|v: &Vec<String>| !v.is_empty())
        .unwrap_or_else(|| vec![DEFAULT_MODEL.to_string()])
}

pub fn append_models(mut list: Value, cfg: &Value) -> Value {
    if !list.is_object() {
        list = json!({"object": "list", "data": []});
    }
    if list.get("data").and_then(|d| d.as_array()).is_none() {
        list["data"] = json!([]);
    }
    let existing: Vec<String> = list["data"]
        .as_array()
        .map(|a| {
            a.iter()
                .filter_map(|m| m.get("id").and_then(|i| i.as_str()).map(|s| s.to_string()))
                .collect()
        })
        .unwrap_or_default();
    if let Some(data) = list["data"].as_array_mut() {
        for id in xai_model_ids(cfg) {
            let fid = format!("xai/{id}");
            if existing.iter().any(|e| e == &fid) {
                continue;
            }
            data.push(json!({"id": fid, "object": "model", "owned_by": "xai", "horizon_label": format!("{} · {id} (cloud)", xai_label(cfg))}));
        }
    }
    if list.get("object").is_none() {
        list["object"] = json!("list");
    }
    list
}

#[cfg(test)]
pub fn prepare_remote(body: Value) -> Value {
    prepare_remote_with(body, DEFAULT_MODEL)
}

pub fn prepare_remote_with(mut body: Value, default: &str) -> Value {
    if let Some(obj) = body.as_object_mut() {
        let model = obj.get("model").and_then(|m| m.as_str()).unwrap_or("").to_string();
        let mut up = upstream_model(&model);
        let rest = model.trim().split_once('/').map(|(_, r)| r.trim()).unwrap_or("");
        if rest.is_empty() {
            up = default.to_string();
        }
        obj.insert("model".into(), json!(up));
        for k in STRIP_KEYS {
            obj.remove(*k);
        }
    }
    body
}

fn key_usable(key: &str) -> bool {
    !key.is_empty()
        && !key.bytes().any(|b| b < 0x20 || b == b'"' || b == 0x7f)
        && key.len() < 4096
}

#[allow(dead_code)]
pub fn load_key() -> Result<String, Error> {
    let raw = fs::read_to_string(key_path()).map_err(|_| Error::MissingKey)?;
    let key = raw.trim().to_string();
    if key.is_empty() {
        return Err(Error::MissingKey);
    }
    if !key_usable(&key) {
        return Err(Error::Remote);
    }
    Ok(key)
}

thread_local! {
    static CONV_ID: std::cell::RefCell<String> = const { std::cell::RefCell::new(String::new()) };
}

/// Stable per-conversation id sent as x-grok-conv-id (xAI routes a conversation to the same cache). Set per request thread.
pub fn set_conv_id(id: &str) {
    let ok: String = id.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-' || *c == '_').take(64).collect();
    CONV_ID.with(|c| *c.borrow_mut() = ok);
}

/// The conversation id set for this request thread (empty when none), for log lines.
pub fn conv_id() -> String {
    CONV_ID.with(|c| c.borrow().clone())
}

fn curl_config(url: &str, key: &str, body_path: &Path, hdr_path: &Path) -> String {
    let conv = CONV_ID.with(|c| c.borrow().clone());
    curl_config_conv(url, key, body_path, hdr_path, &conv)
}

fn curl_config_conv(url: &str, key: &str, body_path: &Path, hdr_path: &Path, conv: &str) -> String {
    let conv_line = if conv.is_empty() { String::new() } else { format!("header = \"x-grok-conv-id: {conv}\"\n") };
    let body = body_path.display().to_string().replace('\\', "\\\\").replace('"', "\\\"");
    let hdr = hdr_path.display().to_string().replace('\\', "\\\\").replace('"', "\\\"");
    format!(
        "url = \"{url}\"\nrequest = \"POST\"\nheader = \"Content-Type: application/json\"\nheader = \"Accept: application/json, text/event-stream\"\nheader = \"Authorization: Bearer {key}\"\n{conv_line}data = \"@{body}\"\ndump-header = \"{hdr}\"\n"
    )
}

fn parse_headers(raw: &str) -> (u16, String) {
    let mut status = 502u16;
    let mut ctype = String::new();
    let blocks: Vec<&str> = raw.split("\r\n\r\n").filter(|b| !b.trim().is_empty()).collect();
    let block = blocks.last().copied().unwrap_or(raw);
    for (i, line) in block.lines().enumerate() {
        let line = line.trim_end_matches('\r');
        if i == 0 {
            if let Some(c) = line.split_whitespace().nth(1).and_then(|c| c.parse().ok()) {
                status = c;
            }
        } else if let Some((k, v)) = line.split_once(':') {
            if k.eq_ignore_ascii_case("content-type") {
                ctype = v.trim().to_string();
            }
        }
    }
    (status, ctype)
}

fn wait_headers(path: &Path, child: &mut Child, timeout: Duration) -> Result<String, Error> {
    let t0 = Instant::now();
    loop {
        if let Ok(s) = fs::read_to_string(path) {
            if s.contains("\r\n\r\n") || s.contains("\n\n") {
                return Ok(s);
            }
        }
        if t0.elapsed() > timeout {
            return Err(Error::Remote);
        }
        if let Ok(Some(_)) = child.try_wait() {
            let s = fs::read_to_string(path).unwrap_or_default();
            if s.trim().is_empty() {
                return Err(Error::Remote);
            }
            return Ok(s);
        }
        std::thread::sleep(Duration::from_millis(20));
    }
}

pub fn proxy_chat(body: &Value, key: &str) -> Result<Up, Error> {
    proxy_post(CHAT_URL, body, key, Duration::from_secs(30))
}

/// POST a JSON body to an api.x.ai URL via curl (key only in curl's stdin config). header_wait: how long to wait for response headers.
pub fn proxy_post(url: &str, body: &Value, key: &str, header_wait: Duration) -> Result<Up, Error> {
    if !key_usable(key) {
        return Err(Error::Remote);
    }
    let dir = key_dir();
    let pid = std::process::id();
    let body_path = dir.join(format!(".grok-body-{pid}"));
    let hdr_path = dir.join(format!(".grok-hdr-{pid}"));
    let _ = fs::remove_file(&body_path);
    let _ = fs::remove_file(&hdr_path);
    {
        let mut f = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&body_path)
            .map_err(|_| Error::Remote)?;
        f.write_all(body.to_string().as_bytes()).map_err(|_| Error::Remote)?;
    }
    let mut child = Command::new("curl")
        .args(["--no-progress-meter", "-N", "-K", "-"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| Error::Remote)?;
    {
        let mut stdin = child.stdin.take().ok_or(Error::Remote)?;
        if stdin.write_all(curl_config(url, key, &body_path, &hdr_path).as_bytes()).is_err() {
            let _ = child.kill();
            let _ = fs::remove_file(&body_path);
            let _ = fs::remove_file(&hdr_path);
            return Err(Error::Remote);
        }
    }
    let headers = match wait_headers(&hdr_path, &mut child, header_wait) {
        Ok(h) => h,
        Err(e) => {
            let _ = child.kill();
            let _ = child.wait();
            let _ = fs::remove_file(&body_path);
            let _ = fs::remove_file(&hdr_path);
            return Err(e);
        }
    };
    let (status, ctype) = parse_headers(&headers);
    let stdout = child.stdout.take().ok_or(Error::Remote)?;
    let _ = fs::remove_file(&body_path);
    Ok(Up {
        status,
        ctype,
        body: Box::new(stdout),
        _child: Some(child),
        _temps: vec![hdr_path],
    })
}

// ---------- per-config key path ----------

/// backends.xai.api_key_file ("~/" expanded), else ~/.horizon/grok.key. Path only; the value is never logged.
pub fn key_path_from(cfg: &Value) -> PathBuf {
    let home = PathBuf::from(std::env::var_os("HOME").unwrap_or_else(|| "/".into()));
    match cfg.pointer("/backends/xai/api_key_file").and_then(|v| v.as_str()).map(str::trim) {
        Some(p) if p.starts_with("~/") => home.join(&p[2..]),
        Some(p) if p.starts_with('/') => PathBuf::from(p),
        Some(p) if !p.is_empty() => home.join(p),
        _ => key_path(),
    }
}

pub fn load_key_from(cfg: &Value) -> Result<String, Error> {
    let raw = fs::read_to_string(key_path_from(cfg)).map_err(|_| Error::MissingKey)?;
    let key = raw.trim().to_string();
    if key.is_empty() {
        return Err(Error::MissingKey);
    }
    if !key_usable(&key) {
        return Err(Error::Remote);
    }
    Ok(key)
}

pub fn xai_str(cfg: &Value, k: &str, dflt: &str) -> String {
    cfg.get("backends")
        .and_then(|b| b.get("xai"))
        .and_then(|x| x.get(k))
        .and_then(|v| v.as_str())
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| dflt.to_string())
}

pub fn xai_default_model(cfg: &Value) -> String {
    let m = xai_str(cfg, "default_model", DEFAULT_MODEL);
    if m.contains('/') { DEFAULT_MODEL.to_string() } else { m }
}

pub fn xai_label(cfg: &Value) -> String {
    xai_str(cfg, "label", "xAI Grok")
}

// ---------- media: images + video (server-side only; the browser never talks to x.ai) ----------

const API: &str = "https://api.x.ai/v1";
static SEQ: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

fn seq() -> u64 {
    SEQ.fetch_add(1, std::sync::atomic::Ordering::Relaxed)
}

fn cfg_quote(s: &str) -> String {
    s.replace('\\', "\\\\").replace('"', "\\\"")
}

/// One HTTPS request via system curl; config (incl. the auth header) goes over stdin, never argv/env.
fn run_curl(method: &str, url: &str, key: Option<&str>, body: Option<&Value>, out_file: Option<&Path>, max_secs: u64) -> Result<(u16, Vec<u8>), Error> {
    ensure_key_dir();
    let mut cfg = format!(
        "url = \"{}\"\nrequest = \"{method}\"\nmax-time = {max_secs}\nconnect-timeout = 15\nwrite-out = \"\\n%{{http_code}}\"\n",
        cfg_quote(url)
    );
    let mut temps: Vec<PathBuf> = Vec::new();
    if let Some(k) = key {
        if !key_usable(k) {
            return Err(Error::Remote);
        }
        cfg.push_str(&format!("header = \"Authorization: Bearer {k}\"\n"));
    }
    if let Some(b) = body {
        let p = key_dir().join(format!(".grok-req-{}-{}", std::process::id(), seq()));
        let _ = fs::remove_file(&p);
        let mut f = OpenOptions::new().write(true).create_new(true).mode(0o600).open(&p).map_err(|_| Error::Remote)?;
        f.write_all(b.to_string().as_bytes()).map_err(|_| Error::Remote)?;
        cfg.push_str("header = \"Content-Type: application/json\"\n");
        cfg.push_str(&format!("data = \"@{}\"\n", cfg_quote(&p.display().to_string())));
        temps.push(p);
    }
    if let Some(o) = out_file {
        cfg.push_str(&format!("output = \"{}\"\n", cfg_quote(&o.display().to_string())));
    }
    let res = (|| {
        let mut child = Command::new("curl")
            .args(["--silent", "-K", "-"])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|_| Error::Remote)?;
        {
            let mut si = child.stdin.take().ok_or(Error::Remote)?;
            si.write_all(cfg.as_bytes()).map_err(|_| Error::Remote)?;
        }
        let out = child.wait_with_output().map_err(|_| Error::Remote)?;
        let mut raw = out.stdout;
        let nl = raw.iter().rposition(|b| *b == b'\n').ok_or(Error::Remote)?;
        let code: u16 = std::str::from_utf8(&raw[nl + 1..]).ok().and_then(|s| s.trim().parse().ok()).unwrap_or(0);
        raw.truncate(nl);
        if code == 0 {
            return Err(Error::Remote);
        }
        Ok((code, raw))
    })();
    for p in temps {
        let _ = fs::remove_file(p);
    }
    res
}

pub fn b64_encode(b: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(b.len().div_ceil(3) * 4);
    for c in b.chunks(3) {
        let n = (c[0] as u32) << 16 | (*c.get(1).unwrap_or(&0) as u32) << 8 | *c.get(2).unwrap_or(&0) as u32;
        out.push(T[(n >> 18) as usize & 63] as char);
        out.push(T[(n >> 12) as usize & 63] as char);
        out.push(if c.len() > 1 { T[(n >> 6) as usize & 63] as char } else { '=' });
        out.push(if c.len() > 2 { T[n as usize & 63] as char } else { '=' });
    }
    out
}

fn b64_decode(s: &str) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(s.len() * 3 / 4);
    let (mut acc, mut bits) = (0u32, 0u32);
    for c in s.bytes() {
        let v = match c {
            b'A'..=b'Z' => c - b'A',
            b'a'..=b'z' => c - b'a' + 26,
            b'0'..=b'9' => c - b'0' + 52,
            b'+' | b'-' => 62,
            b'/' | b'_' => 63,
            b'=' | b'\n' | b'\r' | b' ' => continue,
            _ => return None,
        } as u32;
        acc = (acc << 6) | v;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((acc >> bits) as u8);
            acc &= (1 << bits) - 1;
        }
    }
    Some(out)
}

fn img_ext(b: &[u8]) -> &'static str {
    if b.starts_with(&[0x89, b'P', b'N', b'G']) {
        "png"
    } else if b.len() > 12 && &b[0..4] == b"RIFF" && &b[8..12] == b"WEBP" {
        "webp"
    } else {
        "jpg"
    }
}

/// Only fetch result files from xAI's own HTTPS hosts.
fn xai_result_url_ok(u: &str) -> bool {
    let Some(rest) = u.strip_prefix("https://") else { return false };
    let host = rest.split(|c| c == '/' || c == '?' || c == '#').next().unwrap_or("");
    let host = host.split(':').next().unwrap_or("").to_ascii_lowercase();
    !host.is_empty() && (host == "x.ai" || host.ends_with(".x.ai"))
}

fn stamp() -> String {
    let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis()).unwrap_or(0);
    format!("{t}-{}", seq())
}

fn api_err(code: u16, raw: &[u8]) -> String {
    let v: Value = serde_json::from_slice(raw).unwrap_or(Value::Null);
    let msg = v
        .pointer("/error/message")
        .and_then(|m| m.as_str())
        .or_else(|| v.get("error").and_then(|m| m.as_str()))
        .or_else(|| v.get("message").and_then(|m| m.as_str()))
        .or_else(|| v.get("code").and_then(|m| m.as_str()))
        .unwrap_or("");
    let msg: String = msg.chars().take(200).collect();
    format!("xAI HTTP {code}{}{}", if msg.is_empty() { "" } else { ": " }, msg).replace("xai-", "[id]-")
}

pub struct Media {
    pub file: String,
    pub model: String,
    pub secs: f32,
}

pub fn generate_image(key: &str, model: &str, prompt: &str, media_dir: &Path) -> Result<Media, String> {
    let t0 = Instant::now();
    fs::create_dir_all(media_dir).map_err(|e| format!("media dir: {e}"))?;
    let body = json!({"model": model, "prompt": prompt, "n": 1, "response_format": "b64_json"});
    let (code, raw) = run_curl("POST", &format!("{API}/images/generations"), Some(key), Some(&body), None, 120)
        .map_err(|_| "image request failed (network)".to_string())?;
    if code != 200 {
        return Err(api_err(code, &raw));
    }
    let v: Value = serde_json::from_slice(&raw).map_err(|_| "image response not JSON".to_string())?;
    let item = v.pointer("/data/0").cloned().unwrap_or(Value::Null);
    let bytes = if let Some(b) = item.get("b64_json").and_then(|b| b.as_str()) {
        b64_decode(b).ok_or_else(|| "bad base64 in image response".to_string())?
    } else if let Some(u) = item.get("url").and_then(|u| u.as_str()) {
        if !xai_result_url_ok(u) {
            return Err("image URL not on an x.ai host; refused".into());
        }
        let tmp = media_dir.join(format!(".dl-{}", stamp()));
        let (c, _) = run_curl("GET", u, None, None, Some(&tmp), 120).map_err(|_| "image download failed".to_string())?;
        let b = fs::read(&tmp).unwrap_or_default();
        let _ = fs::remove_file(&tmp);
        if c != 200 {
            return Err(format!("image download HTTP {c}"));
        }
        b
    } else {
        return Err("image response had no data".into());
    };
    if bytes.len() < 64 {
        return Err("image was empty".into());
    }
    let file = format!("grok-img-{}.{}", stamp(), img_ext(&bytes));
    fs::write(media_dir.join(&file), &bytes).map_err(|e| format!("save: {e}"))?;
    Ok(Media { file, model: model.to_string(), secs: t0.elapsed().as_secs_f32() })
}

/// Start, poll until done/failed/timeout, then download the temporary mp4 into media_dir right away.
/// `tick` runs after each poll (SSE keepalives) with the status string.
#[allow(clippy::too_many_arguments)]
pub fn generate_video(
    key: &str,
    model: &str,
    prompt: &str,
    duration: u64,
    resolution: &str,
    media_dir: &Path,
    timeout: Duration,
    tick: &mut dyn FnMut(&str),
    log: &dyn Fn(&str),
    image_data_uri: Option<&str>,
) -> Result<Media, String> {
    let t0 = Instant::now();
    fs::create_dir_all(media_dir).map_err(|e| format!("media dir: {e}"))?;
    let mut body = json!({"model": model, "prompt": prompt, "duration": duration, "resolution": resolution});
    if let Some(u) = image_data_uri {
        body["image"] = json!({"url": u});
    }
    let (code, raw) = run_curl("POST", &format!("{API}/videos/generations"), Some(key), Some(&body), None, 60)
        .map_err(|_| "video start failed (network)".to_string())?;
    if !(200..300).contains(&code) {
        return Err(api_err(code, &raw));
    }
    let v: Value = serde_json::from_slice(&raw).map_err(|_| "video start response not JSON".to_string())?;
    let id = v.get("request_id").and_then(|i| i.as_str()).unwrap_or("").to_string();
    if id.is_empty() || !id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_') {
        return Err("video start returned no usable request_id".into());
    }
    log(&format!("GROK video started id={id} model={model} duration={duration}s resolution={resolution}"));
    let url = loop {
        if t0.elapsed() > timeout {
            return Err(format!("video not done after {}s (request {id})", timeout.as_secs()));
        }
        std::thread::sleep(Duration::from_secs(5));
        let (c, raw) = match run_curl("GET", &format!("{API}/videos/{id}"), Some(key), None, None, 30) {
            Ok(x) => x,
            Err(_) => {
                tick("poll-error");
                continue;
            }
        };
        let v: Value = serde_json::from_slice(&raw).unwrap_or(Value::Null);
        let status = v
            .get("status")
            .and_then(|s| s.as_str())
            .unwrap_or(if c < 300 { "pending" } else { "http-error" })
            .to_string();
        tick(&status);
        match status.as_str() {
            "done" | "completed" | "succeeded" => {
                let u = v
                    .pointer("/video/url")
                    .and_then(|u| u.as_str())
                    .or_else(|| v.get("url").and_then(|u| u.as_str()))
                    .unwrap_or("");
                if u.is_empty() {
                    return Err("video done but no URL".into());
                }
                break u.to_string();
            }
            "failed" | "expired" | "error" | "cancelled" => {
                return Err(format!("video {status}: {}", api_err(c, &raw)));
            }
            _ => {
                if c >= 400 && c != 404 && c != 429 && c < 500 {
                    return Err(api_err(c, &raw));
                }
            }
        }
    };
    if !xai_result_url_ok(&url) {
        return Err("video URL not on an x.ai host; refused".into());
    }
    let file = format!("grok-vid-{}.mp4", stamp());
    let dest = media_dir.join(&file);
    let tmp = media_dir.join(format!(".{file}.part"));
    let (c, _) = run_curl("GET", &url, None, None, Some(&tmp), 180).map_err(|_| "video download failed".to_string())?;
    let size = fs::metadata(&tmp).map(|m| m.len()).unwrap_or(0);
    if c != 200 || size < 1024 {
        let _ = fs::remove_file(&tmp);
        return Err(format!("video download HTTP {c} size={size}"));
    }
    fs::rename(&tmp, &dest).map_err(|e| format!("save: {e}"))?;
    Ok(Media { file, model: model.to_string(), secs: t0.elapsed().as_secs_f32() })
}

#[cfg(test)]
mod tests {
    #[test]
    fn curl_config_carries_conv_id_only_when_set() {
        let p = Path::new("/tmp/b.json");
        let h = Path::new("/tmp/h.txt");
        let with = curl_config_conv("https://api.x.ai/v1/chat/completions", "K", p, h, "hz-0123abcd");
        assert!(with.contains("header = \"x-grok-conv-id: hz-0123abcd\"\n"));
        assert!(with.find("x-grok-conv-id").unwrap() < with.find("data = ").unwrap());
        let without = curl_config_conv("https://api.x.ai/v1/chat/completions", "K", p, h, "");
        assert!(!without.contains("x-grok-conv-id"));
        set_conv_id("hz-ab\"cd\nX");
        assert_eq!(CONV_ID.with(|c| c.borrow().clone()), "hz-abcdX");
        set_conv_id("");
    }

    use super::*;

    #[test]
    fn prefix_and_default() {
        assert!(is_xai("xai/grok-4"));
        assert!(is_xai("XAI/grok-4"));
        assert!(is_xai("xai/"));
        assert!(!is_xai("Qwen4-35B-A3B-oQ4e-mtp"));
        assert!(!is_xai("grok-4"));
        assert_eq!(upstream_model("xai/grok-4"), "grok-4");
        assert_eq!(upstream_model("xai/"), DEFAULT_MODEL);
        assert_eq!(upstream_model("xai/grok-4.7"), "grok-4.7");
    }

    #[test]
    fn strips_omlx_keeps_tools() {
        let v = prepare_remote(json!({
            "model": "xai/grok-4",
            "messages": [{"role":"user","content":"hi"}],
            "stream": true,
            "chat_template_kwargs": {"enable_thinking": false},
            "enable_thinking": false,
            "tools": [{"type":"function"}],
            "tool_choice": "auto",
            "return_progress": true,
            "temperature": 0.2
        }));
        assert_eq!(v["model"], "grok-4");
        assert_eq!(v["temperature"], 0.2);
        assert!(v.get("chat_template_kwargs").is_none());
        assert!(v.get("enable_thinking").is_none());
        // tools / tool_choice pass through to xAI (OpenAI function calling) so Grok can use the hz__ tools.
        assert_eq!(v["tools"][0]["type"], "function");
        assert_eq!(v["tool_choice"], "auto");
        assert!(v.get("return_progress").is_none());
    }

    #[test]
    fn key_path_is_under_home_horizon() {
        assert_eq!(key_path(), key_dir().join("grok.key"));
        assert!(key_path().ends_with(".horizon/grok.key"));
    }

    #[test]
    fn key_rejects_quotes_and_controls() {
        assert!(key_usable("ok-secret"));
        assert!(!key_usable(""));
        assert!(!key_usable("has\"quote"));
        assert!(!key_usable("line\nbreak"));
    }

    #[test]
    fn models_merge_and_studio_down() {
        let cfg = json!({"backends":{"xai":{"models":["grok-4"]}}});
        let empty = append_models(json!({}), &cfg);
        assert_eq!(empty["data"][0]["id"], "xai/grok-4");
        assert_eq!(empty["data"][0]["owned_by"], "xai");
        let studio = append_models(json!({"object":"list","data":[{"id":"Qwen4-35B-A3B-oQ4e-mtp"}]}), &cfg);
        assert_eq!(studio["data"][0]["id"], "Qwen4-35B-A3B-oQ4e-mtp");
        assert_eq!(studio["data"][1]["id"], "xai/grok-4");
        let dup = append_models(json!({"data":[{"id":"xai/grok-4"}]}), &cfg);
        assert_eq!(dup["data"].as_array().unwrap().len(), 1);
    }

    #[test]
    fn b64_and_hosts() {
        assert_eq!(b64_decode("aGVsbG8=").unwrap(), b"hello");
        for s in ["", "a", "ab", "abc", "abcd", "hello world"] {
            assert_eq!(b64_decode(&b64_encode(s.as_bytes())).unwrap(), s.as_bytes());
        }
        assert_eq!(b64_encode(b"hello"), "aGVsbG8=");
        assert!(xai_result_url_ok("https://vidgen.x.ai/a/b.mp4?x=1"));
        assert!(!xai_result_url_ok("https://evil.com/x.ai"));
        assert!(!xai_result_url_ok("http://vidgen.x.ai/a.mp4"));
        assert!(!xai_result_url_ok("https://x.ai.evil.com/a.mp4"));
    }

    #[test]
    fn key_path_and_defaults_from_cfg() {
        let p = key_path_from(&json!({"backends":{"xai":{"api_key_file":"~/.horizon/grok.key"}}}));
        assert!(p.ends_with(".horizon/grok.key"));
        assert_eq!(xai_default_model(&json!({"backends":{"xai":{"default_model":"grok-4.6"}}})), "grok-4.6");
        assert_eq!(prepare_remote_with(json!({"model":"xai/"}), "grok-4.6")["model"], "grok-4.6");
        assert_eq!(prepare_remote_with(json!({"model":"xai/grok-4.3"}), "grok-4.6")["model"], "grok-4.3");
    }

    #[test]
    fn default_model_list_when_backends_absent() {
        let ids = xai_model_ids(&json!({}));
        assert_eq!(ids, vec!["grok-4.7"]);
    }
}
