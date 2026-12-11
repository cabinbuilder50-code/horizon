#!/usr/bin/env python3
# INTENT: /help card reads its buttons from ~/horizon/media/help-links.json (wiki, architecture diagram, code repo) instead of hard-coded links.
# VALIDATE anchors in main.rs, BACKUP, PATCH, cargo test gate, release build, atomic install, restart, DOUBLE-VERIFY /help card + targets; auto-rollback on any mismatch.
import os, re, json, shutil, subprocess, time, hashlib, urllib.request, urllib.error, sys
os.chdir(os.path.expanduser("~/horizon"))
TS = time.strftime("%Y%m%d-%H%M%S"); SUF = TS + "-helplinks"; URL = "http://127.0.0.1:8091"
MAIN, MCTX, HELPRS, BIN, LINKS = "server/src/main.rs", "server/src/mediactx.rs", "server/src/help.rs", "bin/horizon-server", "media/help-links.json"
BACKUPS, CREATED, ST = [], [], {"step": "0", "restart": False, "done": False}
def say(*a): print(*a, flush=True)
def step(n): ST["step"] = n; say("\n==== STEP", n, time.strftime("%I:%M:%S %p"))
class Stop(Exception): pass
class Mismatch(Exception): pass
def hz_postcheck(gate):
    # Horizon post-check hook (commit + push to Forgejo, Archify, gated wiki draft); gate fail = unstage, push nothing
    return subprocess.run([os.path.expanduser("~/horizon/tools/hz-postcheck.sh"), "--change", "help-links /help buttons (hd-helplinks)", "--gate", gate]).returncode
def check(c, why):
    if not c: raise Mismatch(why)
def run(cmd, cwd=None, timeout=1800):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout); return r.returncode, r.stdout + r.stderr
def http(method, path, body=None, timeout=30):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(URL + path, data=data, method=method)
    if data is not None: req.add_header("Content-Type", "application/json")
    req.add_header("Origin", URL)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r: return r.status, r.read()
    except urllib.error.HTTPError as e: return e.code, e.read()
    except Exception as e: return 0, str(e).encode()
def health(wait=30):
    c = 0
    for _ in range(wait):
        c, _ = http("GET", "/health", timeout=3)
        if c == 200: return 200
        time.sleep(1)
    return c
def restart():
    rc, _ = run(["systemctl", "--user", "restart", "horizon.service"], timeout=60); say("restart rc=%d; /health %s" % (rc, health()))
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s):
    t = p + ".tmp-hl"; open(t, "w", encoding="utf-8").write(s); os.replace(t, p)
def bk(p):
    if os.path.exists(p):
        b = p + ".bak." + SUF; shutil.copy2(p, b); BACKUPS.append((p, b)); say("backup:", b)
def atomic_copy(src, dst):
    t = dst + ".tmp-hl"; shutil.copy2(src, t); os.replace(t, dst)
def rollback(why):
    if ST["done"]: return
    ST["done"] = True; say("\nROLLBACK (failed in step %s)" % ST["step"])
    for p, b in BACKUPS:
        try: atomic_copy(b, p); say("  restored", p)
        except Exception as e: say("  RESTORE FAILED", p, e)
    for p in CREATED:
        if os.path.exists(p): os.replace(p, p + ".rolledback." + TS); say("  moved aside", p)
    if ST["restart"]: restart()
    say("MISMATCH:", why)

NEW_FNS = r'''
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
        "<div class=\"hz-media hz-help\" style=\"{MIASMA_BOX}\"><div style=\"{MIASMA_CAP}margin-top:0;\"><strong>Horizon help</strong></div><div style=\"{MIASMA_CAP}\">__CAPTION__</div>{buttons}</div>"
    )
}
'''
LINKS_DATA = {"links": [
    {"label": "Open reference wiki", "href": "/horizon/help"},
    {"label": "Open architecture diagram", "href": "/horizon/media/horizon-help-arch.html"},
    {"label": "Open code repository", "href": "http://<DESKTOP_LAN_IP>:3300/blake/horizon"}]}
WANT = [(d["label"], d["href"]) for d in LINKS_DATA["links"]]

try:
    step("1 VALIDATE (read-only)")
    for t in ("cargo",):
        if not shutil.which(t): raise Stop("cargo not on PATH")
    src = rd(MAIN)
    if "fn help_links(" in src: raise Stop("main.rs already has help_links (already applied?)")
    check_call = src.count("help_html(!placeholder)")
    if check_call != 1: raise Stop("expected one call help_html(!placeholder), found %d" % check_call)
    m = re.search(r'\nfn help_html\(populated: bool\) -> String \{.*?\n\}\n', src, re.S)
    if not m: raise Stop("help_html block not found")
    old_caption = "Horizon help is ready: the reference wiki and the architecture diagram."
    tests_pin = old_caption in "".join(rd(p) for p in ("server/src/main.rs", HELPRS, MCTX)).replace(src[m.start():m.end()], "")
    caption = old_caption if tests_pin else "Horizon help is ready."
    say("help_html found; call site found; caption:", caption, "(pinned by a test)" if tests_pin else "")
    say("horizon.service:", run(["systemctl", "--user", "is-active", "horizon.service"])[1].strip(), "| /health", health(3))
    if os.path.exists(LINKS): raise Stop(LINKS + " already exists")
    for p in ("media/horizon-help.html", "media/horizon-help-arch.html"):
        if not os.path.exists(p): say("note: missing", p)

    step("2 BACKUP")
    for p in (MAIN, HELPRS, MCTX, BIN): bk(p)

    step("3 PATCH main.rs + mediactx.rs CAPS line + links file")
    new = src[:m.end()] + NEW_FNS.replace("__CAPTION__", caption) + src[m.end():]
    new = new.replace("help_html(!placeholder)", "help_html_links(!placeholder, &help_links(&ctx.home))", 1)
    wr(MAIN, new); say("main.rs: added help_links + help_html_links; help_chat now reads media/help-links.json")
    mc = rd(MCTX)
    oldcap = "a card with two Open links, the reference wiki (/horizon/help) and the architecture diagram (/horizon/media/horizon-help-arch.html)."
    if mc.count(oldcap) == 1:
        wr(MCTX, mc.replace(oldcap, "a card of Open links read from media/help-links.json: the reference wiki, the architecture diagram and the code repository."))
        say("mediactx.rs: /help capability line updated")
    else: say("mediactx.rs: capability line not matched; left unchanged")
    wr(LINKS, json.dumps(LINKS_DATA, indent=2) + "\n"); CREATED.append(LINKS); say("created", LINKS)

    step("4 TEST GATE + BUILD + INSTALL + RESTART")
    rc, out = run(["cargo", "test", "--offline"], cwd="server")
    say("\n".join(l for l in out.splitlines() if re.search(r"test result|error|FAILED|panicked", l))[-3000:])
    check(rc == 0, "cargo test failed")
    rc, out = run(["cargo", "build", "--release", "--offline"], cwd="server")
    if rc != 0: say(out[-3000:])
    check(rc == 0, "cargo build --release failed")
    atomic_copy("server/target/release/horizon-server", BIN); say("installed", BIN)
    ST["restart"] = True; restart()
    check(health(5) == 200, "/health not 200 after restart")

    step("5 DOUBLE-VERIFY")
    body = {"model": "Qwen4-35B-A3B-oQ4e-mtp", "stream": False, "messages": [{"role": "user", "content": "/help"}]}
    c, b = http("POST", "/v1/chat/completions", body)
    say("POST /v1/chat/completions /help -> HTTP", c)
    check(c == 200, "/help request HTTP %s: %s" % (c, b[:200]))
    html = json.loads(b)["choices"][0]["message"]["content"]
    got = re.findall(r'<a href="([^"]+)"[^>]*>([^<]+?) &#8599;</a>', html)
    got = [(t, h) for h, t in got]
    say("buttons on /help:"); [say("  ", t, "->", h) for t, h in got]
    check(got == WANT, "buttons differ from links file")
    for t, h in got:
        if h.startswith("/"):
            c2, _ = http("GET", h); say("  target", h, "HTTP", c2); check(c2 == 200, h + " not 200")
        else:
            try:
                c2 = urllib.request.urlopen(h, timeout=8).status
            except urllib.error.HTTPError as e: c2 = e.code
            except Exception as e: c2 = 0
            say("  target", h, "HTTP", c2, "(Forgejo; private repos answer 404 when signed out)"); check(c2 in (200, 401, 403, 404), "repo URL unreachable")
    lg = [l for l in rd("horizon.log").splitlines()[-50:] if "HELP" in l]
    say("log:", lg[-1] if lg else "no HELP line")
    ST["done"] = True
    say("\nCOMPLETE: /help shows %d buttons from %s; tests passed; binary rebuilt and live." % (len(got), os.path.abspath(LINKS)))
    say("rollback: " + "; ".join("cp -a %s %s" % (b, p) for p, b in BACKUPS) + "; mv %s %s.off; systemctl --user restart horizon.service" % (LINKS, LINKS))
    if hz_postcheck("pass") != 0: say("POSTCHECK: hook did not complete (see hz-postcheck.out)"); sys.exit(7)
except Stop as e:
    say("STOP (nothing changed):", e); sys.exit(3)
except Mismatch as e:
    hz_postcheck("fail"); rollback(str(e)); sys.exit(5)
except Exception as e:
    hz_postcheck("fail"); rollback("unexpected: %r" % e); sys.exit(6)
