#!/usr/bin/env python3
"""Benchmark metrics collector: turns ~/horizon/horizon.log (plus, with --studio, a read-only extract of the Studio
oMLX server.log) into one CSV row per request in data/bot-metrics.csv (append-only).
Usage: bot-metrics-collect.py [--dry-run] [--bot SLUG] [--run-id ID] [--since EPOCH|YYYY-MM-DD] [--studio] [--log PATH] [--out PATH]
Columns per request: time to first token, prefill seconds, generation seconds, tokens per second, MTP draft acceptance,
cache hit rate, and context usage. Blank means the source logs did not carry that figure for that request.
- ttfb_seconds: horizon.log "CHAT first-bytes ttfb=". prefill_seconds: oMLX stream_model_ttft when --studio matches,
  else equal to ttfb (prefill_source says which).
- mtp_accept_pct: mean of oMLX "MTP[...] accept=a/b (p%)" lines inside the request window (local Qwen only, --studio).
- cache_hit_pct: Grok cached/input tokens from "GROK usage"; local only if the oMLX line carries a cached-token figure.
- context_used_pct: prompt_tokens / context window (grok-4.3 1M, grok-4.5/4.6/4.7 500k per xAI docs 2026-12-08;
  local Qwen 262144, unconfirmed).
- bot: from a BOTPARAMS line when present, else --bot (live Horizon has no per-request agent log line yet).
HD-105: --expect-model and --expect-user-bytes attribute rows to the benchmark run's own request only (foreign and Benchmark's own chats are ignored).
Reads logs read-only. Requests are paired by sequence and time; overlapping requests can mis-pair, so rows are best-effort.
"""
import argparse, csv, datetime, json, os, re, subprocess, sys
HOME = os.path.expanduser("~/horizon")
FIELDS = ["timestamp","run_id","bot","model","thinking_budget","ttfb_seconds","prefill_seconds","prefill_source",
          "generation_seconds","tokens_per_second","prompt_tokens","output_tokens","cached_tokens","cache_hit_pct",
          "mtp_accept_pct","mtp_lines","context_window","context_used_pct","studio_match"]
CTX = {"grok-4.3": 1000000, "grok-4.5": 500000, "grok-4.6": 500000, "grok-4.7": 500000}
LOCAL_CTX = 262144
LINE = re.compile(r"^\[(\d+)\] (.*)$")
def since_epoch(s):
    if not s: return 0
    if s.isdigit(): return int(s)
    return int(datetime.datetime.fromisoformat(s).timestamp())
def num(s):
    try: return int(s)
    except (TypeError, ValueError): return ""
def _base(m):
    m = (m or "").strip()
    return m[4:] if m.startswith("xai/") else m
def _fp(msg):
    # last message of "messages=[system:15,user:7113]" -> "user:7113"
    mm = re.search(r"messages=\[([^\]]*)\]", msg)
    return mm.group(1).split(",")[-1].strip() if mm and mm.group(1) else ""
def parse_horizon(path, start, lim, expect_model="", expect_user=None):
    """HD-105 attribution. Requests are tracked on a stack (a request that starts while another is in flight is assumed to
    nest inside it: the later start finishes first), so Benchmark's own short Grok chat calls can no longer replace the
    target's long request. With expect_model / expect_user (the byte length of the sweep prompt, the last user message
    of this run's own request) only requests of THIS run become rows; everything else is counted as foreign."""
    rows, stack, pend, last_end, foreign, overlap, fallback = [], [], None, start, 0, 0, []
    def newest(pred):
        return next((r for r in reversed(stack) if pred(r)), None)
    with open(path, "rb") as f:
        f.seek(start); pos = start
        for raw in f:
            pos += len(raw)
            if not raw.endswith(b"\n"): break
            m = LINE.match(raw.decode("utf-8", "replace").rstrip("\n"))
            if not m: continue
            t, msg = int(m.group(1)), m.group(2)
            if msg.startswith("BOTPARAMS bot="):
                bm = re.match(r"BOTPARAMS bot=(\S+)", msg); tb = re.search(r'"thinking_budget":(\d+)', msg)
                pend = {"bot": bm.group(1) if bm else "", "tb": tb.group(1) if tb else ""}
            elif re.match(r"CHAT (model=|remote=)", msg):
                mm = re.search(r"model=(\S+)", msg); model = mm.group(1) if mm else ""
                top = stack[-1] if stack else None
                same_kind = top is not None and (("grok" in model.lower()) == ("grok" in top["model"].lower()) or not model)
                if "remote=" in msg and top and top["ttfb"] is None and t - top["t"] <= 2 and same_kind:
                    if model: top["model"] = model
                    if not top["fp"]: top["fp"] = _fp(msg)
                else:
                    if stack:
                        overlap += 1
                        for r in stack: r["ov"] = True
                    stack.append({"t": t, "model": model, "fp": _fp(msg), "bp": pend or {}, "ttfb": None, "pin": "", "pout": "", "cached": "", "ov": bool(stack)})
                    pend = None
            elif msg.startswith("CHAT first-bytes ttfb="):
                r = newest(lambda x: x["ttfb"] is None)
                if r: r["ttfb"] = float(re.search(r"ttfb=([\d.]+)", msg).group(1))
            elif msg.startswith("GROK usage"):
                gm = re.search(r"model=(\S+)", msg)
                r = (newest(lambda x: gm and _base(x["model"]) == _base(gm.group(1))) if gm else None) or newest(lambda x: True)
                if r:
                    g = lambda k: num((re.search(k + r"=(\d+)", msg) or [None, None])[1])
                    r["pin"], r["cached"], r["pout"] = g("input"), g("cached"), g("output")
            elif msg.startswith("CHAT done total="):
                r = newest(lambda x: x["ttfb"] is not None) or newest(lambda x: True)
                if r:
                    stack.remove(r)
                    r["total"] = float(re.search(r"total=([\d.]+)", msg).group(1)); r["end"] = t
                    last_end = pos
                    if r["t"] >= lim:
                        model_ok = (not expect_model) or _base(r["model"]) == _base(expect_model)
                        fp_ok = expect_user is None or r["fp"] == "user:%d" % expect_user
                        if model_ok and fp_ok: rows.append(r)
                        elif model_ok: fallback.append(r)
                        else: foreign += 1
    notes = ""
    if expect_user is not None and not rows and fallback:
        rows, fallback = fallback, []
        notes += " WARNING: no request had the sweep-prompt fingerprint user:%d; accepted by model only" % expect_user
    foreign += len(fallback)
    if foreign: notes += " ignored=%d request(s) that are not this run (other model or other prompt)" % foreign
    if overlap: notes += " overlap=%d request(s) started while another was in flight; timings paired by nesting (best effort)" % overlap
    return rows, last_end, notes
def studio_extract(since):
    cut = datetime.datetime.fromtimestamp(since).strftime("%Y-%m-%d %H:%M:%S")
    cmd = "awk -v c='%s' 'substr($0,1,19)>=c && (/Chat completion:/ || /MTP\\[/)' /Users/USER/.omlx/logs/server.log" % cut
    try:
        p = subprocess.run(["timeout", "40", "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "studio", cmd], capture_output=True, text=True)
        return p.stdout.splitlines(), (p.returncode == 0)
    except Exception:
        return [], False
def parse_studio(lines):
    comps, mtp = [], []
    for line in lines:
        m = re.match(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", line)
        if not m: continue
        t = int(datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp())
        if "Chat completion:" in line:
            g = lambda r: (re.search(r, line) or [None, ""])[1]
            comps.append({"t": t, "out": num(g(r"(\d+) tokens in")), "tps": g(r"\(([\d.]+) tok/s\)"), "prompt": num(g(r"prompt[:=]\s*(\d+)")),
                          "mttft": g(r"stream_model_ttft[=: ]+([\d.]+)"), "cached": num(g(r"cached(?:_tokens)?[=: ]+(\d+)")), "used": False})
        elif "MTP[" in line:
            a = re.search(r"accept=(\d+)/(\d+)\s*\(([\d.]+)%\)", line)
            if a: mtp.append((t, float(a.group(3))))
    return comps, mtp
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="print rows; write nothing")
    ap.add_argument("--bot", default="", help="label rows that have no BOTPARAMS line (one bot per sweep run)")
    ap.add_argument("--run-id", default="", help="free-text id for this sweep run, e.g. zenith-grok-4.3")
    ap.add_argument("--since", default="", help="only requests at/after this epoch or ISO date (reads from the start of the log, ignores the offset file)")
    ap.add_argument("--studio", action="store_true", help="read-only ssh to the Studio for MTP acceptance, prefill and local token counts")
    ap.add_argument("--log", default=os.path.join(HOME, "horizon.log"))
    ap.add_argument("--studio-file", default="", help="test only: read a saved server.log extract instead of ssh")
    ap.add_argument("--out", default=os.path.join(HOME, "data", "bot-metrics.csv"))
    ap.add_argument("--expect-model", default="", help="HD-105: keep only requests of this model (the target bot's model)")
    ap.add_argument("--expect-user-bytes", type=int, default=None, help="HD-105: keep only requests whose last user message has this many bytes (the sweep prompt)")
    a = ap.parse_args()
    state = os.path.join(os.path.dirname(a.out), ".bot-metrics.offset")
    lim = since_epoch(a.since); start = 0
    if not lim and os.path.exists(state):
        try: start = int(open(state).read().strip() or 0)
        except ValueError: start = 0
    if start > os.path.getsize(a.log): start = 0
    reqs, last_end, attr_notes = parse_horizon(a.log, start, lim, a.expect_model, a.expect_user_bytes)
    comps, mtp, sok = [], [], None
    if (a.studio or a.studio_file) and reqs:
        lines, sok = (open(a.studio_file).read().splitlines(), True) if a.studio_file else studio_extract(min(r["t"] for r in reqs) - 5)
        comps, mtp = parse_studio(lines)
    out = []
    for r in reqs:
        model = r["model"]; is_grok = "grok" in model.lower()
        pin, pout, cached = r["pin"], r["pout"], r["cached"]; prefill, psrc, tps, match = r["ttfb"], "ttfb", "", ""
        mt = [p for (t, p) in mtp if r["t"] <= t <= r["end"] + 1] if not is_grok else []
        if not is_grok and comps:
            best = min((c for c in comps if not c["used"]), key=lambda c: abs(c["t"] - r["end"]), default=None)
            if best and abs(best["t"] - r["end"]) <= 5:
                best["used"] = True; match = "dt=%ds" % abs(best["t"] - r["end"])
                pin = pin if pin != "" else best["prompt"]; pout = pout if pout != "" else best["out"]
                tps = best["tps"]; cached = cached if cached != "" else best["cached"]
                if best["mttft"]: prefill, psrc = float(best["mttft"]), "omlx stream_model_ttft"
        gen = round(r["total"] - r["ttfb"], 3) if r["ttfb"] is not None else ""
        if tps == "" and isinstance(pout, int) and gen != "" and gen > 0: tps = round(pout / gen, 2)
        base = model.split("/")[-1]
        cw = CTX.get(base, CTX.get(base.split("-latest")[0], "")) if is_grok else LOCAL_CTX
        out.append({"timestamp": datetime.datetime.fromtimestamp(r["t"]).astimezone().isoformat(), "run_id": a.run_id,
            "bot": r["bp"].get("bot") or a.bot, "model": model, "thinking_budget": r["bp"].get("tb", ""),
            "ttfb_seconds": "" if r["ttfb"] is None else r["ttfb"], "prefill_seconds": "" if prefill is None else prefill, "prefill_source": psrc,
            "generation_seconds": gen, "tokens_per_second": tps, "prompt_tokens": pin, "output_tokens": pout, "cached_tokens": cached,
            "cache_hit_pct": round(100.0 * cached / pin, 1) if isinstance(cached, int) and isinstance(pin, int) and pin > 0 else "",
            "mtp_accept_pct": round(sum(mt) / len(mt), 1) if mt else "", "mtp_lines": len(mt) if mt else "",
            "context_window": cw, "context_used_pct": round(100.0 * pin / cw, 2) if isinstance(pin, int) and isinstance(cw, int) else "",
            "studio_match": match if not is_grok else "n/a (grok)"})
    note = "" if sok is None else (" studio=ok completions=%d mtp_lines=%d" % (len(comps), len(mtp)) if sok else " studio=FAILED (local MTP/prefill blank)")
    note += attr_notes
    if a.dry_run:
        w = csv.DictWriter(sys.stdout, FIELDS); w.writeheader(); w.writerows(out)
        print("# rows=%d%s (dry run: nothing written)" % (len(out), note), file=sys.stderr); return
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    if os.path.exists(a.out):
        hdr = open(a.out).readline().strip().split(",")
        if hdr != FIELDS:
            os.replace(a.out, a.out + ".old-columns." + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
    new = not os.path.exists(a.out)
    with open(a.out, "a", newline="") as o:
        w = csv.DictWriter(o, FIELDS)
        if new: w.writeheader()
        w.writerows(out)
    if not lim:
        with open(state + ".tmp", "w") as s: s.write(str(last_end))
        os.replace(state + ".tmp", state)
    print("appended %d rows to %s%s" % (len(out), a.out, note))
if __name__ == "__main__":
    main()
