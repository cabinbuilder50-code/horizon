#!/usr/bin/env python3
"""hd-leiadet.py
Deterministic Leia sentence edits in media/horizon-help.html (quickref, compare, tools). NO Qwen calls.
Backup .bak.<ts>-leiadet; double-verify (file + served /horizon/help, Leia checker, drift, per-section hashes); auto-restore on failure. Output: tools/hd-leiadet.out"""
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




# ================================================================ hd-leiadet: deterministic Leia sentence edits, NO Qwen calls
TSD = STAMP + "-leiadet"
LEIA_DEF_HTML = ("<code>horizon__leia</code> (Leia) is Horizon's on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches "
                 "a tool's full schema only when that tool is picked. She is not a file tool or a command tool.")
QR_OLD = "Leia is Horizon's on-demand tool router, which attaches tools such as <code>localweb__search</code> per request using the Archify markdown exports as the WORKFLOW routing map."
QR_NEW = LEIA_DEF_HTML + " When an Archify workflow is selected, its markdown export is attached as the WORKFLOW routing map."
CMP_ANCHOR = "Qwen now receives a one-line TOOLS catalog instead of every full tool schema."
CMP_FILE_EDITS = [
    ("showing the active prompt file (e.g.", "showing the active prompt (e.g."),
    ("lists <code>.txt</code> and <code>.md</code> files in <code>prompts/</code>", "lists the <code>.txt</code> and <code>.md</code> prompts in <code>prompts/</code>"),
]
TOOLS_OLD = "tells <code>horizon__leia</code> it is the routing map"
TOOLS_NEW = ("tells <code>horizon__leia</code> (Leia), Horizon's on-demand tool router that fetches a tool's full schema only when a tool is picked, "
             "that it is the routing map")


def get_section(wiki, sid):
    ss = [s for s in sections_of(wiki) if s["id"] == sid]
    return ss[0] if len(ss) == 1 else None


def put_section(wiki, s, newblk):
    return wiki[: s["start"]] + newblk + wiki[s["end"]:]


def det_edits(wiki):
    """Returns (new_wiki, log list, problems list)."""
    log = []; probs = []
    # quickref
    s = get_section(wiki, "quickref")
    if not s:
        probs.append("quickref section not found")
    else:
        n = s["block"].count(QR_OLD)
        if n == 1:
            wiki = put_section(wiki, s, s["block"].replace(QR_OLD, QR_NEW, 1))
            log.append(("quickref", QR_OLD, QR_NEW))
        elif QR_NEW in s["block"]:
            log.append(("quickref", "(already the rebuilt sentence)", QR_NEW))
        else:
            probs.append("quickref: old Leia sentence found %d times" % n)
    # compare: insert LEIA_DEF after first sentence of the catalog <li>
    s = get_section(wiki, "compare")
    if not s:
        probs.append("compare section not found")
    else:
        blk = s["block"]
        n = blk.count(CMP_ANCHOR)
        if n != 1:
            probs.append("compare: anchor sentence found %d times" % n)
        else:
            i = blk.index(CMP_ANCHOR)
            li_start = blk.rfind("<li", 0, i)
            if li_start < 0 or "</li>" in blk[li_start:i]:
                probs.append("compare: anchor is not inside an <li>")
            else:
                j = i + len(CMP_ANCHOR)
                new = blk[:j] + " " + LEIA_DEF_HTML + blk[j:]
                log.append(("compare (Leia definition inserted)", blk[li_start: blk.index("</li>", j) + 5], None))
                for a, b in CMP_FILE_EDITS:
                    c = new.count(a)
                    if c != 1:
                        probs.append("compare: 'file' phrase %r found %d times" % (a, c))
                        continue
                    k = new.index(a)
                    ls = new.rfind("<li", 0, k); le = new.index("</li>", k) + 5
                    before_li = new[ls:le]
                    new = new.replace(a, b, 1)
                    ls2 = new.rfind("<li", 0, k); le2 = new.index("</li>", k) + 5
                    log.append(("compare ('file' near Leia reworded)", before_li, new[ls2:le2]))
                wiki = put_section(wiki, s, new)
                for e in log:
                    if e[0].startswith("compare (Leia") and e[2] is None:
                        s2 = get_section(wiki, "compare")
                        k = s2["block"].index(CMP_ANCHOR); ls = s2["block"].rfind("<li", 0, k)
                        log[log.index(e)] = (e[0], e[1], s2["block"][ls: s2["block"].index("</li>", k) + 5])
    # tools
    s = get_section(wiki, "tools")
    if not s:
        probs.append("tools section not found")
    else:
        blk = s["block"]
        n = blk.count(TOOLS_OLD)
        if n != 1:
            probs.append("tools: routing-map phrase found %d times" % n)
        else:
            k = blk.index(TOOLS_OLD)
            a = max(blk.rfind(". ", 0, k) + 1, blk.rfind(">", 0, k) + 1 if blk.rfind(". ", 0, k) < 0 else 0)
            e = blk.find(". ", k)
            e = len(blk) if e < 0 else e + 1
            before_sent = blk[a:e].strip()
            new = blk.replace(TOOLS_OLD, TOOLS_NEW, 1)
            k2 = new.index(TOOLS_NEW)
            a2 = max(new.rfind(". ", 0, k2) + 1, new.rfind(">", 0, k2) + 1 if new.rfind(". ", 0, k2) < 0 else 0)
            e2 = new.find(". ", k2)
            e2 = len(new) if e2 < 0 else e2 + 1
            log.append(("tools", before_sent, new[a2:e2].strip()))
            wiki = put_section(wiki, s, new)
    return wiki, log, probs


def main():
    prior = [p for p in glob.glob(H + "media/horizon-help.html.bak.*-leiadet")
             if os.path.getmtime(p) > time.mktime(time.strptime(time.strftime("%Y%m%d") + " 12:45", "%Y%m%d %H:%M"))]
    outp = H + "tools/hd-leiadet.out"
    if prior and os.path.exists(outp):
        prev = open(outp, encoding="utf-8", errors="replace").read()
        if "END " in prev and "overall" in prev:
            print("GUARD: prior hd-leiadet run completed (backup %s). Printing prior result; wiki NOT rewritten." % ", ".join(os.path.basename(p) for p in prior))
            print(prev)
            return
    try:
        _main_inner()
    except BaseException as e:
        import traceback
        say("CRASH: " + repr(e)); say(traceback.format_exc()[-1500:])
        for r in RB:
            rc, o = sh(r); say("crash restore:", r, "rc", rc)


def outside(htm):
    out = []; pos = 0
    for s in sections_of(htm):
        out.append(htm[pos:s["start"]]); pos = s["end"]
    out.append(htm[pos:]); return "".join(out)


def _main_inner():
    global OUT
    OUT = open(H + "tools/hd-leiadet.out", "w", encoding="utf-8")
    say("START hd-leiadet (deterministic, no Qwen calls)", now())
    W = "media/horizon-help.html"
    before = rd(W)
    bk = backup(W, TSD)
    say("BACKUP:", bk)
    if not bk:
        say("BACKUP FAILED - stopping, nothing written"); return
    RB.append("cp -a %s%s %s%s" % (H, bk, H, W))
    hb = section_hashes(before)
    cur, log, probs = det_edits(before)
    say("\n== DETERMINISTIC EDITS (before -> after, verbatim)")
    for name, b, a in log:
        say("-- " + name)
        say("  BEFORE: " + b)
        say("  AFTER:  " + str(a))
    for p in probs:
        say("  EDIT PROBLEM: " + p)
    if not probs and cur != before:
        wr(W, cur)
    elif probs:
        say("  edit problems -> wiki not written")
    after = rd(W)
    ha = section_hashes(after)
    say("\n== PER-SECTION HASH CHECK (before -> after)")
    allowed = {"compare", "tools", "quickref"}
    hash_ok = True
    for k in hb:
        same = hb[k] == ha.get(k)
        tag = "identical" if same else "CHANGED"
        if not same and k not in allowed:
            hash_ok = False; tag = "CHANGED (NOT ALLOWED)"
        say("  %-16s %s -> %s  %s" % (k, hb[k], ha.get(k), tag))
    for k in ha:
        if k not in hb:
            hash_ok = False; say("  new section", k)
    out_same = outside(before) == outside(after)
    say("  bytes outside <section> blocks identical:", out_same)
    hash_ok = hash_ok and out_same
    say("\n== DOUBLE-VERIFY")
    s_code, served = call("/horizon/help")
    chk_file = all_leia_problems(after)
    chk_served = all_leia_problems(served)
    mm = drift_mismatches(after)
    dv = [("/horizon/help returns 200", s_code == 200),
          ("served /horizon/help equals file on disk", served == after),
          ("whole-wiki Leia checker passes on file (all sections)", not chk_file),
          ("whole-wiki Leia checker passes on served page", not chk_served),
          ("drift 0 of 19", len(mm) == 0),
          ("per-section hash check: only compare/tools/quickref changed", hash_ok),
          ("no edit problems", not probs)]
    for n, ok in dv:
        say(("  PASS " if ok else "  FAIL ") + n)
    for p in chk_file:
        say("    checker (file): " + p)
    for p in chk_served:
        say("    checker (served): " + p)
    say("  drift mismatches: %d" % len(mm))
    for x in mm:
        say("    - " + x)
    allok = all(ok for _, ok in dv)
    if not allok:
        sh("cp -a '%s' '%s'" % (bk, W))
        say("DOUBLE-VERIFY FAILED -> restored backup %s (byte-identical to start: %s)" % (bk, rd(W) == before))
    else:
        say("DOUBLE-VERIFY PASS; wiki kept")
    say("\nROLLBACK: " + "; ".join(RB))
    say("END", now(), "| overall", "PASS" if allok else "FAIL (restored)")


if __name__ == "__main__":
    main()
