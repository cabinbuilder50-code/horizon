#!/usr/bin/env bash
# INTENT: add prompt descriptions (horizon.json "prompt_descriptions") served as "descriptions" by /horizon/prompts and shown in the Prompt picker. VALIDATE: anchors exist exactly once, JSON valid. DOUBLE-VERIFY: live /horizon/prompts has descriptions, served page has the description logic, /health 200, headless render if possible. COMPLETE only if all pass, else restore backups + old binary and restart.
set -Eeuo pipefail
STEP="init"
DONE=0
on_err() { rc=$?; echo "FAILED at step [$STEP] (line $1, exit $rc)" >&2
  if [ "$DONE" = 0 ] && [ "${#BACKUPS[@]}" -gt 0 ]; then DONE=1; rollback "unexpected error in step [$STEP]" 5; fi
}
trap 'on_err $LINENO' ERR
H="$HOME/horizon"; cd "$H"
TS="$(date +%Y%m%d-%H%M%S)"; SUF="$TS-descriptions"
JSON="horizon.json"; RS="server/src/main.rs"; PAGE="rendered/chat.html"; BIN="bin/horizon-server"
BACKUPS=()
step() { STEP="$1"; echo; echo "==== STEP $1  $(date '+%I:%M:%S %p %Z')"; }
bk() { local f="$1"; [ -e "$f" ] || return 0; cp -a "$f" "$f.bak.$SUF"; BACKUPS+=("$f -> $f.bak.$SUF"); echo "backup: $f.bak.$SUF"; }

TMPD="$(mktemp -d /tmp/hd-prompt-desc.XXXXXX)"; trap 'rm -rf "$TMPD"' EXIT
cat > "$TMPD/patch.py" <<'PY'
import json, sys
JSON, RS, PAGE = "horizon.json", "server/src/main.rs", "rendered/chat.html"


def once(name, s, a, probs):
    n = s.count(a)
    print("  anchor %-28s x%d" % (name, n))
    if n != 1:
        probs.append("%s found %d times" % (name, n))


RUST_FN = r'''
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
'''

JS_HELPERS = r'''
  /* HD-PROMPT-DESC BEGIN: display descriptions from horizon.json "prompt_descriptions" (served as "descriptions"); the value sent stays the file name. */
  var descriptions = {}, filesSeen = [];
  function takeDescriptions(d) {
    if (d && d.defaults) defaults = d.defaults;
    if (d && d.descriptions && typeof d.descriptions === "object") descriptions = d.descriptions;
    if (d && Array.isArray(d.files)) filesSeen = d.files;
  }
  function descOf(f) { var d = f && descriptions[f]; return typeof d === "string" && d.trim() ? d.trim() : ""; }
  function backendTag(f) {
    if (!f) return "";
    var l = defaults.local === f, x = defaults.xai === f;
    if (l && !x) return "Qwen";
    if (x && !l) return "Grok";
    return "";
  }
  function shownDesc(f) {
    var d = descOf(f);
    if (!d) return { text: f || "", tag: "" };
    var shared = 0;
    Object.keys(descriptions).forEach(function (k) { if (descriptions[k] === d && (filesSeen.length === 0 || filesSeen.indexOf(k) !== -1)) shared++; });
    return { text: d, tag: shared > 1 ? backendTag(f) : "" };
  }
  function refreshDescriptions() {
    origFetch("/horizon/prompts", { cache: "no-store" }).then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (d) { takeDescriptions(d); addRows(); } }).catch(function () {});
  }
  /* HD-PROMPT-DESC END */
'''

RS_OLD = 'json_resp(s, 200, &json!({"files": promptpick::list(&ctx.home), "defaults": {"local": "horizon-system.txt", "xai": xai}}));'
JS_DEF = 'defaults = { local: "horizon-system.txt", xai: "grok-system.txt" };'
JS_PT = 'function promptText(b) { return get(PKEY + b) || lastUsed[b] || defaults[b]; }'
JS_BT = 'bt.textContent = (it.value === current ? "\\u25B8 " : "  ") + it.text;'
JS_ROW = 'text: "Prompt \\u00B7 " + promptText(b), label: "Prompt", value: promptText(b), glyph:'
JS_SPAN = 'if (sp.value) { var v = document.createElement("span"); v.className = "hz-pick-value"; v.textContent = sp.value; r.appendChild(v); }'
JS_DEFITEM = 'var items = [{ text: "Default \\u00B7 " + def, value: "", name: def }];'
JS_FILES = '(d.files || []).forEach(function (f) { if (f !== def) items.push({ text: f, value: f, name: f }); });'
JS_START = '<!-- HZ-PROMPT-LABEL END -->'


def patch():
    mode = sys.argv[1]
    js = open(JSON, encoding="utf-8").read()
    rs = open(RS, encoding="utf-8").read()
    pg = open(PAGE, encoding="utf-8").read()
    probs = []
    print("VALIDATE anchors:")
    try:
        cfg = json.loads(js)
        if not isinstance(cfg, dict):
            probs.append("horizon.json is not an object")
    except Exception as e:
        probs.append("horizon.json invalid: %r" % e); cfg = {}
    if "prompt_descriptions" in cfg:
        print("  horizon.json already has prompt_descriptions:", json.dumps(cfg["prompt_descriptions"]))
    once("rust prompts_list resp", rs, RS_OLD, probs)
    if "fn prompt_descriptions(" in rs:
        probs.append("rust already has fn prompt_descriptions")
    for nm, a in (("js defaults var", JS_DEF), ("js promptText", JS_PT), ("js menu text", JS_BT), ("js prompt row spec", JS_ROW),
                  ("js row text span", JS_SPAN), ("js default item", JS_DEFITEM), ("js file items", JS_FILES), ("js start", JS_START),
                  ("js export", "window.__hzPicks = {")):
        once(nm, pg, a, probs)
    if "HD-PROMPT-DESC" in pg:
        probs.append("page already has HD-PROMPT-DESC")
    if probs:
        print("STOP: " + "; ".join(probs)); sys.exit(3)
    if mode == "validate":
        print("VALIDATE: all anchors ok"); return

    if "prompt_descriptions" not in cfg:
        end = js.rstrip().rfind("}")
        head = js[:end].rstrip()
        sep = "" if head.endswith("{") else ","
        new = head + sep + '\n  "prompt_descriptions": {"horizon-system.txt": "general chat", "grok-system.txt": "general chat"}\n' + js[end:]
        json.loads(new)
        open(JSON, "w", encoding="utf-8").write(new)
        print("patched horizon.json (prompt_descriptions added)")

    new_resp = ('let files = promptpick::list(&ctx.home);\n'
                '    let descriptions = prompt_descriptions(&cfg, &files);\n'
                '    json_resp(s, 200, &json!({"files": files, "defaults": {"local": "horizon-system.txt", "xai": xai}, "descriptions": descriptions}));')
    rs = rs.replace(RS_OLD, new_resp, 1)
    i = rs.index(new_resp) + len(new_resp)
    j = rs.index("\n}\n", i) + len("\n}\n")
    rs = rs[:j] + RUST_FN + rs[j:]
    open(RS, "w", encoding="utf-8").write(rs)
    print("patched", RS)

    pg = pg.replace(JS_DEF, JS_DEF + "\n" + JS_HELPERS.rstrip("\n"), 1)
    pg = pg.replace(JS_PT, JS_PT + '\n  function promptShown(b) { var f = promptText(b); var s = shownDesc(f); return { text: s.text, tag: s.tag, file: f }; }', 1)
    pg = pg.replace(JS_ROW, 'text: "Prompt \\u00B7 " + promptText(b), label: "Prompt", value: promptShown(b).text, backendTag: promptShown(b).tag, glyph:', 1)
    pg = pg.replace(JS_SPAN, JS_SPAN + '\n      if (sp.backendTag) { var tg = document.createElement("span"); tg.className = "hz-desc-backend"; tg.textContent = " \\u00B7 " + sp.backendTag; r.appendChild(tg); }', 1)
    pg = pg.replace(JS_BT, JS_BT + '\n      if (it.backendTag) { var tg = document.createElement("span"); tg.className = "hz-desc-backend"; tg.textContent = " \\u00B7 " + it.backendTag; bt.appendChild(tg); }\n      if (it.file) bt.setAttribute("title", it.file);', 1)
    pg = pg.replace(JS_DEFITEM + "\n          " + JS_FILES,
                    'takeDescriptions(d);\n'
                    '          var ds = shownDesc(def);\n'
                    '          var items = [{ text: "Default \\u00B7 " + ds.text, backendTag: ds.tag, file: def, value: "", name: def }];\n'
                    '          (d.files || []).forEach(function (f) { if (f !== def) { var sf = shownDesc(f); items.push({ text: sf.text, backendTag: sf.tag, file: f, value: f, name: f }); } });', 1)
    k0 = pg.index(JS_START)
    k1 = pg.rfind("})();", 0, k0)
    pg = pg[:k1] + "refreshDescriptions();\n" + pg[k1:]
    pg = pg.replace('window.__hzPicks = {', 'window.__hzPicks = { descriptions: function () { return descriptions; }, shownDesc: shownDesc,', 1)
    css = ('<!-- HD-PROMPT-DESC STYLE BEGIN -->\n<style>.hz-desc-backend{color:#8a8f6a;opacity:.72;font-size:.9em;font-weight:400;margin-left:.15em}</style>\n'
           '<!-- HD-PROMPT-DESC STYLE END -->\n')
    k = pg.find("<!-- HZ-PROMPT-LABEL END -->")
    if k >= 0:
        k += len("<!-- HZ-PROMPT-LABEL END -->")
        pg = pg[:k] + css + pg[k:]
    else:
        pg = pg.replace("</body>", css + "</body>", 1)
    open(PAGE, "w", encoding="utf-8").write(pg)
    print("patched", PAGE)


patch()
PY

rollback() {
  "$H/tools/hz-postcheck.sh" --change "prompt descriptions (hd-prompt-labels)" --gate fail || true
  echo "ROLLBACK: restoring backups"
  for b in "${BACKUPS[@]}"; do src="${b##* -> }"; dst="${b%% -> *}"; cp -a "$src" "$dst" && echo "  restored $dst"; done
  systemctl --user restart horizon.service || true; sleep 2
  echo "MISMATCH: $1"
  echo "rollback commands:"; for b in "${BACKUPS[@]}"; do echo "  cp -a ${b##* -> } ${b%% -> *}"; done; echo "  systemctl --user restart horizon.service"
  exit "$2"
}

step "0 SNAPSHOT old /horizon/prompts"
OLD_PROMPTS="$(curl -s --max-time 10 http://127.0.0.1:8091/horizon/prompts || true)"
echo "$OLD_PROMPTS"

step "1 VALIDATE anchors"
RESUME=0
if grep -q '"prompt_descriptions"' "$JSON" && grep -q 'fn prompt_descriptions(' "$RS" && grep -q 'HD-PROMPT-DESC BEGIN' "$PAGE"; then
  RESUME=1
  for f in "$JSON" "$RS" "$PAGE" "$BIN"; do b="$(ls "$f".bak.*-descriptions 2>/dev/null | sort | tail -1)"; [ -n "$b" ] && BACKUPS+=("$f -> $b"); done
  echo "RESUME: sources already patched by an earlier run that stopped before the build; continuing from the build with the existing -descriptions backups (${#BACKUPS[@]} found)"
  printf '  %s\n' "${BACKUPS[@]}"
else
  python3 "$TMPD/patch.py" validate || { echo "STOP: anchor validation failed; nothing changed"; exit 3; }
fi

step "2 BACKUPS"
if [ "$RESUME" = 0 ]; then bk "$JSON"; bk "$RS"; bk "$PAGE"; bk "$BIN"; else echo "(resume: no new backups)"; fi

step "3 PATCH + JSON check"
if [ "$RESUME" = 0 ]; then if ! python3 "$TMPD/patch.py" patch; then rollback "patch failed" 3; fi; else echo "(resume: already patched)"; fi
python3 -c 'import json; d=json.load(open("horizon.json")); print("horizon.json valid; prompt_descriptions =", json.dumps(d.get("prompt_descriptions")))' || rollback "horizon.json invalid" 3
echo "-- leftover 'label' identifiers added by this feature (added diff lines):"
LEFT=0
for f in "$JSON" "$RS" "$PAGE"; do
  B="$f.bak.$SUF"; [ -f "$B" ] || B="$(ls "$f".bak.*-descriptions 2>/dev/null | sort | tail -1)"
  a="$( { diff "$B" "$f" || true; } | grep '^>' | grep -oi 'label' | wc -l || true)"
  r0="$( { diff "$B" "$f" || true; } | grep '^<' | grep -oi 'label' | wc -l || true)"
  echo "  $f: 'label' occurrences on added lines=$a, on removed lines=$r0 -> newly introduced: $((a - r0))"
  if [ "$a" -gt "$r0" ]; then LEFT=1; { diff "$B" "$f" || true; } | grep -E '^[<>]' | grep -i 'label' | cut -c1-200; fi
done
[ "$LEFT" = 0 ] || rollback "leftover label identifiers in added lines" 3

step "4 BUILD (cargo test, release) + install + restart"
cd server
set +e
cargo test --offline > "$TMPD/test.log" 2>&1
TRC=$?
set -e
grep -E '^test |^running|test result|^error' "$TMPD/test.log" | tail -60
TESTS="$(grep -h 'test result' "$TMPD/test.log" | awk '{for(i=1;i<=NF;i++) if($i=="passed;") s+=$(i-1)} END{print s+0}')"
echo "cargo test exit=$TRC; tests passed (sum over targets): $TESTS"
[ "$TRC" = 0 ] || { cd "$H"; rollback "cargo test failed" 4; }
set +e
cargo build --release --offline > "$TMPD/build.log" 2>&1
BRC=$?
set -e
tail -3 "$TMPD/build.log"
cd "$H"
[ "$BRC" = 0 ] || rollback "cargo build failed" 4
cp -f server/target/release/horizon-server "$BIN"
systemctl --user restart horizon.service
c=0
for i in $(seq 1 30); do c="$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8091/health || true)"; [ "$c" = 200 ] && break; sleep 1; done
echo "restart done; /health HTTP $c"

step "5 DOUBLE-VERIFY"
NEW_PROMPTS="$(curl -s --max-time 10 http://127.0.0.1:8091/horizon/prompts || true)"
PAGE_CODE="$(curl -s -o "$TMPD/page.html" -w '%{http_code}' --max-time 10 http://127.0.0.1:8091/admin/chat || true)"
HEALTH="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:8091/health || true)"
OK=yes; WHY=()
D1="$(printf '%s' "$NEW_PROMPTS" | python3 -c 'import json,sys
try: d=json.load(sys.stdin).get("descriptions") or {}
except Exception: d={}
print(str(d.get("horizon-system.txt",""))+"|"+str(d.get("grok-system.txt","")))')"
[ "$D1" = "general chat|general chat" ] || { OK=no; WHY+=("/horizon/prompts descriptions: $D1"); }
SAME="$(python3 -c 'import json,sys
try:
  a=json.loads(sys.argv[1]); b=json.loads(sys.argv[2]); print("yes" if a.get("files")==b.get("files") and a.get("defaults")==b.get("defaults") else "no")
except Exception: print("no")' "$OLD_PROMPTS" "$NEW_PROMPTS")"
[ "$SAME" = yes ] || { OK=no; WHY+=("files/defaults changed vs old output"); }
JS_OK=no; grep -q 'HD-PROMPT-DESC BEGIN' "$TMPD/page.html" && grep -q 'shownDesc' "$TMPD/page.html" && JS_OK=yes
if [ "$PAGE_CODE" != 200 ] || [ "$JS_OK" != yes ]; then OK=no; WHY+=("served /admin/chat HTTP $PAGE_CODE, description logic present: $JS_OK"); fi
[ "$HEALTH" = 200 ] || { OK=no; WHY+=("/health HTTP $HEALTH"); }
echo "descriptions: $D1 | files/defaults unchanged: $SAME | served page has description logic: $JS_OK (HTTP $PAGE_CODE) | /health $HEALTH"

CHAT="$(curl -s --max-time 120 -H 'Content-Type: application/json' -d '{"model":"Qwen4-35B-A3B-oQ4e-mtp","stream":false,"max_tokens":20,"messages":[{"role":"user","content":"Reply with the single word: ok"}]}' http://127.0.0.1:8091/v1/chat/completions || true)"
CHAT_LEN="$(printf '%s' "$CHAT" | python3 -c 'import json,sys
try: d=json.load(sys.stdin); print(len(((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""))
except Exception: print(0)')"
echo "chat check: reply content chars = $CHAT_LEN (informational)"

CHROME="$(command -v google-chrome || command -v google-chrome-stable || command -v chromium || command -v chromium-browser || true)"
if [ -n "$CHROME" ]; then
  timeout 60 "$CHROME" --headless=new --disable-gpu --no-sandbox --virtual-time-budget=10000 --dump-dom http://127.0.0.1:8091/admin/chat > "$TMPD/dom.html" 2>"$TMPD/chrome.err" || true
  HITS="$(grep -o 'Prompt [^<]*general chat[^<]*' "$TMPD/dom.html" | sort | uniq -c | tr '\n' ';')"
  if [ -n "$HITS" ]; then RENDER="PASS ($CHROME): Prompt row shows $HITS"
  else RENDER="not confirmed ($CHROME): no 'Prompt ... general chat' in headless DOM (dom bytes $(wc -c < "$TMPD/dom.html"); 'general chat' anywhere: $(grep -c 'general chat' "$TMPD/dom.html"))"; fi
else RENDER="headless browser not available (no chrome/chromium) - picker not rendered"; fi
echo "picker render check: $RENDER"

echo
echo "==== OLD /horizon/prompts"; echo "$OLD_PROMPTS"
echo "==== NEW /horizon/prompts"; echo "$NEW_PROMPTS"
echo "==== backups"; printf '  %s\n' "${BACKUPS[@]}"
echo "tests passed: $TESTS"
RB="$(for b in "${BACKUPS[@]}"; do printf 'cp -a %s %s; ' "${b##* -> }" "${b%% -> *}"; done)systemctl --user restart horizon.service"
echo "rollback: $RB"
if [ "$OK" = yes ]; then
  echo "COMPLETE: prompt descriptions live (API + picker JS). Refresh the chat page with Ctrl+Shift+R."
  "$H/tools/hz-postcheck.sh" --change "prompt descriptions (hd-prompt-labels)" --gate pass || exit 7
  exit 0
fi
rollback "${WHY[*]}" 5
