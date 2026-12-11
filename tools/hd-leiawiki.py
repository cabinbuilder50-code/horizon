#!/usr/bin/env python3
"""hd-leiawiki.py
Qwen rewrites wiki sections compare + tools with the fixed Leia definition (INTENT -> VALIDATE -> EXECUTE gate);
quickref Leia sentence rebuilt deterministically. Backup .bak.<ts>-leiawiki; auto-restore on double-verify failure. Never deletes anything.
Read-only coverage report. Output: tools/hd-leiawiki.out"""
import glob, html as htmllib, json, os, re, subprocess, sys, time, urllib.request, urllib.error

os.environ["TZ"] = "America/Los_Angeles"
if hasattr(time, "tzset"):
    time.tzset()
H = os.environ.get("HD_HOME", "/home/USER/horizon/")
URL = "http://127.0.0.1:8091"
QWEN = "Qwen4-35B-A3B-oQ4e-mtp"
T0 = time.time()
STAMP = time.strftime("%Y%m%d-%H%M%S")
TSL = STAMP + "-leiadef"
TSG = STAMP + "-ivegate"
OUT = None
RB = []


def say(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    if OUT:
        OUT.write(s + "\n"); OUT.flush()


def now():
    return time.strftime("%I:%M:%S %p %Z")


def sh(cmd, cwd=None, timeout=900):
    p = subprocess.run(cmd, cwd=cwd or H, shell=True, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + p.stderr


def rd(rel):
    return open(H + rel, encoding="utf-8", errors="replace").read()


def wr(rel, text):
    open(H + rel, "w", encoding="utf-8").write(text)


def backup(rel, suffix):
    if not os.path.exists(H + rel):
        return None
    rc, o = sh("cp -a '%s' '%s.bak.%s'" % (rel, rel, suffix))
    return None if rc else rel + ".bak." + suffix


def call(path, body=None, timeout=300):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, method="POST" if data else "GET", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            return f.status, f.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, repr(e)


def plain(htm):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", htm))).strip()


def sections_of(htm):
    out = []
    for m in re.finditer(r"<section\b[^>]*>.*?</section>", htm, re.I | re.S):
        blk = m.group(0)
        sid = (re.search(r'\bid="([^"]+)"', blk) or [None, ""])[1]
        out.append({"id": sid, "block": blk, "start": m.start(), "end": m.end()})
    return out

# ==== HD-LEIADEF BEGIN (Leia definition, doc gate, meaning checker, intent/validate/execute gate) ====
LEIA_DEF = "horizon__leia (Leia) is Horizon's on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches a tool's full schema only when that tool is picked. She is not a file tool or a command tool."
LEIA_RULE = "Whenever you mention horizon__leia, describe her with this definition and nothing else: " + LEIA_DEF
DOC_GATE = "GROUND RULE: intent, validate, double-verify, complete, for every action (every tool call, write, search, render or command). 1) INTENT: in one short line, say what the action will do and the facts it depends on. 2) VALIDATE: before acting, check those facts against live state (read, list or search first; confirm names, paths, tools and values exist). 3) DOUBLE-VERIFY: after acting, re-check the intended result against what actually happened (for example, the write landed in the right file with the right content, or the search returned results for the right query), not just that the call returned success. 4) COMPLETE only when both checks agree; otherwise stop and report the mismatch instead of claiming success. Keep the intent line short and outside the answer frame."
GROUND_RULE = "GROUND RULE: intent, validate, double-verify, complete, for every action (every tool call, write, search, render or command). 1) INTENT: in one short line, say what the action will do and the facts it depends on. 2) VALIDATE: before acting, check those facts against live state (read, list or search first; confirm names, paths, tools and values exist). 3) DOUBLE-VERIFY: after acting, re-check the intended result against what actually happened (for example, the write landed in the right file with the right content, or the search returned results for the right query), not just that the call returned success. 4) COMPLETE only when both checks agree; otherwise stop and report the mismatch instead of claiming success. Keep the intent line short and outside the answer frame."
LEIA_NEGATION = "not a file tool or a command tool"
INTENT_SYSTEM = ("You output ONLY one JSON object, starting with '{' and ending with '}'. No plan, no preamble, no commentary, no markdown fences, no thinking. "
                 "Shape: {\"section\": \"<section id>\", \"changes\": [{\"what\": \"...\", \"why\": \"...\", \"claims\": [\"exact identifiers or facts you will assert\"]}]}. No HTML. "
                 + DOC_GATE + " " + LEIA_RULE)


def _leia_plain(text):
    try:
        return plain(text)
    except Exception:
        return re.sub(r"<[^>]+>", " ", text)


def leia_meaning_problems(text):
    """Meaning rule: text that mentions leia must say 'tool router' and 'full schema', and must not put 'file', 'command access',
    'command tool' or 'shell' within 200 characters of 'leia', except the exact negation 'not a file tool or a command tool'."""
    t = _leia_plain(text)
    if not re.search(r"leia", t, re.I):
        return []
    probs = []
    low = t.lower()
    if "tool router" not in low:
        probs.append("mentions Leia but does not say 'tool router'")
    if "full schema" not in low:
        probs.append("mentions Leia but does not say 'full schema'")
    scrub = re.sub(re.escape(LEIA_NEGATION), lambda m: " " * len(m.group(0)), t, flags=re.I)
    hits = []
    for m in re.finditer(r"leia", scrub, re.I):
        win = scrub[max(0, m.start() - 200): m.end() + 200]
        for bad, rx in (("file", r"\bfiles?\b"), ("command access", r"command access"), ("command tool", r"command tools?\b"), ("shell", r"\bshells?\b")):
            if re.search(rx, win, re.I) and bad not in hits:
                hits.append(bad)
    if hits:
        probs.append("banned near 'leia' (within 200 chars): " + ", ".join(hits))
    return probs


def leia_scope_problems(htm):
    """Whole document: each <section> that mentions Leia is checked on its own; documents without sections are checked whole."""
    secs = sections_of(htm)
    if not secs:
        return leia_meaning_problems(htm)
    out = []
    for s in secs:
        for p in leia_meaning_problems(s["block"]):
            out.append("section %s: %s" % (s["id"] or "?", p))
    return out


def _corpus(extra=""):
    parts = [extra]
    for p in sorted(glob.glob(H + "server/src/*.rs")) + [H + "horizon.json"]:
        try:
            parts.append(open(p, encoding="utf-8", errors="replace").read())
        except OSError:
            pass
    try:
        parts.append(open(H + "media/horizon-help.html", encoding="utf-8", errors="replace").read())
    except OSError:
        pass
    try:
        parts.append(", ".join(json.loads(open(H + "horizon.json").read()).get("mcp_allowed_tools") or []))
    except Exception:
        pass
    return "\n".join(parts)


CLAIM_STOP = set("the a an is are was were be been of to in on for and or with by as at from that this it its it's their there these those which who whom what when where how not no only one any all each every can could will would should may might must does do did has have had into than then also more most such very just about over under between per via you your we our they them he she her his i me my if so but because while until before after both same other another new old use uses used using make makes made get gets got give gives given show shows shown see sees seen say says said call calls called let lets put puts set sets".split())


def validate_intent(raw, sid, extra_sources=""):
    """Script-side VALIDATE of an INTENT reply. Returns (ok, intent_obj, failed_claims)."""
    t = (raw or "").strip()
    if not (t.startswith("{") and t.endswith("}")):
        return False, None, ["intent reply is not bare JSON starting with { and ending with }"]
    try:
        obj = json.loads(t)
    except Exception as e:
        return False, None, ["intent JSON invalid: %s" % repr(e)[:80]]
    if not isinstance(obj, dict) or not isinstance(obj.get("changes"), list) or not obj["changes"]:
        return False, obj, ["intent has no 'changes' list"]
    failed = []
    if sid and obj.get("section") not in (sid, None):
        failed.append("intent section %r is not %r" % (obj.get("section"), sid))
    corpus = _corpus(extra_sources)
    corpus_low = corpus.lower()
    try:
        allowed = json.loads(open(H + "horizon.json").read()).get("mcp_allowed_tools") or []
    except Exception:
        allowed = []
    claims = []
    for ch in obj["changes"]:
        if isinstance(ch, dict):
            claims += [str(c) for c in (ch.get("claims") or [])]
    for c in claims:
        if not c.strip():
            continue
        why = []
        why += leia_meaning_problems(c) if re.search(r"leia", c, re.I) else []
        for tok in ("localweb__crawl", "localweb__map", "rag__index_docs", "rag__index_text"):
            if tok in c and tok not in allowed:
                why.append("names removed tool " + tok)
        ids = set(re.findall(r"\b[A-Za-z][A-Za-z0-9_]*(?:__[A-Za-z0-9_]+)+\b|/horizon/[a-z_/]+|\bX-Horizon-[A-Za-z-]+|\bhorizon_[a-z_]+\b|\b[a-z_]+\.(?:rs|txt|json|md|html|js|css)\b", c))
        missing = [x for x in sorted(ids) if x.lower() not in corpus_low]
        if missing:
            why.append("identifier with no source match: " + ", ".join(missing))
        words = [w for w in re.findall(r"[a-z][a-z\-]{3,}", c.lower()) if w not in CLAIM_STOP]
        if words:
            found = [w for w in words if w in corpus_low]
            if len(found) / len(words) < 0.6:
                why.append("no source match for most words (%d/%d found in live code, horizon.json, wiki or summary)" % (len(found), len(words)))
        if why:
            failed.append("%r: %s" % (c[:160], "; ".join(why)))
    return (not failed), obj, failed
# ==== HD-LEIADEF END ====

# ================================================================ hd-leiawiki additions
import hashlib
TSW2 = STAMP + "-leiawiki"
EXTRA_BAN = [("attaches tools", r"attaches tools"), ("attaches localweb__search", r"attaches\s+(<code>)?localweb__search")]


def leia_extra_problems(text):
    t = text
    if not re.search(r"leia", plain(t), re.I):
        return []
    hits = []
    for m in re.finditer(r"leia", t, re.I):
        win = t[max(0, m.start() - 200): m.end() + 200]
        for name, rx in EXTRA_BAN:
            if re.search(rx, win, re.I) and name not in hits:
                hits.append(name)
    return ["banned near 'leia': " + ", ".join(hits)] if hits else []


def all_leia_problems(htm):
    out = []
    for s in sections_of(htm):
        for p in leia_meaning_problems(s["block"]) + leia_extra_problems(s["block"]):
            out.append("section %s: %s" % (s["id"] or "?", p))
    return out


STRICT_W = (
    "You output ONLY the updated HTML section(s). Your reply must start with '<section' and end with '</section>'. "
    "No plan, no preamble, no commentary, no markdown fences, no thinking or reasoning, no text before or after the section(s). "
    "Keep the existing markup, ids, h2 text and CSS classes exactly; add no new tags except <strong> and no new classes. "
    "Change only the sentences that mention Leia; keep every other sentence word for word. Plain factual tone, short sentences. "
    "Wrap tool names, paths, endpoints, headers, fields and config keys in <code>. Do not invent facts. "
    + LEIA_RULE + " Rewrite every sentence that mentions Leia so it states this definition (you may split it into short sentences, "
    "and you may keep a following clause about the WORKFLOW routing map). Near any mention of Leia (within 200 characters) never write "
    "'attaches tools', 'attaches localweb__search', 'file', 'command access', 'command tool' or 'shell', except the exact phrase "
    "'not a file tool or a command tool'. " + DOC_GATE)

WORKFLOW_CLAUSE = " When an Archify workflow is selected, its markdown export is attached as the WORKFLOW routing map."


def ask_qwen(system, user, max_tokens=12000, timeout=330):
    omlx = os.environ.get("HD_OMLX", "http://<STUDIO_LAN_IP>:8000/v1/chat/completions")
    base = {"model": QWEN, "temperature": 0.2, "top_p": 0.8, "max_tokens": max_tokens, "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    t0 = time.time(); last = None
    for think_off in (True, False):
        pl = dict(base)
        if think_off:
            pl["chat_template_kwargs"] = {"enable_thinking": False}
            pl["enable_thinking"] = False
        req = urllib.request.Request(omlx, data=json.dumps(pl).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as f:
                d = json.loads(f.read().decode("utf-8", "replace"))
            msg = (d.get("choices") or [{}])[0].get("message") or {}
            return {"raw": msg.get("content") or "", "sec": time.time() - t0}
        except urllib.error.HTTPError as e:
            last = "HTTP %s %s" % (e.code, e.read()[:200].decode("utf-8", "replace"))
            if e.code not in (400, 422):
                break
        except Exception as e:
            last = repr(e)[:200]; break
    return {"raw": "", "error": last, "sec": time.time() - t0}


def structure_problems(raw, sid, orig):
    p = []
    if not raw.lstrip().startswith("<section"):
        p.append("does not start with <section")
    if not raw.rstrip().endswith("</section>"):
        p.append("does not end with </section>")
    if chr(96)*3 in raw:
        p.append("markdown fence")
    if re.search(r"<think|</think|<thinking|reasoning_content", raw, re.I):
        p.append("thinking markers")
    ss = sections_of(raw)
    if len(ss) != 1 or raw.lower().count("<section") != 1:
        p.append("must contain exactly one <section>")
    elif ss[0]["id"] != sid:
        p.append("section id %r is not %r" % (ss[0]["id"], sid))
    tags_o = set(re.findall(r"<\s*([a-zA-Z0-9]+)", orig)); tags_n = set(re.findall(r"<\s*([a-zA-Z0-9]+)", raw))
    if tags_n - tags_o - {"strong"}:
        p.append("new tags: %s" % sorted(tags_n - tags_o - {"strong"}))
    return p


KEEP_FACTS = ["one-line TOOLS catalog", "always attached", "stay attached", "routing map", "X-Horizon-Workflow", "horizon_workflow", "mcp_allowed_tools", "Grok still gets full schemas"]


def kept_facts(orig, new):
    po, pn = plain(orig), plain(new)
    return [f for f in KEEP_FACTS if f in po and f not in pn]


def sentences_with_leia(block):
    out = []
    for m in re.finditer(r"<p\b[^>]*>.*?</p>|<li\b[^>]*>.*?</li>|<dt\b[^>]*>.*?</dd>", block, re.S | re.I):
        if re.search(r"leia", m.group(0), re.I):
            out.append(m.group(0).strip())
    return out


# ================================================================ quickref deterministic fix, qwen rewrite, verify, coverage
NEW_LEIA_SENT = ("<code>horizon__leia</code> (Leia) is Horizon's on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches "
                 "a tool's full schema only when that tool is picked. She is not a file tool or a command tool." + WORKFLOW_CLAUSE)


def split_sentences(block):
    """Return (start, end) spans of sentences in an HTML block (split on '. ' outside tags)."""
    spans = []; start = 0; in_tag = False
    i = 0
    while i < len(block):
        c = block[i]
        if c == "<":
            in_tag = True
        elif c == ">":
            in_tag = False
        elif c == "." and not in_tag and (i + 1 == len(block) or block[i + 1] in " \n\t<"):
            spans.append((start, i + 1)); start = i + 1
        i += 1
    if start < len(block):
        spans.append((start, len(block)))
    return spans


def quickref_fix(wiki):
    secs = [s for s in sections_of(wiki) if s["id"] == "quickref"]
    if not secs:
        return wiki, "quickref section not found", None
    q = secs[0]
    blk = q["block"]
    for a, b in split_sentences(blk):
        sent = blk[a:b]
        if re.search(r"leia", sent, re.I) and re.search(r"attaches tools", sent, re.I):
            lead = sent[: len(sent) - len(sent.lstrip())]
            newblk = blk[:a] + lead + NEW_LEIA_SENT + blk[b:]
            return wiki[: q["start"]] + newblk + wiki[q["end"]:], "replaced quickref Leia sentence", sent.strip()
    # already correct?
    if not leia_meaning_problems(blk) and not leia_extra_problems(blk):
        return wiki, "quickref Leia sentence already correct; unchanged", None
    return wiki, "quickref: wrong Leia sentence not found by pattern", None


def gate_log(*a):
    say(*a)


def rewrite_section(wiki, sid):
    """Two-call gate for one section. Returns (new_block or None, status)."""
    secs = [s for s in sections_of(wiki) if s["id"] == sid]
    if not secs:
        return None, "section missing"
    orig = secs[0]["block"]
    leia_sum = "LEIA DEFINITION (fixed): " + LEIA_DEF
    intent_user = ("Section id: %s\nTask: rewrite only the sentences in this section that mention Leia so every Leia mention uses the fixed Leia definition. "
                   "Keep all other facts intact (the catalog, localweb__search always attached, loaded tools stay attached, WORKFLOW routing map, X-Horizon-Workflow).\n%s\n\nORIGINAL SECTION:\n%s"
                   % (sid, leia_sum, orig))
    intent = ask_qwen(INTENT_SYSTEM, intent_user, max_tokens=3000)
    ok, obj, failed = validate_intent(intent.get("raw", ""), sid, extra_sources=leia_sum)
    if intent.get("error"):
        ok = False; failed = ["intent call error: " + intent["error"]]
    gate_log("GATE %s INTENT: %s" % (sid, (intent.get("raw") or "").strip()[:600].replace("\n", " ")))
    if not ok:
        gate_log("GATE %s VALIDATE: FAIL -> GATE STOP (writes nothing): %s" % (sid, "; ".join(failed)[:800]))
        return None, "GATE STOP"
    gate_log("GATE %s VALIDATE: PASS (intent claims checked against live code, horizon.json, wiki)" % sid)
    reason = ""
    for attempt in (1, 2, 3):
        user = ("Section id: %s\nVALIDATED INTENT:\n%s\n\n%s\n\nORIGINAL SECTION:\n%s%s"
                % (sid, json.dumps(obj, ensure_ascii=False), leia_sum, orig,
                   ("\n\nPREVIOUS ATTEMPT REJECTED: " + reason + "\nFix exactly that.") if reason else ""))
        ex = ask_qwen(STRICT_W, user)
        raw = (ex.get("raw") or "").strip()
        probs = structure_problems(raw, sid, orig)
        if not probs:
            probs += leia_meaning_problems(raw) + leia_extra_problems(raw)
            kf = kept_facts(orig, raw)
            if kf:
                probs.append("dropped facts: " + ", ".join(kf))
        if not probs and not re.search(r"leia", raw, re.I):
            probs.append("Leia mention removed")
        gate_log("GATE %s EXECUTE attempt %d: %s (%.0fs)" % (sid, attempt, "PASS" if not probs else "REJECT: " + "; ".join(probs)[:500], ex.get("sec", 0)))
        if not probs:
            return sections_of(raw)[0]["block"], "applied"
        reason = "; ".join(probs)[:600]
    return None, "EXECUTE rejected 3 times: " + reason


def h(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:12]


def section_hashes(htm):
    d = {}
    n = {}
    for s in sections_of(htm):
        k = s["id"] or "?"
        n[k] = n.get(k, 0) + 1
        if n[k] > 1:
            k = "%s#%d" % (k, n[k])
        d[k] = h(s["block"])
    return d


def drift_mismatches(wiki):
    low = wiki.lower()
    try:
        cfg = json.loads(rd("horizon.json"))
    except Exception:
        cfg = {}
    allowed = cfg.get("mcp_allowed_tools") or []
    main = rd("server/src/main.rs")
    page = rd("rendered/chat.html")
    mism = []

    def need(topic, token, why):
        if token.lower() not in low:
            mism.append(f"[{topic}] wiki never mentions {token!r}: {why}")
    need("Leia", "horizon__leia", "the trim router is in mcp_allowed_tools")
    need("Leia", "catalog", "Qwen gets a one-line TOOLS catalog, not full schemas")
    if not re.search(r"localweb__search[^.]{0,200}(always|every request|first turn)", wiki, re.I):
        mism.append("[Leia] wiki does not say localweb__search is always attached with its full schema")
    if not re.search(r"grok[^.]{0,200}full schema", wiki, re.I):
        mism.append("[Leia] wiki does not say Grok still gets full schemas")
    need("Archify", "archify__render", "native tool in diagram.rs")
    need("Archify", "diagram.rs", "native tool source")
    for topic, tok in [("Prompt switcher", "/horizon/prompts"), ("Prompt switcher", "horizon_prompt"), ("Prompt switcher", "X-Horizon-Prompt"),
                       ("Archify tab", "/horizon/workflows"), ("Archify tab", "horizon_workflow"), ("Archify tab", "X-Horizon-Workflow")]:
        need(topic, tok, "chain1 addition")
    if not re.search(r"archify-[^ ]*\.md|markdown export", wiki, re.I):
        mism.append("[Archify tab] wiki does not mention the media/archify-<id>.md exports")
    if "tools strip" not in low and "tools panel" not in low:
        need("UI", "hz-tools-panel", "the olive Tools strip")
    for t in allowed:
        need("Allowlist", t, "in mcp_allowed_tools")
    for t in sorted(set(re.findall(r"\b[a-z]+__[a-z_]+\b", wiki))):
        if t not in allowed and not t.startswith("hz__x"):
            mism.append(f"[Allowlist] wiki mentions {t} but it is not in mcp_allowed_tools")
    m = re.search(r"TOOL_TIMEOUT_MS:\s*(\d+)", page)
    tt = int(m.group(1)) if m else None
    if tt and not re.search(r"\b(%d|%d ?s|%d seconds)\b" % (tt, tt // 1000, tt // 1000), wiki):
        mism.append(f"[Timeouts] page TOOL_TIMEOUT_MS is {tt} ms")
    for r in sorted(set(re.findall(r'\("(?:GET|POST)", "(/[^"]+)"\)', main))):
        if r.lower() not in low:
            mism.append(f"[Endpoints] {r} is served but not in the wiki")
    for c in ["/new", "/help", "/diagram", "/image", "/video"]:
        if c not in wiki:
            mism.append(f"[Slash commands] {c} works but is not in the wiki")
    return mism


# ================================================================ coverage (read-only)
COVERAGE = [
    ("prompt switcher", [r"prompt switcher", r"MODEL // PROMPT", r"switch(es|ing)? (the )?prompt", r"X-Horizon-Prompt", r"horizon_prompt"]),
    ("Archify workflow row", [r"archify (workflow )?(row|tab)", r"workflow (row|tab)", r"Archify tab", r"/horizon/workflows"]),
    ("olive Tools menu (emoji rows, Context/Commands groups)", [r"olive", r"emoji", r"\bContext\b.{0,80}\bCommands\b|\bCommands\b.{0,80}\bContext\b", r"tools (menu|strip|panel)"]),
    ("context meter (32768 yellow / 40960 red, /new resets)", [r"context meter", r"ctx meter", r"32,?768", r"40,?960"]),
    ("input bar at the top", [r"input bar", r"composer", r"top of the (chat|page)"]),
    ("slash commands", [r"slash command", r"/(new|help|diagram|image|video)"]),
]


def coverage_report(wiki):
    say("\n== COVERAGE (read-only)")
    secs = sections_of(wiki)
    for name, pats in COVERAGE:
        found = []
        for s in secs:
            txt = plain(s["block"])
            hits = [p for p in pats if re.search(p, txt, re.I)]
            if hits:
                found.append((s["id"], len(hits), txt))
        if not found:
            say("  %s: ABSENT" % name)
            continue
        found.sort(key=lambda x: -x[1])
        sid, nh, txt = found[0]
        # quote one sentence matching the first matching pattern
        quote = ""
        for sent in re.split(r"(?<=[.!?])\s+", txt):
            if any(re.search(p, sent, re.I) for p in pats):
                quote = sent[:300]; break
        say("  %s: COVERED in section %s (%d/%d signals) | quote: %s" % (name, sid, nh, len(pats), quote))
        if len(found) > 1:
            say("      also in: " + ", ".join(f[0] for f in found[1:6]))
    say("  -- flags")
    flags = []
    for pat, lab in [(r"\bTODO\b", "TODO"), (r"\bTBD\b", "TBD"), (r"coming soon", "coming soon"), (r"planned", "planned"), (r"will be added", "will be added"), (r"placeholder", "placeholder")]:
        for m in re.finditer(pat, plain(wiki), re.I):
            flags.append("planning text (%s): ...%s..." % (lab, plain(wiki)[max(0, m.start() - 80): m.end() + 80]))
    from html.parser import HTMLParser
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
    stack = []; errs = []

    class P(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag not in VOID:
                stack.append(tag)
        def handle_endtag(self, tag):
            if tag in VOID:
                return
            if stack and stack[-1] == tag:
                stack.pop()
            else:
                errs.append("unexpected </%s> (open: %s)" % (tag, stack[-1] if stack else "none"))
                if tag in stack:
                    while stack and stack.pop() != tag:
                        pass
    P().feed(wiki)
    if stack:
        errs.append("unclosed tags: " + ", ".join(stack[-5:]))
    flags += ["broken HTML: " + e for e in errs[:8]]
    try:
        allowed = json.loads(rd("horizon.json")).get("mcp_allowed_tools") or []
    except Exception:
        allowed = []
    for t in sorted(set(re.findall(r"\b[a-z]+__[a-z_]+\b", plain(wiki)))):
        if t not in allowed and not t.startswith("hz__x"):
            flags.append("stale claim: tool %s mentioned but not in mcp_allowed_tools" % t)
    for p in all_leia_problems(wiki):
        flags.append("Leia checker: " + p)
    for f in flags or ["none found"]:
        say("  - " + f)


def main():
    # GUARD: never rewrite the wiki twice. A leiawiki backup newer than 12:45 PT today plus a completed output means a prior run finished.
    prior = [p for p in glob.glob(H + "media/horizon-help.html.bak.*-leiawiki")
             if os.path.getmtime(p) > time.mktime(time.strptime(time.strftime("%Y%m%d") + " 12:45", "%Y%m%d %H:%M"))]
    outp = H + "tools/hd-leiawiki.out"
    if prior and os.path.exists(outp):
        prev = open(outp, encoding="utf-8", errors="replace").read()
        if "END " in prev and "overall" in prev:
            print("GUARD: prior hd-leiawiki run completed (backup %s). Printing prior result; wiki NOT rewritten." % ", ".join(os.path.basename(p) for p in prior))
            print(prev)
            return
    try:
        _main_inner()
    except BaseException as e:
        import traceback
        say("CRASH: " + repr(e)); say(traceback.format_exc()[-1500:])
        try:
            for r in RB:
                if "-leiawiki" in r:
                    rc,o=sh(r); say("crash restore:", r, "rc", rc)
        except Exception as e2:
            say("crash restore failed", repr(e2))

def _main_inner():
    global OUT
    OUT = open(H + "tools/hd-leiawiki.out", "w", encoding="utf-8")
    say("START hd-leiawiki", now())
    W = "media/horizon-help.html"
    before = rd(W)
    bk = backup(W, TSW2)
    say("BACKUP:", bk)
    if not bk:
        say("BACKUP FAILED - stopping, nothing written"); return
    RB.append("cp -a %s%s %s%s" % (H, bk, H, W))
    hb = section_hashes(before)
    say("sections before:", ", ".join(hb))

    # 3) quickref deterministic
    mid, qmsg, oldsent = quickref_fix(before)
    say("\n== QUICKREF (deterministic, no Qwen):", qmsg)
    if oldsent:
        say("  old sentence:", oldsent)
        say("  new sentence:", NEW_LEIA_SENT)

    # 2) qwen compare + tools
    say("\n== QWEN REWRITES (compare, tools)")
    cur = mid
    status = {}
    for sid in ("compare", "tools"):
        nb, st = rewrite_section(cur, sid)
        status[sid] = st
        if nb is not None:
            s0 = [s for s in sections_of(cur) if s["id"] == sid][0]
            cur = cur[: s0["start"]] + nb + cur[s0["end"]:]
    say("section status:", status)

    changed = cur != before
    if changed:
        wr(W, cur)

    # 4) hashes
    after = rd(W)
    ha = section_hashes(after)
    say("\n== PER-SECTION HASH CHECK (before -> after)")
    allowed_change = {"compare", "tools", "quickref"}
    hash_ok = True
    for k in hb:
        same = hb[k] == ha.get(k)
        tag = "identical" if same else "CHANGED"
        if not same and k not in allowed_change:
            hash_ok = False; tag = "CHANGED (NOT ALLOWED)"
        say("  %-16s %s -> %s  %s" % (k, hb[k], ha.get(k), tag))
    for k in ha:
        if k not in hb:
            hash_ok = False; say("  new section", k)
    # outside-section bytes
    def outside(htm):
        out = []; pos = 0
        for s in sections_of(htm):
            out.append(htm[pos:s["start"]]); pos = s["end"]
        out.append(htm[pos:]); return "".join(out)
    out_same = outside(before) == outside(after)
    say("  bytes outside <section> blocks identical:", out_same)
    hash_ok = hash_ok and out_same

    # 5) double-verify
    say("\n== DOUBLE-VERIFY")
    s_code, served = call("/horizon/help")
    dv = []
    dv.append(("/horizon/help returns 200", s_code == 200))
    dv.append(("served /horizon/help equals file on disk", served == after))
    chk_file = all_leia_problems(after)
    chk_served = all_leia_problems(served)
    dv.append(("whole-wiki Leia checker passes on file (all sections)", not chk_file))
    dv.append(("whole-wiki Leia checker passes on served page", not chk_served))
    mm = drift_mismatches(after)
    dv.append(("drift 0 of 19", len(mm) == 0))
    dv.append(("per-section hash check: only compare/tools/quickref changed", hash_ok))
    dv.append(("compare rewritten by Qwen", status.get("compare") == "applied"))
    dv.append(("tools rewritten by Qwen", status.get("tools") == "applied"))
    dv.append(("quickref Leia sentence fixed or already correct", qmsg.startswith("replaced") or "already correct" in qmsg))
    for n, ok in dv:
        say(("  PASS " if ok else "  FAIL ") + n)
    for p in chk_file:
        say("    checker: " + p)
    say("  drift mismatches: %d" % len(mm))
    for x in mm:
        say("    - " + x)
    allok = all(ok for _, ok in dv)
    if not allok:
        sh("cp -a '%s' '%s'" % (bk, W))
        restored = rd(W) == before
        say("DOUBLE-VERIFY FAILED -> restored backup %s (byte-identical to start: %s)" % (bk, restored))
    else:
        say("DOUBLE-VERIFY PASS; wiki kept")

    final = rd(W)
    say("\n== FINAL LEIA TEXT")
    for sid in ("compare", "tools", "quickref"):
        for s in sections_of(final):
            if s["id"] == sid:
                say("-- section", sid)
                for x in sentences_with_leia(s["block"]):
                    say("  " + x)
    coverage_report(final)
    say("\nROLLBACK:", "; ".join(RB))
    say("END", now(), "| overall", "PASS" if allok else "FAIL (restored)")


if __name__ == "__main__":
    main()
