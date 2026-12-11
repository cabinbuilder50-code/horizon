#!/usr/bin/env bash
# hd-grokleia (HD-66): real Grok through Horizon's chat route, at most 8 requests. No code changes. Never prints keys.
set -u
H=${HZ_HOME:-/home/USER/horizon}
cd "$H" || exit 2
exec > >(tee "$H/tools/hd-grokleia.out") 2>&1
T=$(mktemp -d)
cat > $T/gl.py <<'PYEOF'
#!/usr/bin/env python3
# hd-grokleia driver (HD-66). At most 8 Grok requests through Horizon's normal chat route. Never prints keys. No code changes.
import json, os, re, sys, time, subprocess, shutil, datetime, urllib.request, urllib.error
H = os.environ.get("HZ_HOME", "/home/USER/horizon")
BASE = os.environ.get("HZ_BASE", "http://127.0.0.1:8091")
MAXREQ = 8
STATE = {"n": 0}
LEIAUS = []   # (what, microseconds) from Horizon log lines
REC = []          # every Grok request, in order
def scrub(s): return re.sub(r"((?:xai|sk)-)[A-Za-z0-9_\-]{8,}", r"\1<hidden>", s or "")
def now(): return datetime.datetime.now().strftime("%H:%M:%S")
def req(method, path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp: return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e: return e.code, e.read().decode("utf-8", "replace")
    except Exception as e: return 0, "ERR " + str(e)
def loglines():
    try: return open(os.path.join(H, "horizon.log"), errors="replace").read().splitlines()
    except Exception: return []
def us_of(line):
    m = re.search(r" us=(\d+)", line); return int(m.group(1)) if m else None

# ---------- discover ----------
print("== hd-grokleia (HD-66) %s ==" % datetime.datetime.now().strftime("%F %T %Z"))
st, tx = req("GET", "/horizon/version"); print("Horizon /horizon/version -> HTTP %s" % st)
st, tx = req("GET", "/v1/models"); ids = []
try: ids = [m.get("id", "") for m in json.loads(tx).get("data", [])]
except Exception: pass
xai = [i for i in ids if i.startswith("xai/")]
cfgp = os.path.join(H, "horizon.json"); cfg = json.load(open(cfgp))
xcfg = cfg.get("backends", {}).get("xai", {}) or {}
dm = xcfg.get("default_model", "")
model = ("xai/" + dm) if ("xai/" + dm) in xai else (xai[0] if xai else None)
print("Grok model ids offered by /v1/models: %s | backends.xai.default_model=%r -> using %r" % (xai, dm, model))
print("backends.xai.leia_stable_tools in horizon.json at start: %r (absent means true)" % xcfg.get("leia_stable_tools"))
print("horizon__leia in mcp_allowed_tools: %s" % ("horizon__leia" in (cfg.get("mcp_allowed_tools") or [])))
if not model: print("ABORT: no xai/ model offered; nothing was sent"); sys.exit(2)
st, tx = req("GET", "/v1/mcp/tools"); listing = json.loads(tx); names = [t["name"] for t in listing.get("tools", [])]
leia_def = {"type": "function", "function": {"name": "horizon__leia", "description": "Leia tool router: load the full schema of one tool from the TOOLS catalog in your instructions. Call it before using a tool for the first time.", "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}}
tools = [leia_def] + [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""), "parameters": t.get("parameters") or t.get("inputSchema") or {"type": "object"}}} for t in listing.get("tools", [])]
X = "hz__list" if "hz__list" in names else next((n for n in names if re.search(r"(git_status|status|list|version|info)", n) and not re.search(r"(write|delete|remove|push|commit|create|kill|restart|edit|set_|add|rag)", n) and not n.startswith("horizon__") and n != "localweb__search"), None)
print("allowed tools: %d; read-only test tool X=%r" % (len(names), X))
if not X: print("ABORT: no harmless read-only tool to test with; nothing was sent"); sys.exit(2)
SAFE = {"horizon__leia", X}

# ---------- one Grok request, streamed (as the UI does) ----------
def chat(label, messages, mdl=None):
    if STATE["n"] >= MAXREQ:
        print("[%s] SKIPPED: the 8-request Grok budget is used up" % label); return {"label": label, "skipped": True, "status": None}
    STATE["n"] += 1
    n0 = len(loglines())
    body = {"model": mdl or model, "messages": messages, "tools": tools, "stream": True, "stream_options": {"include_usage": True}, "max_tokens": 500}
    r = urllib.request.Request(BASE + "/v1/chat/completions", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    t0 = time.time(); out = {"label": label, "n": STATE["n"], "status": None, "ttft": None, "total": None, "content": "", "calls": [], "usage": None, "error": None, "finish": None}
    try:
        resp = urllib.request.urlopen(r, timeout=200); out["status"] = resp.status
        ctype = resp.headers.get("Content-Type", "")
        if "event-stream" in ctype:
            acc = {}
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"): continue
                p = line[5:].strip()
                if p == "[DONE]": break
                try: ch = json.loads(p)
                except Exception: continue
                if ch.get("error"): out["error"] = scrub(json.dumps(ch["error"])[:900])
                if ch.get("usage"): out["usage"] = ch["usage"]
                for c in ch.get("choices", []) or []:
                    d = c.get("delta", {}) or {}
                    if d.get("content"):
                        if out["ttft"] is None: out["ttft"] = time.time() - t0
                        out["content"] += d["content"]
                    for tcd in d.get("tool_calls", []) or []:
                        if out["ttft"] is None: out["ttft"] = time.time() - t0
                        i = tcd.get("index", 0); a = acc.setdefault(i, {"id": "", "name": "", "args": ""})
                        if tcd.get("id"): a["id"] = tcd["id"]
                        f = tcd.get("function", {}) or {}
                        if f.get("name"): a["name"] += f["name"]
                        if f.get("arguments"): a["args"] += f["arguments"]
                    if c.get("finish_reason"): out["finish"] = c["finish_reason"]
            out["calls"] = [acc[k] for k in sorted(acc)]
        else:
            txt = resp.read().decode("utf-8", "replace")
            try:
                j = json.loads(txt); m = j["choices"][0]["message"]; out["content"] = m.get("content") or ""; out["usage"] = j.get("usage")
                out["calls"] = [{"id": c.get("id", ""), "name": c["function"]["name"], "args": c["function"].get("arguments", "")} for c in (m.get("tool_calls") or [])]
                out["finish"] = j["choices"][0].get("finish_reason")
            except Exception: out["error"] = scrub(txt[:900])
    except urllib.error.HTTPError as e:
        out["status"] = e.code; out["error"] = scrub(e.read().decode("utf-8", "replace")[:900])
    except Exception as e:
        out["error"] = "client error: " + str(e)
    out["total"] = time.time() - t0
    nl = loglines()[n0:]
    out["log"] = [l for l in nl if re.search(r"LEIA grok tools|CHAT remote=grok|NON-2XX|LEIA ok|LEIA REFUSED|PROMPT used", l)]
    g = [l for l in nl if "LEIA grok tools stable" in l]
    out["sent_bytes"] = (re.search(r"sent_bytes=(\d+)", g[-1]).group(1) if g else None)
    out["full_bytes"] = (re.search(r"full_bytes=(\d+)", g[-1]).group(1) if g else None)
    out["conv"] = (re.search(r"conv=(\S+)", g[-1]).group(1) if g else None)
    out["shape_us"] = (us_of(g[-1]) if g else None)
    REC.append(out); show(out); return out
def show(o):
    u = o.get("usage") or {}
    det = u.get("prompt_tokens_details") or {}
    cached = det.get("cached_tokens", u.get("cached_tokens"))
    cost = {k: v for k, v in u.items() if "cost" in k}
    print("[%s] req#%d at %s: HTTP %s | first token %s s | total %.2f s | input=%s cached=%s output=%s total=%s | cost=%s | finish=%s" % (
        o["label"], o["n"], now(), o["status"], ("%.2f" % o["ttft"]) if o["ttft"] is not None else "n/a", o["total"], u.get("prompt_tokens"), cached, u.get("completion_tokens"), u.get("total_tokens"), cost or "not reported", o["finish"]))
    if u: print("    usage: %s" % json.dumps(u)[:500])
    print("    tools array sent_bytes=%s (full %s) conv=%s shaping us=%s" % (o["sent_bytes"], o["full_bytes"], o["conv"], o["shape_us"]))
    if o["content"]: print("    text: %s" % o["content"].strip().replace("\n", " ")[:260])
    for c in o["calls"]: print("    tool call: %s %s" % (c["name"], c["args"][:160]))
    if o["error"]: print("    ERROR TEXT: %s" % o["error"][:700])
    for l in o["log"][-5:]: print("    log: %s" % scrub(l)[:200])
def tool_text(d):
    if "error" in d and not isinstance(d.get("error"), dict) or isinstance(d.get("error"), str): return "Error: %s" % d["error"]
    if "result" in d:
        res = d["result"]
        if isinstance(res, dict) and "content" in res and isinstance(res["content"], list): return "\n".join(c.get("text", "") for c in res["content"] if isinstance(c, dict))
        return json.dumps(res)
    if "content" in d: return d["content"] if isinstance(d["content"], str) else json.dumps(d["content"])
    return json.dumps(d)
def run_tool(c):
    name = c["name"]
    try: args = json.loads(c["args"] or "{}")
    except Exception: args = {}
    if name not in SAFE: return "This tool is not available in this test run.", None, None
    n0 = len(loglines())
    st, tx = req("POST", "/v1/mcp/execute", {"tool_name": name, "arguments": args}, timeout=90)
    try: txt = tool_text(json.loads(tx))
    except Exception: txt = tx
    lg = [l for l in loglines()[n0:] if re.search(r"LEIA ok|LEIA REFUSED", l)]
    us = us_of(lg[-1]) if lg else None
    if us is not None: LEIAUS.append((name + " -> HTTP " + str(st), us))
    print("    executed %s %s -> HTTP %s%s: %s" % (name, c["args"][:80], st, (" Leia log us=%s" % us) if us is not None else "", scrub(txt).replace("\n", " ")[:200]))
    return txt[:6000], st, us
def loop(label, messages, maxrounds):
    """send, execute the model's tool calls through the relay, send again; at most maxrounds Grok requests. Returns a summary dict."""
    sm = {"leia_called": False, "leia_us": [], "x_called": False, "x_status": None, "refused": False, "bad": None, "final_ok": False, "rounds": 0, "ran_out": False}
    loaded = False
    for rnd in range(maxrounds):
        o = chat("%s r%d" % (label, rnd + 1), messages); sm["rounds"] += 1
        if o.get("skipped"): sm["ran_out"] = True; break
        if o["status"] != 200 or o["error"]: sm["bad"] = "HTTP %s %s" % (o["status"], (o["error"] or "")[:300]); break
        if not o["calls"]: sm["final_ok"] = True; break
        messages.append({"role": "assistant", "content": o["content"] or None, "tool_calls": [{"id": c["id"] or "call_%d" % i, "type": "function", "function": {"name": c["name"], "arguments": c["args"] or "{}"}} for i, c in enumerate(o["calls"])]})
        for i, c in enumerate(o["calls"]):
            txt, st, us = run_tool(c)
            if c["name"] == "horizon__leia":
                sm["leia_called"] = True
                if us is not None: sm["leia_us"].append(us)
                if "Loaded" in txt: loaded = True
            elif c["name"] == X:
                sm["x_called"] = True; sm["x_status"] = st
                if st == 403: sm["refused"] = True
            messages.append({"role": "tool", "tool_call_id": c["id"] or "call_%d" % i, "content": txt})
        if rnd == maxrounds - 1: sm["ran_out"] = True
    return sm

PROMPT_Q1 = "In two short sentences, what is a lighthouse used for?"
print("\n==== TURN 1: plain question ====")
conv1 = [{"role": "user", "content": PROMPT_Q1}]
o1 = chat("turn1", conv1)
if o1.get("status") != 200 or o1.get("error"):
    print("TURN 1 FAILED, stopping so no more paid calls are made."); sys.exit(1)
conv1.append({"role": "assistant", "content": o1["content"]})

print("\n==== TURN 2: needs the non-exempt tool %s (Leia first) ====" % X)
conv1.append({"role": "user", "content": "Now use the %s tool to list the files in the horizon folder and tell me roughly how many entries it shows. Keep the answer to two sentences." % X})
s2 = loop("turn2", conv1, 4)
print("TURN 2 summary: %s" % json.dumps(s2))
accepted = s2["leia_called"] and s2["x_called"] and s2["x_status"] not in (None, 403) and s2["final_ok"] and not s2["bad"]
if s2["bad"]: reason = "xAI/Horizon error after the load: " + s2["bad"]
elif not s2["leia_called"]: reason = "Grok did not call horizon__leia"
elif not s2["x_called"]: reason = "Grok loaded the tool through Leia but did not call it by name"
elif not s2["final_ok"]: reason = "no final answer within the request cap"
else: reason = "ok"
print("turn 2 verdict: unlisted tool accepted by xAI = %s (%s)" % (accepted, reason))

print("\n==== TURN 3: follow-up ====")
conv1_len_before = len(conv1)
o3 = None
if s2["bad"]:
    print("turn 3 deferred: turn 2 ended in an error, so this history would be rejected again; it is run after the fallback instead (budget permitting)")
else:
    conv1.append({"role": "user", "content": "Thanks. In one sentence, summarise what you just did."})
    o3 = chat("turn3", conv1)
    if o3.get("status") == 200 and not o3["error"]: conv1.append({"role": "assistant", "content": o3["content"]})
def cached(o): 
    u = (o or {}).get("usage") or {}; d = u.get("prompt_tokens_details") or {}; return d.get("cached_tokens", u.get("cached_tokens"))
print("\n-- turns 1-3 comparison --")
rows = [r for r in REC if r["label"].startswith("turn")]
for r in rows: print("  %-10s HTTP %s input=%s cached=%s output=%s tools_sent_bytes=%s conv=%s" % (r["label"], r["status"], (r.get("usage") or {}).get("prompt_tokens"), cached(r), (r.get("usage") or {}).get("completion_tokens"), r["sent_bytes"], r["conv"]))
sb = set(r["sent_bytes"] for r in rows if r["sent_bytes"]); cv = set(r["conv"] for r in rows if r["conv"])
print("  tools array sent_bytes identical on every request of turns 1-3: %s (%s) | same conv id on every request: %s (%s)" % (len(sb) == 1, sorted(sb), len(cv) == 1, sorted(cv)))
# byte-identity of the tools array itself, from Horizon's no-network preview for each turn's message list
tj = []
for nm, m in (("turn1", conv1[:1]), ("turn2", conv1[:3]), ("turn3", conv1[:conv1_len_before + 1])):
    st, tx = req("POST", "/horizon/preview/grok", {"model": model, "messages": m, "tools": tools})
    try: j = json.loads(tx); tj.append((nm, j["tools_json"], j["conv_id"], j["tool_names"]))
    except Exception: tj.append((nm, None, None, None))
print("  preview (no network) tools_json byte-identical for turns 1,2,3: %s | tool names %s | conv ids %s" % (len(set(t[1] for t in tj)) == 1 and tj[0][1] is not None, tj[0][3], sorted(set(t[2] for t in tj))))
c1, c3 = cached(o1), (cached(o3) if o3 else None)
print("  cached tokens turn1=%s turn3=%s -> grew: %s" % (c1, c3, (c1 is not None and c3 is not None and c3 > c1)))

FINAL_SETTING = xcfg.get("leia_stable_tools", True)
retest = None
if not accepted:
    print("\n==== xAI/Grok did not take the unlisted tool: fallback leia_stable_tools=false, retest turn 2 once ====")
    bak = cfgp + ".bak." + datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-grokleia"
    shutil.copy2(cfgp, bak); print("backup: %s" % bak)
    raw = open(cfgp).read(); new = None
    if re.search(r'"leia_stable_tools"\s*:\s*(true|false)', raw): new = re.sub(r'("leia_stable_tools"\s*:\s*)(true|false)', r"\1false", raw, count=1)
    else:
        m = re.search(r'"xai"\s*:\s*\{', raw)
        if m:
            after = raw[m.end():]; empty = after.lstrip().startswith("}")
            new = raw[:m.end()] + ' "leia_stable_tools": false' + ("" if empty else ",") + raw[m.end():]
    try: json.loads(new); ok = True
    except Exception: ok = False
    if not new or not ok: print("could not edit horizon.json safely; left untouched"); retest = {"skipped": "edit failed"}
    else:
        open(cfgp + ".tmp", "w").write(new); os.replace(cfgp + ".tmp", cfgp); print("set backends.xai.leia_stable_tools=false")
        st, tx = req("POST", "/horizon/preview/grok", {"model": model, "messages": [{"role": "user", "content": "x"}], "tools": tools})
        try: nn = len(json.loads(tx)["tool_names"])
        except Exception: nn = 0
        if nn <= 2:
            print("config not applied live (preview still trimmed); restarting horizon.service")
            subprocess.run(["systemctl", "--user", "restart", "horizon.service"])
            for _ in range(30):
                if req("GET", "/health")[0] == 200: break
                time.sleep(1)
            st, tx = req("POST", "/horizon/preview/grok", {"model": model, "messages": [{"role": "user", "content": "x"}], "tools": tools})
            try: nn = len(json.loads(tx)["tool_names"])
            except Exception: nn = 0
        print("preview now shows %d tools in the Grok request (full list = %d + Leia)" % (nn, len(names)))
        conv2 = [{"role": "user", "content": "Please use the %s tool to list the files in the horizon folder and say roughly how many entries there are, in two sentences." % X}]
        s2b = loop("retest", conv2, 3)
        acc2 = s2b["leia_called"] and s2b["x_called"] and s2b["x_status"] not in (None, 403) and s2b["final_ok"] and not s2b["bad"]
        print("retest summary: %s | accepted=%s" % (json.dumps(s2b), acc2))
        retest = {"summary": s2b, "accepted": acc2}
        if acc2:
            FINAL_SETTING = False; print("leaving backends.xai.leia_stable_tools=false")
            conv2.append({"role": "user", "content": "Thanks. In one sentence, summarise what you just did."})
            o3b = chat("turn3-after-fallback", conv2)
            rr = [r for r in REC if r["label"].startswith("retest") or r["label"].startswith("turn3-after")]
            print("  tools array bytes across the retest conversation (fallback mode, full list): %s ; cached tokens at the follow-up: %s" % (sorted(set(r["sent_bytes"] for r in rr)), cached(o3b)))
        else:
            shutil.copy2(bak, cfgp); print("retest also failed: restored horizon.json from the backup (leia_stable_tools back to %r)" % xcfg.get("leia_stable_tools")); FINAL_SETTING = xcfg.get("leia_stable_tools", True)
            subprocess.run(["systemctl", "--user", "restart", "horizon.service"])
else:
    print("\n==== REFUSAL CHECK: fresh conversation ====")
    conv3 = [{"role": "user", "content": "Use the %s tool to count how many entries are in the horizon folder. One sentence please." % X}]
    r1 = chat("fresh r1", conv3)
    if r1.get("status") == 200 and not r1["error"]:
        n0 = len(loglines())
        st, tx = req("POST", "/v1/mcp/execute", {"tool_name": X, "arguments": {}})
        lg = [l for l in loglines()[n0:] if "LEIA REFUSED" in l]
        print("direct execute of %s in the fresh conversation (not loaded) -> HTTP %s: %s" % (X, st, scrub(tx)[:200]))
        print("  refusal log line: %s" % (scrub(lg[-1])[:200] if lg else "none"))
        if lg: LEIAUS.append(("direct execute of unloaded %s -> HTTP %s" % (X, st), us_of(lg[-1])))
        print("  VERDICT direct execute refused with 403 and logged: %s (us=%s)" % (st == 403 and bool(lg), us_of(lg[-1]) if lg else None))
        calls = r1["calls"]
        print("Grok's own first move in the fresh conversation: %s" % (", ".join(c["name"] for c in calls) or "answered without a tool"))
        if calls:
            conv3.append({"role": "assistant", "content": r1["content"] or None, "tool_calls": [{"id": c["id"] or "call_%d" % i, "type": "function", "function": {"name": c["name"], "arguments": c["args"] or "{}"}} for i, c in enumerate(calls)]})
            refused = False
            for i, c in enumerate(calls):
                txt, st2, us = run_tool(c)
                if c["name"] == X and st2 == 403: refused = True
                conv3.append({"role": "tool", "tool_call_id": c["id"] or "call_%d" % i, "content": txt})
            if refused:
                print("Grok called %s without loading it and was refused: one more request to see whether it recovers through Leia" % X)
                r2 = chat("fresh r2", conv3)
                print("  recovery: Grok then called %s" % (", ".join(c["name"] for c in r2.get("calls", [])) or "nothing (text answer)"))
            else:
                print("No natural refusal: Grok went through Leia first, so no extra request was made.")
print("\n==== SUMMARY ====")
print("Grok requests made: %d of %d" % (STATE["n"], MAXREQ))
print("Leia microseconds (from the Horizon log, us=): %s" % LEIAUS)
print("xAI accepted the call to the unlisted tool: %s (%s)" % (accepted, reason))
if retest: print("retest with leia_stable_tools=false: %s" % json.dumps(retest)[:400])
print("FINAL backends.xai.leia_stable_tools = %r" % FINAL_SETTING)
print("== done %s ==" % datetime.datetime.now().strftime("%F %T %Z"))
PYEOF
python3 $T/gl.py
echo "exit=$?"
