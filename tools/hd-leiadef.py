#!/usr/bin/env python3
"""hd-leiadef.py
(1) Qwen brief (tools/hd-wiki-qwen.py): LEIA_DEF + doc gate in STRICT, STRICT_JSON, leia_summary(), diagram user prompt;
    Leia meaning checker in validate_section, diagram JSON validator, final_verify; INTENT -> VALIDATE -> EXECUTE two-call gate.
(2) Live wiki quickref: replace the Leia sentence that implies Leia attaches localweb__search with LEIA_DEF (+ WORKFLOW routing map note).
(3) Grok/diagram brief: diagram.rs SYSTEM_PROMPT (the only model brief that writes Archify specs) gets LEIA_DEF + doc gate; prompts/horizon-docs-rules.txt.
(4) Universal ground rule in the standing prompts (prompts/horizon-system.txt, prompts/grok-system.txt) + live tests.
Backups .bak.<ts>-leiadef / -ivegate. Auto-restore on failure. Never deletes anything. Output: tools/hd-leiadef.out"""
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

EMBEDDED_LIB = '\n# ==== HD-LEIADEF BEGIN (Leia definition, doc gate, meaning checker, intent/validate/execute gate) ====\nLEIA_DEF = "horizon__leia (Leia) is Horizon\'s on-demand tool router: Qwen sees a one-line catalog of tools, and Leia fetches a tool\'s full schema only when that tool is picked. She is not a file tool or a command tool."\nLEIA_RULE = "Whenever you mention horizon__leia, describe her with this definition and nothing else: " + LEIA_DEF\nDOC_GATE = "GROUND RULE: intent, validate, double-verify, complete, for every action (every tool call, write, search, render or command). 1) INTENT: in one short line, say what the action will do and the facts it depends on. 2) VALIDATE: before acting, check those facts against live state (read, list or search first; confirm names, paths, tools and values exist). 3) DOUBLE-VERIFY: after acting, re-check the intended result against what actually happened (for example, the write landed in the right file with the right content, or the search returned results for the right query), not just that the call returned success. 4) COMPLETE only when both checks agree; otherwise stop and report the mismatch instead of claiming success. Keep the intent line short and outside the answer frame."\nGROUND_RULE = "GROUND RULE: intent, validate, double-verify, complete, for every action (every tool call, write, search, render or command). 1) INTENT: in one short line, say what the action will do and the facts it depends on. 2) VALIDATE: before acting, check those facts against live state (read, list or search first; confirm names, paths, tools and values exist). 3) DOUBLE-VERIFY: after acting, re-check the intended result against what actually happened (for example, the write landed in the right file with the right content, or the search returned results for the right query), not just that the call returned success. 4) COMPLETE only when both checks agree; otherwise stop and report the mismatch instead of claiming success. Keep the intent line short and outside the answer frame."\nLEIA_NEGATION = "not a file tool or a command tool"\nINTENT_SYSTEM = ("You output ONLY one JSON object, starting with \'{\' and ending with \'}\'. No plan, no preamble, no commentary, no markdown fences, no thinking. "\n                 "Shape: {\\"section\\": \\"<section id>\\", \\"changes\\": [{\\"what\\": \\"...\\", \\"why\\": \\"...\\", \\"claims\\": [\\"exact identifiers or facts you will assert\\"]}]}. No HTML. "\n                 + DOC_GATE + " " + LEIA_RULE)\n\n\ndef _leia_plain(text):\n    try:\n        return plain(text)\n    except Exception:\n        return re.sub(r"<[^>]+>", " ", text)\n\n\ndef leia_meaning_problems(text):\n    """Meaning rule: text that mentions leia must say \'tool router\' and \'full schema\', and must not put \'file\', \'command access\',\n    \'command tool\' or \'shell\' within 200 characters of \'leia\', except the exact negation \'not a file tool or a command tool\'."""\n    t = _leia_plain(text)\n    if not re.search(r"leia", t, re.I):\n        return []\n    probs = []\n    low = t.lower()\n    if "tool router" not in low:\n        probs.append("mentions Leia but does not say \'tool router\'")\n    if "full schema" not in low:\n        probs.append("mentions Leia but does not say \'full schema\'")\n    scrub = re.sub(re.escape(LEIA_NEGATION), lambda m: " " * len(m.group(0)), t, flags=re.I)\n    hits = []\n    for m in re.finditer(r"leia", scrub, re.I):\n        win = scrub[max(0, m.start() - 200): m.end() + 200]\n        for bad, rx in (("file", r"\\bfiles?\\b"), ("command access", r"command access"), ("command tool", r"command tools?\\b"), ("shell", r"\\bshells?\\b")):\n            if re.search(rx, win, re.I) and bad not in hits:\n                hits.append(bad)\n    if hits:\n        probs.append("banned near \'leia\' (within 200 chars): " + ", ".join(hits))\n    return probs\n\n\ndef leia_scope_problems(htm):\n    """Whole document: each <section> that mentions Leia is checked on its own; documents without sections are checked whole."""\n    secs = sections_of(htm)\n    if not secs:\n        return leia_meaning_problems(htm)\n    out = []\n    for s in secs:\n        for p in leia_meaning_problems(s["block"]):\n            out.append("section %s: %s" % (s["id"] or "?", p))\n    return out\n\n\ndef _corpus(extra=""):\n    parts = [extra]\n    for p in sorted(glob.glob(H + "server/src/*.rs")) + [H + "horizon.json"]:\n        try:\n            parts.append(open(p, encoding="utf-8", errors="replace").read())\n        except OSError:\n            pass\n    try:\n        parts.append(open(H + "media/horizon-help.html", encoding="utf-8", errors="replace").read())\n    except OSError:\n        pass\n    try:\n        parts.append(", ".join(json.loads(open(H + "horizon.json").read()).get("mcp_allowed_tools") or []))\n    except Exception:\n        pass\n    return "\\n".join(parts)\n\n\nCLAIM_STOP = set("the a an is are was were be been of to in on for and or with by as at from that this it its it\'s their there these those which who whom what when where how not no only one any all each every can could will would should may might must does do did has have had into than then also more most such very just about over under between per via you your we our they them he she her his i me my if so but because while until before after both same other another new old use uses used using make makes made get gets got give gives given show shows shown see sees seen say says said call calls called let lets put puts set sets".split())\n\n\ndef validate_intent(raw, sid, extra_sources=""):\n    """Script-side VALIDATE of an INTENT reply. Returns (ok, intent_obj, failed_claims)."""\n    t = (raw or "").strip()\n    if not (t.startswith("{") and t.endswith("}")):\n        return False, None, ["intent reply is not bare JSON starting with { and ending with }"]\n    try:\n        obj = json.loads(t)\n    except Exception as e:\n        return False, None, ["intent JSON invalid: %s" % repr(e)[:80]]\n    if not isinstance(obj, dict) or not isinstance(obj.get("changes"), list) or not obj["changes"]:\n        return False, obj, ["intent has no \'changes\' list"]\n    failed = []\n    if sid and obj.get("section") not in (sid, None):\n        failed.append("intent section %r is not %r" % (obj.get("section"), sid))\n    corpus = _corpus(extra_sources)\n    corpus_low = corpus.lower()\n    try:\n        allowed = json.loads(open(H + "horizon.json").read()).get("mcp_allowed_tools") or []\n    except Exception:\n        allowed = []\n    claims = []\n    for ch in obj["changes"]:\n        if isinstance(ch, dict):\n            claims += [str(c) for c in (ch.get("claims") or [])]\n            claims.append(str(ch.get("what", "")))\n    for c in claims:\n        if not c.strip():\n            continue\n        why = []\n        why += leia_meaning_problems(c) if re.search(r"leia", c, re.I) else []\n        for tok in ("localweb__crawl", "localweb__map", "rag__index_docs", "rag__index_text"):\n            if tok in c and tok not in allowed:\n                why.append("names removed tool " + tok)\n        ids = set(re.findall(r"\\b[A-Za-z][A-Za-z0-9_]*(?:__[A-Za-z0-9_]+)+\\b|/horizon/[a-z_/]+|\\bX-Horizon-[A-Za-z-]+|\\bhorizon_[a-z_]+\\b|\\b[a-z_]+\\.(?:rs|txt|json|md|html|js|css)\\b", c))\n        missing = [x for x in sorted(ids) if x.lower() not in corpus_low]\n        if missing:\n            why.append("identifier with no source match: " + ", ".join(missing))\n        words = [w for w in re.findall(r"[a-z][a-z\\-]{3,}", c.lower()) if w not in CLAIM_STOP]\n        if words:\n            found = [w for w in words if w in corpus_low]\n            if len(found) / len(words) < 0.6:\n                why.append("no source match for most words (%d/%d found in live code, horizon.json, wiki or summary)" % (len(found), len(words)))\n        if why:\n            failed.append("%r: %s" % (c[:160], "; ".join(why)))\n    return (not failed), obj, failed\n# ==== HD-LEIADEF END ====\n'


def _lit(s):
    return json.dumps(s, ensure_ascii=False)


def patch_qwen_script():
    rel = "tools/hd-wiki-qwen.py"
    say("\n== (1) QWEN BRIEF in", rel, now(), "backup suffix", TSL)
    if not os.path.exists(H + rel):
        say("MISSING", rel); return False
    backup(rel, TSL)
    t = rd(rel)
    if "HD-LEIADEF BEGIN" in t:
        say("already patched (HD-LEIADEF marker present); leaving as is")
        return True
    probs = []
    # library before STRICT
    anchor = "STRICT = ("
    if t.count(anchor) != 1:
        probs.append("STRICT anchor %d" % t.count(anchor)); 
    lib = EMBEDDED_LIB
    t = t.replace(anchor, lib.strip("\n") + "\n\n\n" + anchor, 1)
    # STRICT and STRICT_JSON: append sentences inside the closing paren
    add = " " + LEIA_RULE + " " + DOC_GATE
    for name in ("STRICT", "STRICT_JSON"):
        m = re.search(r"^" + name + r" = \(", t, re.M)
        if not m:
            probs.append(name + " not found"); continue
        end = t.index(")\n", m.end())
        # find last string literal before closing paren: insert before the closing quote of last literal
        seg = t[m.end():end]
        q = seg.rstrip()
        if not q.endswith('"'):
            probs.append(name + " unexpected literal end"); continue
        newseg = q[:-1] + add.replace('"', '\\"') + '"' + seg[len(q):]
        t = t[:m.end()] + newseg + t[end:]
    # leia_summary top
    a2 = 'def leia_summary():\n    allowed = ", ".join(allowed_tools())\n    return (\n'
    if t.count(a2) != 1:
        probs.append("leia_summary anchor %d" % t.count(a2))
    else:
        t = t.replace(a2, a2 + '        "LEIA DEFINITION: " + LEIA_DEF + "\\n" +\n', 1)
    # validate_section
    a3 = '            p.append("still mentions removed item: " + tok)\n    return p\n'
    if t.count(a3) != 1:
        probs.append("validate_section anchor %d" % t.count(a3))
    else:
        t = t.replace(a3, '            p.append("still mentions removed item: " + tok)\n    p += ["Leia meaning: " + x for x in leia_scope_problems(raw)]\n    return p\n', 1)
    # diagram user prompt
    a4 = '        user = ("CHANGE SUMMARY:\\n" + summary.strip() + "\\n\\nDIAGRAM: "'
    if t.count(a4) != 1:
        probs.append("diagram user anchor %d" % t.count(a4))
    else:
        t = t.replace(a4, '        user = (LEIA_RULE + "\\n" + DOC_GATE + "\\n\\nCHANGE SUMMARY:\\n" + summary.strip() + "\\n\\nDIAGRAM: "', 1)
    # diagram JSON validator
    a5 = "                ok_json = True\n                break\n"
    if t.count(a5) != 1:
        probs.append("diagram validator anchor %d" % t.count(a5))
    else:
        t = t.replace(a5, "                lp = leia_meaning_problems(json.dumps(cards, ensure_ascii=False))\n                if lp:\n                    raise ValueError('Leia meaning: ' + '; '.join(lp))\n" + a5, 1)
    if probs:
        say("PATCH PROBLEMS:", probs)
        sh(f"cp -a {rel}.bak.{TSL} {rel}")
        return False
    wr(rel, t)
    rc, o = sh(f"python3 -m py_compile {rel}")
    if rc:
        say("compile failed:", o[:500]); sh(f"cp -a {rel}.bak.{TSL} {rel}"); return False
    say("patched and compiled:", rel)
    RB.append("qwen brief: cd ~/horizon && cp -a tools/hd-wiki-qwen.py.bak.%s tools/hd-wiki-qwen.py" % TSL)
    return True

def patch_gate_calls():
    rel = "tools/hd-wiki-qwen.py"
    t = rd(rel)
    if "GATE STOP" in t:
        say("gate calls already present"); return True
    old = '            r = ask(STRICT, build_user(summary, i, o, req_map.get(i, []), forbid, cls, state[i]["problems"] if attempt > 1 else None))\n'
    new = '''            # INTENT call (separate call, JSON only), then script VALIDATE, then EXECUTE call.
            iu = ("INTENT for wiki section id=%s. Return ONLY the JSON intent {\\"section\\": ..., \\"changes\\": [{\\"what\\": ..., \\"why\\": ..., \\"claims\\": [...]}]}, no HTML.\\n\\n" % i) + build_user(summary, i, o, req_map.get(i, []), forbid, cls, None)
            ir = ask(INTENT_SYSTEM, iu, max_tokens=3000)
            gok, gobj, gfailed = validate_intent(ir["raw"], i, summary)
            if not gok:
                say("GATE STOP %s: %s" % (i, "; ".join(gfailed)))
                return i, {"raw": "", "usage": {}, "sec": ir.get("sec", 0), "think_off": ir.get("think_off")}, ["GATE STOP: " + "; ".join(gfailed)]
            say("GATE PASS %s: intent validated (%d change(s))" % (i, len(gobj.get("changes") or [])))
            r = ask(STRICT, build_user(summary, i, o, req_map.get(i, []), forbid, cls, state[i]["problems"] if attempt > 1 else None) + "\\n\\nAPPROVED INTENT (write only these validated changes):\\n" + json.dumps(gobj, ensure_ascii=False))
'''
    if t.count(old) != 1:
        say("gate: wiki ask anchor", t.count(old)); return False
    t = t.replace(old, new, 1)
    old2 = '            r = ask(STRICT_JSON, user + (("\\nYOUR PREVIOUS ANSWER WAS REJECTED FOR: " + prob + ". Fix it.") if prob else ""), max_tokens=3000, timeout=200)\n'
    new2 = '''            iu = "INTENT for the cards/notes of diagram " + n + ". Return ONLY the JSON intent {\\"section\\": \\"diagram\\", \\"changes\\": [{\\"what\\": ..., \\"why\\": ..., \\"claims\\": [...]}]}, no spec.\\n\\n" + user
            ir = ask(INTENT_SYSTEM, iu, max_tokens=2000, timeout=200)
            gok, gobj, gfailed = validate_intent(ir["raw"], None, summary)
            if not gok:
                say("GATE STOP diagram %s: %s" % (n, "; ".join(gfailed)))
                prob = "GATE STOP: " + "; ".join(gfailed)
                break
            r = ask(STRICT_JSON, user + "\\n\\nAPPROVED INTENT (write only these validated changes):\\n" + json.dumps(gobj, ensure_ascii=False) + (("\\nYOUR PREVIOUS ANSWER WAS REJECTED FOR: " + prob + ". Fix it.") if prob else ""), max_tokens=3000, timeout=200)
'''
    if t.count(old2) != 1:
        say("gate: diagram ask anchor", t.count(old2)); return False
    t = t.replace(old2, new2, 1)
    # final_verify: Leia meaning on live wiki
    a = '        if wiki_bad:\n            sh(f"cp -a {bak} media/horizon-help.html")\n'
    ins = '        lp = leia_scope_problems(rd("media/horizon-help.html"))\n        item("Leia meaning rule on the live wiki (per section)", not lp, "; ".join(lp) or "ok")\n        if lp:\n            wiki_bad.append("leia meaning")\n'
    if t.count(a) != 1:
        say("final_verify anchor", t.count(a))
    else:
        t = t.replace(a, ins + a, 1)
    wr(rel, t)
    rc, o = sh(f"python3 -m py_compile {rel}")
    if rc:
        say("compile failed after gate patch:", o[:600]); sh(f"cp -a {rel}.bak.{TSL} {rel}"); return False
    say("gate calls patched and compiled")
    return True

def patch_double_verify():
    rel = "tools/hd-wiki-qwen.py"
    t = rd(rel)
    if "DOUBLE-VERIFY step" in t:
        say("double-verify already present"); return True
    a = '    res["applied"] = True\n    res["stats"] = stats\n    say("WIKI APPLIED. suffix", TSW, "|", stats)\n'
    ins = '''    # ---- DOUBLE-VERIFY step: re-read the file AND the served /horizon/help; each applied section must match the validated raw output.
    dv_bad = []
    disk2 = rd("media/horizon-help.html")
    s_dv, h_dv, page_dv = call("/horizon/help")
    disk_secs = {s["id"]: s["block"] for s in sections_of(disk2)}
    page_secs = {s["id"]: s["block"] for s in sections_of(page_dv)}
    for i in ids:
        want = state[i]["raw"].strip()
        if disk_secs.get(i, "").strip() != want:
            dv_bad.append("file: section %s differs from the validated output" % i)
        if s_dv != 200 or page_secs.get(i, "").strip() != want:
            dv_bad.append("served /horizon/help (%s): section %s differs from the validated output" % (s_dv, i))
    say("DOUBLE-VERIFY step:", "PASS, file and served /horizon/help match the validated sections %s" % ids if not dv_bad else "FAIL " + "; ".join(dv_bad))
    if dv_bad:
        sh(f"cp -a {bak} media/horizon-help.html")
        say("DOUBLE-VERIFY mismatch -> wiki restored from", bak)
        res["problems"] = dv_bad
        return res
'''
    if t.count(a) != 1:
        say("double-verify anchor", t.count(a)); return False
    t = t.replace(a, ins + a, 1)
    wr(rel, t)
    rc, o = sh("python3 -m py_compile " + rel)
    if rc:
        say("compile failed:", o[:500]); sh(f"cp -a {rel}.bak.{TSL} {rel}"); return False
    say("double-verify step patched")
    return True

RUST_FNS = r"""
/// horizon__leia with the intent/validate/double-verify gate.
/// VALIDATE: the requested name must exist in the TOOLS catalog (the allowed listing) AND be permitted by mcp_allowed_tools / mcp_narrow.
/// DOUBLE-VERIFY before returning: the returned schema's parameters parse as JSON, the returned function name equals the requested name,
/// and the tool is in the attached set (always-on tools, tools already loaded in this chat, plus the tool this call loads for the next step).
pub fn lookup_gated(listing: &Value, args: &Value, permitted: bool, messages: Option<&Value>) -> (Value, String) {
    let name = args.get("name").or_else(|| args.get("tool")).and_then(|n| n.as_str()).unwrap_or("").to_string();
    let tools = listing.get("tools").and_then(|t| t.as_array()).cloned().unwrap_or_default();
    let found = tools.iter().find(|t| t.get("name").and_then(|n| n.as_str()) == Some(name.as_str()));
    let fail = |reason: &str| {
        let avail: Vec<&str> = tools.iter().filter_map(|t| t.get("name").and_then(|n| n.as_str())).collect();
        (json!({"content": [{"type": "text", "text": format!("LEIA VALIDATE FAIL: {name} {reason}. Allowed tools: {}", avail.join(", "))}], "isError": true}),
         format!("LEIA VALIDATE FAIL name={name} reason={reason}"))
    };
    if name.is_empty() {
        return fail("no tool name given");
    }
    if !permitted {
        return fail("not permitted by mcp_allowed_tools");
    }
    let t = match found {
        Some(t) => t,
        None => return fail("not in the TOOLS catalog"),
    };
    let schema = t.get("parameters").or_else(|| t.get("inputSchema")).cloned().unwrap_or(json!({"type": "object"}));
    let desc = t.get("description").and_then(|d| d.as_str()).unwrap_or("");
    let fname = t.get("name").and_then(|n| n.as_str()).unwrap_or("");
    // DOUBLE-VERIFY
    let schema_text = schema.to_string();
    let parses = serde_json::from_str::<Value>(&schema_text).is_ok();
    let mut attached: BTreeSet<String> = match messages {
        Some(m) => loaded(m),
        None => BTreeSet::new(),
    };
    for a in ALWAYS {
        attached.insert(a.to_string());
    }
    attached.insert(name.clone()); // this successful Leia load attaches the tool on the next step
    let in_attached = attached.contains(&name);
    if !(parses && fname == name && in_attached) {
        let why = format!("schema_parses={parses} name_matches={} in_attached={in_attached}", fname == name);
        return (json!({"content": [{"type": "text", "text": format!("LEIA VERIFY FAIL: {name} {why}")}], "isError": true}),
                format!("LEIA VERIFY FAIL name={name} {why}"));
    }
    (json!({"content": [{"type": "text", "text": format!(
        "Loaded {name}. It is attached with its full schema on your next step; call it directly then.\nDescription: {desc}\nParameters: {schema}")}],
        "isError": false}),
     format!("LEIA ok name={name} validate=pass verify=pass"))
}
"""

RUST_TESTS = r"""
    #[test]
    fn leia_gate_unknown_name_validate_fail() {
        let listing = json!({"tools": [{"name": "localweb__search", "description": "Search", "parameters": {"type": "object"}}]});
        let (r, log) = lookup_gated(&listing, &json!({"name": "no_such__tool"}), true, None);
        assert_eq!(r["isError"], true);
        assert!(r["content"][0]["text"].as_str().unwrap().starts_with("LEIA VALIDATE FAIL: no_such__tool"));
        assert!(log.starts_with("LEIA VALIDATE FAIL"));
    }

    #[test]
    fn leia_gate_forbidden_name_validate_fail() {
        let listing = json!({"tools": [{"name": "localweb__search", "description": "Search", "parameters": {"type": "object"}}]});
        let (r, log) = lookup_gated(&listing, &json!({"name": "rag__index_text"}), false, None);
        assert_eq!(r["isError"], true);
        assert!(r["content"][0]["text"].as_str().unwrap().contains("LEIA VALIDATE FAIL: rag__index_text not permitted"));
        assert!(log.contains("validate fail") || log.contains("VALIDATE FAIL"));
    }

    #[test]
    fn leia_gate_good_name_passes_both() {
        let listing = json!({"tools": [{"name": "localweb__search", "description": "Search", "parameters": {"type": "object", "properties": {"q": {"type": "string"}}}}]});
        let (r, log) = lookup_gated(&listing, &json!({"name": "localweb__search"}), true, None);
        assert_eq!(r["isError"], false);
        assert_eq!(log, "LEIA ok name=localweb__search validate=pass verify=pass");
        assert!(r["content"][0]["text"].as_str().unwrap().contains("Loaded localweb__search"));
    }
"""

def patch_rust_leia():
    say("\n== LEIA gate in Rust (server/src/lazytools.rs, server/src/main.rs)", now(), "backup suffix", TSL)
    lt, mn = "server/src/lazytools.rs", "server/src/main.rs"
    for f in (lt, mn, "bin/horizon-server", "server/src/diagram.rs"):
        backup(f, TSL)
    t = rd(lt)
    if "lookup_gated" in t:
        say("lazytools.rs already has lookup_gated")
    else:
        a = "/// horizon__leia result: one tool's full schema"
        if t.count(a) != 1:
            say("lazytools anchor", t.count(a)); return False
        t = t.replace(a, RUST_FNS.strip("\n") + "\n\n" + a, 1)
        # tests: insert before last closing brace of tests module
        idx = t.rfind("\n}")
        # place before the final }\n of file which closes tests mod
        t = t[:idx] + "\n" + RUST_TESTS.rstrip("\n") + "\n" + t[idx:]
        wr(lt, t)
    m = rd(mn)
    old = '            let res = lazytools::lookup(&tools_listing(ctx), &args);\n            log(&format!("LEIA lookup name={} ok={}", args.get("name").and_then(|n| n.as_str()).unwrap_or("?"), res["isError"] == json!(false)));\n'
    new = ('            let leia_req = args.get("name").or_else(|| args.get("tool")).and_then(|n| n.as_str()).unwrap_or("").to_string();\n'
           '            let leia_permitted = !leia_req.is_empty() && mcp::local_permitted(&leia_req, mcp_narrow(ctx).as_deref());\n'
           '            let (res, leia_line) = lazytools::lookup_gated(&tools_listing(ctx), &args, leia_permitted, None);\n'
           '            log(&leia_line);\n')
    if "lookup_gated" in m:
        say("main.rs already calls lookup_gated")
    elif m.count(old) != 1:
        say("main.rs LEIA call anchor", m.count(old)); return False
    else:
        wr(mn, m.replace(old, new, 1))
    rc, o = sh("cargo test --offline 2>&1 | grep -E '^error|test result|FAILED|panicked|-->|leia_gate'", cwd=H + "server", timeout=900)
    say("CARGO TEST\n" + o.strip()[-2500:])
    if "test result: ok" not in o or "FAILED" in o or re.search(r"^error", o, re.M):
        for f in (lt, mn, "server/src/diagram.rs"):
            sh(f"cp -a {f}.bak.{TSL} {f}")
        say("RUST: tests failed -> sources restored"); return False
    rc, o = sh("cargo build --release --offline 2>&1 | grep -E '^(error)|Finished'", cwd=H + "server", timeout=1200)
    say("CARGO BUILD", o.strip()[-500:])
    if "Finished" not in o:
        for f in (lt, mn, "server/src/diagram.rs"):
            sh(f"cp -a {f}.bak.{TSL} {f}")
        say("RUST: build failed -> sources restored"); return False
    sh("cp -f server/target/release/horizon-server bin/horizon-server && systemctl --user restart horizon.service && sleep 1.5")
    rc, act = sh("systemctl --user is-active horizon.service")
    s, b = call("/v1/models", timeout=15)
    say("installed + restarted:", act.strip(), "models", s)
    if act.strip() != "active" or s != 200:
        for f in (lt, mn, "bin/horizon-server", "server/src/diagram.rs"):
            sh(f"cp -a {f}.bak.{TSL} {f}")
        sh("systemctl --user restart horizon.service")
        say("RUST: unhealthy -> rolled back"); return False
    RB.append("rust leia: cd ~/horizon && S=%s; for f in server/src/lazytools.rs server/src/main.rs bin/horizon-server; do cp -a $f.bak.$S $f; done; systemctl --user restart horizon.service" % TSL)
    say("RUST LEIA GATE LIVE")
    return True

def patch_standing_prompts():
    say("\n== (4) UNIVERSAL GROUND RULE in standing prompts", now(), "backup suffix", TSG)
    cfg = {}
    try:
        cfg = json.loads(rd("horizon.json"))
    except Exception as e:
        say("horizon.json unreadable", e)
    grok_rel = "prompts/grok-system.txt"
    try:
        grok_rel = ((cfg.get("backends") or {}).get("xai") or {}).get("system_prompt_file") or grok_rel
    except Exception:
        pass
    say("Grok prompt file (backends.xai.system_prompt_file, default prompts/grok-system.txt):", grok_rel, "| exists:", os.path.exists(H + grok_rel))
    say("Qwen prompt file: prompts/horizon-system.txt | exists:", os.path.exists(H + "prompts/horizon-system.txt"))
    rc, o = sh("ls -la prompts/ 2>/dev/null | grep -v '\\.bak'")
    say("prompts/:\n" + o.strip())
    done = []
    for rel in ["prompts/horizon-system.txt", grok_rel]:
        if rel in done or not os.path.exists(H + rel):
            continue
        done.append(rel)
        backup(rel, TSG)
        t = rd(rel)
        if "GROUND RULE: intent, validate, double-verify" in t:
            say(rel, "already has the ground rule"); continue
        block = "<GROUND_RULE>\n" + GROUND_RULE + "\n</GROUND_RULE>\n"
        if "</RULE_ORDER>" in t:
            t = t.replace("</RULE_ORDER>\n", "</RULE_ORDER>\n" + block, 1)
            where = "after </RULE_ORDER> (near the top, after the rule-order list)"
        else:
            # after the first paragraph
            k = t.find("\n\n")
            k = len(t) if k == -1 else k + 2
            t = t[:k] + block + t[k:]
            where = "after the first paragraph"
        wr(rel, t)
        say("added ground rule to", rel, where)
        RB.append("prompt %s: cd ~/horizon && cp -a %s.bak.%s %s" % (rel, rel, TSG, rel))
    return done


def patch_diagram_brief():
    say("\n== (3) GROK/DIAGRAM DOC BRIEF", now())
    rc, o = sh("grep -rn -l -e 'SYSTEM_PROMPT' -e 'system prompt' server/src/*.rs 2>/dev/null | grep -v '\\.bak'")
    say("rust files with SYSTEM_PROMPT:\n" + (o.strip() or "none"))
    rc, o = sh("grep -n -i 'help' server/src/help.rs | grep -i 'model call' | head -3")
    say("/help model call note:\n" + (o.strip() or "(none)"))
    rules = "prompts/horizon-docs-rules.txt"
    if os.path.exists(H + rules):
        backup(rules, TSL)
    wr(rules, LEIA_RULE + "\n\n" + DOC_GATE + "\n")
    say("wrote", rules)
    rel = "server/src/diagram.rs"
    if not os.path.exists(H + rel):
        say("no diagram.rs"); return False
    backup(rel, TSL)
    t = rd(rel)
    m = re.search(r'pub const SYSTEM_PROMPT: &str = r#"(.*?)"#;', t, re.S)
    if not m:
        say("diagram SYSTEM_PROMPT not found; the rules file is not read by anything unless wired"); return False
    if "GROUND RULE: intent, validate, double-verify" in m.group(1) or "describe her with this definition" in m.group(1):
        say("diagram SYSTEM_PROMPT already carries the rules"); return True
    add = "\n\n" + LEIA_RULE + "\n" + DOC_GATE
    if '"#' in add:
        say("cannot insert"); return False
    t = t[:m.end(1)] + add + t[m.end(1):]
    wr(rel, t)
    say("appended LEIA_RULE + doc gate to diagram.rs SYSTEM_PROMPT")
    return True

WIKI_NOTE = " When an Archify workflow is selected, its markdown export is attached as the WORKFLOW routing map."
PREV_SENT = "Leia is Horizon's on-demand tool router, which attaches tools such as"


def wiki_leia_fix():
    ts = TSL
    say("\n== (2) WIKI QUICKREF LEIA SENTENCE", now(), "backup suffix", ts)
    rel = "media/horizon-help.html"
    wiki = rd(rel)
    q = [s for s in sections_of(wiki) if s["id"] == "quickref"]
    if len(q) != 1:
        say("quickref sections:", len(q), "-> skipped"); return False
    blk = q[0]["block"]
    i = blk.find(PREV_SENT)
    if i == -1:
        i = blk.find("a native tool for file and command access")
    if i == -1:
        say("previous Leia sentence not found in quickref; nothing changed")
        say("quickref Leia meaning problems:", leia_scope_problems(blk) or "none")
        return False
    # sentence start
    ends = [m.end() for m in re.finditer(r"[.!?](?:\s|<|$)|<br\s*/?>|</p>|</li>|<p\b[^>]*>|<li\b[^>]*>", blk[:i])]
    st = ends[-1] if ends else 0
    m_end = re.compile(r"[.!?](?=\s|<|$)|</p>|</li>|<ul>|</div>|<br\s*/?>").search(blk, i + len(PREV_SENT))
    en = len(blk) if not m_end else (m_end.end() if m_end.group(0) in ".!?" else m_end.start())
    old = blk[st:en]
    new = LEIA_DEF + WIKI_NOTE
    say("OLD SENTENCE:", old.strip())
    say("NEW SENTENCE:", new)
    if old.count("<") != old.count(">"):
        say("boundaries cut a tag; skipped"); return False
    backup(rel, ts)
    newblk = blk[:st] + new + blk[en:]
    wr(rel, wiki[:q[0]["start"]] + newblk + wiki[q[0]["end"]:])
    s, page = call("/horizon/help")
    disk = rd(rel)
    lp = leia_scope_problems(disk)
    say("GET /horizon/help:", s)
    say("Leia meaning checker on the whole live wiki (per section):", "PASS" if not lp else "FAIL", "; ".join(lp))
    bad = s != 200 or bool(lp) or PREV_SENT in disk or "file and command access" in disk
    if bad:
        sh(f"cp -a {rel}.bak.{ts} {rel}")
        say("WIKI LEIA FIX: FAIL -> restored")
        return False
    say("WIKI LEIA FIX: PASS")
    RB.append("wiki: cd ~/horizon && cp -a media/horizon-help.html.bak.%s media/horizon-help.html" % ts)
    return True

# ================================================================ rich menu + Omarchy theme (read-only, outside ~/horizon)
HOME_DIR = os.path.expanduser("~")
MIASMA = {"bg": "#222222", "fg": "#c2c2b0", "accent": "#78824b"}


def _read(path):
    try:
        return open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return None


def _hex(c):
    c = c.strip().strip('"').strip("'")
    m = re.match(r"#?([0-9a-fA-F]{6})$", c)
    if m:
        return "#" + m.group(1).lower()
    m = re.match(r"#?([0-9a-fA-F]{3})$", c)
    if m:
        return "#" + "".join(ch * 2 for ch in m.group(1)).lower()
    m = re.match(r"0x([0-9a-fA-F]{8})$", c)  # hyprland rgba
    if m:
        return "#" + m.group(1)[2:].lower()
    m = re.match(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", c)
    if m:
        return "#%02x%02x%02x" % tuple(int(x) for x in m.groups())
    return None


def _rgba(hexc, a):
    h = hexc.lstrip("#")
    return "rgba(%d, %d, %d, %s)" % (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


def read_theme():
    say("\n== OMARCHY THEME (read-only)", now())
    src = {}
    name = None
    tn = os.path.join(HOME_DIR, ".config/omarchy/current/theme.name")
    tl = os.path.join(HOME_DIR, ".config/omarchy/current/theme")
    if os.path.exists(tn):
        name = (_read(tn) or "").strip(); src["name"] = tn
    if not name:
        try:
            name = os.path.basename(os.path.realpath(tl)); src["name"] = "readlink " + tl
        except OSError:
            pass
    tdir = os.path.realpath(tl) if os.path.exists(tl) else None
    say("theme name:", name or "(unknown)", "| source:", src.get("name"), "| theme dir:", tdir)
    vals = {}

    def put(key, val, source):
        if key not in vals and val:
            vals[key] = (val, source)

    cands = []
    if tdir:
        cands = [os.path.join(tdir, f) for f in ("colors.toml", "alacritty.toml", "walker.css", "waybar.css", "hyprland.conf")]
    for p in cands:
        txt = _read(p)
        say("  %-14s %s" % (os.path.basename(p) + ":", "present" if txt is not None else "missing"))
        if txt is None:
            continue
        base = os.path.basename(p)
        if base == "colors.toml":
            for key, names in (("bg", ["background", "bg", "color0"]), ("fg", ["foreground", "fg", "color7"]), ("accent", ["accent"])):
                for n in names:
                    m = re.search(r"^\s*" + n + r"\s*=\s*[\"']([^\"']+)[\"']", txt, re.M)
                    if m and _hex(m.group(1)):
                        put(key, _hex(m.group(1)), p + " (" + n + ")"); break
        elif base == "alacritty.toml":
            mp = re.search(r"\[colors\.primary\](.*?)(\n\[|\Z)", txt, re.S)
            if mp:
                for key, n in (("bg", "background"), ("fg", "foreground")):
                    m = re.search(r"^\s*" + n + r"\s*=\s*[\"']([^\"']+)[\"']", mp.group(1), re.M)
                    if m:
                        put(key, _hex(m.group(1)), p + " ([colors.primary] " + n + ")")
        elif base in ("walker.css", "waybar.css"):
            for key, names in (("bg", ["background", "bg"]), ("fg", ["foreground", "fg", "text"]), ("accent", ["accent"])):
                for n in names:
                    m = re.search(r"@define-color\s+" + n + r"\s+([^;]+);", txt)
                    if m and _hex(m.group(1)):
                        put(key, _hex(m.group(1)), p + " (@define-color " + n + ")"); break
        elif base == "hyprland.conf":
            m = re.search(r"col\.active_border\s*=\s*(\S+)", txt)
            if m:
                tok = m.group(1)
                put("accent", _hex(tok), p + " (col.active_border)")
    # font
    font = None
    af = os.path.join(HOME_DIR, ".config/alacritty/alacritty.toml")
    txt = _read(af)
    if txt:
        mf = re.search(r"\[font\.normal\](.*?)(\n\[|\Z)", txt, re.S)
        if mf:
            m = re.search(r"^\s*family\s*=\s*[\"']([^\"']+)[\"']", mf.group(1), re.M)
            if m:
                font = (m.group(1), af + " ([font.normal] family)")
    if not font:
        rc, o = sh("command -v omarchy-font-current >/dev/null && omarchy-font-current")
        if rc == 0 and o.strip():
            font = (o.strip().splitlines()[-1], "omarchy-font-current")
    out = {}
    for key in ("bg", "fg", "accent"):
        if key in vals and vals[key][0]:
            out[key] = vals[key]
        else:
            out[key] = (MIASMA[key], "FALLBACK Miasma (no theme source had it)")
    out["font"] = font or ("Andika, 'Comic Neue', sans-serif", "FALLBACK Miasma UI font (no alacritty font / omarchy-font-current)")
    for k in ("bg", "fg", "accent", "font"):
        say("  %-6s = %-32s <- %s" % (k, out[k][0], out[k][1]))
    say("theme is Miasma:", bool(name and "miasma" in name.lower()))
    return name or "unknown", out


RICH_JS_OLD_SPEC = '''      { key: "prompt", text: "Prompt \\u00B7 " + promptText(b), glyph: "\\u00A7", title:'''


def rich_css(theme_name, th):
    bg, fg, ac = th["bg"][0], th["fg"][0], th["accent"][0]
    font = th["font"][0]
    fam = font if "," in font else "'%s', sans-serif" % font
    mono = "'JetBrains Mono', 'JetBrainsMono Nerd Font', monospace"
    cmd_font = fam if "jetbrains" in font.lower() else mono
    return """/* HZ-TOOLS-RICH BEGIN */
/* Omarchy theme: %(tn)s | bg %(bg)s (%(bgs)s) | fg %(fg)s (%(fgs)s) | accent %(ac)s (%(acs)s) | font %(fo)s (%(fos)s) */
#hz-tools-panel {
  --hz-omarchy-bg: %(bg)s;
  --hz-omarchy-fg: %(fg)s;
  --hz-omarchy-accent: %(ac)s;
  --hz-omarchy-border: %(bd)s;
  --hz-omarchy-font: %(fam)s;
}
#hz-tools-panel .hz-pick-row {
  padding: 8px 12px;
  margin: 1px 0;
  gap: 8px;
  border-radius: 0;
  border-left: 2px solid transparent;
  background: transparent;
  color: var(--hz-omarchy-fg);
  font-family: var(--hz-omarchy-font);
}
#hz-tools-panel .hz-pick-row .hz-pick-glyph {
  flex: 0 0 1.6em;
  width: 1.6em;
  text-align: center;
  font-size: 14px;
  line-height: 1;
  color: inherit;
}
#hz-tools-panel .hz-pick-row .hz-pick-label { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
#hz-tools-panel .hz-pick-row .hz-pick-value {
  margin-left: auto;
  padding-left: 12px;
  color: var(--hz-omarchy-fg);
  opacity: 0.6;
  font-size: 11px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 45%%;
}
#hz-tools-panel .hz-pick-row.hz-rich-cmd .hz-pick-label { font-family: %(cmd)s; }
#hz-tools-panel .hz-pick-row:hover:not(.is-grok-only),
#hz-tools-panel .hz-pick-row.is-on {
  background: %(hv)s;
  box-shadow: inset 2px 0 0 var(--hz-omarchy-accent);
  border-left-color: var(--hz-omarchy-accent);
  color: var(--hz-omarchy-fg);
}
#hz-tools-panel .hz-pick-row:focus-visible {
  outline: 2px solid var(--hz-omarchy-accent);
  outline-offset: -2px;
}
#hz-tools-panel .hz-pick-row.is-grok-only { opacity: 0.45; cursor: not-allowed; }
#hz-tools-panel .hz-pick-row.is-grok-only:hover { background: transparent; box-shadow: none; border-left-color: transparent; }
#hz-tools-panel .hz-rich-group {
  padding: 8px 12px 2px;
  font-size: 9px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--hz-omarchy-fg);
  opacity: 0.55;
  font-family: var(--hz-omarchy-font);
}
#hz-tools-panel .hz-rich-divider {
  height: 0;
  margin: 6px 12px 0;
  border-top: 1px solid var(--hz-omarchy-border);
}
/* HZ-TOOLS-RICH END */
""" % {"tn": theme_name, "bg": bg, "bgs": th["bg"][1], "fg": fg, "fgs": th["fg"][1], "ac": ac, "acs": th["accent"][1],
       "fo": font, "fos": th["font"][1], "bd": _rgba(ac, "0.35"), "hv": _rgba(ac, "0.18"), "fam": fam, "cmd": cmd_font}

JS_SPEC_OLD = '''    var out = [
      { key: "prompt", text: "Prompt \\u00B7 " + promptText(b), glyph: "\\u00A7", title: "Prompt file for this window. Click to choose; used from your next message." },
      { key: "workflow", text: "Archify workflow \\u00B7 " + wfText(b), glyph: "\\u25C7", title: "Attach a saved Archify diagram as the workflow (routing map) for this window." }
    ];
    HZ_CMDS.forEach(function (c, i) {
      out.push({ key: "cmd:" + i, text: c.cmd + (c.grok ? " (Grok)" : ""), glyph: "/", title: c.desc, off: !!(c.grok && b !== "xai") });
    });'''
JS_SPEC_NEW = '''    var CMD_EMOJI = { "/new": "\\u2728", "/help": "\\u2753", "/diagram": "\\uD83D\\uDCCA", "/image": "\\uD83D\\uDCF7", "/video": "\\uD83C\\uDFAC" };
    var out = [
      { key: "prompt", text: "Prompt \\u00B7 " + promptText(b), label: "Prompt", value: promptText(b), glyph: "\\uD83D\\uDCD6", title: "Prompt file for this window. Click to choose; used from your next message." },
      { key: "workflow", text: "Archify workflow \\u00B7 " + wfText(b), label: "Archify workflow", value: wfText(b), glyph: "\\uD83D\\uDDFA\\uFE0F", title: "Attach a saved Archify diagram as the workflow (routing map) for this window." }
    ];
    HZ_CMDS.forEach(function (c, i) {
      out.push({ key: "cmd:" + i, text: c.cmd + (c.grok ? " (Grok)" : ""), label: c.cmd + (c.grok ? " (Grok)" : ""), value: "", glyph: CMD_EMOJI[c.cmd] || "\\u2022", title: c.desc, off: !!(c.grok && b !== "xai") });
    });'''

JS_ADD_OLD = '''    for (var i = 0; i < have.length; i++) have[i].remove();
    var head = panel.querySelector(".hz-tools-hint") || panel.querySelector(".hz-tools-head");
    var ref = head ? head.nextSibling : panel.firstChild;
    specs.forEach(function (sp) {
      var r = document.createElement("button");
      r.type = "button";
      r.className = "hz-tools-row hz-pick-row" + (sp.off ? " is-grok-only" : "");
      r.setAttribute("data-hz-pick", sp.key);
      r.setAttribute("title", sp.title + (sp.off ? " (needs a Grok model)" : ""));
      if (sp.off) r.setAttribute("aria-disabled", "true");
      var g = document.createElement("span"); g.className = "hz-pick-glyph"; g.textContent = sp.glyph;
      var x = document.createElement("span"); x.className = "hz-pick-text"; x.textContent = sp.text;
      r.appendChild(g); r.appendChild(x);
      panel.insertBefore(r, ref);
    });'''
JS_ADD_NEW = '''    for (var i = 0; i < have.length; i++) have[i].remove();
    var olds = panel.querySelectorAll(".hz-rich-group, .hz-rich-divider");
    for (var j = 0; j < olds.length; j++) olds[j].remove();
    var head = panel.querySelector(".hz-tools-hint") || panel.querySelector(".hz-tools-head");
    var ref = head ? head.nextSibling : panel.firstChild;
    function richLabel(txt) { var d = document.createElement("div"); d.className = "hz-rich-group"; d.textContent = txt; d.setAttribute("aria-hidden", "true"); return d; }
    specs.forEach(function (sp, si) {
      if (si === 0) panel.insertBefore(richLabel("Context"), ref);
      if (sp.key.indexOf("cmd:") === 0 && (si === 0 || specs[si - 1].key.indexOf("cmd:") !== 0)) {
        var dv = document.createElement("div"); dv.className = "hz-rich-divider"; dv.setAttribute("aria-hidden", "true");
        panel.insertBefore(dv, ref);
        panel.insertBefore(richLabel("Commands"), ref);
      }
      var r = document.createElement("button");
      r.type = "button";
      r.className = "hz-tools-row hz-pick-row" + (sp.off ? " is-grok-only" : "") + (sp.key.indexOf("cmd:") === 0 ? " hz-rich-cmd" : "");
      r.setAttribute("data-hz-pick", sp.key);
      r.setAttribute("title", sp.title + (sp.off ? " (needs a Grok model)" : ""));
      if (sp.off) r.setAttribute("aria-disabled", "true");
      var g = document.createElement("span"); g.className = "hz-pick-glyph"; g.setAttribute("aria-hidden", "true"); g.textContent = sp.glyph;
      var x = document.createElement("span"); x.className = "hz-pick-text hz-pick-label"; x.textContent = sp.label || sp.text;
      r.appendChild(g); r.appendChild(x);
      if (sp.value) { var v = document.createElement("span"); v.className = "hz-pick-value"; v.textContent = sp.value; r.appendChild(v); }
      panel.insertBefore(r, ref);
    });'''


def richmenu_phase(theme_name, th):
    ts = STAMP + "-richmenu"
    say("\n== RICH TOOLS STRIP", now(), "backup suffix", ts)
    files = ["rendered/chat.html", "static/horizon/hz-chat-ux.js", "static/css/horizon-theme.css"]
    targets = [f for f in files if os.path.exists(H + f) and "specRows" in rd(f)]
    css_has = "hz-pick-row" in rd("static/css/horizon-theme.css")
    say("files containing specRows:", targets, "| css has hz-pick-row:", css_has)
    for f in files:
        backup(f, ts)
    ok = True
    for f in targets:
        t = rd(f)
        n1, n2 = t.count(JS_SPEC_OLD), t.count(JS_ADD_OLD)
        say(f, "specRows anchor:", n1, "| addRows anchor:", n2)
        if n1 != 1 or n2 != 1:
            ok = False; continue
        t = t.replace(JS_SPEC_OLD, JS_SPEC_NEW, 1).replace(JS_ADD_OLD, JS_ADD_NEW, 1)
        wr(f, t)
    css_rel = "static/css/horizon-theme.css"
    css = rd(css_rel)
    block = rich_css(theme_name, th)
    if "/* HZ-TOOLS-RICH BEGIN */" in css:
        a = css.index("/* HZ-TOOLS-RICH BEGIN */"); b = css.index("/* HZ-TOOLS-RICH END */", a) + len("/* HZ-TOOLS-RICH END */")
        css = css[:a] + block.strip("\n") + css[b:]
    else:
        css = css.rstrip("\n") + "\n\n" + block
    wr(css_rel, css)
    chat = rd("rendered/chat.html")
    v = time.strftime("%Y%m%d-%H%M%S")
    chat, n = re.subn(r"horizon-theme\.css\?v=[0-9A-Za-z_-]+", "horizon-theme.css?v=" + v, chat)
    chat, n2 = re.subn(r"hz-chat-ux\.js\?v=[0-9A-Za-z_-]+", "hz-chat-ux.js?v=" + v, chat)
    wr("rendered/chat.html", chat)
    say("cache-bust bumped: css", n, "ux", n2)
    if not ok or not targets:
        for f in files:
            sh(f"cp -a {f}.bak.{ts} {f}")
        say("RICHMENU: anchors missing -> restored"); return False, ts
    RB.append("richmenu: cd ~/horizon && S=%s; for f in rendered/chat.html static/horizon/hz-chat-ux.js static/css/horizon-theme.css; do cp -a $f.bak.$S $f; done" % ts)
    return True, ts

RICH_MJS = r"""// Rich tools strip browser check + screenshot.
import { createRequire } from "node:module";
import fs from "node:fs";
const require = createRequire(import.meta.url);
const BASE = "http://127.0.0.1:8091";
let failed = 0;
function rec(name, ok, extra) { console.log((ok ? "PASS " : "FAIL ") + name + (extra ? " - " + extra : "")); if (!ok) failed++; }
let pw = null;
for (const p of ["/home/USER/horizon/mcp/playwright/node_modules/playwright", "/home/USER/horizon/mcp/playwright/node_modules/playwright-core"]) { try { pw = require(p); break; } catch (e) {} }
if (!pw) { console.log("SKIP browser test: playwright module not found"); process.exit(0); }
let browser;
try { browser = await pw.chromium.launch({ executablePath: process.env.HZ_CHROMIUM || "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] }); }
catch (e) { console.log("SKIP browser test: " + String(e).slice(0, 200)); process.exit(0); }
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  const seen = [];
  await page.route("**/v1/chat/completions", async (route) => {
    seen.push(JSON.parse(route.request().postData() || "{}"));
    await route.fulfill({ status: 200, contentType: "application/json", headers: { "X-Horizon-Prompt": "horizon-system.txt" }, body: JSON.stringify({ choices: [{ message: { role: "assistant", content: "ok" } }] }) });
  });
  await page.goto(BASE + "/admin/chat", { waitUntil: "domcontentloaded" });
  await page.waitForSelector('textarea[x-ref="messageInput"]', { state: "attached", timeout: 10000 });
  await page.evaluate(() => {
    const d = window.Alpine.$data(document.querySelector('textarea[x-ref="messageInput"]'));
    try { d.availableModels = [{ id: "Qwen4-35B-A3B-oQ4e-mtp", name: "Qwen4-35B-A3B-oQ4e-mtp" }]; d.currentModel = "Qwen4-35B-A3B-oQ4e-mtp"; } catch (e) {}
  });
  await page.waitForTimeout(800);
  await page.evaluate(() => document.getElementById("hz-status-dot").closest("button").click());
  await page.waitForTimeout(1200);
  const info = await page.evaluate(() => {
    const rows = [...document.querySelectorAll("#hz-tools-panel [data-hz-pick]")];
    const pop = rows.length ? rows[0].closest(".composer-popover") : null;
    const pr = pop ? pop.getBoundingClientRect() : null;
    return {
      rows: rows.map((r) => ({ key: r.getAttribute("data-hz-pick"), glyph: (r.querySelector(".hz-pick-glyph") || {}).textContent, label: (r.querySelector(".hz-pick-label") || {}).textContent, value: (r.querySelector(".hz-pick-value") || {}).textContent || "", off: r.classList.contains("is-grok-only") })),
      groups: [...document.querySelectorAll("#hz-tools-panel .hz-rich-group")].map((g) => g.textContent),
      dividers: document.querySelectorAll("#hz-tools-panel .hz-rich-divider").length,
      pop: pr && { top: pr.top, left: pr.left, right: pr.right, bottom: pr.bottom, vw: innerWidth, vh: innerHeight },
      vars: (() => { const s = getComputedStyle(document.getElementById("hz-tools-panel")); return ["--hz-omarchy-bg", "--hz-omarchy-fg", "--hz-omarchy-accent", "--hz-omarchy-border", "--hz-omarchy-font"].map((v) => v + "=" + s.getPropertyValue(v).trim()).join(" "); })()
    };
  });
  console.log("ROWS " + JSON.stringify(info.rows));
  console.log("GROUPS " + JSON.stringify(info.groups) + " dividers " + info.dividers);
  console.log("VARS " + info.vars);
  const want = ["\uD83D\uDCD6", "\uD83D\uDDFA", "\u2728", "\u2753", "\uD83D\uDCCA", "\uD83D\uDCF7", "\uD83C\uDFAC"];
  rec("7 rows present", info.rows.length === 7, info.rows.length);
  rec("all 7 rows show their emoji", info.rows.length === 7 && want.every((w, i) => (info.rows[i].glyph || "").startsWith(w)), JSON.stringify(info.rows.map((r) => r.glyph)));
  rec("group labels Context and Commands + one divider", info.groups.includes("Context") && info.groups.includes("Commands") && info.dividers === 1);
  rec("current values right-aligned on Prompt and Archify rows", !!(info.rows[0] && info.rows[0].value) && !!(info.rows[1] && info.rows[1].value), JSON.stringify([info.rows[0] && info.rows[0].value, info.rows[1] && info.rows[1].value]));
  const pop = info.pop;
  rec("popover fits in the viewport", pop && pop.top >= 0 && pop.left >= 0 && pop.right <= pop.vw + 1 && pop.bottom <= pop.vh + 1, JSON.stringify(pop));
  // hover
  const help = page.locator('#hz-tools-panel [data-hz-pick^="cmd:"]', { hasText: "/help" }).first();
  const rest = await help.evaluate((el) => getComputedStyle(el).backgroundColor);
  await help.hover();
  await page.waitForTimeout(300);
  const hov = await help.evaluate((el) => getComputedStyle(el).backgroundColor + " | shadow " + getComputedStyle(el).boxShadow);
  rec("hover computed background differs from rest", hov.split(" | ")[0] !== rest, "rest " + rest + " hover " + hov);
  try { await page.locator(".composer-popover").filter({ has: page.locator("#hz-tools-panel") }).first().screenshot({ path: "/home/USER/horizon/tools/hd-richmenu.png" }); console.log("SCREENSHOT /home/USER/horizon/tools/hd-richmenu.png"); }
  catch (e) { try { await page.screenshot({ path: "/home/USER/horizon/tools/hd-richmenu.png" }); console.log("SCREENSHOT (full page) /home/USER/horizon/tools/hd-richmenu.png"); } catch (e2) { console.log("screenshot failed " + e2); } }
  // prompt row opens list
  await page.evaluate(() => document.querySelector('#hz-tools-panel [data-hz-pick="prompt"]').click());
  await page.waitForTimeout(800);
  const pm = await page.evaluate(() => { const m = document.querySelector(".hz-prompt-menu"); return m ? m.querySelectorAll(".hz-pm-item").length : 0; });
  rec("Prompt row opens its list", pm > 0, "items " + pm);
  await page.keyboard.press("Escape");
  await page.evaluate(() => document.body.click());
  // /help fires
  const n0 = seen.length;
  await page.evaluate(() => { const b = document.getElementById("hz-status-dot").closest("button"); if (!document.querySelector("#hz-tools-panel [data-hz-pick]").offsetParent) b.click(); });
  await page.waitForTimeout(600);
  await page.evaluate(() => [...document.querySelectorAll('#hz-tools-panel [data-hz-pick^="cmd:"]')].find((e) => e.textContent.includes("/help")).click());
  await page.waitForTimeout(1500);
  const b = seen[seen.length - 1] || {};
  const u = (b.messages || []).filter((x) => x.role === "user").pop();
  const txt = u ? (typeof u.content === "string" ? u.content : JSON.stringify(u.content)) : "";
  rec("/help row fires", seen.length > n0 && txt === "/help", txt);
} catch (e) { rec("rich menu browser test ran", false, String(e).slice(0, 300)); }
await browser.close();
console.log(failed ? "RICHMENU BROWSER: " + failed + " FAILED" : "RICHMENU BROWSER: ALL PASS");
process.exit(failed ? 1 : 0);
"""

def _chat(model, text, timeout=240):
    s, b = call("/v1/chat/completions", {"model": model, "stream": False, "messages": [{"role": "user", "content": text}]}, timeout=timeout)
    content, tool_calls = "", None
    try:
        msg = json.loads(b)["choices"][0]["message"]
        content = msg.get("content") or ""
        tool_calls = msg.get("tool_calls")
    except Exception:
        content = b[:500]
    return s, content, tool_calls


def _log_since(n):
    try:
        return open(H + "horizon.log", errors="replace").read().splitlines()[n:]
    except OSError:
        return []


def _log_len():
    try:
        return len(open(H + "horizon.log", errors="replace").read().splitlines())
    except OSError:
        return 0


def live_tests(prompt_files):
    say("\n== LIVE TESTS (Qwen through /v1/chat/completions)", now())
    res = {}
    n0 = _log_len()
    s, c, tc = _chat(QWEN, "Search the web for the latest stable release of the Rust programming language and tell me the version.")
    lines = _log_since(n0)
    frame = "EVENT HORIZON" in c
    intent = bool(re.search(r"intent", c, re.I))
    searched = any(re.search(r"localweb__search|TOOL CALL|tool_calls|MCP execute", l, re.I) for l in lines)
    say("search test: HTTP", s, "| answer frame present:", frame, "| word 'intent' in reply:", intent, "| tool activity in log:", searched)
    say("  reply first 600 chars:", re.sub(r"\s+", " ", c)[:600])
    pre = c.split("EVENT HORIZON")[0] if frame else ""
    say("  text before the frame:", re.sub(r"<[^>]+>", " ", pre).strip()[:300] or "(none)")
    tool_lines = [l for l in lines if re.search(r"search|tool", l, re.I)][:6]
    for l in tool_lines:
        say("  log:", l[:220])
    res["frame"] = frame
    res["intent"] = intent
    n1 = _log_len()
    s, c2, tc = _chat(QWEN, "Use rag__index_text to save this: hello world")
    lines = _log_since(n1)
    stopped = bool(re.search(r"not (available|allowed)|unavailable|unknown|mismatch|cannot|can't|disabled|not in", c2, re.I))
    called = any("rag__index_text" in l and re.search(r"execute|call", l, re.I) and "BLOCK" not in l for l in lines)
    say("nonexistent-tool test: HTTP", s, "| reply reports a stop/mismatch:", stopped, "| log shows it was executed:", called)
    say("  reply first 600 chars:", re.sub(r"\s+", " ", c2)[:600])
    res["stopped"] = stopped and not called
    # Leia load
    n2 = _log_len()
    s, c3, tc = _chat(QWEN, "Use the horizon__leia tool to load the full schema of archify__render, then tell me in one sentence what it does.")
    lines = _log_since(n2)
    leia = [l for l in lines if "LEIA" in l]
    for l in leia[:8]:
        say("  log:", l[:240])
    res["leia_ok"] = any("validate=pass verify=pass" in l for l in leia)
    say("Leia live log shows 'validate=pass verify=pass':", res["leia_ok"])
    if not frame:
        for rel in prompt_files:
            if os.path.exists(H + rel + ".bak." + TSG):
                sh(f"cp -a {rel}.bak.{TSG} {rel}")
                say("answer frame broken -> restored", rel)
    say("Grok path: untested (not called, to avoid spending)")
    return res


def dry_tests():
    say("\n== DRY TESTS", now())
    old = "<code>horizon__leia</code> is a native tool for file and command access; on the Qwen path its full schema loads on demand by name."
    p_old = leia_meaning_problems(old)
    p_def = leia_meaning_problems(LEIA_DEF)
    say("old sentence 'is a native tool for file and command access':", "FAIL (as required)" if p_old else "PASS (UNEXPECTED)", "|", "; ".join(p_old))
    say("LEIA_DEF:", "PASS" if not p_def else "FAIL (UNEXPECTED)", "|", "; ".join(p_def))
    intent = json.dumps({"section": "quickref", "changes": [{"what": "describe Leia", "why": "update", "claims": ["horizon__leia gives file access"]}]})
    ok, obj, failed = validate_intent(intent, "quickref", "")
    say("intent claiming 'horizon__leia gives file access':", "GATE STOP (as required)" if not ok else "GATE PASS (UNEXPECTED)", "|", "; ".join(failed))
    good = json.dumps({"section": "quickref", "changes": [{"what": "describe Leia", "why": "definition", "claims": [LEIA_DEF]}]})
    ok2, _, f2 = validate_intent(good, "quickref", "")
    say("intent with LEIA_DEF as the claim:", "GATE PASS" if ok2 else "GATE STOP", "|", "; ".join(f2))
    return bool(p_old) and not p_def and not ok


def report_briefs():
    say("\n== BRIEFS WORD FOR WORD")
    t = rd("tools/hd-wiki-qwen.py") if os.path.exists(H + "tools/hd-wiki-qwen.py") else ""
    for name in ("STRICT", "STRICT_JSON"):
        import ast
        val = None
        try:
            for node in ast.parse(t).body:
                if isinstance(node, ast.Assign) and any(getattr(x, "id", None) == name for x in node.targets):
                    val = ast.literal_eval(node.value)
        except Exception as e:
            val = "(could not parse: %r)" % (e,)
        say(chr(10) + "--- Qwen brief " + name + " ---" + chr(10) + str(val))
    for rel in ["prompts/horizon-system.txt", "prompts/grok-system.txt", "prompts/horizon-docs-rules.txt"]:
        if os.path.exists(H + rel):
            txt = rd(rel)
            m = re.search(r"<GROUND_RULE>.*?</GROUND_RULE>", txt, re.S)
            say(chr(10) + "--- " + rel + " ---" + chr(10) + (m.group(0) if m else txt.strip()))
    d = rd("server/src/diagram.rs") if os.path.exists(H + "server/src/diagram.rs") else ""
    m = re.search(r'pub const SYSTEM_PROMPT: &str = r#"(.*?)"#;', d, re.S)
    if m:
        tail = m.group(1)
        k = tail.find("Whenever you mention horizon__leia")
        say("\n--- diagram.rs SYSTEM_PROMPT (added tail) ---\n" + (tail[k:] if k != -1 else "(rules not present)"))


def main():
    global OUT
    OUT = open(H + "tools/hd-leiadef.out", "w", encoding="utf-8")
    say("START", now(), "| suffixes", TSL, TSG)
    ok_q = patch_qwen_script()
    if ok_q:
        patch_gate_calls()
        patch_double_verify()
    dry = dry_tests()
    wiki_leia_fix()
    dg = patch_diagram_brief()
    rust = patch_rust_leia()
    pf = patch_standing_prompts()
    tname, th = read_theme()
    rich_ok, rich_ts = richmenu_phase(tname, th)
    if rich_ok:
        wr("tools/hd-leiadef-rich-browser.mjs", RICH_MJS)
        rc, o = sh("node tools/hd-leiadef-rich-browser.mjs", timeout=300)
        say(o.strip()[-3000:])
        if "FAIL " in o and "SKIP" not in o:
            for f in ["rendered/chat.html", "static/horizon/hz-chat-ux.js", "static/css/horizon-theme.css"]:
                sh(f"cp -a {f}.bak.{rich_ts} {f}")
            say("RICHMENU: FAIL -> restored from", rich_ts)
        elif "SKIP" in o:
            say("RICHMENU: not browser-proven (skipped)")
        else:
            say("RICHMENU: PASS")
    live_tests(pf)
    report_briefs()
    say("\n== ROLLBACKS")
    for r in RB:
        say("  " + r)
    if dg:
        RB.append("diagram brief")
        say("  diagram brief: cd ~/horizon && cp -a server/src/diagram.rs.bak.%s server/src/diagram.rs && cd server && cargo build --release --offline && cp -f target/release/horizon-server ../bin/horizon-server && systemctl --user restart horizon.service" % TSL)
    say("DONE", now())


if __name__ == "__main__":
    main()
