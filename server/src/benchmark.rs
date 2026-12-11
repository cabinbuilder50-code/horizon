//! HD-99: horizon__benchmark, a native tool served by Horizon itself (no MCP process), for the Benchmark bot.
//! Real mode sends agents/benchmark/sweep-prompt.md to one target bot through Horizon's own /v1/chat/completions
//! (horizon_agent=<target>, same path as a page request), waits for it to finish, then runs the metrics collector
//! with a fixed argv (no shell). dry_run writes synthetic log lines to a temp log and runs the collector on that,
//! with a temp CSV: no model call, no network, data/bot-metrics.csv untouched. One run at a time.
//! HD-107: model keepers (keeper.rs): profiles/<model>/ holds dials.json, history.json, keeper.md, recommendations.json, keeper.json; model_dials reads a starter {"dials": [...], "starter": true} file as dial_source keeper-starter; roster and status show the keeper path; a sweep refreshes history.json + recommendations.json; action=keepers lists (and, with detect/models_json, detects) keepers.
//! HD-106: a dial sweep chains passes by itself: after each pass the next starts on the tightened ranges until every dial converges (range change < converge_pct of its width, default 10) or max_passes (default 3); cancel stops the chain.
//! HD-105: dials=[...] runs a dial sweep (the sweep prompt once per grid value); the server proposes tighter ranges, saves profiles/<model>/<bot>/ranges.json and the next sweep uses them (ranges="wide" forces the wide grid). The collector is told the run's model and prompt size so it never counts other requests.
//! HD-104: target=all runs a server-side sweep (one worker, one bot at a time, archive CSV + HTML report when done).
//! HD-103: a real run starts a background worker and returns at once (status action polls it); Grok (xai) bots are refused in every mode.
use serde_json::{json, Value};
use std::fs;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const TOOL_NAME: &str = "horizon__benchmark";
pub const GROK_REFUSAL: &str = "REFUSED: Grok (xai) bots are out of Benchmark's scope (locals only)";
const CHAT_TIMEOUT_SECS: u64 = 900;
const COLLECT_TIMEOUT_SECS: u64 = 120;

pub const TOOL_DESC: &str = "Benchmark bot only. Runs the Stage 2 sweep prompt (agents/benchmark/sweep-prompt.md) against ONE local Horizon bot and returns the metrics collector's CSV row(s) (ttfb, prefill, tokens/s, MTP acceptance, cache hit, context use). LOCALS ONLY: Grok (xai) bots are refused in every mode. Arguments: target (bot slug, case-insensitive, never benchmark; target='list' = roster), model (optional; a local bot runs only its own model), run_id (letters a-z, digits, dot, dash, underscore), dry_run (true = no model call: synthetic log, temp CSV, one row back, instant). ROSTER: target='list' returns JSON {bots:[local bots with slug, backend, model, profile], excluded_grok:[Grok bots left out]} with no model call. BACKGROUND RUNS: a real run (dry_run not true) starts a background worker and returns at once with {started:true, run_id, target, model, status_hint}; poll it with {action:'status', run_id:'...'} (no run_id = the current or last run): running (elapsed_s), done (rows, profile, chat_s) or failed (error). A real run can take minutes (up to 900 s chat plus 120 s collector). One run at a time: a second start returns BUSY at once with the running run id. SWEEP (benchmark all): target='all' (also 'benchmark all' or sweep=true) starts ONE server-side sweep over the live local roster (no benchmark, no Grok), optional only=[slugs] and skip=[slugs]; it returns at once {started:true, sweep_id, bots, model, status_hint}. The server runs the bots one after another (same per-bot run path, run_id <sweep_id>-<slug>), saves rows and profile per bot as each finishes, records a failed bot and goes on. Poll {action:'status', sweep_id} (no id = the current or last run): overall running, done or failed plus a per-bot list (pending, running with elapsed, done with rows/profile/chat_s, failed with error) and current_bot; a finished sweep also carries archive_csv, report_path and report_url (a ready markdown link to the HTML report). {action:'cancel'} stops the sweep after the current bot. A sweep holds the single-run slot: any other start gets BUSY. Never start bots one by one for a sweep. AUTONOMOUS (HD-106): target='all' ('benchmark all') with no dials runs the chain on every local bot over the default dials temperature, top_p, top_k, thinking_budget (other dials only when named); pass 1 has 5 values per dial, later passes 3, only dials still moving are re-swept; max_total_requests (default 180) caps the chain (stop_reason request_cap). baseline=true (or quick=true, dials=[]) = one baseline request per bot. The report adds per bot 'Recommended settings (proposed, not applied)' from speed only, also saved as recommendations.json. Every request is a fresh chat (one user message, no history). CHAIN (HD-106): a dial sweep runs pass after pass by itself, each on the ranges the previous pass tightened, until every dial's range moves less than converge_pct (default 10) percent of its width, or max_passes (default 3); still ONE call that returns a sweep_id at once, then poll status (pass, max_passes, chain with each dial's low/high/change_pct, stop_reason converged|max_passes|failed|cancelled). Cancel stops the whole chain. Worst case = pass 1 + (max_passes-1) x dials x bots x 3, capped by max_total_requests (per pass 100). DIAL SWEEP (HD-105): dials=[\"temperature\",...] with target=<bot> or target=all sends the sweep prompt once per grid value of each dial (5 values per dial, wide defaults in the server, or the saved tightened band from profiles/<model>/<bot>/ranges.json; ranges=\"wide\" forces the wide grid). After the sweep the server applies a fixed rule per dial (floor = where the metric starts moving >5%, ceiling = where it flattens <3%, 10% margin, clamped to the wide range, min 3 points else wide kept with a reason), saves ranges.json and shows the curve, the band and a next-pass table in the report. action=ranges target=<bot> reads the wide defaults and the saved ranges. Cost: one real model call per grid value, so dials sweeps are opt-in. PROFILES: every real run saves its rows to agents/benchmark/profiles/<model>/<bot>/results.csv and writes settings.json there; data/bot-metrics.csv is still appended. A dry run saves a profile only when profile_model=<fake id> is given. Read a profile with {action:'profile', target:'<slug>', model:'<model id, optional>', last_n:10}. Profile model ids must match [A-Za-z0-9._-]{1,96}, no slashes, no '..'. MODEL KEEPERS (HD-107): every local model has a keeper folder agents/benchmark/profiles/<model-id>/ with dials.json (the dial list; a new model gets a starter list of the 4 defaults, dial_source keeper-starter), history.json (sweep-history summary, refreshed after each sweep), keeper.md (model-adaptation notes), recommendations.json (model-level latest proposed settings, applied=false) and keeper.json (index). Horizon creates missing keeper files by itself when it sees a new local model (startup, GET /v1/models, horizon.json, agent model fields); Grok/xai models get none. action=keepers lists them; roster and status show each keeper path. Nothing in a keeper is ever applied to a bot.";

pub fn tool_def() -> Value {
    let schema = json!({
        "type": "object",
        "properties": {
            "target": {"type": "string", "description": "Local bot slug to benchmark (agents/<slug>/agent.md), case-insensitive. Not benchmark itself. list = roster mode: return the local bots (and the excluded Grok bots)."},
            "model": {"type": "string", "description": "Optional model override. A local bot runs only its own model."},
            "run_id": {"type": "string", "description": "Run label, [a-z0-9._-], max 64. Default <target>-<model>-<epoch>."},
            "dry_run": {"type": "boolean", "description": "true: no model call; synthetic log + temp CSV; returns exactly one row, instantly."},
            "confirm_spend": {"type": "boolean", "description": "Ignored. Grok (xai) bots are refused in every mode."},
            "action": {"type": "string", "enum": ["profile", "status", "cancel", "ranges", "keepers"], "description": "keepers = HD-107 model keepers: list every profiles/<model>/ keeper (dials.json, history.json, keeper.md, recommendations.json, keeper.json); with detect=[model ids] or models_json, run keeper detection for those ids. ranges = the wide dial defaults plus the saved ranges.json of target (read only). cancel = stop the current sweep after its current point. status = state of a background run or sweep (run_id optional: default the current or last run). profile = read back a bot's stored profile for a model: settings.json plus the last N rows of results.csv."},
            "only": {"type": "array", "items": {"type": "string"}, "description": "target=all only: sweep just these local bots (validated against the roster; Grok bots refused)."},
            "skip": {"type": "array", "items": {"type": "string"}, "description": "target=all only: leave these local bots out."},
            "sweep": {"type": "boolean", "description": "true = same as target=all."},
            "dials": {"type": "array", "items": {"type": "string"}, "description": "HD-105 dial sweep: send the sweep prompt once per grid value of each listed dial (temperature, top_p, top_k, min_p, presence_penalty, repetition_penalty, thinking_budget) on target=<bot> or target=all. The server then proposes tighter ranges and saves profiles/<model>/<bot>/ranges.json. Max 100 requests per sweep."},
            "baseline": {"type": "boolean", "description": "HD-106: true (or quick=true, or dials=[]) = one baseline request per bot, no dials, no chain. Without it, target=all runs the autonomous chain."},
            "quick": {"type": "boolean", "description": "Same as baseline=true."},
            "max_total_requests": {"type": "integer", "description": "HD-106: cap on requests across the whole chain (1-500, default 180); the chain stops with stop_reason request_cap before a pass that would cross it."},
            "max_passes": {"type": "integer", "description": "HD-106, dial chain only: the most passes (1-10, default 3). 1 = a single pass as in HD-105."},
            "converge_pct": {"type": "number", "description": "HD-106, dials only: the chain stops as converged when every dial's range changes less than this percent of its width between two passes (default 10)."},
            "ranges": {"type": "string", "description": "dials only: \"wide\" = ignore any saved ranges.json and use the wide default grid; omitted or \"saved\" = use the saved tightened band when there is one."},
            "sweep_id": {"type": "string", "description": "action=status or cancel: the sweep to look at (default: the current or last run). With target=all: an optional label for the new sweep."},
            "profile_model": {"type": "string", "description": "Dry run only: also save the dry-run row into agents/benchmark/profiles/<profile_model>/<target>/ (use a fake id such as hd103-gate-model). Without it a dry run writes no profile."},
            "detect": {"type": "array", "items": {"type": "string"}, "description": "HD-107, action=keepers only: model ids to run keeper detection on (creates missing starter files; Grok/xai skipped, invalid ids refused)."},
            "models_json": {"type": "object", "description": "HD-107, action=keepers only: an OpenAI /v1/models style list {data:[{id}]} to run keeper detection on."},
            "last_n": {"type": "integer", "description": "action=profile: how many of the newest rows to return (default 10, max 200)."}
        },
        "required": []
    });
    json!({"name": TOOL_NAME, "description": TOOL_DESC, "inputSchema": schema.clone(), "parameters": schema})
}

pub fn ok_id(s: &str) -> bool {
    !s.is_empty() && s.len() <= 64 && s.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '.' || c == '_' || c == '-')
        && !s.starts_with('-') && !s.starts_with('.')
}

fn now() -> u64 { SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0) }

fn res(text: String, err: bool) -> Value { json!({"content": [{"type": "text", "text": text}], "isError": err}) }

/// Validated plan for one run.
#[derive(Debug, Clone, PartialEq)]
pub struct Plan { pub target: String, pub backend: String, pub model: String, pub run_id: String, pub dry_run: bool, pub extra: Value, pub fake_tps: Option<f64>, pub decoy: bool }

/// Validate the arguments against agents/ and horizon.json. Err = the refusal text for the model.
pub fn plan(home: &Path, cfg: &Value, args: &Value) -> Result<Plan, String> {
    // HD-100: target is case-insensitive ("Zenith" -> "zenith"); slug validation below is unchanged.
    let target = args.get("target").and_then(|v| v.as_str()).unwrap_or("").trim().to_ascii_lowercase();
    if target.is_empty() { return Err("REFUSED: target is required (a bot slug from /horizon/agents)".into()); }
    if !crate::agents::ok_slug(&target) { return Err(format!("REFUSED: target {:?} is not a valid bot slug", target.chars().take(40).collect::<String>())); }
    if target == "benchmark" { return Err("REFUSED: Benchmark does not benchmark itself".into()); }
    let Some(a) = crate::agents::find(home, &target) else { return Err(format!("REFUSED: unknown target {target:?}: no agents/{target}/agent.md")) };
    if a.backend == "xai" { return Err(GROK_REFUSAL.into()); }
    let dry_run = args.get("dry_run").and_then(|v| v.as_bool()).unwrap_or(false);
    let ovr = args.get("model").and_then(|v| v.as_str()).map(|s| s.trim().trim_start_matches("xai/").to_string()).filter(|s| !s.is_empty());
    let model = if a.backend == "xai" {
        let list: Vec<String> = cfg.pointer("/backends/xai/models").and_then(|m| m.as_array()).map(|v| v.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default();
        let m = ovr.clone().unwrap_or_else(|| a.model.trim_start_matches("xai/").to_string());
        if !list.iter().any(|x| x == &m) { return Err(format!("REFUSED: model {m:?} is not in horizon.json backends.xai.models {list:?}")); }
        m
    } else {
        let own = if a.model.is_empty() { cfg.get("default_model").and_then(|v| v.as_str()).unwrap_or("").to_string() } else { a.model.clone() };
        match ovr { Some(m) if m != own => return Err(format!("REFUSED: local bot {target} runs only its own model {own:?}, not {m:?}")), _ => own }
    };
    if !model.chars().all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '_' || c == '-') { return Err(format!("REFUSED: model id {model:?} has characters outside [a-zA-Z0-9._-]")); }
    let run_id = match args.get("run_id").and_then(|v| v.as_str()).map(str::trim).filter(|s| !s.is_empty()) {
        Some(r) => { if !ok_id(r) { return Err(format!("REFUSED: run_id {:?} must be [a-z0-9._-], 1-64 chars", r.chars().take(70).collect::<String>())); } r.to_string() }
        None => format!("{target}-{}-{}", model.to_lowercase(), now()),
    };
    let decoy = dry_run && args.get("fake_decoy").and_then(|v| v.as_bool()).unwrap_or(false);
    Ok(Plan { target, backend: a.backend, model, run_id, dry_run, extra: Value::Null, fake_tps: None, decoy })
}

/// Run a fixed argv with a timeout; returns (exit ok, stdout, stderr).
fn run_fixed(argv: &[String], secs: u64) -> Result<(bool, String, String), String> {
    let mut child = Command::new(&argv[0]).args(&argv[1..]).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped())
        .spawn().map_err(|e| format!("could not start collector: {e}"))?;
    let mut out = child.stdout.take().unwrap();
    let mut err = child.stderr.take().unwrap();
    let to = std::thread::spawn(move || { let mut s = String::new(); let _ = out.read_to_string(&mut s); s });
    let te = std::thread::spawn(move || { let mut s = String::new(); let _ = err.read_to_string(&mut s); s });
    let t0 = Instant::now();
    let status = loop {
        match child.try_wait() {
            Ok(Some(st)) => break st,
            Ok(None) if t0.elapsed() > Duration::from_secs(secs) => { let _ = child.kill(); let _ = child.wait(); return Err(format!("collector timed out after {secs}s")); }
            Ok(None) => std::thread::sleep(Duration::from_millis(50)),
            Err(e) => return Err(format!("collector wait failed: {e}")),
        }
    };
    Ok((status.success(), to.join().unwrap_or_default(), te.join().unwrap_or_default()))
}

fn collector_argv(home: &Path, p: &Plan, since: u64, log: &Path, out: &Path, studio: bool, user_bytes: usize) -> Vec<String> {
    let mut v = vec!["python3".to_string(), home.join("agents/benchmark/bot-metrics-collect.py").to_string_lossy().into_owned(),
        "--bot".into(), p.target.clone(), "--run-id".into(), p.run_id.clone(), "--since".into(), since.to_string(),
        "--log".into(), log.to_string_lossy().into_owned(), "--out".into(), out.to_string_lossy().into_owned()];
    // HD-105: only requests of this model whose last user message is the sweep prompt become rows (Benchmark's own chats and other bots are ignored)
    v.push("--expect-model".into()); v.push(p.model.clone());
    v.push("--expect-user-bytes".into()); v.push(user_bytes.to_string());
    if studio { v.push("--studio".into()); }
    v
}

/// Data rows of the CSV appended after byte offset 'from' (header excluded).
fn new_rows(path: &Path, from: u64) -> Vec<String> {
    let b = fs::read(path).unwrap_or_default();
    let tail = if (from as usize) <= b.len() { &b[from as usize..] } else { &b[..] };
    String::from_utf8_lossy(tail).lines().filter(|l| !l.trim().is_empty() && !l.starts_with("timestamp,")).map(String::from).collect()
}

/// Synthetic horizon.log lines for one fake request, in the live format the collector parses.
#[allow(dead_code)]
pub fn synthetic_lines(p: &Plan, t: u64) -> String { synthetic_lines_for(p, t, 7000) }

/// HD-105: user_bytes = size of the sweep prompt (the attribution fingerprint). p.fake_tps adds a usage line so the row carries tokens/s;
/// p.decoy nests a foreign Grok request (a different model, prompt and conv) inside the run, like Benchmark's own chat calls on a live box.
pub fn synthetic_lines_for(p: &Plan, t: u64, user_bytes: usize) -> String {
    if p.backend == "xai" {
        return format!("[{t}] BENCH dry-run synthetic request target={} run_id={}\n[{t}] CHAT remote=grok-responses model={} stream=true server_tools=[] tools_total=0 input_items=1\n[{t}] CHAT first-bytes ttfb=0.42s\n[{}] GROK usage input=1600 cached=1200 output=900 cost_in_usd_ticks=0 model={} conv=hz-dry-{}\n[{}] CHAT done total=5.42s\n",
            p.target, p.run_id, p.model, t + 5, p.model, p.run_id, t + 5);
    }
    let mut s = format!("[{t}] BENCH dry-run synthetic request target={} run_id={}\n[{t}] CHAT model={} stream=true thinking=true images=0 prompt_file=agent system_injected=true messages=[system:100,user:{user_bytes}]\n[{t}] CHAT first-bytes ttfb=0.42s\n", p.target, p.run_id, p.model);
    if p.decoy {
        s.push_str(&format!("[{}] CHAT model=grok-4.3 stream=true thinking=true images=0 prompt_file=agent system_injected=true messages=[system:900,user:55]\n[{}] CHAT remote=grok-responses model=grok-4.3 stream=true server_tools=[] tools_total=3 input_items=4\n[{}] CHAT first-bytes ttfb=0.90s\n[{}] GROK usage input=5000 cached=4000 output=300 cost_in_usd_ticks=0 model=grok-4.3 conv=hz-decoy-{}\n[{}] CHAT done total=2.00s\n",
            t + 1, t + 1, t + 2, t + 3, p.run_id, t + 3));
    }
    if let Some(tps) = p.fake_tps { s.push_str(&format!("[{}] GROK usage input=1600 cached=0 output={} cost_in_usd_ticks=0 model={} conv=\n", t + 5, (tps * 5.0).round().max(1.0) as u64, p.model)); }
    s.push_str(&format!("[{}] CHAT done total=5.42s\n", t + 5));
    s
}

static DRY_SEQ: AtomicU64 = AtomicU64::new(0);

struct DryOut { ok: bool, rows: Vec<String>, text: String, profile: Option<String> }

fn dry_core(home: &Path, cfg: &Value, p: &Plan, profile_model: Option<&str>, log: &dyn Fn(&str)) -> Result<DryOut, String> {
    let dir: PathBuf = std::env::temp_dir().join(format!("hz-bench-dry-{}-{}-{}", std::process::id(), now(), DRY_SEQ.fetch_add(1, Ordering::SeqCst)));
    fs::create_dir_all(&dir).map_err(|e| format!("dry run failed: temp dir: {e}"))?;
    let t = now().saturating_sub(10);
    let lp = dir.join("horizon-dry.log");
    let cp = dir.join("bot-metrics-dry.csv");
    let ub = fs::read_to_string(home.join("agents/benchmark/sweep-prompt.md")).map(|s| s.len()).unwrap_or(7000);
    let r = fs::write(&lp, synthetic_lines_for(p, t, ub)).map_err(|e| format!("temp log: {e}"))
        .and_then(|_| run_fixed(&collector_argv(home, p, t, &lp, &cp, false, ub), COLLECT_TIMEOUT_SECS));
    let out = match r {
        Ok((ok, so, se)) => {
            let rows = new_rows(&cp, 0);
            log(&format!("BENCH dry-run done target={} model={} run_id={} rows={} collector_ok={ok}", p.target, p.model, p.run_id, rows.len()));
            let hdr = fs::read_to_string(&cp).ok().and_then(|s| s.lines().next().map(String::from)).unwrap_or_default();
            let mut prof = String::new();
            let mut prof_rel = None;
            if let (Some(pm), true) = (profile_model, ok && rows.len() == 1) {
                match save_profile(home, cfg, p, pm, &rows, true) {
                    Ok(rel) => { log(&format!("BENCH profile saved {rel} rows=1 dry_run=true")); prof = format!("\nprofile saved: {rel}"); prof_rel = Some(rel); }
                    Err(e) => { log(&format!("BENCH profile fail {}", e.replace('\n', " "))); prof = format!("\nprofile NOT saved: {e}"); }
                }
            }
            let txt = format!("DRY RUN (no model call, temp CSV, data/bot-metrics.csv untouched). target={} model={} run_id={}\nrows={}\n{}\n{}\ncollector: {}{}",
                p.target, p.model, p.run_id, rows.len(), hdr, rows.join("\n"), so.trim(), if se.trim().is_empty() { String::new() } else { format!(" | {}", se.trim()) }) + &prof;
            Ok(DryOut { ok, rows, text: txt, profile: prof_rel })
        }
        Err(e) => { log(&format!("BENCH dry-run fail target={} err={}", p.target, e.replace('\n', " "))); Err(format!("dry run failed: {e}")) }
    };
    let _ = fs::remove_dir_all(&dir);
    out
}

fn dry(home: &Path, cfg: &Value, p: &Plan, profile_model: Option<&str>, log: &dyn Fn(&str)) -> Value {
    match dry_core(home, cfg, p, profile_model, log) {
        Ok(o) => { let bad = !(o.ok && o.rows.len() == 1); res(o.text, bad) }
        Err(e) => res(e, true),
    }
}

/// HD-106: the body of one benchmark request. Always a FRESH chat: exactly one user message (the sweep prompt), no history, no conversation id;
/// Horizon injects the bot's system prompt. Nothing is carried from one request, point or pass to the next.
fn chat_body(p: &Plan, prompt: &str) -> Value {
    let model = if p.backend == "xai" { format!("xai/{}", p.model) } else { p.model.clone() };
    let mut bodyv = json!({"model": model, "stream": true, "horizon_agent": p.target, "messages": [{"role": "user", "content": prompt}]});
    // HD-105: the swept dial rides in the request body (thinking_budget through chat_template_kwargs, the rest as top-level sampling fields)
    if let Some(o) = p.extra.as_object() {
        for (k, v) in o {
            if k == "thinking_budget" { bodyv["chat_template_kwargs"] = json!({"thinking_budget": v}); } else { bodyv[k.as_str()] = v.clone(); }
        }
    }
    bodyv
}

/// HD-106: one-line proof of the request shape (logged for every sweep point).
fn chat_shape(b: &Value) -> String {
    let msgs = b["messages"].as_array().cloned().unwrap_or_default();
    let roles: Vec<&str> = msgs.iter().map(|m| m["role"].as_str().unwrap_or("?")).collect();
    let conv = ["conversation_id", "conv_id", "conv", "previous_response_id", "history"].iter().any(|k| b.get(*k).is_some());
    format!("fresh_chat={} messages={} roles={} conv={}", msgs.len() == 1 && roles == ["user"] && !conv, msgs.len(), roles.join(","), if conv { "SET" } else { "none" })
}

/// POST the sweep prompt to our own /v1/chat/completions (streamed, read to the end). Returns bytes read.
fn internal_chat(port: u16, p: &Plan, prompt: &str) -> Result<usize, String> {
    let body = chat_body(p, prompt).to_string();

    let mut s = TcpStream::connect(("127.0.0.1", port)).map_err(|e| format!("connect 127.0.0.1:{port}: {e}"))?;
    let _ = s.set_read_timeout(Some(Duration::from_secs(CHAT_TIMEOUT_SECS)));
    let req = format!("POST /v1/chat/completions HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1:{port}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
    s.write_all(req.as_bytes()).map_err(|e| format!("send: {e}"))?;
    let mut buf = Vec::new();
    s.read_to_end(&mut buf).map_err(|e| format!("read (timeout {CHAT_TIMEOUT_SECS}s?): {e}"))?;
    let head = String::from_utf8_lossy(&buf[..buf.len().min(200)]).to_string();
    let code = head.split_whitespace().nth(1).unwrap_or("?").to_string();
    if code != "200" { return Err(format!("chat returned HTTP {code}")); }
    Ok(buf.len())
}

struct Done { rows: Vec<String>, profile: String, chat_s: f64 }

/// The real run, used by the background worker: chat, collector, profile. Err = the failure text.
fn real_core(home: &Path, cfg: &Value, port: u16, p: &Plan, log: &dyn Fn(&str)) -> Result<Done, String> {
    let prompt = match fs::read_to_string(home.join("agents/benchmark/sweep-prompt.md")) {
        Ok(t) if !t.trim().is_empty() => t,
        _ => return Err("REFUSED: agents/benchmark/sweep-prompt.md is missing or empty".into()),
    };
    let since = now().saturating_sub(1);
    let t0 = Instant::now();
    if let Err(e) = internal_chat(port, p, &prompt) {
        log(&format!("BENCH run fail target={} model={} run_id={} err={}", p.target, p.model, p.run_id, e));
        return Err(format!("benchmark chat failed: {e}"));
    }
    let secs = t0.elapsed().as_secs_f64();
    std::thread::sleep(Duration::from_millis(300));
    let csv = home.join("data/bot-metrics.csv");
    let _ = fs::create_dir_all(home.join("data"));
    let before = fs::metadata(&csv).map(|m| m.len()).unwrap_or(0);
    let argv = collector_argv(home, p, since, &home.join("horizon.log"), &csv, p.backend != "xai", prompt.len());
    match run_fixed(&argv, COLLECT_TIMEOUT_SECS) {
        Ok((ok, so, se)) => {
            let rows: Vec<String> = new_rows(&csv, before).into_iter().filter(|r| r.starts_with("20")).collect();
            log(&format!("BENCH run done target={} model={} run_id={} chat_s={secs:.1} rows={} collector_ok={ok}", p.target, p.model, p.run_id, rows.len()));
            if so.contains("ignored=") || so.contains("WARNING") || se.contains("ignored=") || se.contains("WARNING") {
                log(&format!("BENCH run collector note run_id={} {}", p.run_id, format!("{} {}", so.trim(), se.trim()).replace('\n', " ").chars().take(300).collect::<String>()));
            }
            if !ok { return Err(format!("collector failed: {} {}", so.trim(), se.trim())); }
            if rows.is_empty() { return Err("chat finished but the collector found 0 new rows in horizon.log".into()); }
            let prof = match save_profile(home, cfg, p, &p.model, &rows, false) {
                Ok(rel) => { log(&format!("BENCH profile saved {rel} rows={}", rows.len())); rel }
                Err(e) => { log(&format!("BENCH profile fail {}", e.replace('\n', " "))); format!("NOT saved: {e}") }
            };
            Ok(Done { rows, profile: prof, chat_s: secs })
        }
        Err(e) => { log(&format!("BENCH collect fail target={} err={e}", p.target)); Err(format!("chat finished but collector failed: {e}")) }
    }
}

// ---------- HD-100 per-model profiles: agents/benchmark/profiles/<model-id>/<bot>/{results.csv,settings.json} ----------
pub const PROFILES_REL: &str = "agents/benchmark/profiles";
const CSV_HEADER: &str = "timestamp,run_id,bot,model,thinking_budget,ttfb_seconds,prefill_seconds,prefill_source,generation_seconds,tokens_per_second,prompt_tokens,output_tokens,cached_tokens,cache_hit_pct,mtp_accept_pct,mtp_lines,context_window,context_used_pct,studio_match";

/// [A-Za-z0-9._-]{1,96}, no "..", not "." alone.
pub fn ok_model_id(s: &str) -> bool {
    !s.is_empty() && s.len() <= 96 && s != "." && !s.contains("..")
        && s.chars().all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '_' || c == '-')
}

/// profiles/<model>/<bot>, checked lexically and, once it exists, by canonicalize so symlinks cannot escape profiles/.
pub fn profile_dir(home: &Path, model_id: &str, bot: &str) -> Result<PathBuf, String> {
    let m = model_id.trim().trim_start_matches("xai/");
    if !ok_model_id(m) {
        return Err(format!("REFUSED: model id {:?} is not allowed for a profile: use [A-Za-z0-9._-]{{1,96}}, no slashes, no '..'", model_id.chars().take(60).collect::<String>()));
    }
    if !crate::agents::ok_slug(bot) || bot == "benchmark" {
        return Err(format!("REFUSED: bot {:?} is not a valid profile bot", bot.chars().take(40).collect::<String>()));
    }
    let root = home.join(PROFILES_REL);
    let d = root.join(m).join(bot);
    if let (Ok(cr), Ok(cd)) = (root.canonicalize(), d.canonicalize()) {
        if !cd.starts_with(&cr) { return Err("REFUSED: profile path resolves outside agents/benchmark/profiles".into()); }
    }
    Ok(d)
}

fn profile_rel(model_id: &str, bot: &str) -> String {
    format!("{PROFILES_REL}/{}/{}", model_id.trim_start_matches("xai/"), bot)
}

pub(crate) fn iso_now() -> String {
    Command::new("date").arg("-Iseconds").output().ok().filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string()).unwrap_or_else(|| now().to_string())
}

fn frontmatter(home: &Path, slug: &str) -> Value {
    let text = fs::read_to_string(home.join("agents").join(slug).join("agent.md")).unwrap_or_default();
    let mut m = serde_json::Map::new();
    let mut it = text.lines();
    if it.next().map(str::trim) != Some("---") { return Value::Object(m); }
    for l in it {
        if l.trim() == "---" { break; }
        if let Some((k, v)) = l.split_once(':') {
            let k = k.trim();
            if !k.is_empty() && k.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-') {
                m.insert(k.to_string(), json!(v.trim().trim_matches('"').trim_matches('\'')));
            }
        }
    }
    Value::Object(m)
}

/// Append rows to the profile results.csv (header written once), then rewrite settings.json for this run.
fn save_profile(home: &Path, _cfg: &Value, p: &Plan, model_id: &str, rows: &[String], dry: bool) -> Result<String, String> {
    let d = profile_dir(home, model_id, &p.target)?;
    fs::create_dir_all(&d).map_err(|e| format!("profile dir: {e}"))?;
    let csv = d.join("results.csv");
    let existing = fs::read_to_string(&csv).unwrap_or_default();
    let mut add = String::new();
    if existing.trim().is_empty() { add.push_str(CSV_HEADER); add.push('\n'); }
    else if !existing.ends_with('\n') { add.push('\n'); }
    for r in rows { add.push_str(r); add.push('\n'); }
    fs::OpenOptions::new().create(true).append(true).open(&csv).and_then(|mut f| f.write_all(add.as_bytes())).map_err(|e| format!("results.csv: {e}"))?;
    // HD-100 fix: live has no bot_params.rs; settings come only from the agent.md frontmatter (null if absent).
    let fm = frontmatter(home, &p.target);
    let tb = fm.get("thinking_budget").cloned().unwrap_or(Value::Null);
    let settings = json!({
        "bot": p.target, "backend": p.backend, "model": model_id.trim_start_matches("xai/"), "run_model": p.model,
        "thinking_budget": tb, "bot_params": Value::Null, "agent_frontmatter": fm,
        "run_id": p.run_id, "timestamp": iso_now(), "dry_run": dry, "rows_added": rows.len()
    });
    let sj = d.join("settings.json");
    fs::write(d.join(".settings.json.tmp"), serde_json::to_string_pretty(&settings).unwrap_or_default() + "\n").map_err(|e| format!("settings.json: {e}"))?;
    fs::rename(d.join(".settings.json.tmp"), &sj).map_err(|e| format!("settings.json: {e}"))?;
    Ok(format!("{}/", profile_rel(model_id, &p.target)))
}

pub fn wants_profile_read(args: &Value) -> bool {
    args.get("action").and_then(|v| v.as_str()).map(|s| s.trim().eq_ignore_ascii_case("profile")).unwrap_or(false)
        || args.get("profile").and_then(|v| v.as_bool()).unwrap_or(false)
}

/// action=profile: settings.json + last N rows of results.csv for bot + model (model arg, else the bot's own model). Read-only.
pub fn read_profile(home: &Path, cfg: &Value, args: &Value, log: &dyn Fn(&str)) -> Value {
    let bot = args.get("target").and_then(|v| v.as_str()).unwrap_or("").trim().to_ascii_lowercase();
    if bot.is_empty() || bot == "list" { return res("REFUSED: action=profile needs target=<bot slug>".into(), true); }
    let Some(a) = crate::agents::find(home, &bot) else { return res(format!("REFUSED: unknown target {bot:?}: no agents/{bot}/agent.md"), true) };
    if a.backend == "xai" { return res(GROK_REFUSAL.into(), true); }
    let model = args.get("model").and_then(|v| v.as_str()).map(str::trim).filter(|s| !s.is_empty()).map(String::from)
        .or_else(|| args.get("profile_model").and_then(|v| v.as_str()).map(str::trim).filter(|s| !s.is_empty()).map(String::from))
        .unwrap_or_else(|| if a.model.is_empty() { cfg.get("default_model").and_then(|v| v.as_str()).unwrap_or("").to_string() } else { a.model.clone() });
    let d = match profile_dir(home, &model, &bot) { Ok(d) => d, Err(e) => { log(&format!("BENCH profile refused {}", e)); return res(e, true); } };
    let n = args.get("last_n").and_then(|v| v.as_u64()).unwrap_or(10).clamp(1, 200) as usize;
    let settings: Value = fs::read_to_string(d.join("settings.json")).ok().and_then(|s| serde_json::from_str(&s).ok()).unwrap_or(Value::Null);
    let csv = fs::read_to_string(d.join("results.csv")).unwrap_or_default();
    let mut lines = csv.lines().filter(|l| !l.trim().is_empty());
    let header = lines.next().unwrap_or("").to_string();
    let all: Vec<String> = lines.map(String::from).collect();
    let last: Vec<String> = all.iter().rev().take(n).rev().cloned().collect();
    log(&format!("BENCH profile read bot={bot} model={} rows_total={} returned={}", model.trim_start_matches("xai/"), all.len(), last.len()));
    let v = json!({"profile": profile_rel(&model, &bot) + "/", "bot": bot, "model": model.trim_start_matches("xai/"),
        "exists": d.join("results.csv").exists() || d.join("settings.json").exists(),
        "settings": settings, "header": header, "rows_total": all.len(), "rows": last});
    res(v.to_string(), false)
}
/// HD-100 roster mode: target="list" (or list=true). Reads agents/ only: no model call, no collector, no spend.
pub fn wants_list(args: &Value) -> bool {
    args.get("target").and_then(|v| v.as_str()).map(|s| s.trim().eq_ignore_ascii_case("list")).unwrap_or(false)
        || args.get("list").and_then(|v| v.as_bool()).unwrap_or(false)
}

pub fn roster(home: &Path, log: &dyn Fn(&str)) -> Value {
    let (ok, bad) = crate::agents::load_all(home);
    let mut bots: Vec<Value> = Vec::new();
    let mut grok: Vec<Value> = Vec::new();
    for a in ok.iter().filter(|a| a.slug != "benchmark") {
        let m = if a.model.is_empty() { String::new() } else { a.model.trim_start_matches("xai/").to_string() };
        if a.backend == "xai" {
            grok.push(json!({"slug": a.slug, "backend": a.backend, "model": m}));
        } else {
            let prof = if ok_model_id(&m) { json!(profile_rel(&m, &a.slug) + "/") } else { Value::Null };
            let kp = if ok_model_id(&m) { json!(crate::keeper::rel(&m)) } else { Value::Null };
            bots.push(json!({"slug": a.slug, "backend": a.backend, "model": m, "profile": prof, "keeper": kp}));
        }
    }
    let v = json!({"roster": true, "bots": bots, "excluded": ["benchmark"], "excluded_grok": grok, "count": bots.len(),
        "note": "Grok (xai) bots are out of Benchmark's scope (locals only)"});
    log(&format!("BENCH list bots={} grok_excluded={} invalid={} (no model call)", bots.len(), grok.len(), bad.len()));
    res(v.to_string(), false)
}

// ---------- HD-105 dials, wide defaults and range detection ----------
// Wide defaults live HERE (before HD-105 no numeric range existed anywhere: sweep-prompt.md is one fixed prompt and the skill text only
// names the dials). A dial sweep sends the same sweep prompt once per grid value with that one dial set in the request body.
pub struct Dial { pub name: &'static str, pub min: f64, pub max: f64, pub int: bool, pub grid: [f64; 5] }
pub static DIALS: [Dial; 7] = [
    Dial { name: "temperature", min: 0.0, max: 1.2, int: false, grid: [0.0, 0.3, 0.6, 0.9, 1.2] },
    Dial { name: "top_p", min: 0.5, max: 1.0, int: false, grid: [0.5, 0.65, 0.8, 0.9, 1.0] },
    Dial { name: "top_k", min: 1.0, max: 100.0, int: true, grid: [1.0, 10.0, 25.0, 50.0, 100.0] },
    Dial { name: "min_p", min: 0.0, max: 0.2, int: false, grid: [0.0, 0.02, 0.05, 0.1, 0.2] },
    Dial { name: "presence_penalty", min: 0.0, max: 2.0, int: false, grid: [0.0, 0.5, 1.0, 1.5, 2.0] },
    Dial { name: "repetition_penalty", min: 1.0, max: 1.5, int: false, grid: [1.0, 1.1, 1.2, 1.3, 1.5] },
    Dial { name: "thinking_budget", min: 0.0, max: 16384.0, int: true, grid: [0.0, 1024.0, 4096.0, 8192.0, 16384.0] },
];
const FLOOR_PCT: f64 = 5.0;
const FLAT_PCT: f64 = 3.0;
const MIN_POINTS: usize = 3;
const MARGIN_FRAC: f64 = 0.10;
const MAX_REQUESTS: usize = 100;
const MIN_WIDTH_FRAC: f64 = 0.10;
const DEFAULT_PASSES: u32 = 3;
const NEXT_GRID: usize = 3;
const DEFAULT_TOTAL: u32 = 180;
const MAX_TOTAL_LIMIT: u32 = 500;
/// HD-106: what 'benchmark all' sweeps when no dials are named (presence_penalty stays opt-in: Qwen thinking mode keeps it at 0).
pub const DEFAULT_DIALS: [&str; 4] = ["temperature", "top_p", "top_k", "thinking_budget"];
const MAX_PASSES_LIMIT: u32 = 10;
const DEFAULT_CONVERGE_PCT: f64 = 10.0;
pub const METHOD: &str = "floor = the last swept value before the metric first moves more than 5% from its start value; ceiling = the first value after which every later point changes less than 3%; both widened by a 10% margin of the floor-to-ceiling span and clamped to the wide range; at least 3 measured points are needed, otherwise the wide range is kept with a reason; a band narrower than 10% of the wide range is widened to that minimum around its centre (a range never collapses to one point)";

fn dial_by(name: &str) -> Option<&'static Dial> { DIALS.iter().find(|d| d.name == name) }
fn rnd(v: f64, int: bool) -> f64 { if int { v.round() } else { (v * 1000.0).round() / 1000.0 } }
fn val_str(v: f64) -> String {
    let s = format!("{:.3}", v);
    let s = s.trim_end_matches('0').trim_end_matches('.').to_string();
    if s.is_empty() || s == "-0" { "0".into() } else { s }
}
fn val_json(d: &Dial, v: f64) -> Value { if d.int { json!(v.round() as i64) } else { json!(v) } }
/// Five evenly spaced values over [lo, hi] (the next-pass grid), rounded, duplicates dropped.
fn spread(lo: f64, hi: f64, int: bool) -> Vec<f64> {
    let mut out: Vec<f64> = Vec::new();
    for i in 0..5 { let v = rnd(lo + (hi - lo) * i as f64 / 4.0, int); if out.last() != Some(&v) { out.push(v); } }
    out
}

/// HD-106: n evenly spaced values over [lo, hi] (later passes use NEXT_GRID = 3), rounded, duplicates dropped.
fn spread_n(lo: f64, hi: f64, int: bool, n: usize) -> Vec<f64> {
    let n = n.max(2);
    let mut out: Vec<f64> = Vec::new();
    for i in 0..n { let v = rnd(lo + (hi - lo) * i as f64 / (n - 1) as f64, int); if out.last() != Some(&v) { out.push(v); } }
    out
}

struct Det { status: &'static str, reason: String, proposed: Option<(f64, f64)> }

/// The documented detection rule (see METHOD). pts = (swept value, metric).
fn detect(d: &Dial, pts: &[(f64, f64)]) -> Det {
    let mut p: Vec<(f64, f64)> = pts.to_vec();
    p.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal));
    p.dedup_by(|a, b| (a.0 - b.0).abs() < 1e-9);
    let n = p.len();
    let wide = |why: String| Det { status: "wide", reason: why, proposed: None };
    if n < MIN_POINTS { return wide(format!("kept wide: need at least {MIN_POINTS} measured points, have {n}")); }
    let base = p[0].1;
    if base.abs() < 1e-9 { return wide("kept wide: the metric at the start value is 0, so a relative change is undefined".into()); }
    let rel = |m: f64, r: f64| (m - r).abs() / r.abs().max(1e-9) * 100.0;
    let Some(f) = (1..n).find(|&i| rel(p[i].1, base) > FLOOR_PCT) else {
        return wide(format!("kept wide: the metric moved less than {FLOOR_PCT}% from its start value across the swept range (flat)"));
    };
    let c = (f..n).find(|&i| (i + 1..n).all(|j| rel(p[j].1, p[i].1) < FLAT_PCT)).unwrap_or(n - 1);
    let (lo_v, hi_v) = (p[f - 1].0, p[c].0);
    let margin = (hi_v - lo_v) * MARGIN_FRAC;
    let mut lo = (lo_v - margin).max(d.min);
    let mut hi = (hi_v + margin).min(d.max);
    if d.int { lo = lo.floor(); hi = hi.ceil(); } else { lo = (lo * 1000.0).floor() / 1000.0; hi = (hi * 1000.0).ceil() / 1000.0; }
    lo = lo.max(d.min); hi = hi.min(d.max);
    let widened = hi - lo < (d.max - d.min) * MIN_WIDTH_FRAC - 1e-9;
    if widened { let (a, b) = min_width(d, lo, hi); lo = a; hi = b; }
    if lo <= d.min + 1e-9 && hi >= d.max - 1e-9 { return wide("kept wide: the metric changes across the whole swept range, so no tighter band was found".into()); }
    Det { status: "tightened", reason: format!("metric first moved >{FLOOR_PCT}% after {} and flattened (<{FLAT_PCT}% further change) from {}{}", val_str(lo_v), val_str(hi_v),
        if widened { format!("; widened to the minimum width ({}% of the wide range)", MIN_WIDTH_FRAC * 100.0) } else { String::new() }), proposed: Some((lo, hi)) }
}

/// HD-106: widen [lo, hi] to at least MIN_WIDTH_FRAC of the wide range around its centre, shifted back inside the wide bounds.
fn min_width(d: &Dial, lo: f64, hi: f64) -> (f64, f64) {
    let w = (d.max - d.min) * MIN_WIDTH_FRAC;
    let c = (lo + hi) / 2.0;
    let (mut a, mut b) = (c - w / 2.0, c + w / 2.0);
    if a < d.min { b += d.min - a; a = d.min; }
    if b > d.max { a -= b - d.max; b = d.max; }
    if d.int { a = a.floor(); b = b.ceil(); } else { a = (a * 1000.0).floor() / 1000.0; b = (b * 1000.0).ceil() / 1000.0; }
    (a.max(d.min), b.min(d.max))
}

#[derive(Clone, Debug, Default)]
struct Pt { dial: String, value: f64, run_id: String, status: String, rows: Vec<String>, tps: Option<f64>, ttfb: Option<f64>, chat_s: f64, error: String, started: u64, finished: u64, pass: u32 }
#[derive(Clone, Debug, Default)]
struct DialRes { dial: String, range_used: String, grid: Vec<f64>, wmin: f64, wmax: f64, status: String, reason: String, proposed: Option<(f64, f64)>, points: Vec<(f64, f64)>, metric: String, pass: u32, change: Option<f64> }

fn row_col(row: &str, name: &str) -> Option<f64> {
    let i = CSV_HEADER.split(',').position(|c| c == name)?;
    row.split(',').nth(i).and_then(|x| x.trim().parse::<f64>().ok())
}

/// (metric name, [(value, metric)]) of the done points of one dial: tokens/s when any point has it, else ttfb seconds.
fn series(pts: &[Pt], dial: &str, pass: u32) -> (String, Vec<(f64, f64)>) {
    let mine: Vec<&Pt> = pts.iter().filter(|p| p.dial == dial && p.status == "done" && p.pass == pass).collect();
    let use_tps = mine.iter().any(|p| p.tps.is_some());
    let v: Vec<(f64, f64)> = mine.iter().filter_map(|p| Some((p.value, if use_tps { p.tps? } else { p.ttfb? }))).collect();
    (if use_tps { "tokens_per_second".into() } else { "ttfb_seconds".into() }, v)
}

fn ranges_path(home: &Path, m: &str, slug: &str) -> Result<PathBuf, String> { Ok(profile_dir(home, m, slug)?.join("ranges.json")) }
fn load_ranges(home: &Path, m: &str, slug: &str) -> Value {
    ranges_path(home, m, slug).ok().and_then(|p| fs::read_to_string(p).ok()).and_then(|s| serde_json::from_str(&s).ok()).unwrap_or(Value::Null)
}
/// Merge the dials of this sweep into profiles/<model>/<bot>/ranges.json (other dials stay).
fn save_ranges(home: &Path, m: &str, slug: &str, sweep_id: &str, res: &[DialRes]) -> Result<String, String> {
    let p = ranges_path(home, m, slug)?;
    let cur = load_ranges(home, m, slug);
    let mut dials = cur.get("dials").and_then(|d| d.as_object()).cloned().unwrap_or_default();
    let ts = iso_now();
    for r in res {
        dials.insert(r.dial.clone(), json!({"source_sweep_id": sweep_id, "timestamp": ts, "method": METHOD, "metric": r.metric,
            "wide": [r.wmin, r.wmax], "proposed": r.proposed.map(|(a, b)| json!([a, b])), "status": r.status, "reason": r.reason,
            "points": r.points.iter().map(|(a, b)| json!([a, b])).collect::<Vec<_>>()}));
    }
    let v = json!({"bot": slug, "model": m, "updated": ts, "dials": Value::Object(dials)});
    let dir = p.parent().map(|x| x.to_path_buf()).unwrap_or_default();
    fs::create_dir_all(&dir).map_err(|e| format!("ranges dir: {e}"))?;
    let tmp = dir.join(".ranges.json.tmp");
    fs::write(&tmp, serde_json::to_string_pretty(&v).unwrap_or_default() + "\n").map_err(|e| format!("ranges.json: {e}"))?;
    fs::rename(&tmp, &p).map_err(|e| format!("ranges.json: {e}"))?;
    Ok(format!("{}/ranges.json", profile_rel(m, slug)))
}
/// Grid for one dial: the saved tightened band (5 points inside it) unless ranges="wide" or nothing saved.
fn grid_for(home: &Path, m: &str, slug: &str, d: &Dial, force_wide: bool) -> (Vec<f64>, String) {
    if !force_wide {
        let r = load_ranges(home, m, slug);
        if let Some(e) = r.get("dials").and_then(|x| x.get(d.name)) {
            if e["status"].as_str() == Some("tightened") {
                if let (Some(lo), Some(hi)) = (e["proposed"][0].as_f64(), e["proposed"][1].as_f64()) {
                    let (lo, hi) = (lo.max(d.min), hi.min(d.max));
                    if hi > lo { return (spread(lo, hi, d.int), format!("saved:{}", e["source_sweep_id"].as_str().unwrap_or("?"))); }
                }
            }
        }
    }
    (d.grid.to_vec(), if force_wide { "wide (forced)".to_string() } else { "wide".to_string() })
}

/// HD-106: the dial list of a model when no dials are named: profiles/<model-id>/dials.json (a JSON array of dial names), else the built-in
/// DEFAULT_DIALS with a warning. Returns (dials, dial_source "model-file" | "default", warning).
pub fn model_dials(home: &Path, model: &str) -> (Vec<String>, String, Option<String>) {
    let m = model.trim_start_matches("xai/");
    let rel = format!("{PROFILES_REL}/{m}/dials.json");
    let dflt = || DEFAULT_DIALS.iter().map(|s| s.to_string()).collect::<Vec<_>>();
    let ok_model = !m.is_empty() && m.chars().all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '_' || c == '-') && !m.starts_with('.');
    if !ok_model { return (dflt(), "default".into(), Some(format!("model id {m:?} cannot have a dials.json; using the built-in default dials"))); }
    let txt = match fs::read_to_string(home.join(&rel)) { Ok(s) => s, Err(_) => return (dflt(), "default".into(), Some(format!("no {rel}; using the built-in default dials {:?}", DEFAULT_DIALS))) };
    let bad = |why: &str| (dflt(), "default".to_string(), Some(format!("{rel} is invalid ({why}); using the built-in default dials {:?}", DEFAULT_DIALS)));
    // HD-107: the keeper writes {"dials": [...], "starter": true, "dial_source": "keeper-starter"}; a plain array still works as before.
    let (a, starter) = match serde_json::from_str::<Value>(&txt) {
        Ok(Value::Array(a)) => (a, false),
        Ok(Value::Object(o)) => match o.get("dials") { Some(Value::Array(a)) => (a.clone(), o.get("starter").and_then(|s| s.as_bool()).unwrap_or(false)), _ => return bad("an object without a dials list") },
        _ => return bad("not a JSON array of dial names"),
    };
    let mut out: Vec<String> = Vec::new();
    for x in a {
        let Some(s) = x.as_str().map(|s| s.trim().to_ascii_lowercase()) else { return bad("an entry is not a string") };
        if dial_by(&s).is_none() { return bad(&format!("unknown dial {s:?}")); }
        if !out.contains(&s) { out.push(s); }
    }
    if out.is_empty() { return bad("empty list"); }
    if starter { return (out, crate::keeper::STARTER_SOURCE.into(), Some(format!("{rel} is the keeper's starter list (the 4 defaults); edit it to choose this model's dials"))); }
    (out, "model-file".into(), None)
}

pub fn wants_ranges(args: &Value) -> bool {
    args.get("action").and_then(|v| v.as_str()).map(|s| s.trim().eq_ignore_ascii_case("ranges")).unwrap_or(false)
}
/// action=ranges [target] [model]: the wide defaults, plus the saved ranges.json of that bot and model. Read-only.
pub fn ranges_read(home: &Path, cfg: &Value, args: &Value, log: &dyn Fn(&str)) -> Value {
    let wide: Vec<Value> = DIALS.iter().map(|d| json!({"dial": d.name, "min": d.min, "max": d.max, "grid": d.grid, "integer": d.int})).collect();
    let mut v = json!({"wide_defaults": wide, "rule": {"method": METHOD, "floor_pct": FLOOR_PCT, "flat_pct": FLAT_PCT, "min_points": MIN_POINTS, "margin_fraction": MARGIN_FRAC}});
    let bot = args.get("target").and_then(|x| x.as_str()).unwrap_or("").trim().to_ascii_lowercase();
    if !bot.is_empty() && bot != "list" && bot != "all" {
        let Some(a) = crate::agents::find(home, &bot) else { return res(format!("REFUSED: unknown target {bot:?}: no agents/{bot}/agent.md"), true) };
        if a.backend == "xai" { return res(GROK_REFUSAL.into(), true); }
        let model = args.get("model").and_then(|x| x.as_str()).map(str::trim).filter(|s| !s.is_empty()).map(String::from)
            .unwrap_or_else(|| if a.model.is_empty() { cfg.get("default_model").and_then(|x| x.as_str()).unwrap_or("").to_string() } else { a.model.clone() });
        let r = load_ranges(home, &model, &bot);
        if let Err(e) = profile_dir(home, &model, &bot) { return res(e, true); }
        v["bot"] = json!(bot); v["model"] = json!(model); v["path"] = json!(format!("{}/ranges.json", profile_rel(&model, &bot)));
        v["saved"] = r;
        let (dl, ds, dw) = model_dials(home, &model);
        v["dials_for_model"] = json!({"model": model, "dial_source": ds, "dials": dl, "warning": dw});
        log(&format!("BENCH ranges read bot={bot} model={model}"));
    }
    res(v.to_string(), false)
}

// ---------- HD-103 background runs + HD-104 server-side sweep: state in memory plus data/bench-runs.json ----------
const KEEP_RUNS: usize = 20;
const SETTINGS: [&str; 7] = ["temperature", "top_p", "top_k", "min_p", "presence_penalty", "repetition_penalty", "thinking_budget"];

#[derive(Clone, Debug, Default)]
struct SweepBot { slug: String, model: String, run_id: String, status: String, started: u64, finished: u64, rows: Vec<String>, profile: String, chat_s: f64, error: String, pts: Vec<Pt>, dials: Vec<DialRes> }
#[derive(Clone, Debug, Default)]
struct Output { model: String, archive: String, report_path: String, report_url: String, ranges: Vec<String> }
#[derive(Clone, Debug, Default)]
struct SweepData { bots: Vec<SweepBot>, current: String, cancel: bool, profile_model: String, outputs: Vec<Output>, error: String, max_passes: u32, conv_pct: f64, pass: u32, stop_reason: String, chain: Vec<Value>, dials: Vec<String>, max_total: u32, dial_source: String, dial_info: Vec<Value>, notes: Vec<String> }

#[derive(Clone, Debug)]
struct Run { run_id: String, target: String, model: String, dry: bool, status: String, started: u64, finished: u64, rows: Vec<String>, profile: String, chat_s: f64, error: String, sweep: Option<Box<SweepData>> }

static STATE: Mutex<Option<Vec<Run>>> = Mutex::new(None);

fn runs_path(home: &Path) -> PathBuf { home.join("data/bench-runs.json") }

fn sget(v: &Value, k: &str) -> String { v.get(k).and_then(|x| x.as_str()).unwrap_or("").to_string() }
fn rows_of(v: &Value) -> Vec<String> { v.get("rows").and_then(|x| x.as_array()).map(|a| a.iter().filter_map(|r| r.as_str().map(String::from)).collect()).unwrap_or_default() }
fn u64_of(v: &Value, k: &str) -> u64 { v.get(k).and_then(|x| x.as_u64()).unwrap_or(0) }
fn f64_of(v: &Value, k: &str) -> f64 { v.get(k).and_then(|x| x.as_f64()).unwrap_or(0.0) }

fn pt_store(p: &Pt) -> Value {
    json!({"dial": p.dial, "value": p.value, "run_id": p.run_id, "status": p.status, "rows": p.rows, "tps": p.tps, "ttfb": p.ttfb, "chat_s": p.chat_s, "error": p.error, "started": p.started, "finished": p.finished, "pass": p.pass})
}
fn pt_load(v: &Value) -> Pt {
    Pt { dial: sget(v, "dial"), value: f64_of(v, "value"), run_id: sget(v, "run_id"), status: sget(v, "status"), rows: rows_of(v), tps: v.get("tps").and_then(|x| x.as_f64()),
        ttfb: v.get("ttfb").and_then(|x| x.as_f64()), chat_s: f64_of(v, "chat_s"), error: sget(v, "error"), started: u64_of(v, "started"), finished: u64_of(v, "finished"), pass: u64_of(v, "pass").max(1) as u32 }
}
fn dres_store(d: &DialRes) -> Value {
    json!({"dial": d.dial, "range_used": d.range_used, "grid": d.grid, "wmin": d.wmin, "wmax": d.wmax, "status": d.status, "reason": d.reason,
        "proposed": d.proposed.map(|(a, b)| json!([a, b])), "points": d.points.iter().map(|(a, b)| json!([a, b])).collect::<Vec<_>>(), "metric": d.metric, "pass": d.pass, "change": d.change})
}
fn dres_load(v: &Value) -> DialRes {
    DialRes { dial: sget(v, "dial"), range_used: sget(v, "range_used"), grid: v.get("grid").and_then(|x| x.as_array()).map(|a| a.iter().filter_map(|y| y.as_f64()).collect()).unwrap_or_default(),
        wmin: f64_of(v, "wmin"), wmax: f64_of(v, "wmax"), status: sget(v, "status"), reason: sget(v, "reason"),
        proposed: match (v["proposed"][0].as_f64(), v["proposed"][1].as_f64()) { (Some(a), Some(b)) => Some((a, b)), _ => None },
        points: v.get("points").and_then(|x| x.as_array()).map(|a| a.iter().filter_map(|y| Some((y[0].as_f64()?, y[1].as_f64()?))).collect()).unwrap_or_default(), metric: sget(v, "metric"), pass: u64_of(v, "pass").max(1) as u32, change: v.get("change").and_then(|x| x.as_f64()) }
}
fn bot_store(b: &SweepBot) -> Value {
    json!({"slug": b.slug, "model": b.model, "run_id": b.run_id, "status": b.status, "started": b.started, "finished": b.finished, "rows": b.rows, "profile": b.profile, "chat_s": b.chat_s, "error": b.error,
        "pts": b.pts.iter().map(pt_store).collect::<Vec<_>>(), "dials": b.dials.iter().map(dres_store).collect::<Vec<_>>()})
}
fn bot_load(v: &Value) -> SweepBot {
    SweepBot { slug: sget(v, "slug"), model: sget(v, "model"), run_id: sget(v, "run_id"), status: sget(v, "status"), started: u64_of(v, "started"), finished: u64_of(v, "finished"),
        rows: rows_of(v), profile: sget(v, "profile"), chat_s: f64_of(v, "chat_s"), error: sget(v, "error"),
        pts: v.get("pts").and_then(|x| x.as_array()).map(|a| a.iter().map(pt_load).collect()).unwrap_or_default(),
        dials: v.get("dials").and_then(|x| x.as_array()).map(|a| a.iter().map(dres_load).collect()).unwrap_or_default() }
}
fn out_store(o: &Output) -> Value { json!({"model": o.model, "archive_csv": o.archive, "report_path": o.report_path, "report_url": o.report_url, "ranges": o.ranges}) }
fn out_load(v: &Value) -> Output {
    Output { model: sget(v, "model"), archive: sget(v, "archive_csv"), report_path: sget(v, "report_path"), report_url: sget(v, "report_url"),
        ranges: v.get("ranges").and_then(|x| x.as_array()).map(|a| a.iter().filter_map(|r| r.as_str().map(String::from)).collect()).unwrap_or_default() }
}
fn sweep_store(s: &SweepData) -> Value {
    json!({"bots": s.bots.iter().map(bot_store).collect::<Vec<_>>(), "current": s.current, "cancel": s.cancel, "profile_model": s.profile_model,
        "outputs": s.outputs.iter().map(out_store).collect::<Vec<_>>(), "error": s.error,
        "max_passes": s.max_passes, "conv_pct": s.conv_pct, "pass": s.pass, "stop_reason": s.stop_reason, "chain": s.chain, "dials": s.dials, "max_total": s.max_total, "dial_source": s.dial_source, "dial_info": s.dial_info, "notes": s.notes})
}
fn sweep_load(v: &Value) -> SweepData {
    SweepData { bots: v.get("bots").and_then(|x| x.as_array()).map(|a| a.iter().map(bot_load).collect()).unwrap_or_default(),
        current: sget(v, "current"), cancel: v.get("cancel").and_then(|x| x.as_bool()).unwrap_or(false), profile_model: sget(v, "profile_model"),
        outputs: v.get("outputs").and_then(|x| x.as_array()).map(|a| a.iter().map(out_load).collect()).unwrap_or_default(), error: sget(v, "error"),
        max_passes: u64_of(v, "max_passes") as u32, conv_pct: f64_of(v, "conv_pct"), pass: u64_of(v, "pass") as u32, stop_reason: sget(v, "stop_reason"),
        chain: v.get("chain").and_then(|x| x.as_array()).cloned().unwrap_or_default(), dials: v.get("dials").and_then(|x| x.as_array()).map(|a| a.iter().filter_map(|y| y.as_str().map(String::from)).collect()).unwrap_or_default(), max_total: u64_of(v, "max_total") as u32, dial_source: sget(v, "dial_source"),
        dial_info: v.get("dial_info").and_then(|x| x.as_array()).cloned().unwrap_or_default(), notes: v.get("notes").and_then(|x| x.as_array()).map(|a| a.iter().filter_map(|y| y.as_str().map(String::from)).collect()).unwrap_or_default() }
}

fn run_store(r: &Run) -> Value {
    json!({"run_id": r.run_id, "target": r.target, "model": r.model, "status": r.status, "started": r.started, "finished": r.finished,
        "rows": r.rows, "profile": r.profile, "chat_s": r.chat_s, "error": r.error, "sweep": r.sweep.as_ref().map(|s| sweep_store(s))})
}

fn run_load(v: &Value) -> Option<Run> {
    Some(Run { run_id: v.get("run_id")?.as_str()?.to_string(), target: sget(v, "target"), model: sget(v, "model"), dry: false, status: sget(v, "status"),
        started: u64_of(v, "started"), finished: u64_of(v, "finished"),
        rows: rows_of(v), profile: sget(v, "profile"), chat_s: f64_of(v, "chat_s"), error: sget(v, "error"),
        sweep: v.get("sweep").filter(|x| x.is_object()).map(|x| Box::new(sweep_load(x))) })
}

fn load_runs(home: &Path) -> Vec<Run> {
    let v: Value = fs::read_to_string(runs_path(home)).ok().and_then(|s| serde_json::from_str(&s).ok()).unwrap_or(Value::Null);
    let mut out: Vec<Run> = v.get("runs").and_then(|a| a.as_array()).map(|a| a.iter().filter_map(run_load).collect()).unwrap_or_default();
    for r in out.iter_mut() {
        if r.status == "running" {
            r.status = "failed".into(); r.finished = now();
            if let Some(s) = r.sweep.as_mut() {
                r.error = "interrupted: Horizon restarted while this sweep was running; the bots finished before the restart are kept".into();
                s.current.clear();
                for b in s.bots.iter_mut() {
                    for p in b.pts.iter_mut() {
                        if p.status == "running" { p.status = "failed".into(); p.finished = now(); p.error = "interrupted: Horizon restarted".into(); }
                        else if p.status == "pending" { p.status = "skipped".into(); }
                    }
                    if b.status == "running" { b.status = "failed".into(); b.finished = now(); b.error = "interrupted: Horizon restarted during this bot's run".into(); }
                    else if b.status == "pending" { b.status = "skipped".into(); }
                }
            } else {
                r.error = "Horizon restarted while this run was in progress; its result is unknown (check data/bot-metrics.csv and the profile)".into();
            }
        }
    }
    out
}

fn persist(home: &Path, runs: &[Run]) {
    let keep: Vec<&Run> = runs.iter().filter(|r| !r.dry).collect();
    if keep.is_empty() { return; }
    let start = keep.len().saturating_sub(KEEP_RUNS);
    let v = json!({"runs": keep[start..].iter().map(|r| run_store(r)).collect::<Vec<_>>()});
    let p = runs_path(home);
    let _ = fs::create_dir_all(home.join("data"));
    let tmp = home.join("data/.bench-runs.json.tmp");
    if fs::write(&tmp, serde_json::to_string_pretty(&v).unwrap_or_default() + "\n").is_ok() { let _ = fs::rename(&tmp, &p); }
}

fn with_state<R>(home: &Path, f: impl FnOnce(&mut Vec<Run>) -> R) -> R {
    let mut g = STATE.lock().unwrap_or_else(|e| e.into_inner());
    if g.is_none() { *g = Some(load_runs(home)); }
    f(g.as_mut().unwrap())
}

/// Update one run in place (and persist it when it is a real run).
fn upd(home: &Path, id: &str, f: impl FnOnce(&mut Run)) {
    with_state(home, |v| {
        if let Some(r) = v.iter_mut().find(|r| r.run_id == id) { f(r); }
        if v.iter().any(|r| r.run_id == id && !r.dry) { persist(home, v); }
    });
}

fn iso_at(t: u64) -> String {
    Command::new("date").args(["-d", &format!("@{t}"), "-Iseconds"]).output().ok().filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string()).unwrap_or_else(|| t.to_string())
}
fn date_fmt(t: u64, fmt: &str) -> String {
    Command::new("date").args(["-d", &format!("@{t}"), &format!("+{fmt}")]).output().ok().filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string()).unwrap_or_else(|| t.to_string())
}

fn dial_json(d: &DialRes, pts: &[Pt]) -> Value {
    let points: Vec<Value> = pts.iter().filter(|p| p.dial == d.dial).map(|p| json!({"value": p.value, "status": p.status, "run_id": p.run_id,
        "tokens_per_second": p.tps, "ttfb_seconds": p.ttfb, "error": if p.error.is_empty() { Value::Null } else { json!(p.error) }})).collect();
    json!({"dial": d.dial, "range_used": d.range_used, "grid": d.grid, "wide": [d.wmin, d.wmax], "status": d.status, "reason": d.reason,
        "proposed": d.proposed.map(|(a, b)| json!([a, b])), "metric": d.metric, "points": points})
}

fn bot_json(b: &SweepBot) -> Value {
    let mut v = json!({"slug": b.slug, "run_id": b.run_id, "model": b.model, "status": b.status,
        "points_total": b.pts.len(), "points_done": b.pts.iter().filter(|p| p.status == "done").count(), "points_failed": b.pts.iter().filter(|p| p.status == "failed").count()});
    match b.status.as_str() {
        "running" => { v["started"] = json!(b.started); v["elapsed_s"] = json!(now().saturating_sub(b.started));
            if let Some(p) = b.pts.iter().find(|p| p.status == "running") { v["current_point"] = json!({"dial": p.dial, "value": p.value, "run_id": p.run_id}); } }
        "done" => { v["started"] = json!(b.started); v["finished"] = json!(b.finished); v["elapsed_s"] = json!(b.finished.saturating_sub(b.started));
            v["rows_count"] = json!(b.rows.len()); v["rows"] = json!(b.rows); v["profile"] = json!(b.profile); v["chat_s"] = json!(b.chat_s); }
        "failed" => { v["started"] = json!(b.started); v["finished"] = json!(b.finished); v["error"] = json!(b.error); }
        _ => {}
    }
    if !b.dials.is_empty() { v["dials"] = json!(b.dials.iter().map(|d| dial_json(d, &b.pts)).collect::<Vec<_>>()); }
    v
}

/// HD-107: the profile models a sweep writes to (profile_model, else each bot's model), valid ids only.
fn sweep_models(sw: &SweepData) -> Vec<String> {
    let mut ms: Vec<String> = Vec::new();
    for b in &sw.bots { let m = if sw.profile_model.is_empty() { b.model.trim_start_matches("xai/").to_string() } else { sw.profile_model.clone() }; if ok_model_id(&m) && !ms.contains(&m) { ms.push(m); } }
    ms
}

fn sweep_json(r: &Run) -> Value {
    let sw = r.sweep.clone().unwrap_or_default();
    let end = if r.status == "running" { now() } else { r.finished };
    let cnt = |s: &str| sw.bots.iter().filter(|b| b.status == s).count();
    let mut v = json!({"sweep": true, "status": r.status, "sweep_id": r.run_id, "dry_run": r.dry, "model": r.model,
        "started": r.started, "finished": r.finished, "started_at": iso_at(r.started), "elapsed_s": end.saturating_sub(r.started),
        "current_bot": sw.current, "bots": sw.bots.iter().map(bot_json).collect::<Vec<_>>(),
        "counts": {"pending": cnt("pending"), "running": cnt("running"), "done": cnt("done"), "failed": cnt("failed"), "cancelled": cnt("cancelled") + cnt("skipped")}});
    v["keepers"] = json!(sweep_models(&sw).iter().map(|m| crate::keeper::rel(m)).collect::<Vec<_>>());
    if !sw.dials.is_empty() {
        v["pass"] = json!(sw.pass); v["max_passes"] = json!(sw.max_passes); v["converge_pct"] = json!(sw.conv_pct); v["chain"] = json!(sw.chain); v["dials"] = json!(sw.dials);
        v["max_total_requests"] = json!(sw.max_total); v["dial_source"] = json!(sw.dial_source); v["dial_sources"] = json!(sw.dial_info);
        if !sw.notes.is_empty() { v["notes"] = json!(sw.notes); } v["requests_used"] = json!(sw.bots.iter().map(|b| b.pts.iter().filter(|p| p.status == "done" || p.status == "failed").count()).sum::<usize>());
        if let Some(last) = sw.chain.last() {
            v["last_pass_changes"] = json!(last["dials"].as_array().map(|a| a.iter().map(|d| json!({"bot": d["bot"], "dial": d["dial"], "low": d["low"], "high": d["high"], "change_pct": d["change_pct"]})).collect::<Vec<_>>()).unwrap_or_default());
        }
        if r.status != "running" { v["stop_reason"] = json!(sw.stop_reason); }
        else if let Some(o) = sw.outputs.first() { v["latest_report_url"] = json!(o.report_url); }
    }
    if r.status == "running" {
        v["note"] = json!(if sw.cancel { "cancel requested: stops after the current point; no further pass starts".to_string() } else if !sw.dials.is_empty() { format!("dial sweep running: pass {} of at most {}; check again later", sw.pass, sw.max_passes) } else { "sweep still running; check again later".to_string() });
    } else {
        if !r.error.is_empty() { v["error"] = json!(r.error); }
        if let Some(o) = sw.outputs.first() {
            v["archive_csv"] = json!(o.archive); v["report_path"] = json!(o.report_path); v["report_url"] = json!(o.report_url);
            v["ranges_files"] = json!(sw.outputs.iter().flat_map(|o| o.ranges.clone()).collect::<Vec<_>>());
            v["outputs"] = json!(sw.outputs.iter().map(out_store).collect::<Vec<_>>());
        }
    }
    v
}

fn run_json(r: &Run) -> Value {
    if r.sweep.is_some() { return sweep_json(r); }
    let end = if r.status == "running" { now() } else { r.finished };
    let mut v = json!({"status": r.status, "run_id": r.run_id, "target": r.target, "model": r.model, "dry_run": r.dry,
        "started_at": iso_at(r.started), "elapsed_s": end.saturating_sub(r.started)});
    match r.status.as_str() {
        "done" => { v["rows_count"] = json!(r.rows.len()); v["rows"] = json!(r.rows); v["profile"] = json!(r.profile); v["chat_s"] = json!(r.chat_s); }
        "failed" => { v["error"] = json!(r.error); }
        _ => { v["note"] = json!("still running; check again in 30-60 s"); }
    }
    v
}

fn busy_text(r: &Run) -> String {
    if let Some(s) = &r.sweep {
        let names: Vec<&str> = s.bots.iter().map(|b| b.slug.as_str()).collect();
        return format!("BUSY: sweep {} (bots {}; current {}) running since {} ({} s ago). One benchmark run or sweep at a time: wait, then check horizon__benchmark {{\"action\":\"status\",\"sweep_id\":\"{}\"}}",
            r.run_id, names.join(","), if s.current.is_empty() { "-" } else { &s.current }, iso_at(r.started), now().saturating_sub(r.started), r.run_id);
    }
    format!("BUSY: run {} (target {}) running since {} ({} s ago). Only one benchmark run at a time: wait, then check horizon__benchmark {{\"action\":\"status\",\"run_id\":\"{}\"}}",
        r.run_id, r.target, iso_at(r.started), now().saturating_sub(r.started), r.run_id)
}

fn finish(home: &Path, id: &str, out: Result<Done, String>) {
    let line = with_state(home, |v| {
        let mut line = String::new();
        if let Some(r) = v.iter_mut().find(|r| r.run_id == id) {
            r.finished = now();
            match out {
                Ok(d) => { r.status = "done".into(); line = format!("BENCH status run_id={} status=done rows={} chat_s={:.1} elapsed_s={}", r.run_id, d.rows.len(), d.chat_s, r.finished.saturating_sub(r.started)); r.rows = d.rows; r.profile = d.profile; r.chat_s = d.chat_s; }
                Err(e) => { line = format!("BENCH status run_id={} status=failed err={}", r.run_id, e.replace('\n', " ").chars().take(200).collect::<String>()); r.status = "failed".into(); r.error = e; }
            }
        }
        if v.iter().any(|r| r.run_id == id && !r.dry) { persist(home, v); }
        line
    });
    if !line.is_empty() { crate::log(&line); }
}

fn dry_done(o: DryOut) -> Result<Done, String> {
    if o.ok && o.rows.len() == 1 { Ok(Done { rows: o.rows, profile: o.profile.unwrap_or_default(), chat_s: 0.0 }) }
    else { Err(format!("dry run failed: {}", o.text.lines().next().unwrap_or(""))) }
}

/// Start a background run (a real run, or a dry run with the test-only fake delay). Returns at once.
fn start_background(home: &Path, cfg: &Value, port: u16, p: &Plan, pm: Option<String>, fake: Option<u64>, log: &dyn Fn(&str)) -> Value {
    let mut busy: Option<Run> = None;
    let started = now();
    let ok = with_state(home, |v| {
        if let Some(r) = v.iter().find(|r| r.status == "running") { busy = Some(r.clone()); return false; }
        v.retain(|r| r.run_id != p.run_id);
        v.push(Run { run_id: p.run_id.clone(), target: p.target.clone(), model: p.model.clone(), dry: p.dry_run, status: "running".into(), started, finished: 0, rows: vec![], profile: String::new(), chat_s: 0.0, error: String::new(), sweep: None });
        if !p.dry_run { persist(home, v); }
        true
    });
    if !ok {
        let r = busy.unwrap();
        log(&format!("BENCH refused busy target={} running={}", p.target, r.run_id));
        return res(busy_text(&r), true);
    }
    log(&format!("BENCH started target={} backend={} model={} run_id={} dry_run={} fake_delay_s={}", p.target, p.backend, p.model, p.run_id, p.dry_run, fake.unwrap_or(0)));
    let (h, c, pp) = (home.to_path_buf(), cfg.clone(), p.clone());
    let spawned = std::thread::Builder::new().name("hz-bench".into()).spawn(move || {
        let lg = |m: &str| crate::log(m);
        let out = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            if pp.dry_run {
                if let Some(d) = fake { std::thread::sleep(Duration::from_secs(d)); }
                dry_core(&h, &c, &pp, pm.as_deref(), &lg).and_then(dry_done)
            } else { real_core(&h, &c, port, &pp, &lg) }
        })).unwrap_or_else(|_| Err("benchmark worker crashed".to_string()));
        finish(&h, &pp.run_id, out);
    });
    if let Err(e) = spawned {
        finish(home, &p.run_id, Err(format!("could not start the worker thread: {e}")));
        return res(format!("benchmark worker could not start: {e}"), true);
    }
    let v = json!({"started": true, "run_id": p.run_id, "target": p.target, "model": p.model, "dry_run": p.dry_run,
        "status_hint": format!("call horizon__benchmark {{\"action\":\"status\",\"run_id\":\"{}\"}}", p.run_id)});
    res(v.to_string(), false)
}

// ---------- HD-104 sweep: archive CSV + HTML report (HD-105: dial points, wide curve + proposed band, next-pass table) ----------
fn group_model(sw: &SweepData, b: &SweepBot) -> String { if sw.profile_model.is_empty() { b.model.clone() } else { sw.profile_model.clone() } }

/// (header, data rows) of profiles/<model>/<bot>/results.csv
fn read_results(home: &Path, m: &str, slug: &str) -> (String, Vec<String>) {
    let Ok(d) = profile_dir(home, m, slug) else { return (CSV_HEADER.to_string(), vec![]) };
    let txt = fs::read_to_string(d.join("results.csv")).unwrap_or_default();
    let mut it = txt.lines();
    let hdr = it.next().filter(|l| l.starts_with("timestamp,")).map(String::from).unwrap_or_else(|| CSV_HEADER.to_string());
    (hdr, it.filter(|l| !l.trim().is_empty()).map(String::from).collect())
}

fn write_archive(home: &Path, m: &str, sweep_id: &str, ts: &str, bots: &[&SweepBot]) -> Result<String, String> {
    let dir = profile_dir(home, m, "archive")?;
    fs::create_dir_all(&dir).map_err(|e| format!("archive dir: {e}"))?;
    let has_dials = bots.iter().any(|b| b.pts.iter().any(|p| !p.dial.is_empty()));
    let mut header = CSV_HEADER.to_string();
    let mut lines: Vec<String> = Vec::new();
    for b in bots {
        let (h, hist) = read_results(home, m, &b.slug);
        header = h;
        for p in b.pts.iter().filter(|p| p.status == "done") {
            let mut mine: Vec<String> = hist.iter().filter(|l| l.split(',').nth(1) == Some(p.run_id.as_str())).cloned().collect();
            if mine.is_empty() { mine = p.rows.clone(); }
            for row in mine {
                lines.push(if has_dials { format!("{row},{},{},{}", p.pass.max(1), p.dial, if p.dial.is_empty() { String::new() } else { val_str(p.value) }) } else { row });
            }
        }
    }
    if has_dials { header.push_str(",pass,dial,value"); }
    let name = format!("sweep-{ts}-{sweep_id}.csv");
    let tmp = dir.join(format!(".{name}.tmp"));
    fs::write(&tmp, format!("{header}\n{}", lines.iter().map(|l| format!("{l}\n")).collect::<String>())).map_err(|e| format!("archive csv: {e}"))?;
    fs::rename(&tmp, dir.join(&name)).map_err(|e| format!("archive csv: {e}"))?;
    Ok(format!("{PROFILES_REL}/{m}/archive/{name}"))
}

fn esc(s: &str) -> String { s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;") }
fn num(x: f64) -> String { if (x - x.round()).abs() < 1e-9 { format!("{}", x.round() as i64) } else { format!("{:.2}", x) } }

/// One inline-SVG line chart. pts = (swept value, metric) sorted by x; first = start, highest y = peak.
/// xr = the wide range (the axis spans it); band = the proposed range, drawn as a shaded band.
fn chart(title: &str, xlab: &str, pts: &[(f64, f64)], xr: Option<(f64, f64)>, band: Option<(f64, f64)>) -> String {
    if pts.is_empty() { return format!("<p class=\"note\">{}: no numeric values</p>", esc(title)); }
    let (w, h, ml, mr, mt, mb) = (520.0_f64, 230.0_f64, 56.0_f64, 18.0_f64, 30.0_f64, 40.0_f64);
    let (xmin, xmax) = match xr { Some(r) => r, None => (pts.iter().map(|p| p.0).fold(f64::MAX, f64::min), pts.iter().map(|p| p.0).fold(f64::MIN, f64::max)) };
    let ymax = pts.iter().map(|p| p.1).fold(0.0_f64, f64::max).max(1e-9) * 1.12;
    let single = (xmax - xmin).abs() < 1e-9;
    let px = |x: f64| if single { ml + (w - ml - mr) / 2.0 } else { ml + (x - xmin) / (xmax - xmin) * (w - ml - mr) };
    let py = |y: f64| mt + (h - mt - mb) * (1.0 - y / ymax);
    let mut pk = 0usize;
    for (i, p) in pts.iter().enumerate() { if p.1 > pts[pk].1 { pk = i; } }
    let mut s = format!("<svg class=\"chart\" xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 520 230\" width=\"520\" height=\"230\" role=\"img\" aria-label=\"{}\">", esc(title));
    s.push_str("<rect x=\"1\" y=\"1\" width=\"518\" height=\"228\" fill=\"#222222\" stroke=\"#78824b\" stroke-width=\"2\"/>");
    if let Some((lo, hi)) = band {
        s.push_str(&format!("<rect class=\"band\" x=\"{:.1}\" y=\"{mt}\" width=\"{:.1}\" height=\"{}\" fill=\"#78824b\" fill-opacity=\"0.22\" stroke=\"#78824b\" stroke-dasharray=\"4 3\"/>", px(lo), (px(hi) - px(lo)).max(2.0), h - mt - mb));
        s.push_str(&format!("<text x=\"{:.1}\" y=\"{}\" fill=\"#78824b\" font-size=\"10\">proposed {} to {}</text>", px(lo) + 3.0, mt + 11.0, num(lo), num(hi)));
    }
    s.push_str(&format!("<text x=\"{ml}\" y=\"18\" fill=\"#c2c2b0\" font-size=\"12\">{}</text>", esc(title)));
    s.push_str(&format!("<line x1=\"{ml}\" y1=\"{}\" x2=\"{}\" y2=\"{}\" stroke=\"#c2c2b0\" stroke-width=\"1\"/><line x1=\"{ml}\" y1=\"{mt}\" x2=\"{ml}\" y2=\"{}\" stroke=\"#c2c2b0\" stroke-width=\"1\"/>", h - mb, w - mr, h - mb, h - mb));
    s.push_str(&format!("<text x=\"6\" y=\"{}\" fill=\"#c2c2b0\" font-size=\"10\">0</text><text x=\"6\" y=\"{}\" fill=\"#c2c2b0\" font-size=\"10\">{}</text>", h - mb, mt + 8.0, num(ymax)));
    s.push_str(&format!("<text x=\"{ml}\" y=\"{}\" fill=\"#c2c2b0\" font-size=\"10\">{}</text><text x=\"{}\" y=\"{}\" fill=\"#c2c2b0\" font-size=\"10\" text-anchor=\"end\">{}</text><text x=\"{}\" y=\"{}\" fill=\"#c2c2b0\" font-size=\"10\" text-anchor=\"middle\">{}</text>",
        h - mb + 14.0, num(xmin), w - mr, h - mb + 14.0, num(xmax), (ml + w - mr) / 2.0, h - 6.0, esc(xlab)));
    if pts.len() > 1 {
        let path: Vec<String> = pts.iter().map(|p| format!("{:.1},{:.1}", px(p.0), py(p.1))).collect();
        s.push_str(&format!("<polyline class=\"curve\" fill=\"none\" stroke=\"#c2c2b0\" stroke-width=\"2\" points=\"{}\"/>", path.join(" ")));
    }
    for (i, p) in pts.iter().enumerate() {
        let fill = if i == pk { "#78824b" } else { "#222222" };
        s.push_str(&format!("<circle cx=\"{:.1}\" cy=\"{:.1}\" r=\"{}\" fill=\"{fill}\" stroke=\"#78824b\" stroke-width=\"2\"/>", px(p.0), py(p.1), if i == pk { 5 } else { 3 }));
    }
    s.push_str(&format!("<text x=\"{:.1}\" y=\"{:.1}\" fill=\"#c2c2b0\" font-size=\"10\" text-anchor=\"middle\">peak {}</text>", px(pts[pk].0), py(pts[pk].1) - 9.0, num(pts[pk].1)));
    s.push_str("</svg>");
    s
}

struct RepBot { slug: String, status: String, error: String, run_id: String, sweep_rows: usize, hist_hdr: String, hist: Vec<String>, dials: Vec<DialRes>, recs: Vec<Value> }

fn next_grid(d: &DialRes) -> Vec<f64> {
    let int = dial_by(&d.dial).map(|x| x.int).unwrap_or(false);
    match d.proposed { Some((lo, hi)) if d.status == "tightened" || d.status == "kept-saved" => spread(lo, hi, int), _ => dial_by(&d.dial).map(|x| x.grid.to_vec()).unwrap_or_default() }
}

fn dial_section(b: &RepBot) -> String {
    let mut charts = String::new();
    for d in &b.dials {
        let mut pts = d.points.clone();
        pts.sort_by(|a, c| a.0.partial_cmp(&c.0).unwrap_or(std::cmp::Ordering::Equal));
        charts.push_str(&chart(&format!("{} vs {} (wide curve)", if d.metric.is_empty() { "metric" } else { &d.metric }, d.dial), &d.dial, &pts, Some((d.wmin, d.wmax)), d.proposed));
    }
    let mut t = String::from("<table class=\"next\"><caption>next pass</caption><tr><th>dial</th><th>wide range</th><th>used this pass</th><th>proposed range</th><th>status</th><th>why</th><th>next grid</th></tr>");
    for d in &b.dials {
        t.push_str(&format!("<tr><td>{}</td><td>{} to {}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>",
            esc(&d.dial), num(d.wmin), num(d.wmax), esc(&d.range_used),
            d.proposed.map(|(a, c)| format!("{} to {}", num(a), num(c))).unwrap_or_else(|| "none (wide kept)".into()),
            esc(&d.status), esc(&d.reason), next_grid(d).iter().map(|v| val_str(*v)).collect::<Vec<_>>().join(", ")));
    }
    t.push_str("</table>");
    format!("<div class=\"charts\">{charts}</div>{t}")
}

fn report_section(b: &RepBot) -> String {
    let cols: Vec<&str> = b.hist_hdr.split(',').collect();
    let pos = |n: &str| cols.iter().position(|c| *c == n);
    let cell = |row: &str, i: usize| -> Option<f64> { row.split(',').nth(i).and_then(|x| x.trim().parse::<f64>().ok()) };
    let mut out = format!("<section class=\"bot\" data-bot=\"{}\"><h2>{} <span class=\"st st-{}\">{}</span></h2><p class=\"meta\">run {} | rows in this sweep: {} | rows in profile: {}</p>",
        esc(&b.slug), esc(&b.slug), esc(&b.status), esc(&b.status), esc(&b.run_id), b.sweep_rows, b.hist.len());
    if b.status == "failed" { out.push_str(&format!("<p class=\"fail\">failed: {}</p>", esc(&b.error))); }
    if !b.dials.is_empty() { out.push_str(&dial_section(b)); out.push_str(&recs_html(&b.recs)); out.push_str("</section>"); return out; }
    // baseline sweep (no dials): the HD-104 view from the profile history
    let metric = ["tokens_per_second", "ttfb_seconds"].into_iter().find(|m| pos(m).map(|i| b.hist.iter().any(|r| cell(r, i).is_some())).unwrap_or(false));
    let unit = if metric == Some("tokens_per_second") { "tok/s" } else { "s" };
    let iy = metric.and_then(|m| pos(m));
    let mut charts = String::new();
    if let Some(iy) = iy {
        for s in SETTINGS {
            let Some(ix) = pos(s) else { continue };
            let mut pts: Vec<(f64, f64)> = b.hist.iter().filter_map(|r| Some((cell(r, ix)?, cell(r, iy)?))).collect();
            if pts.is_empty() { continue; }
            pts.sort_by(|a, c| a.0.partial_cmp(&c.0).unwrap_or(std::cmp::Ordering::Equal));
            charts.push_str(&chart(&format!("{} vs {s}", metric.unwrap_or("")), s, &pts, None, None));
            let pk = pts.iter().cloned().fold(pts[0], |a, c| if c.1 > a.1 { c } else { a });
            charts.push_str(&format!("<p class=\"meta\">{s}: start {} {unit} at {} to peak {} {unit} at {} ({} points)</p>", num(pts[0].1), num(pts[0].0), num(pk.1), num(pk.0), pts.len()));
        }
        if charts.is_empty() {
            let pts: Vec<(f64, f64)> = b.hist.iter().enumerate().filter_map(|(i, r)| Some(((i + 1) as f64, cell(r, iy)?))).collect();
            if !pts.is_empty() {
                charts.push_str(&chart(&format!("{} by run (no swept setting values in these rows)", metric.unwrap_or("")), "run #", &pts, None, None));
                let pk = pts.iter().cloned().fold(pts[0], |a, c| if c.1 > a.1 { c } else { a });
                charts.push_str(&format!("<p class=\"meta\">start {} {unit} to peak {} {unit} at run {}</p>", num(pts[0].1), num(pk.1), num(pk.0)));
            }
        }
    }
    if charts.is_empty() { charts.push_str("<p class=\"note\">no measured rows for this bot in this sweep</p>"); }
    out.push_str("<div class=\"charts\">"); out.push_str(&charts); out.push_str("</div></section>");
    out
}

const REPORT_CSS: &str = "body{background:#222222;color:#c2c2b0;font-family:'JetBrains Mono',ui-monospace,monospace;margin:24px;line-height:1.45}h1,h2{color:#c2c2b0;font-weight:700}h1{border-bottom:2px solid #78824b;padding-bottom:8px}section.bot{border:2px solid #78824b;border-radius:0;padding:12px 16px;margin:18px 0}.st{border:2px solid #78824b;padding:0 6px;font-size:12px;border-radius:0}.st-failed{border-color:#c2c2b0}.meta,.note{color:#c2c2b0;font-size:12px;margin:6px 0}.fail{color:#222222;background:#c2c2b0;padding:4px 8px;display:inline-block}.charts{display:flex;flex-wrap:wrap;gap:14px;align-items:flex-start}.charts p{flex-basis:100%;margin:0}svg.chart{background:#222222;border-radius:0;max-width:100%;height:auto}b{color:#78824b}table.next{border-collapse:collapse;margin:12px 0;font-size:12px;width:100%}table.next caption{text-align:left;color:#78824b;font-weight:700;padding:4px 0}table.next th,table.next td{border:2px solid #78824b;padding:4px 8px;text-align:left;vertical-align:top;border-radius:0}table.next th{color:#78824b}";

fn report_html(model: &str, sweep_id: &str, started_iso: &str, dry: bool, bots: &[RepBot], chain: &str) -> String {
    let mut h = String::from("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">");
    h.push_str(&format!("<title>Benchmark sweep {} - {}</title><style>{REPORT_CSS}</style></head><body>", esc(sweep_id), esc(model)));
    h.push_str(&format!("<h1>Benchmark sweep report</h1><p class=\"meta\">model <b>{}</b> | sweep <b>{}</b> | started {} | {} bots{}</p>",
        esc(model), esc(sweep_id), esc(started_iso), bots.len(), if dry { " | DRY RUN (synthetic rows, no model call)" } else { "" }));
    h.push_str("<p class=\"meta\">Generated by Horizon from the per-bot profile results (agents/benchmark/profiles); not edited by hand. Each dial chart shows the wide discovery curve (the measured metric against the swept value, start to peak) and the proposed band for the next pass; the next-pass table lists the proposed ranges and the grid the next sweep will use.</p>");
    h.push_str(chain);
    for b in bots { h.push_str(&report_section(b)); }
    h.push_str("</body></html>\n");
    h
}

fn write_report(home: &Path, m: &str, sweep_id: &str, ts: &str, started_iso: &str, dry: bool, bots: &[&SweepBot], chain: &str) -> Result<(String, String), String> {
    let rep: Vec<RepBot> = bots.iter().map(|b| {
        let (hdr, mut hist) = read_results(home, m, &b.slug);
        if hist.is_empty() { hist = b.rows.clone(); }
        RepBot { slug: b.slug.clone(), status: b.status.clone(), error: b.error.clone(), run_id: b.run_id.clone(), sweep_rows: b.rows.len(), hist_hdr: hdr, hist, dials: b.dials.clone(), recs: recs_for(b) }
    }).collect();
    let dir = home.join("media");
    fs::create_dir_all(&dir).map_err(|e| format!("media dir: {e}"))?;
    let name = format!("benchmark-{m}-sweep-{ts}.html");
    let tmp = dir.join(format!(".{name}.tmp"));
    fs::write(&tmp, report_html(m, sweep_id, started_iso, dry, &rep, chain)).map_err(|e| format!("report: {e}"))?;
    fs::rename(&tmp, dir.join(&name)).map_err(|e| format!("report: {e}"))?;
    Ok((format!("media/{name}"), format!("[Benchmark sweep report {sweep_id}](/horizon/media/{name})")))
}

/// HD-106 recommendation for one swept dial of one bot: PROPOSED only, never applied. Speed only (tokens/s, ttfb when tokens/s is missing);
/// quality is not measured. Flat (< FLOOR_PCT) or fewer than MIN_POINTS discovery points = keep current. Otherwise the value where speed
/// reaches its plateau (first value within FLAT_PCT of the best) among the measured points inside the converged band.
fn recommend(b: &SweepBot, dial: &str) -> Value {
    let Some(dl) = dial_by(dial) else { return Value::Null };
    let first = b.pts.iter().filter(|p| p.dial == dial).map(|p| p.pass.max(1)).min().unwrap_or(1);
    let (metric, disc) = series(&b.pts, dial, first);
    let lower = metric == "ttfb_seconds";
    let unit = if lower { "s to first token" } else { "tok/s" };
    let mut xs: Vec<f64> = disc.iter().map(|p| p.0).collect();
    xs.sort_by(|a, c| a.partial_cmp(c).unwrap_or(std::cmp::Ordering::Equal)); xs.dedup_by(|a, c| (*a - *c).abs() < 1e-9);
    let keep = |why: String| json!({"dial": dial, "status": "proposed", "recommendation": "keep current", "value": Value::Null, "reason": why, "metric": metric, "points_used": disc.len()});
    if xs.len() < MIN_POINTS { return keep(format!("keep current: only {} measured points (need {MIN_POINTS})", xs.len())); }
    let det = detect(dl, &disc);
    if det.status != "tightened" && det.reason.contains("flat") { return keep(format!("keep current: speed is flat across {}-{} (moved less than {FLOOR_PCT}%)", val_str(xs[0]), val_str(xs[xs.len() - 1]))); }
    let mut acc: Vec<(f64, f64, usize)> = Vec::new();
    for p in b.pts.iter().filter(|p| p.dial == dial && p.status == "done") {
        let Some(m) = (if lower { p.ttfb } else { p.tps }) else { continue };
        if let Some(e) = acc.iter_mut().find(|e| (e.0 - p.value).abs() < 1e-9) { e.1 += m; e.2 += 1; } else { acc.push((p.value, m, 1)); }
    }
    let mut pts: Vec<(f64, f64)> = acc.iter().map(|e| (e.0, e.1 / e.2 as f64)).collect();
    pts.sort_by(|a, c| a.0.partial_cmp(&c.0).unwrap_or(std::cmp::Ordering::Equal));
    let band = b.dials.iter().find(|d| d.dial == dial).and_then(|d| d.proposed.or_else(|| Some((*d.grid.first()?, *d.grid.last()?))));
    let inside: Vec<(f64, f64)> = match band { Some((lo, hi)) => pts.iter().cloned().filter(|p| p.0 >= lo - 1e-9 && p.0 <= hi + 1e-9).collect(), None => vec![] };
    let pool = if inside.is_empty() { pts.clone() } else { inside };
    if pool.is_empty() { return keep("keep current: no measured points".into()); }
    let best = pool.iter().cloned().fold(pool[0], |a, c| if (lower && c.1 < a.1) || (!lower && c.1 > a.1) { c } else { a });
    let plat = pool.iter().cloned().find(|p| (p.1 - best.1).abs() / best.1.abs().max(1e-9) * 100.0 < FLAT_PCT).unwrap_or(best);
    let v = rnd(plat.0, dl.int);
    let bt = band.map(|(lo, hi)| format!(" inside the band {}-{}", val_str(lo), val_str(hi))).unwrap_or_default();
    let why = if (plat.0 - best.0).abs() < 1e-9 { format!("fastest measured point{bt}: {} {unit} at {}", num(best.1), val_str(best.0)) }
              else { format!("speed plateaus from {}{bt} ({} {unit}, within {FLAT_PCT}% of the best {} at {})", val_str(plat.0), num(plat.1), num(best.1), val_str(best.0)) };
    json!({"dial": dial, "status": "proposed", "recommendation": val_json(dl, v), "value": val_json(dl, v), "reason": format!("{why}; speed only, quality not measured"), "metric": metric, "points_used": pool.len()})
}
fn recs_for(b: &SweepBot) -> Vec<Value> { b.dials.iter().map(|d| recommend(b, &d.dial)).filter(|v| !v.is_null()).collect() }
const REC_BASIS: &str = "speed only (tokens/s, or time to first token when tokens/s was not measured); reasoning quality and coherence are NOT measured";
/// HD-106: profiles/<model>/<bot>/recommendations.json next to ranges.json (proposed, applied=false; nothing touches bot params or config).
fn save_recs(home: &Path, m: &str, slug: &str, sweep_id: &str, recs: &[Value]) -> Result<String, String> {
    let dir = profile_dir(home, m, slug)?;
    fs::create_dir_all(&dir).map_err(|e| format!("recs dir: {e}"))?;
    let mut d = serde_json::Map::new();
    for r in recs { if let Some(k) = r["dial"].as_str() { d.insert(k.to_string(), r.clone()); } }
    let v = json!({"bot": slug, "model": m, "updated": iso_now(), "source_sweep_id": sweep_id, "status": "proposed", "applied": false, "basis": REC_BASIS, "dials": Value::Object(d)});
    let tmp = dir.join(".recommendations.json.tmp");
    fs::write(&tmp, serde_json::to_string_pretty(&v).unwrap_or_default() + "\n").map_err(|e| format!("recommendations.json: {e}"))?;
    fs::rename(&tmp, dir.join("recommendations.json")).map_err(|e| format!("recommendations.json: {e}"))?;
    Ok(format!("{}/recommendations.json", profile_rel(m, slug)))
}
fn recs_html(recs: &[Value]) -> String {
    if recs.is_empty() { return String::new(); }
    let mut h = format!("<div class=\"recs\"><h3>Recommended settings (proposed, not applied)</h3><p class=\"note\">Based on {REC_BASIS}. No value here is claimed to improve answers. Nothing is written to the bot's params or config.</p><table class=\"next\"><tr><th>dial</th><th>recommended</th><th>reason</th><th>status</th></tr>");
    for r in recs {
        let rv = match &r["recommendation"] { Value::String(s) => s.clone(), Value::Number(n) => val_str(n.as_f64().unwrap_or(0.0)), _ => "keep current".into() };
        h.push_str(&format!("<tr class=\"rec-row\" data-dial=\"{}\"><td>{}</td><td>{}</td><td>{}</td><td>proposed</td></tr>", esc(r["dial"].as_str().unwrap_or("")), esc(r["dial"].as_str().unwrap_or("")), esc(&rv), esc(r["reason"].as_str().unwrap_or(""))));
    }
    h.push_str("</table></div>");
    h
}

/// HD-106: per bot and dial, apply the detection rule to this sweep's points and save ranges.json (real sweeps, or dry sweeps with a profile_model).
fn compute_ranges(home: &Path, sweep_id: &str, sw: &mut SweepData, dry: bool, pass: u32, log: &dyn Fn(&str)) -> Vec<(String, String)> {
    let pmodel = sw.profile_model.clone();
    let mut written: Vec<(String, String)> = Vec::new();
    for b in sw.bots.iter_mut() {
        if b.dials.is_empty() { continue; }
        let gm = if pmodel.is_empty() { b.model.clone() } else { pmodel.clone() };
        let mut to_save: Vec<DialRes> = Vec::new();
        let pts = b.pts.clone();
        for d in b.dials.iter_mut().filter(|d| d.pass == pass) {
            let (metric, series_pts) = series(&pts, &d.dial, pass);
            d.metric = metric; d.points = series_pts.clone();
            let Some(dl) = dial_by(&d.dial) else { continue };
            if series_pts.is_empty() { d.status = "no-data".into(); d.reason = "no measured points (every request failed or had no metric); nothing saved".into(); d.proposed = None; continue; }
            let det = detect(dl, &series_pts);
            if (d.range_used.starts_with("saved") || d.range_used.starts_with("pass ")) && det.status != "tightened" {
                d.status = "kept-saved".into(); d.reason = format!("kept the saved band: this pass over it found nothing tighter ({})", det.reason);
                d.proposed = d.grid.first().zip(d.grid.last()).map(|(a, c)| (*a, *c));
            } else {
                d.status = det.status.into(); d.reason = det.reason; d.proposed = det.proposed;
                to_save.push(d.clone());
            }
            log(&format!("BENCH sweep ranges sweep_id={sweep_id} pass={pass} bot={} dial={} status={} proposed={} reason={}", b.slug, d.dial, d.status,
                d.proposed.map(|(a, c)| format!("{}..{}", val_str(a), val_str(c))).unwrap_or_else(|| "-".into()), d.reason.replace('\n', " ")));
        }
        if (!dry || !pmodel.is_empty()) && !to_save.is_empty() {
            match save_ranges(home, &gm, &b.slug, sweep_id, &to_save) {
                Ok(rel) => written.push((gm.clone(), rel)),
                Err(e) => log(&format!("BENCH sweep ranges save fail sweep_id={sweep_id} bot={} {}", b.slug, e.replace('\n', " "))),
            }
        }
        if (!dry || !pmodel.is_empty()) && !b.dials.is_empty() {
            let recs = recs_for(b);
            match save_recs(home, &gm, &b.slug, sweep_id, &recs) {
                Ok(rel) => { if !written.iter().any(|w| w.1 == rel) { written.push((gm.clone(), rel)); } log(&format!("BENCH sweep recommendations saved bot={} dials={} applied=false", b.slug, recs.len())); }
                Err(e) => log(&format!("BENCH sweep recommendations save fail bot={} {}", b.slug, e.replace('\n', " "))),
            }
        }
    }
    written
}

/// HD-106: convergence progress of a dial sweep (one row per pass, bot and dial), rewritten after every pass.
fn chain_html(sw: &SweepData, m: &str) -> String {
    if sw.dials.is_empty() { return String::new(); }
    let slugs: Vec<&str> = sw.bots.iter().filter(|b| group_model(sw, b) == m).map(|b| b.slug.as_str()).collect();
    let done = sw.chain.len();
    let state = if sw.stop_reason.is_empty() { format!("pass {} done; pass {} starting", done, done + 1) } else { format!("stopped: {}", sw.stop_reason) };
    let mut h = format!("<section class=\"chain\"><h2>Convergence: pass {done} of at most {}</h2><p class=\"meta\">stop rule: every dial's range changes less than {}% of its width from one pass to the next (converged), or max_passes {} reached, or a pass measures nothing (failed), or cancel | <b>{}</b></p>",
        sw.max_passes, num(sw.conv_pct), sw.max_passes, esc(&state));
    h.push_str(&format!("<p class=\"meta dial-source\">dials swept: {} | dial_source: {}{}</p>", esc(&sw.dials.join(", ")), esc(&sw.dial_source),
        if sw.notes.is_empty() { String::new() } else { format!(" | warning: {}", esc(&sw.notes.join("; "))) }));
    h.push_str("<table class=\"next\"><caption>per-pass ranges</caption><tr><th>pass</th><th>bot</th><th>dial</th><th>swept low</th><th>swept high</th><th>proposed low</th><th>proposed high</th><th>change %</th><th>status</th></tr>");
    for p in &sw.chain {
        for d in p["dials"].as_array().cloned().unwrap_or_default() {
            if !slugs.contains(&d["bot"].as_str().unwrap_or("")) { continue; }
            let f = |k: &str| d[k].as_f64().map(val_str).unwrap_or_else(|| "-".into());
            h.push_str(&format!("<tr class=\"pass-row\"><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>",
                p["pass"], esc(d["bot"].as_str().unwrap_or("")), esc(d["dial"].as_str().unwrap_or("")), f("low_in"), f("high_in"), f("low"), f("high"),
                d["change_pct"].as_f64().map(|x| format!("{x:.1}")).unwrap_or_else(|| "n/a".into()), esc(d["status"].as_str().unwrap_or(""))));
        }
    }
    h.push_str("</table></section>");
    h
}

fn sweep_outputs(home: &Path, sweep_id: &str, started: u64, sw: &SweepData, dry: bool, ranges: &[(String, String)], log: &dyn Fn(&str)) -> Vec<Output> {
    let mut models: Vec<String> = Vec::new();
    for b in &sw.bots { let m = group_model(sw, b); if !models.contains(&m) { models.push(m); } }
    let ts = date_fmt(started, "%Y%m%d-%H%M%S");
    let iso = iso_at(started);
    let mut outs = Vec::new();
    for m in models {
        let bots: Vec<&SweepBot> = sw.bots.iter().filter(|b| group_model(sw, b) == m).collect();
        let mut o = Output { model: m.clone(), ranges: ranges.iter().filter(|(gm, _)| *gm == m).map(|(_, r)| r.clone()).collect(), ..Default::default() };
        match write_archive(home, &m, sweep_id, &ts, &bots) { Ok(rel) => o.archive = rel, Err(e) => log(&format!("BENCH sweep archive fail sweep_id={sweep_id} {}", e.replace('\n', " "))) }
        match write_report(home, &m, sweep_id, &ts, &iso, dry, &bots, &chain_html(sw, &m)) { Ok((p, u)) => { o.report_path = p; o.report_url = u; } Err(e) => log(&format!("BENCH sweep report fail sweep_id={sweep_id} {}", e.replace('\n', " "))) }
        outs.push(o);
    }
    outs
}

// ---------- HD-104 sweep: start, worker, cancel ----------
pub fn wants_sweep(args: &Value) -> bool {
    let t = args.get("target").and_then(|v| v.as_str()).unwrap_or("").trim().to_ascii_lowercase();
    t == "all" || t == "benchmark all" || args.get("sweep").and_then(|v| v.as_bool()).unwrap_or(false)
}
/// HD-105: dials=[...] on a single bot or on all = a dial sweep (a single bot becomes a one-bot sweep).
pub fn wants_dials(args: &Value) -> bool { args.get("dials").map(|v| !v.is_null()).unwrap_or(false) }

fn str_list(args: &Value, k: &str) -> Result<Option<Vec<String>>, String> {
    match args.get(k) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Array(a)) => {
            let mut out = Vec::new();
            for x in a { match x.as_str() { Some(s) => out.push(s.trim().to_ascii_lowercase()), None => return Err(format!("REFUSED: {k} must be an array of strings")) } }
            Ok(Some(out))
        }
        Some(_) => Err(format!("REFUSED: {k} must be an array of strings")),
    }
}

#[derive(Clone)]
struct ChainCfg { max_total: u32, max_passes: u32, conv: f64, curve: Option<Value>, decoy: bool, pm: Option<String>, dry: bool }

/// Test hook (dry only): fake tokens/s for grid index j of a dial; fake_curve = {dial: [5 values]} or {dial: [[pass 1 values], [pass 2 values], ...]}.
fn fake_point(curve: &Option<Value>, dial: &str, pass: u32, j: usize) -> Option<f64> {
    let a = curve.as_ref()?.get(dial)?.as_array()?;
    if a.first().map(|x| x.is_array()).unwrap_or(false) {
        let k = ((pass.max(1) - 1) as usize).min(a.len().saturating_sub(1));
        a.get(k)?.get(j)?.as_f64()
    } else { a.get(j)?.as_f64() }
}

fn pass_run_id(sid: &str, slug: &str, dial: &str, v: f64, pass: u32) -> String {
    if pass <= 1 { format!("{sid}-{slug}-{dial}-{}", val_str(v)) } else { format!("{sid}-p{pass}-{slug}-{dial}-{}", val_str(v)) }
}

/// HD-106: requests already sent (done or failed points) in this sweep.
fn used_now(sw: &SweepData) -> usize { sw.bots.iter().map(|b| b.pts.iter().filter(|p| p.status == "done" || p.status == "failed").count()).sum() }
/// HD-106: requests the next pass would send (dials that moved >= converge_pct, NEXT_GRID values each).
fn next_size(sw: &SweepData, pass: u32, conv: f64) -> usize {
    sw.bots.iter().map(|b| b.dials.iter().filter(|d| d.pass == pass && d.change.map(|c| c >= conv).unwrap_or(false))
        .map(|d| match (d.proposed, dial_by(&d.dial)) { (Some((lo, hi)), Some(dl)) if hi > lo => spread_n(lo, hi, dl.int, NEXT_GRID).len(), _ => d.grid.len() }).sum::<usize>()).sum()
}

fn sweep_cancelled(h: &Path, sid: &str) -> bool {
    with_state(h, |v| v.iter().find(|r| r.run_id == sid).and_then(|r| r.sweep.as_ref()).map(|s| s.cancel).unwrap_or(false))
}

/// One pass: every bot's plans in order (an empty list = that bot sits this pass out). The pass's points are already in the state.
fn run_pass(h: &Path, c: &Value, port: u16, plans: &[Vec<Plan>], pm: Option<&str>, fake: u64, fails: &[String], sid: &str, pass: u32) {
    let lg = |m: &str| crate::log(m);
    let n = plans.iter().filter(|b| !b.is_empty()).count();
    let offsets: Vec<usize> = with_state(h, |v| v.iter().find(|r| r.run_id == sid).and_then(|r| r.sweep.as_ref())
        .map(|s| s.bots.iter().zip(plans.iter()).map(|(b, p)| b.pts.len().saturating_sub(p.len())).collect()).unwrap_or_default());
    let mut k = 0usize;
    for (i, bplans) in plans.iter().enumerate() {
        if bplans.is_empty() { continue; }
        k += 1;
        let off = offsets.get(i).copied().unwrap_or(0);
        let slug = bplans[0].target.clone();
        if sweep_cancelled(h, sid) {
            upd(h, sid, |r| { if let Some(s) = r.sweep.as_mut() { for b in s.bots.iter_mut().skip(i) { if b.status == "pending" { b.status = "cancelled".into(); } for p in b.pts.iter_mut() { if p.status == "pending" { p.status = "cancelled".into(); } } } } });
            lg(&format!("BENCH sweep cancelled sweep_id={sid} before_bot={slug} pass={pass}"));
            break;
        }
        let t0 = now();
        upd(h, sid, |r| { if let Some(s) = r.sweep.as_mut() { s.current = slug.clone(); if let Some(b) = s.bots.get_mut(i) { b.status = "running".into(); b.started = t0; b.error.clear(); } } });
        lg(&format!("BENCH sweep bot start sweep_id={sid} bot={slug} run_id={} n={k}/{n} pass={pass} points={} ts={t0}", bplans[0].run_id, bplans.len()));
        let (mut ok_n, mut chat_total, mut rows_all, mut last_prof, mut first_err) = (0usize, 0.0f64, Vec::<String>::new(), String::new(), String::new());
        for (j, pl) in bplans.iter().enumerate() {
            let jj = off + j;
            if j > 0 && sweep_cancelled(h, sid) {
                upd(h, sid, |r| { if let Some(s) = r.sweep.as_mut() { if let Some(b) = s.bots.get_mut(i) { for p in b.pts.iter_mut().skip(jj) { if p.status == "pending" { p.status = "cancelled".into(); } } } } });
                break;
            }
            let tj = now();
            upd(h, sid, |r| { if let Some(s) = r.sweep.as_mut() { if let Some(p) = s.bots.get_mut(i).and_then(|b| b.pts.get_mut(jj)) { p.status = "running".into(); p.started = tj; } } });
            if let Some((kk, _)) = pl.extra.as_object().and_then(|o| o.iter().next()) {
                lg(&format!("BENCH sweep point start sweep_id={sid} bot={slug} pass={pass} dial={kk} value={} run_id={} n={}/{} ts={tj} {}", pl.extra[kk], pl.run_id, j + 1, bplans.len(), chat_shape(&chat_body(pl, "x"))));
            }
            let out = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                if pl.dry_run {
                    if fake > 0 { std::thread::sleep(Duration::from_secs(fake)); }
                    if fails.contains(&pl.target) { Err(format!("fake failure (test hook) for {}", pl.target)) }
                    else { dry_core(h, c, pl, pm, &lg).and_then(dry_done) }
                } else { real_core(h, c, port, pl, &lg) }
            })).unwrap_or_else(|_| Err("benchmark worker crashed".to_string()));
            let tf = now();
            match &out {
                Ok(d) => { ok_n += 1; chat_total += d.chat_s; rows_all.extend(d.rows.iter().cloned()); last_prof = d.profile.clone(); }
                Err(e) => { if first_err.is_empty() { first_err = e.clone(); } }
            }
            upd(h, sid, |r| { if let Some(s) = r.sweep.as_mut() { if let Some(p) = s.bots.get_mut(i).and_then(|b| b.pts.get_mut(jj)) {
                p.finished = tf;
                match out { Ok(d) => { p.status = "done".into(); p.tps = d.rows.first().and_then(|x| row_col(x, "tokens_per_second")); p.ttfb = d.rows.first().and_then(|x| row_col(x, "ttfb_seconds")); p.rows = d.rows; p.chat_s = d.chat_s; }
                            Err(e) => { p.status = "failed".into(); p.error = e; } }
            } } });
        }
        let t1 = now();
        let line = if ok_n > 0 { format!("BENCH sweep bot done sweep_id={sid} bot={slug} status=done pass={pass} points_ok={ok_n}/{} rows={} chat_s={:.1} elapsed_s={} ts={t1}", bplans.len(), rows_all.len(), chat_total, t1.saturating_sub(t0)) }
                   else { format!("BENCH sweep bot done sweep_id={sid} bot={slug} status=failed pass={pass} elapsed_s={} ts={t1} err={}", t1.saturating_sub(t0), first_err.replace('\n', " ").chars().take(160).collect::<String>()) };
        upd(h, sid, |r| { if let Some(s) = r.sweep.as_mut() { s.current.clear(); if let Some(b) = s.bots.get_mut(i) {
            b.finished = t1;
            if ok_n > 0 { b.status = "done".into(); b.rows.extend(rows_all); b.profile = last_prof; b.chat_s += chat_total; } else { b.status = "failed".into(); b.error = first_err; }
        } } });
        lg(&line);
    }
}

/// HD-106: the sweep worker runs pass after pass. A plain sweep (no dials) is one pass, as in HD-104. A dial sweep proposes ranges after each
/// pass, saves them, rewrites the archive and report, and starts the next pass on the tightened grid until every dial's range moves less than
/// converge_pct of its width (converged), max_passes is reached, a pass measures nothing (failed) or cancel is requested (cancelled).
fn sweep_worker(h: PathBuf, c: Value, port: u16, first: Vec<Vec<Plan>>, cc: ChainCfg, fake: u64, fails: Vec<String>, sid: String) {
    let lg = |m: &str| crate::log(m);
    let chain = with_state(&h, |v| v.iter().find(|r| r.run_id == sid).and_then(|r| r.sweep.as_ref()).map(|s| !s.dials.is_empty()).unwrap_or(false));
    let mut plans = first;
    let mut pass: u32 = 1;
    let stop: String;
    loop {
        let reqs: usize = plans.iter().map(|b| b.len()).sum();
        if chain { lg(&format!("BENCH sweep pass start sweep_id={sid} pass={pass}/{} requests={reqs}", cc.max_passes)); }
        upd(&h, &sid, |r| { if let Some(s) = r.sweep.as_mut() { s.pass = pass; } });
        run_pass(&h, &c, port, &plans, cc.pm.as_deref(), fake, &fails, &sid, pass);
        let Some(snap) = with_state(&h, |v| v.iter().find(|r| r.run_id == sid).cloned()) else { return };
        let mut sw = snap.sweep.clone().unwrap_or_default();
        let src = if pass <= 1 { sid.clone() } else { format!("{sid}-p{pass}") };
        let ranges = compute_ranges(&h, &src, &mut sw, cc.dry, pass, &lg);
        let pass_done = sw.bots.iter().any(|b| b.pts.iter().any(|p| p.pass == pass && p.status == "done"));
        let (mut rows, mut maxch, mut live, mut conv_all) = (Vec::<Value>::new(), 0.0f64, 0usize, true);
        for b in sw.bots.iter_mut() {
            for d in b.dials.iter_mut().filter(|d| d.pass == pass) {
                let (lo_in, hi_in) = (d.grid.first().copied().unwrap_or(d.wmin), d.grid.last().copied().unwrap_or(d.wmax));
                let (lo, hi) = d.proposed.unwrap_or((lo_in, hi_in));
                let ch = if d.status == "no-data" { None } else {
                    let w = (hi_in - lo_in).abs().max(1e-9);
                    Some(((lo - lo_in).abs().max((hi - hi_in).abs()) / w * 1000.0).round() / 10.0)
                };
                d.change = ch;
                if let Some(x) = ch { live += 1; maxch = maxch.max(x); if x >= cc.conv { conv_all = false; } }
                rows.push(json!({"bot": b.slug, "dial": d.dial, "low_in": lo_in, "high_in": hi_in, "low": lo, "high": hi, "change_pct": ch, "status": d.status, "reason": d.reason}));
            }
        }
        let reason: Option<&str> = if sw.cancel { Some("cancelled") } else if !pass_done { Some("failed") } else if !chain { Some("") }
            else if live == 0 { Some("failed") } else if conv_all { Some("converged") } else if pass >= cc.max_passes { Some("max_passes") }
            else if used_now(&sw) + next_size(&sw, pass, cc.conv) > cc.max_total as usize { Some("request_cap") } else { None };
        if chain {
            sw.chain.push(json!({"pass": pass, "converged": reason == Some("converged"), "max_change_pct": maxch, "dials": rows, "finished": now()}));
            if let Some(r) = reason { sw.stop_reason = r.to_string(); }
        }
        let mut outputs = sweep_outputs(&h, &sid, snap.started, &sw, cc.dry, &ranges, &lg);
        for o in outputs.iter_mut() { if let Some(prev) = sw.outputs.iter().find(|p| p.model == o.model) { for r in &prev.ranges { if !o.ranges.contains(r) { o.ranges.push(r.clone()); } } } }
        if chain { lg(&format!("BENCH sweep pass done sweep_id={sid} pass={pass}/{} max_change_pct={maxch:.1} converge_pct={} stop={}", cc.max_passes, cc.conv, reason.map(|r| if r.is_empty() { "single" } else { r }).unwrap_or("next-pass"))); }
        let (bots_now, chain_now, stop_now) = (sw.bots.clone(), sw.chain.clone(), sw.stop_reason.clone());
        upd(&h, &sid, |r| { if let Some(s) = r.sweep.as_mut() { s.bots = bots_now; s.chain = chain_now; s.stop_reason = stop_now; s.outputs = outputs; s.current.clear(); } });
        if let Some(r) = reason { stop = r.to_string(); break; }
        if sweep_cancelled(&h, &sid) { stop = "cancelled".into(); break; }
        // next pass: tightened dials run 5 values inside the new band, the others repeat their grid; dials without data stop
        pass += 1;
        let (mut next, mut adds, mut perr) = (Vec::<Vec<Plan>>::new(), Vec::<(Vec<Pt>, Vec<DialRes>)>::new(), String::new());
        for b in sw.bots.iter() {
            let (mut bp, mut pts, mut dres) = (Vec::new(), Vec::new(), Vec::new());
            for d in b.dials.iter().filter(|d| d.pass == pass - 1 && d.change.map(|c| c >= cc.conv).unwrap_or(false)) {
                let Some(dl) = dial_by(&d.dial) else { continue };
                let grid = match d.proposed { Some((lo, hi)) if d.status == "tightened" && hi > lo => spread_n(lo, hi, dl.int, NEXT_GRID), _ => d.grid.clone() };
                for (j, v) in grid.iter().enumerate() {
                    let rid = pass_run_id(&sid, &b.slug, &d.dial, *v, pass);
                    match plan(&h, &c, &json!({"target": b.slug, "dry_run": cc.dry, "run_id": rid, "fake_decoy": cc.decoy})) {
                        Ok(mut p) => {
                            let mut om = serde_json::Map::new(); om.insert(d.dial.clone(), val_json(dl, *v)); p.extra = Value::Object(om);
                            p.fake_tps = if cc.dry { fake_point(&cc.curve, &d.dial, pass, j) } else { None };
                            bp.push(p);
                            pts.push(Pt { dial: d.dial.clone(), value: *v, run_id: rid, status: "pending".into(), pass, ..Default::default() });
                        }
                        Err(e) => { if perr.is_empty() { perr = e; } }
                    }
                }
                dres.push(DialRes { dial: d.dial.clone(), range_used: format!("pass {}", pass - 1), grid, wmin: d.wmin, wmax: d.wmax, status: "pending".into(), pass, ..Default::default() });
            }
            next.push(bp); adds.push((pts, dres));
        }
        if !perr.is_empty() {
            lg(&format!("BENCH sweep pass plan fail sweep_id={sid} pass={pass} {}", perr.replace('\n', " ")));
            upd(&h, &sid, |r| { r.error = format!("pass {pass} could not be planned: {perr}"); if let Some(s) = r.sweep.as_mut() { s.stop_reason = "failed".into(); } });
            stop = "failed".into(); break;
        }
        upd(&h, &sid, |r| { if let Some(s) = r.sweep.as_mut() { for (b, (pts, dres)) in s.bots.iter_mut().zip(adds.into_iter()) {
            if !dres.is_empty() {
                b.pts.extend(pts);
                // converged dials stay in the list (frozen at their last pass) so the report and recommendations keep them
                let keep: Vec<DialRes> = b.dials.iter().filter(|o| !dres.iter().any(|n| n.dial == o.dial)).cloned().collect();
                b.dials = dres; b.dials.extend(keep);
                let order = s.dials.clone();
                b.dials.sort_by_key(|d| order.iter().position(|x| *x == d.dial).unwrap_or(99));
                b.status = "pending".into();
            }
        } } });
        plans = next;
    }
    let Some(snap) = with_state(&h, |v| v.iter().find(|r| r.run_id == sid).cloned()) else { return };
    let sw = snap.sweep.clone().unwrap_or_default();
    let done_any = sw.bots.iter().any(|b| b.pts.iter().any(|p| p.status == "done"));
    let cnt = |s: &str| sw.bots.iter().filter(|b| b.status == s).count();
    let (done_n, failed_n) = (cnt("done"), cnt("failed"));
    let status = if stop == "cancelled" || sw.cancel { "cancelled" } else if done_any { "done" } else { "failed" };
    let (arch, rep) = sw.outputs.first().map(|o| (o.archive.clone(), o.report_path.clone())).unwrap_or_default();
    let stop_c = stop.clone();
    // HD-107: refresh the model keeper (history.json + recommendations.json) of every model this sweep saved profile data for.
    if !cc.dry || cc.pm.is_some() {
        for m in sweep_models(&sw) {
            let summary = json!({"sweep_id": sid, "finished_at": iso_now(), "status": status, "stop_reason": if chain { stop.as_str() } else { "" }, "passes": pass,
                "dry_run": cc.dry, "bots": sw.bots.iter().map(|b| b.slug.clone()).collect::<Vec<_>>(), "dials": sw.dials, "dial_source": sw.dial_source,
                "archive": sw.outputs.iter().find(|o| o.model == m).map(|o| o.archive.clone()).unwrap_or_default(),
                "report": sw.outputs.iter().find(|o| o.model == m).map(|o| o.report_path.clone()).unwrap_or_default()});
            match crate::keeper::refresh_after_sweep(&h, &m, summary) {
                Ok(()) => lg(&format!("KEEPER refreshed model={m} sweep_id={sid} files=history.json,recommendations.json")),
                Err(e) => lg(&format!("KEEPER refresh fail model={m} sweep_id={sid} {}", e.replace('\n', " "))),
            }
        }
    }
    upd(&h, &sid, |r| {
        r.status = status.into(); r.finished = now();
        if status == "failed" && r.error.is_empty() { r.error = "every bot in the sweep failed".into(); }
        if let Some(s) = r.sweep.as_mut() { s.current.clear(); if chain { s.stop_reason = stop_c; } }
    });
    lg(&format!("BENCH sweep done sweep_id={sid} status={status} done={done_n} failed={failed_n} bots={} passes={pass} stop_reason={} elapsed_s={} archive={arch} report={rep}",
        sw.bots.len(), if chain { stop.as_str() } else { "-" }, now().saturating_sub(snap.started)));
}

/// target=all | "benchmark all" | sweep=true | dials=[...]: one server-side sweep over the local roster (only/skip/dials/ranges optional).
fn start_sweep(home: &Path, cfg: &Value, port: u16, args: &Value, log: &dyn Fn(&str)) -> Value {
    let refuse = |e: String| { log(&format!("BENCH refused {}", e.replace('\n', " ").chars().take(200).collect::<String>())); res(e, true) };
    let dry = args.get("dry_run").and_then(|v| v.as_bool()).unwrap_or(false);
    let only = match str_list(args, "only") { Ok(x) => x, Err(e) => return refuse(e) };
    let skip = match str_list(args, "skip") { Ok(x) => x, Err(e) => return refuse(e) };
    let (ok, _bad) = crate::agents::load_all(home);
    let locals: Vec<String> = ok.iter().filter(|a| a.slug != "benchmark" && a.backend != "xai").map(|a| a.slug.clone()).collect();
    let groks: Vec<String> = ok.iter().filter(|a| a.slug != "benchmark" && a.backend == "xai").map(|a| a.slug.clone()).collect();
    for (k, l) in [("only", &only), ("skip", &skip)] {
        if let Some(l) = l { for s in l {
            if s == "benchmark" { return refuse(format!("REFUSED: {k}: Benchmark does not benchmark itself")); }
            if groks.contains(s) { return refuse(GROK_REFUSAL.to_string()); }
            if !locals.contains(s) { return refuse(format!("REFUSED: {k}: {s:?} is not a local bot; the roster is {locals:?}")); }
        } }
    }
    let base: Vec<String> = match &only { Some(o) => { let mut u: Vec<String> = Vec::new(); for s in o { if !u.contains(s) { u.push(s.clone()); } } u } None => locals.clone() };
    let bots: Vec<String> = base.into_iter().filter(|s| !skip.as_ref().map(|k| k.contains(s)).unwrap_or(false)).collect();
    if bots.is_empty() { return refuse("REFUSED: no local bots left to sweep (check only and skip)".into()); }
    let dials_given = match str_list(args, "dials") { Ok(x) => x, Err(e) => return refuse(e) };
    let flag = |k: &str| args.get(k).and_then(|v| v.as_bool()).unwrap_or(false);
    let baseline = flag("baseline") || flag("quick") || matches!(&dials_given, Some(v) if v.is_empty());
    if baseline && dials_given.as_ref().map(|v| !v.is_empty()).unwrap_or(false) { return refuse("REFUSED: baseline/quick and dials=[...] contradict each other; pick one".into()); }
    // HD-106: no dials named = the autonomous chain over DEFAULT_DIALS; baseline=true, quick=true or dials=[] = one baseline request per bot
    let default_dials = !baseline && dials_given.is_none();
    let mut dials_arg: Vec<String> = if baseline { vec![] } else { dials_given.unwrap_or_else(|| DEFAULT_DIALS.iter().map(|s| s.to_string()).collect()) };
    let mut seen: Vec<String> = Vec::new(); dials_arg.retain(|d| { if seen.contains(d) { false } else { seen.push(d.clone()); true } });
    for d in &dials_arg {
        if dial_by(d).is_none() { return refuse(format!("REFUSED: unknown dial {d:?}; the dials are {:?}", DIALS.iter().map(|x| x.name).collect::<Vec<_>>())); }
    }
    let force_wide = match args.get("ranges").and_then(|v| v.as_str()).map(|s| s.trim().to_ascii_lowercase()) {
        None => false,
        Some(s) if s == "wide" => true,
        Some(s) if s == "saved" || s == "auto" || s.is_empty() => false,
        Some(s) => return refuse(format!("REFUSED: ranges must be \"wide\" or \"saved\" (got {s:?})")),
    };
    // HD-106 chain parameters: dial sweeps only (option 1: no implicit default dials, so plain 'benchmark all' never turns into a chain)
    let given = |k: &str| args.get(k).map(|v| !v.is_null()).unwrap_or(false);
    if dials_arg.is_empty() && (given("max_passes") || given("converge_pct") || given("max_total_requests")) {
        return refuse("REFUSED: max_passes, converge_pct and max_total_requests belong to the dial chain; baseline=true (or quick=true, dials=[]) is one baseline request per bot with no ranges".into());
    }
    let max_passes: u32 = if dials_arg.is_empty() { 1 } else if !given("max_passes") { DEFAULT_PASSES } else {
        match args["max_passes"].as_u64() { Some(n) if n >= 1 && n <= MAX_PASSES_LIMIT as u64 => n as u32, _ => return refuse(format!("REFUSED: max_passes must be a whole number from 1 to {MAX_PASSES_LIMIT}")) }
    };
    let conv: f64 = if !given("converge_pct") { DEFAULT_CONVERGE_PCT } else {
        match args["converge_pct"].as_f64() { Some(x) if x > 0.0 && x <= 50.0 => x, _ => return refuse("REFUSED: converge_pct must be a number above 0 and at most 50 (percent of the range width)".into()) }
    };
    let max_total: u32 = if !given("max_total_requests") { DEFAULT_TOTAL } else {
        match args["max_total_requests"].as_u64() { Some(n) if n >= 1 && n <= MAX_TOTAL_LIMIT as u64 => n as u32, _ => return refuse(format!("REFUSED: max_total_requests must be a whole number from 1 to {MAX_TOTAL_LIMIT}")) }
    };
    let pm = args.get("profile_model").and_then(|v| v.as_str()).map(str::trim).filter(|s| !s.is_empty()).map(String::from);
    if let Some(m) = &pm {
        if !dry { return refuse("REFUSED: profile_model is only for dry runs; a real sweep saves to each bot's own model profile".into()); }
        if let Err(e) = profile_dir(home, m, "archive") { return refuse(e); }
    }
    let fake: u64 = if dry { args.get("fake_delay_s").and_then(|v| v.as_u64()).unwrap_or(0).min(30) } else { 0 };
    let fails: Vec<String> = if dry { str_list(args, "fake_fail").ok().flatten().unwrap_or_default() } else { vec![] };
    let curve = if dry { args.get("fake_curve").cloned() } else { None };
    let decoy = dry && args.get("fake_decoy").and_then(|v| v.as_bool()).unwrap_or(false);
    let sweep_id = match args.get("sweep_id").or_else(|| args.get("run_id")).and_then(|v| v.as_str()).map(str::trim).filter(|s| !s.is_empty()) {
        Some(s) => { if !ok_id(s) || s.len() > 40 { return refuse(format!("REFUSED: sweep_id {:?} must be [a-z0-9._-], 1-40 chars", s.chars().take(50).collect::<String>())); } s.to_string() }
        None => format!("sw-{}", date_fmt(now(), "%m%d-%H%M%S")),
    };
    if max_passes > 1 {
        for s in &bots { for d in &dials_arg {
            if sweep_id.len() + 5 + s.len() + 1 + d.len() + 1 + 7 > 64 { return refuse(format!("REFUSED: sweep_id {sweep_id:?} is too long for a multi-pass run id with bot {s} and dial {d}; use a shorter sweep_id")); }
        } }
    }
    let mut plans: Vec<Vec<Plan>> = Vec::new();
    let mut sbots: Vec<SweepBot> = Vec::new();
    let mut dial_plan_lines: Vec<String> = Vec::new();
    let mut plan_json: Vec<Value> = Vec::new();
    let mut notes: Vec<String> = Vec::new();
    let mut dial_info: Vec<Value> = Vec::new();
    for s in &bots {
        let mk = |rid: String| plan(home, cfg, &json!({"target": s, "dry_run": dry, "run_id": rid, "fake_decoy": decoy}));
        let basep = match mk(format!("{sweep_id}-{s}")) { Ok(p) => p, Err(e) => return refuse(e) };
        let gm = pm.clone().unwrap_or_else(|| basep.model.clone());
        let mut bp: Vec<Plan> = Vec::new();
        let mut pts: Vec<Pt> = Vec::new();
        let mut dres: Vec<DialRes> = Vec::new();
        let (bot_dials, dsrc) = if dials_arg.is_empty() { (vec![], "baseline".to_string()) } else if default_dials {
            let (l, s_, w) = model_dials(home, &gm);
            if let Some(w) = w { if !notes.contains(&w) { log(&format!("BENCH sweep dials warning {w}")); notes.push(w); } }
            (l, s_)
        } else { (dials_arg.clone(), "explicit".to_string()) };
        if !dials_arg.is_empty() { dial_info.push(json!({"bot": s, "model": gm, "dial_source": dsrc, "dials": bot_dials})); }
        if dials_arg.is_empty() {
            pts.push(Pt { run_id: basep.run_id.clone(), status: "pending".into(), pass: 1, ..Default::default() });
            bp.push(basep.clone());
        } else {
            for dn in &bot_dials {
                let d = dial_by(dn).unwrap();
                let (grid, src) = grid_for(home, &gm, s, d, force_wide);
                dial_plan_lines.push(format!("BENCH sweep dial plan sweep_id={sweep_id} bot={s} dial={dn} range_used={src} grid={}", grid.iter().map(|v| val_str(*v)).collect::<Vec<_>>().join(",")));
                plan_json.push(json!({"bot": s, "dial": dn, "range_used": src, "grid": grid}));
                for (j, v) in grid.iter().enumerate() {
                    let rid = pass_run_id(&sweep_id, s, dn, *v, 1);
                    let mut p = match mk(rid.clone()) { Ok(p) => p, Err(e) => return refuse(e) };
                    let mut om = serde_json::Map::new(); om.insert(dn.clone(), val_json(d, *v)); p.extra = Value::Object(om);
                    p.fake_tps = fake_point(&curve, dn, 1, j);
                    bp.push(p);
                    pts.push(Pt { dial: dn.clone(), value: *v, run_id: rid, status: "pending".into(), pass: 1, ..Default::default() });
                }
                dres.push(DialRes { dial: dn.clone(), range_used: src, grid, wmin: d.min, wmax: d.max, status: "pending".into(), pass: 1, ..Default::default() });
            }
        }
        sbots.push(SweepBot { slug: s.clone(), model: basep.model.clone(), run_id: basep.run_id.clone(), status: "pending".into(), pts, dials: dres, ..Default::default() });
        plans.push(bp);
    }
    let total: usize = plans.iter().map(|b| b.len()).sum();
    if total > MAX_REQUESTS { return refuse(format!("REFUSED: this sweep would send {total} requests per pass (cap {MAX_REQUESTS}); narrow only, skip or dials")); }
    let slots: usize = dial_info.iter().map(|d| d["dials"].as_array().map(|a| a.len()).unwrap_or(0)).sum();
    let worst_raw = total + (max_passes.saturating_sub(1) as usize) * slots * NEXT_GRID;
    let union: Vec<String> = if !default_dials { dials_arg.clone() } else { DIALS.iter().map(|d| d.name.to_string()).filter(|n| dial_info.iter().any(|i| i["dials"].as_array().map(|a| a.iter().any(|x| x.as_str() == Some(n.as_str()))).unwrap_or(false))).collect() };
    let srcs: Vec<String> = dial_info.iter().filter_map(|i| i["dial_source"].as_str().map(String::from)).collect();
    let dial_source = if srcs.is_empty() { String::new() } else if srcs.iter().all(|x| *x == srcs[0]) { srcs[0].clone() } else { "mixed".to_string() };
    let worst = if dials_arg.is_empty() { total } else { worst_raw.min(max_total as usize) };
    if !dials_arg.is_empty() && total > max_total as usize { return refuse(format!("REFUSED: pass 1 alone needs {total} requests, above max_total_requests {max_total}")); }
    let mut models: Vec<String> = Vec::new();
    for b in &sbots { if !models.contains(&b.model) { models.push(b.model.clone()); } }
    let model = if models.len() == 1 { models[0].clone() } else { "mixed".to_string() };
    let sw = SweepData { bots: sbots, profile_model: pm.clone().unwrap_or_default(), max_passes, conv_pct: conv, pass: 1, dials: union.clone(), max_total, dial_source: dial_source.clone(), dial_info: dial_info.clone(), notes: notes.clone(), ..Default::default() };
    let started = now();
    let mut busy: Option<Run> = None;
    let okk = with_state(home, |v| {
        if let Some(r) = v.iter().find(|r| r.status == "running") { busy = Some(r.clone()); return false; }
        v.retain(|r| r.run_id != sweep_id);
        v.push(Run { run_id: sweep_id.clone(), target: "all".into(), model: model.clone(), dry, status: "running".into(), started, finished: 0, rows: vec![], profile: String::new(), chat_s: 0.0, error: String::new(), sweep: Some(Box::new(sw.clone())) });
        if !dry { persist(home, v); }
        true
    });
    if !okk {
        let r = busy.unwrap();
        log(&format!("BENCH refused busy sweep running={}", r.run_id));
        return res(busy_text(&r), true);
    }
    log(&format!("BENCH sweep started sweep_id={sweep_id} bots={} model={model} dry_run={dry} fake_delay_s={fake} dials={} ranges={} requests={total} max_passes={max_passes} converge_pct={conv} max_total_requests={max_total} worst_case_requests={worst} default_dials={default_dials}",
        bots.join(","), union.join(","), if force_wide { "wide" } else { "saved-if-any" }));
    for l in &dial_plan_lines { log(l); }
    let cc = ChainCfg { max_total, max_passes, conv, curve, decoy, pm: pm.clone(), dry };
    let (h, c, sid, pl) = (home.to_path_buf(), cfg.clone(), sweep_id.clone(), plans);
    let spawned = std::thread::Builder::new().name("hz-sweep".into()).spawn(move || {
        let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| sweep_worker(h.clone(), c, port, pl, cc, fake, fails, sid.clone())));
        if r.is_err() { upd(&h, &sid, |r| { r.status = "failed".into(); r.finished = now(); r.error = "sweep worker crashed".into(); if let Some(s) = r.sweep.as_mut() { s.current.clear(); } }); }
    });
    if let Err(e) = spawned {
        upd(home, &sweep_id, |r| { r.status = "failed".into(); r.finished = now(); r.error = format!("could not start the sweep thread: {e}"); });
        return res(format!("sweep worker could not start: {e}"), true);
    }
    let mut v = json!({"started": true, "sweep": true, "sweep_id": sweep_id, "bots": bots, "model": model, "dry_run": dry, "requests": total,
        "dials": dials_arg, "ranges": if force_wide { "wide" } else { "saved-if-any" }, "dial_plan": plan_json,
        "status_hint": format!("call horizon__benchmark {{\"action\":\"status\",\"sweep_id\":\"{sweep_id}\"}}")});
    if !dials_arg.is_empty() {
        v["requests_per_pass"] = json!(total); v["max_passes"] = json!(max_passes); v["converge_pct"] = json!(conv); v["worst_case_requests"] = json!(worst);
        v["max_total_requests"] = json!(max_total); v["worst_case_hours_at_3min"] = json!((worst as f64 * 3.0 / 60.0 * 10.0).round() / 10.0); v["default_dials"] = json!(default_dials);
        v["later_pass_grid"] = json!(NEXT_GRID); v["dials"] = json!(union); v["dial_source"] = json!(dial_source); v["dial_sources"] = json!(dial_info);
        if !notes.is_empty() { v["notes"] = json!(notes); }
    }
    res(v.to_string(), false)
}

pub fn wants_cancel(args: &Value) -> bool {
    args.get("action").and_then(|v| v.as_str()).map(|s| s.trim().eq_ignore_ascii_case("cancel")).unwrap_or(false)
}

/// action=cancel [sweep_id]: stop the current sweep after its current point (HD-105: points, not whole bots).
pub fn cancel(home: &Path, args: &Value, log: &dyn Fn(&str)) -> Value {
    let id = args.get("sweep_id").or_else(|| args.get("run_id")).and_then(|v| v.as_str()).map(str::trim).filter(|s| !s.is_empty()).map(String::from);
    let out = with_state(home, |v| {
        let r = match &id { Some(i) => v.iter_mut().find(|r| &r.run_id == i), None => v.iter_mut().find(|r| r.status == "running" && r.sweep.is_some()) };
        match r {
            None => Err("REFUSED: no such sweep".to_string()),
            Some(r) if r.sweep.is_none() => Err("REFUSED: only a sweep can be cancelled (single runs finish on their own)".to_string()),
            Some(r) if r.status != "running" => Ok((r.run_id.clone(), String::new(), false, r.dry)),
            Some(r) => { let s = r.sweep.as_mut().unwrap(); s.cancel = true; Ok((r.run_id.clone(), s.current.clone(), true, r.dry)) }
        }
    });
    match out {
        Err(e) => res(e, true),
        Ok((sid, cur, true, dry)) => {
            if !dry { with_state(home, |v| persist(home, v)); }
            log(&format!("BENCH sweep cancel requested sweep_id={sid} current={cur}"));
            res(json!({"cancel_requested": true, "sweep_id": sid, "current_bot": cur, "note": "the sweep stops after the current point finishes and no further pass starts; the remaining points and bots are marked cancelled and the archive, ranges and report are still written for what was measured"}).to_string(), false)
        }
        Ok((sid, _, false, _)) => res(json!({"cancel_requested": false, "sweep_id": sid, "note": "that sweep is not running"}).to_string(), false),
    }
}

/// HD-107: action=keepers: list the model keepers (read-only). With detect=[ids] and/or models_json={"data":[{"id":..}]} it runs the same
/// detection the server runs at startup and on GET /v1/models for just those ids (creates missing starter files only; xai skipped, invalid refused).
pub fn wants_keepers(args: &Value) -> bool {
    args.get("action").and_then(|v| v.as_str()).map(|s| s.trim().eq_ignore_ascii_case("keepers")).unwrap_or(false)
}
fn keepers_action(home: &Path, cfg: &Value, args: &Value, log: &dyn Fn(&str)) -> Value {
    let mut extra: Vec<String> = args.get("detect").and_then(|v| v.as_array()).map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default();
    if let Some(mj) = args.get("models_json") { extra.extend(crate::keeper::list_ids(mj)); }
    if extra.is_empty() && args.get("detect").is_none() && args.get("models_json").is_none() {
        log("BENCH keepers list (read only)");
        return res(crate::keeper::list(home).to_string(), false);
    }
    if extra.len() > 50 { return res("REFUSED: at most 50 model ids per detect call".into(), true); }
    let out = crate::keeper::detect(home, cfg, &[], &extra, false, "action=keepers detect", log);
    log(&format!("BENCH keepers detect ids={}", out.len()));
    res(json!({"detect": out, "note": "creates missing keeper files only; existing files are never overwritten; recommendations stay proposed, not applied"}).to_string(), false)
}

pub fn wants_status(args: &Value) -> bool {
    args.get("action").and_then(|v| v.as_str()).map(|s| s.trim().eq_ignore_ascii_case("status")).unwrap_or(false)
}

/// action=status [sweep_id|run_id]: no id = the running run or sweep, else the latest real one, else the latest dry one.
pub fn status(home: &Path, args: &Value, log: &dyn Fn(&str)) -> Value {
    let id = args.get("sweep_id").or_else(|| args.get("run_id")).and_then(|v| v.as_str()).map(str::trim).filter(|s| !s.is_empty()).map(String::from);
    if let Some(i) = &id { if !ok_id(i) { return res(format!("REFUSED: run_id {:?} must be [a-z0-9._-], 1-64 chars", i.chars().take(70).collect::<String>()), true); } }
    let found = with_state(home, |v| match &id {
        Some(i) => v.iter().find(|r| &r.run_id == i).cloned(),
        None => v.iter().find(|r| r.status == "running").cloned()
            .or_else(|| v.iter().rev().find(|r| !r.dry).cloned()).or_else(|| v.last().cloned()),
    });
    match found {
        Some(r) => { log(&format!("BENCH status read run_id={} status={}", r.run_id, r.status)); res(run_json(&r).to_string(), false) }
        None => {
            log(&format!("BENCH status read run_id={} status=none", id.clone().unwrap_or_default()));
            res(json!({"status": if id.is_some() { "unknown" } else { "none" }, "run_id": id, "note": "no such run (only the last 20 real runs are kept)"}).to_string(), false)
        }
    }
}

/// horizon__benchmark entry point. log = main's log().
pub fn run_tool(home: &Path, cfg: &Value, port: u16, args: &Value, log: &dyn Fn(&str)) -> Value {
    if wants_list(args) { return roster(home, log); }
    if wants_status(args) { return status(home, args, log); }
    if wants_cancel(args) { return cancel(home, args, log); }
    if wants_ranges(args) { return ranges_read(home, cfg, args, log); }
    if wants_keepers(args) { return keepers_action(home, cfg, args, log); }
    if wants_profile_read(args) {
        let r = read_profile(home, cfg, args, log);
        if r["isError"] == json!(true) { log("BENCH profile refused"); }
        return r;
    }
    if wants_sweep(args) { return start_sweep(home, cfg, port, args, log); }
    if wants_dials(args) {
        // a single bot with dials = a one-bot dial sweep
        let t = args.get("target").and_then(|v| v.as_str()).unwrap_or("").trim().to_ascii_lowercase();
        if t.is_empty() { return res("REFUSED: dials needs target=<bot slug> or target=all".into(), true); }
        let mut a = args.clone();
        a["only"] = json!([t]);
        return start_sweep(home, cfg, port, &a, log);
    }
    let p = match plan(home, cfg, args) {
        Ok(p) => p,
        Err(e) => { log(&format!("BENCH refused {}", e.replace('\n', " ").chars().take(200).collect::<String>())); return res(e, true); }
    };
    let pm = args.get("profile_model").and_then(|v| v.as_str()).map(str::trim).filter(|s| !s.is_empty()).map(String::from);
    if let Some(m) = &pm {
        if !p.dry_run { let e = "REFUSED: profile_model is only for dry runs; a real run saves to its effective model's profile".to_string(); log(&format!("BENCH refused {e}")); return res(e, true); }
        if let Err(e) = profile_dir(home, m, &p.target) { log(&format!("BENCH refused {e}")); return res(e, true); }
    }
    // Test-only hook: a dry run with fake_delay_s runs in the background worker after that many seconds (1..=30).
    let fake = if p.dry_run { args.get("fake_delay_s").and_then(|v| v.as_u64()).map(|d| d.clamp(1, 30)) } else { None };
    if !p.dry_run || fake.is_some() { return start_background(home, cfg, port, &p, pm, fake, log); }
    log(&format!("BENCH start target={} backend={} model={} run_id={} dry_run=true", p.target, p.backend, p.model, p.run_id));
    dry(home, cfg, &p, pm.as_deref(), log)
}

#[cfg(test)]
mod tests {
    use super::*;
    static HSEQ: AtomicU64 = AtomicU64::new(0);
    fn home() -> PathBuf {
        let d = std::env::temp_dir().join(format!("hz-bench-test-{}-{}", std::process::id(), HSEQ.fetch_add(1, Ordering::SeqCst)));
        for (s, b, m) in [("zenith", "xai", "grok-4.3"), ("studio", "xai", "grok-4.3"), ("scout", "local", "Qwen-x"), ("benchmark", "xai", "grok-4.3")] {
            fs::create_dir_all(d.join("agents").join(s)).unwrap();
            fs::write(d.join("agents").join(s).join("agent.md"), format!("---\nname: {s}\nslug: {s}\nbackend: {b}\nmodel: {m}\ndescription: t\n---\nbody\n")).unwrap();
        }
        d
    }
    fn cfg() -> Value { json!({"default_model": "Qwen-x", "backends": {"xai": {"models": ["grok-4.3", "grok-4.7"]}}}) }
    fn txt(v: &Value) -> String { v["content"][0]["text"].as_str().unwrap_or("").to_string() }
    #[test]
    fn refusals() {
        let h = home();
        assert!(plan(&h, &cfg(), &json!({"target": "nobody"})).unwrap_err().contains("unknown target"));
        assert!(plan(&h, &cfg(), &json!({"target": "benchmark", "dry_run": true})).unwrap_err().contains("itself"));
        assert!(plan(&h, &cfg(), &json!({"target": "scout", "dry_run": true, "run_id": "Bad id;rm"})).unwrap_err().contains("run_id"));
        assert!(plan(&h, &cfg(), &json!({"target": "scout", "model": "other"})).unwrap_err().contains("own model"));
        assert!(plan(&h, &cfg(), &json!({"target": "../etc"})).unwrap_err().contains("valid"));
        let p = plan(&h, &cfg(), &json!({"target": "scout", "run_id": "s-1"})).unwrap();
        assert_eq!((p.run_id.as_str(), p.dry_run, p.backend.as_str()), ("s-1", false, "local"));
        let _ = fs::remove_dir_all(h);
    }
    #[test]
    fn grok_is_locked_in_every_mode() {
        let h = home();
        for args in [json!({"target": "zenith"}), json!({"target": "zenith", "dry_run": true}), json!({"target": "Zenith", "confirm_spend": true}),
                     json!({"target": "studio", "dry_run": true, "profile_model": "hd103-x"})] {
            assert_eq!(plan(&h, &cfg(), &args).unwrap_err(), GROK_REFUSAL);
            assert_eq!(txt(&run_tool(&h, &cfg(), 1, &args, &|_| {})), GROK_REFUSAL);
        }
        let r = run_tool(&h, &cfg(), 1, &json!({"target": "zenith", "action": "profile"}), &|_| {});
        assert_eq!(txt(&r), GROK_REFUSAL);
        assert!(GROK_REFUSAL.contains("locals only") && GROK_REFUSAL.starts_with("REFUSED"));
        let _ = fs::remove_dir_all(h);
    }
    #[test]
    fn target_case_insensitive() {
        let h = home();
        let p = plan(&h, &cfg(), &json!({"target": "  Scout ", "dry_run": true})).unwrap();
        assert_eq!(p.target, "scout");
        assert!(wants_list(&json!({"target": "LIST"})));
        let _ = fs::remove_dir_all(h);
    }
    #[test]
    fn roster_locals_only_with_grok_excluded() {
        let h = home();
        assert!(wants_list(&json!({"target": "list"})) && wants_list(&json!({"list": true})) && !wants_list(&json!({"target": "scout"})));
        let v: Value = serde_json::from_str(&txt(&roster(&h, &|_| {}))).unwrap();
        let slugs: Vec<&str> = v["bots"].as_array().unwrap().iter().map(|b| b["slug"].as_str().unwrap()).collect();
        assert_eq!(slugs, vec!["scout"]);
        let g: Vec<&str> = v["excluded_grok"].as_array().unwrap().iter().map(|b| b["slug"].as_str().unwrap()).collect();
        assert!(g.contains(&"zenith") && g.contains(&"studio") && !g.contains(&"benchmark"));
        assert_eq!(v["count"], json!(1));
        let _ = fs::remove_dir_all(h);
    }
    #[test]
    fn run_json_shapes() {
        let mut r = Run { run_id: "r1".into(), target: "scout".into(), model: "m".into(), dry: false, status: "running".into(), started: now(), finished: 0, rows: vec![], profile: String::new(), chat_s: 0.0, error: String::new(), sweep: None };
        assert_eq!(run_json(&r)["status"], json!("running"));
        r.status = "done".into(); r.finished = r.started + 3; r.rows = vec!["a,b".into()]; r.profile = "p/".into(); r.chat_s = 2.5;
        let d = run_json(&r);
        assert_eq!((d["status"].as_str(), d["rows_count"].as_u64(), d["profile"].as_str(), d["elapsed_s"].as_u64()), (Some("done"), Some(1), Some("p/"), Some(3)));
        r.status = "failed".into(); r.error = "boom".into();
        assert_eq!(run_json(&r)["error"], json!("boom"));
        let back = run_load(&run_store(&r)).unwrap();
        assert_eq!((back.run_id.as_str(), back.status.as_str(), back.rows.len()), ("r1", "failed", 1));
        assert_eq!(wants_status(&json!({"action": "Status"})), true);
    }
    #[test]
    fn sweep_args_and_grok_lock() {
        let h = home();
        assert!(wants_sweep(&json!({"target": "all"})) && wants_sweep(&json!({"target": " Benchmark ALL "})) && wants_sweep(&json!({"sweep": true})) && !wants_sweep(&json!({"target": "scout"})));
        for args in [json!({"target": "all", "only": ["zenith"]}), json!({"target": "all", "skip": ["studio"]}), json!({"target": "all", "dry_run": true, "only": ["scout", "zenith"]})] {
            assert_eq!(txt(&run_tool(&h, &cfg(), 1, &args, &|_| {})), GROK_REFUSAL);
        }
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "all", "only": ["nobody"]}), &|_| {})).contains("not a local bot"));
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "all", "only": ["benchmark"]}), &|_| {})).contains("itself"));
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "all", "only": "scout"}), &|_| {})).contains("array"));
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "all", "skip": ["scout"]}), &|_| {})).contains("no local bots left"));
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "all", "profile_model": "x"}), &|_| {})).contains("only for dry runs"));
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "all", "dry_run": true, "sweep_id": "Bad id"}), &|_| {})).contains("sweep_id"));
        let _ = fs::remove_dir_all(h);
    }
    #[test]
    fn sweep_json_and_store_roundtrip() {
        let mk = |slug: &str, st: &str| SweepBot { slug: slug.into(), model: "m".into(), run_id: format!("s1-{slug}"), status: st.into(), started: 10, finished: 13, rows: vec!["2026-12-10T00:00:00-08:00,s1-a,a,m".into()], profile: "p/".into(), chat_s: 1.5, error: if st == "failed" { "boom".into() } else { String::new() }, ..Default::default() };
        let sw = SweepData { bots: vec![mk("a", "done"), mk("b", "failed"), mk("c", "pending")], outputs: vec![Output { model: "m".into(), archive: "arc.csv".into(), report_path: "media/r.html".into(), report_url: "[r](/horizon/media/r.html)".into(), ..Default::default() }], ..Default::default() };
        let r = Run { run_id: "s1".into(), target: "all".into(), model: "m".into(), dry: false, status: "done".into(), started: 10, finished: 20, rows: vec![], profile: String::new(), chat_s: 0.0, error: String::new(), sweep: Some(Box::new(sw)) };
        let j = run_json(&r);
        assert_eq!((j["sweep"].as_bool(), j["status"].as_str(), j["counts"]["done"].as_u64(), j["counts"]["failed"].as_u64(), j["counts"]["pending"].as_u64()), (Some(true), Some("done"), Some(1), Some(1), Some(1)));
        assert_eq!((j["bots"][0]["rows_count"].as_u64(), j["bots"][1]["error"].as_str(), j["archive_csv"].as_str(), j["report_url"].as_str()), (Some(1), Some("boom"), Some("arc.csv"), Some("[r](/horizon/media/r.html)")));
        let back = run_load(&run_store(&r)).unwrap();
        let bs = back.sweep.unwrap();
        assert_eq!((bs.bots.len(), bs.bots[1].status.as_str(), bs.outputs[0].report_path.as_str()), (3, "failed", "media/r.html"));
        assert!(busy_text(&Run { status: "running".into(), ..r.clone() }).contains("sweep s1"));
    }
    #[test]
    fn report_has_one_svg_section_per_bot() {
        let hdr = CSV_HEADER.to_string();
        let row = |id: &str, tps: &str| format!("2026-12-10T00:00:00-08:00,{id},a,m,,1.0,1.0,ttfb,2.0,{tps},1,1,,,,,1,");
        let bots = vec![
            RepBot { slug: "scout".into(), status: "done".into(), error: String::new(), run_id: "s-scout".into(), sweep_rows: 1, hist_hdr: hdr.clone(), hist: vec![row("a", "10.0"), row("b", "30.5"), row("c", "20.0")], dials: vec![], recs: vec![] },
            RepBot { slug: "librarian".into(), status: "failed".into(), error: "boom <b>".into(), run_id: "s-lib".into(), sweep_rows: 0, hist_hdr: hdr, hist: vec![], dials: vec![], recs: vec![] },
        ];
        let h = report_html("my-model.1", "sw-1", "2026-12-10T00:00:00-08:00", true, &bots, "");
        assert_eq!(h.matches("<section class=\"bot\"").count(), 2);
        assert!(h.contains("my-model.1") && h.contains("<svg") && h.contains("peak 30.50") && h.contains("#222222") && h.contains("#78824b") && h.contains("boom &lt;b&gt;"));
        assert!(!h.contains("http://") || h.matches("http://").count() == h.matches("xmlns=\"http://www.w3.org/2000/svg\"").count());
        let c = chart("t", "x", &[(1.0, 2.0)], None, None);
        assert!(c.contains("<circle") && !c.contains("<polyline"));
    }
    #[test]
    fn synthetic_has_collector_lines() {
        let p = Plan { target: "zenith".into(), backend: "xai".into(), model: "grok-4.3".into(), run_id: "r".into(), dry_run: true, extra: Value::Null, fake_tps: None, decoy: false };
        let s = synthetic_lines(&p, 100);
        assert!(s.contains("[100] CHAT remote=grok-responses model=grok-4.3") && s.contains("CHAT first-bytes ttfb=") && s.contains("GROK usage input=") && s.contains("CHAT done total="));
    }

    #[test]
    fn detect_rule_knee_flat_and_short() {
        let d = dial_by("temperature").unwrap();
        let knee = [(0.0, 10.0), (0.3, 10.2), (0.6, 20.0), (0.9, 30.0), (1.2, 30.3)];
        let r = detect(d, &knee);
        assert_eq!(r.status, "tightened");
        let (lo, hi) = r.proposed.unwrap();
        assert!(lo > d.min && hi <= d.max && hi - lo < d.max - d.min, "{lo} {hi}");
        assert!(lo <= 0.3 && hi >= 0.9);
        let flat = [(0.0, 10.0), (0.3, 10.1), (0.6, 10.2), (0.9, 10.1), (1.2, 10.0)];
        let f = detect(d, &flat);
        assert!(f.status == "wide" && f.proposed.is_none() && f.reason.contains("flat"));
        let s = detect(d, &[(0.0, 1.0), (1.2, 5.0)]);
        assert!(s.status == "wide" && s.reason.contains("at least 3"));
        let ramp = [(0.0, 10.0), (0.3, 20.0), (0.6, 30.0), (0.9, 40.0), (1.2, 50.0)];
        assert_eq!(detect(d, &ramp).status, "wide");
        assert!(detect(d, &[(0.0, 0.0), (0.6, 5.0), (1.2, 9.0)]).reason.contains("0"));
    }
    #[test]
    fn spread_valstr_and_integer_dials() {
        assert_eq!(spread(0.3, 0.9, false), vec![0.3, 0.45, 0.6, 0.75, 0.9]);
        assert_eq!(spread(1.0, 3.0, true), vec![1.0, 2.0, 3.0]);
        assert_eq!((val_str(0.3), val_str(1.0), val_str(0.0), val_str(4096.0), val_str(0.45)), ("0.3".to_string(), "1".to_string(), "0".to_string(), "4096".to_string(), "0.45".to_string()));
        let tk = dial_by("top_k").unwrap();
        let r = detect(tk, &[(1.0, 10.0), (10.0, 10.1), (25.0, 20.0), (50.0, 30.0), (100.0, 30.2)]);
        let (lo, hi) = r.proposed.unwrap();
        assert!(lo.fract() == 0.0 && hi.fract() == 0.0 && lo >= 1.0 && hi <= 100.0);
    }
    #[test]
    fn ranges_json_roundtrip_and_grid_for() {
        let h = home();
        let d = dial_by("temperature").unwrap();
        let (g0, s0) = grid_for(&h, "gate-model", "scout", d, false);
        assert_eq!((g0, s0.as_str()), (d.grid.to_vec(), "wide"));
        let r = DialRes { dial: "temperature".into(), range_used: "wide".into(), grid: d.grid.to_vec(), wmin: 0.0, wmax: 1.2, status: "tightened".into(), reason: "x".into(), proposed: Some((0.2, 0.8)), points: vec![(0.0, 1.0)], metric: "tokens_per_second".into(), pass: 1, change: None };
        let rel = save_ranges(&h, "gate-model", "scout", "sw-t", &[r]).unwrap();
        assert!(rel.ends_with("gate-model/scout/ranges.json"));
        let v = load_ranges(&h, "gate-model", "scout");
        assert_eq!((v["dials"]["temperature"]["source_sweep_id"].as_str(), v["dials"]["temperature"]["proposed"][0].as_f64(), v["dials"]["temperature"]["wide"][1].as_f64()), (Some("sw-t"), Some(0.2), Some(1.2)));
        let (g1, s1) = grid_for(&h, "gate-model", "scout", d, false);
        assert_eq!((g1, s1.as_str()), (vec![0.2, 0.35, 0.5, 0.65, 0.8], "saved:sw-t"));
        let (g2, s2) = grid_for(&h, "gate-model", "scout", d, true);
        assert_eq!((g2, s2.as_str()), (d.grid.to_vec(), "wide (forced)"));
        let r2 = DialRes { dial: "top_p".into(), status: "wide".into(), wmin: 0.5, wmax: 1.0, ..Default::default() };
        save_ranges(&h, "gate-model", "scout", "sw-u", &[r2]).unwrap();
        let v = load_ranges(&h, "gate-model", "scout");
        assert!(v["dials"]["temperature"].is_object() && v["dials"]["top_p"]["source_sweep_id"] == "sw-u");
        let _ = fs::remove_dir_all(h);
    }
    #[test]
    fn dial_args_refusals_and_ranges_read() {
        let h = home();
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "all", "dry_run": true, "dials": ["nope"]}), &|_| {})).contains("unknown dial"));
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "all", "dry_run": true, "dials": ["temperature"], "ranges": "narrow"}), &|_| {})).contains("ranges must be"));
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"dials": ["temperature"]}), &|_| {})).contains("target"));
        let v: Value = serde_json::from_str(&txt(&run_tool(&h, &cfg(), 1, &json!({"action": "ranges"}), &|_| {}))).unwrap();
        assert_eq!(v["wide_defaults"].as_array().map(|a| a.len()), Some(7));
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"action": "ranges", "target": "zenith"}), &|_| {})).contains("REFUSED"));
        let _ = fs::remove_dir_all(h);
    }
    #[test]
    fn chart_band_and_decoy_lines() {
        let c = chart("t", "x", &[(0.0, 1.0), (0.6, 5.0), (1.2, 5.1)], Some((0.0, 1.2)), Some((0.3, 0.9)));
        assert!(c.contains("class=\"band\"") && c.contains("proposed 0.30 to 0.90") && c.contains("<polyline"));
        let p = Plan { target: "scout".into(), backend: "local".into(), model: "Qwen-x".into(), run_id: "r1".into(), dry_run: true, extra: Value::Null, fake_tps: Some(40.0), decoy: true };
        let s = synthetic_lines_for(&p, 100, 7113);
        assert!(s.contains("user:7113") && s.contains("model=grok-4.3") && s.contains("conv=hz-decoy-r1") && s.contains("output=200 "));
        let a = collector_argv(Path::new("/h"), &p, 5, Path::new("/l"), Path::new("/c"), false, 7113);
        assert!(a.windows(2).any(|w| w[0] == "--expect-model" && w[1] == "Qwen-x") && a.windows(2).any(|w| w[0] == "--expect-user-bytes" && w[1] == "7113"));
    }

    #[test]
    fn min_width_never_collapses() {
        let d = dial_by("temperature").unwrap();
        let r = detect(d, &[(0.0, 10.0), (0.01, 10.0), (0.02, 30.0), (0.03, 30.0), (1.2, 30.0)]);
        let (lo, hi) = r.proposed.unwrap();
        assert!(hi - lo >= 0.12 - 1e-9 && lo >= 0.0 && hi <= 1.2 && r.reason.contains("minimum width"), "{lo} {hi} {}", r.reason);
        let (a, b) = min_width(d, 1.19, 1.2);
        assert!(b <= 1.2 && b - a >= 0.12 - 1e-9);
        let tk = dial_by("top_k").unwrap();
        let (a, b) = min_width(tk, 50.0, 50.0);
        assert!(b - a >= 9.9 && a.fract() == 0.0);
    }
    #[test]
    fn chain_args_and_caps() {
        let h = home();
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "all", "dry_run": true, "baseline": true, "max_passes": 3}), &|_| {})).contains("baseline"));
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "all", "dry_run": true, "dials": [], "converge_pct": 5}), &|_| {})).contains("baseline"));
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "all", "dry_run": true, "quick": true, "dials": ["top_p"]}), &|_| {})).contains("contradict"));
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "scout", "dry_run": true, "dials": ["temperature"], "max_total_requests": 0}), &|_| {})).contains("max_total_requests must be"));
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "scout", "dry_run": true, "dials": ["temperature", "top_p"], "max_total_requests": 9}), &|_| {})).contains("pass 1 alone"));
        assert_eq!(DEFAULT_DIALS, ["temperature", "top_p", "top_k", "thinking_budget"]);
        assert_eq!(spread_n(0.3, 0.9, false, 3), vec![0.3, 0.6, 0.9]);
        for bad in [json!(0), json!(11), json!("x")] {
            assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "scout", "dry_run": true, "dials": ["temperature"], "max_passes": bad}), &|_| {})).contains("max_passes must be"));
        }
        assert!(txt(&run_tool(&h, &cfg(), 1, &json!({"target": "scout", "dry_run": true, "dials": ["temperature"], "converge_pct": 0}), &|_| {})).contains("converge_pct must be"));
        assert_eq!(fake_point(&Some(json!({"t": [[1.0, 2.0], [3.0, 4.0]]})), "t", 2, 1), Some(4.0));
        assert_eq!(fake_point(&Some(json!({"t": [[1.0, 2.0]]})), "t", 3, 0), Some(1.0));
        assert_eq!(fake_point(&Some(json!({"t": [5.0, 6.0]})), "t", 4, 1), Some(6.0));
        assert_eq!(pass_run_id("s", "b", "top_p", 0.5, 1), "s-b-top_p-0.5");
        assert_eq!(pass_run_id("s", "b", "top_p", 0.5, 3), "s-p3-b-top_p-0.5");
        let _ = fs::remove_dir_all(h);
    }

    #[test]
    fn every_request_is_a_fresh_chat() {
        let mut p = Plan { target: "scout".into(), backend: "local".into(), model: "Qwen-x".into(), run_id: "r1".into(), dry_run: false, extra: json!({"temperature": 0.3}), fake_tps: None, decoy: false };
        let b = chat_body(&p, "PROMPT");
        assert_eq!(b["messages"].as_array().map(|a| a.len()), Some(1));
        assert_eq!((b["messages"][0]["role"].as_str(), b["messages"][0]["content"].as_str(), b["temperature"].as_f64()), (Some("user"), Some("PROMPT"), Some(0.3)));
        assert_eq!(chat_shape(&b), "fresh_chat=true messages=1 roles=user conv=none");
        p.extra = json!({"thinking_budget": 1024});
        let b2 = chat_body(&p, "PROMPT");
        assert!(b2.get("conversation_id").is_none() && b2.get("previous_response_id").is_none() && b2["chat_template_kwargs"]["thinking_budget"] == 1024);
        let mut bad = b.clone(); bad["messages"] = json!([{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}, {"role": "user", "content": "c"}]);
        assert!(chat_shape(&bad).starts_with("fresh_chat=false messages=3"));
    }

    #[test]
    fn recommendations_are_proposed_and_honest() {
        let mk = |dial: &str, vals: &[(f64, f64)]| vals.iter().map(|(v, m)| Pt { dial: dial.into(), value: *v, status: "done".into(), tps: Some(*m), pass: 1, ..Default::default() }).collect::<Vec<_>>();
        let mut pts = mk("temperature", &[(0.0, 10.0), (0.3, 10.2), (0.6, 20.0), (0.9, 30.0), (1.2, 30.3)]);
        pts.extend(mk("top_p", &[(0.5, 10.0), (0.65, 10.1), (0.8, 10.0), (0.9, 10.1), (1.0, 10.0)]));
        pts.extend(mk("top_k", &[(1.0, 10.0), (100.0, 30.0)]));
        let d = |n: &str, p: Option<(f64, f64)>| DialRes { dial: n.into(), proposed: p, grid: dial_by(n).unwrap().grid.to_vec(), pass: 1, ..Default::default() };
        let b = SweepBot { slug: "scout".into(), pts, dials: vec![d("temperature", Some((0.24, 0.961))), d("top_p", None), d("top_k", None)], ..Default::default() };
        let r = recs_for(&b);
        assert_eq!(r.len(), 3);
        assert!(r.iter().all(|x| x["status"] == "proposed" && !x["reason"].as_str().unwrap_or("").is_empty()));
        assert_eq!(r[0]["value"].as_f64(), Some(0.9));
        assert!(r[0]["reason"].as_str().unwrap().contains("quality not measured"));
        assert_eq!((r[1]["recommendation"].as_str(), r[2]["recommendation"].as_str()), (Some("keep current"), Some("keep current")));
        assert!(r[1]["reason"].as_str().unwrap().contains("flat") && r[2]["reason"].as_str().unwrap().contains("need 3"));
        let h = recs_html(&r);
        assert!(h.contains("Recommended settings (proposed, not applied)") && h.contains("NOT measured") && h.matches("class=\"rec-row\"").count() == 3 && !h.contains("presence_penalty"));
    }

    #[test]
    fn model_dials_keeper_starter_object() {
        let h = home();
        let d = h.join(PROFILES_REL).join("m-keep"); fs::create_dir_all(&d).unwrap();
        fs::write(d.join("dials.json"), "{\"dials\": [\"temperature\", \"top_p\", \"top_k\", \"thinking_budget\"], \"starter\": true}").unwrap();
        let (l, s, w) = model_dials(&h, "m-keep");
        assert_eq!((l.len(), s.as_str(), w.is_some()), (4, "keeper-starter", true));
        fs::write(d.join("dials.json"), "{\"dials\": [\"top_k\"]}").unwrap();
        assert_eq!(model_dials(&h, "m-keep").1, "model-file");
        fs::write(d.join("dials.json"), "{\"x\": 1}").unwrap();
        assert_eq!(model_dials(&h, "m-keep").1, "default");
    }
    #[test]
    fn model_dials_file_default_and_invalid() {
        let h = home();
        let (l, s, w) = model_dials(&h, "m-none");
        assert_eq!((l, s.as_str(), w.is_some()), (vec!["temperature".to_string(), "top_p".into(), "top_k".into(), "thinking_budget".into()], "default", true));
        let d = h.join(PROFILES_REL).join("m-file"); fs::create_dir_all(&d).unwrap();
        fs::write(d.join("dials.json"), "[\"top_p\", \"Temperature\"]").unwrap();
        let (l, s, w) = model_dials(&h, "m-file");
        assert_eq!((l, s.as_str(), w), (vec!["top_p".to_string(), "temperature".into()], "model-file", None));
        fs::write(d.join("dials.json"), "[\"bogus\"]").unwrap();
        let (_, s, w) = model_dials(&h, "m-file");
        assert!(s == "default" && w.unwrap().contains("invalid"));
        let _ = fs::remove_dir_all(h);
    }
}
