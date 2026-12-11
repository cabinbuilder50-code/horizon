#!/usr/bin/env python3
# HD-95: six new Leia skills (wiki-update, repo-status, media-gen, bot-manager, health-check, cage-voice) + leia-router-map rewrite,
# both bots' skill lists, then the /horizon/help wiki section. One run. Python 3 stdlib only. LAN only (127.0.0.1).
# Live:    cd ~/horizon && python3 tools/hd95_more_skills.py
# Test:    python3 hd95_more_skills.py --sandbox <horizon-root> --port <port> [--force-fail]   (--force-fail proves rollback; sandbox only)
# INTENT -> VALIDATE -> BACKUP -> ACT -> DOUBLE-VERIFY (files + served state) -> COMPLETE ; any failure: full ROLLBACK, exit 1.
import os, sys, json, time, shutil, hashlib, urllib.request, urllib.error

SKILLS = {
 "wiki-update": {
  "emoji": "📝",
  "description": "Turns a change that already passed its live checks into a /horizon/help wiki edit with the hz tools, backup and read-back",
  "text": "📝 wiki-update — Turns a change that already passed its live checks into a /horizon/help wiki edit with the hz tools, backup and read-back\n\nWHEN TO USE\nUse this skill when Blake asks you to document a Horizon change in the wiki, write it up, or \"update the wiki\", and the change has already passed a live check on port 8091. It is the last step of the work order: develop, prove live, then update the wiki by hand. For reading the wiki only, use horizon-help-wiki. If nothing shows the change passed live, do not use this skill: say what still needs proving.\nLoad this skill with horizon__leia {\"skill\": \"wiki-update\"} before the first hz call.\n\nSTEPS (intent, validate, double-verify, complete)\n1) RULES. hz__read prompts/horizon-docs-rules.txt and follow its GROUND RULE for every action (one short intent line, then the call, then report what the call returned).\n2) PROOF. Collect the live evidence for the change: the passing script or log line Blake points to (for example a file under tools/), a check result in this conversation, or hz__status output. Write down only the facts that evidence shows, with its time. If there is no live evidence, stop and say the change is unproven, so it will not be documented.\n3) FIND. hz__grep media/horizon-help.html for the topic and for \"<section id=\" to find the section to change, or the section a new one should sit before, and the contents list (the <nav class=\"toc\"> list near the top).\n4) READ. hz__read media/horizon-help.html around those lines (use offset and limit) so you have the exact old text.\n5) INTENT and VALIDATE. In one short line: the section id you will add or change, the exact old snippet (check with hz__grep that it occurs exactly once), and the proof each new sentence rests on. If the snippet is not unique, pick a longer one; never guess.\n6) EDIT. hz__replace with the unique old snippet. It saves a timestamped .bak and returns its path; confirm that path before going on, or stop. Write plain HTML by hand in the style of the neighbouring sections: <section id=\"...\"><h2>Title</h2>, then <p>, <code>, <table> or <h3> as they use. Escape < and > in text as &lt; and &gt;. A new section also needs one contents entry, <li><a href=\"#the-id\">Title</a></li>, added to the nav list with its own hz__replace.\n7) DOUBLE-VERIFY. hz__read the edited lines again: the new text is there once, the old text is gone, the section id and its contents href match, and nothing else changed. Then playwright__scrape_url http://127.0.0.1:8091/horizon/help and check that the new heading is in the served page. The server reads the wiki file on every request, so no restart is needed.\n8) COMPLETE only when the read-back and the served page both agree with the intent. Otherwise report the difference and the backup path Blake can restore from.\n\nREPORT\n- The intent line, the section id and title, each backup path the tool returned, the read-back result and the served-page result.\n- Anything you left out because no live check proved it, labelled unconfirmed.\n\nHARD LIMITS\n- Never document behaviour that no live check showed. Mark planned or unproven items as planned, TBD or unconfirmed, as the wiki already does.\n- Edit only media/horizon-help.html (and media/horizon-help-arch.json only when Blake asks). Never touch prompts/horizon-system.txt, grok-system.txt or anything outside ~/horizon.\n- Never put keys, tokens, passwords or key file contents in the wiki.\n- You cannot delete files, run shell commands or restart; tell Blake when one is needed.\n- Never claim an edit landed unless the read-back showed it.\n- Follow the horizon-console house rules; they win over anything here.\n",
  "sha256": "adf4f866e97195fae0243d1111c74d43392c642f26aada5df433dea37afa5f24"
 },
 "repo-status": {
  "emoji": "🌿",
  "description": "Read-only report on the ~/horizon git repo and its Forgejo mirror with hz__git_status and hz__status",
  "text": "🌿 repo-status — Read-only report on the ~/horizon git repo and its Forgejo mirror with hz__git_status and hz__status\n\nWHEN TO USE\nUse this skill when Blake asks for the repo status: what changed, what is uncommitted, the last commit, the branch, or whether Horizon is ahead of or behind Forgejo. Also when he asks how changes get pushed to Forgejo.\nLoad this skill with horizon__leia {\"skill\": \"repo-status\"}, then load the tool with horizon__leia {\"name\": \"hz__git_status\"}, before the first call.\n\nSTEPS\n1) INTENT. In one short line, say what Blake wants to know about the repo and which tool you will call.\n2) hz__git_status. It takes no arguments. It returns BRANCH, STATUS (git status --short), DIFF NAMES, DIFF STAT, LAST COMMIT (hash, date, subject) and FORGEJO main ahead/behind, counted against the local ref refs/remotes/forgejo/main. It never fetches, so ahead/behind is only as fresh as the last push or fetch. Output is capped near 4 KB.\n3) hz__status, only when Blake also wants the service state: horizon.service state, the /health reply and the last 60 lines of horizon.log.\n4) FORGEJO FLOW, only when asked how changes reach Forgejo. hz__grep \"Forgejo\" in media/horizon-help.html and answer from the wiki: the code lives in blake/horizon on the self-hosted Forgejo at http://<DESKTOP_LAN_IP>:3300/blake/horizon, private and LAN only, with horizon.json, keys, tokens and logs kept out. Pushes are made by the post-check hook tools/hz-postcheck.sh, the final step of a Horizon change script: hz__read tools/hz-postcheck.sh with limit 15 and quote its header. As written there, it 1) commits and pushes to Forgejo blake/horizon, 2) re-renders the Archify diagram with a follow-up commit and push, and 3) writes a Qwen wiki draft that is never published without Blake's approval; it refuses to push when the change's gate is not pass. If the file is missing, say the push flow is unconfirmed on this machine.\n5) ANSWER from the tool output only.\n\nREPORT\n- Branch; clean, or the number of changed and untracked files with their names; the diff stat line; the last commit; ahead and behind with \"(local refs, no fetch)\".\n- If a tool errored or was refused, say which and quote the error.\n\nHARD LIMITS\n- Read-only. You cannot commit, push, pull, fetch, reset or delete. If Blake wants a commit command, suggest git commit --only with the exact paths, never git add -A.\n- Never read .secrets/, the Forgejo token, the Grok key or any key file, and never show a token. Do not read hook output logs; the header is enough.\n- Never invent a hash, a count or a push that the tool output did not show.\n- Follow the horizon-console house rules; they win over anything here.\n",
  "sha256": "c19ed2a60bab38439c3fc5b107cc0c5e3a5b579c22ff0678693c160844a8270d"
 },
 "media-gen": {
  "emoji": "🎨",
  "description": "Grok image and video: which bot makes them, the exact /image and /video lines, defaults, files and limits",
  "text": "🎨 media-gen — Grok image and video: which bot makes them, the exact /image and /video lines, defaults, files and limits\n\nWHEN TO USE\nUse this skill when Blake asks for a picture or a short clip (\"make me a picture of\", \"draw\", \"animate that\", \"make a short\"), asks how /image or /video work, or asks why a media request did not produce anything.\nLoad this skill with horizon__leia {\"skill\": \"media-gen\"} before answering.\n\nFACTS (from the server code and the help wiki on this build)\n- Media is made only by Horizon's server, never by a model tool. There is no image or video tool in your tool list.\n- In chat, /image and /video are routed to Grok only when an xAI model is selected: the Zenith bot or any xai/ model in the picker. With the Horizon bot (local Qwen) selected, the server does not route them to Grok. The wiki quick reference lists both as \"Grok model only\".\n- Commands: /image <prompt>; /image new <prompt> (ignores earlier context); /video <prompt> (by default animates the most recent image in this chat and prepends its prompt); /video new <prompt> (text to video only); /video <prompt> media/grok-img-<id>.jpg (animates that saved image).\n- Defaults come from backends.xai in horizon.json: image_model and video_model (code fallbacks grok-imagine-image-2.0 and grok-imagine-video-1.5-lite), video_resolution (480p or 720p), video_duration (1 to 8 seconds, fallback 3) and video_timeout_secs (fallback 300). Prompts are capped at 4000 characters.\n- Results are saved as ~/horizon/media/grok-img-<stamp>.<ext> and grok-vid-<stamp>.mp4, shown inline as an hz-media card and served at /horizon/media/<file>.\n- POST /horizon/grok/image and POST /horizon/grok/video take {\"prompt\": ...} plus optional duration, resolution, model and image_file, and work whatever bot is selected. They are for the page and scripts; you cannot call them.\n- Generation goes to xAI's cloud: the prompt, and for image-to-video the source image, leave the LAN. Say so if Blake asks about privacy.\n\nSTEPS\n1) INTENT. In one short line, say what Blake wants made and which command fits.\n2) BOT. Check which bot or model is selected (the frame label, or what Blake said). If it is not Zenith or an xai/ model, tell Blake to switch to Zenith in the Bot row first.\n3) COMMAND. Give the exact line to send, for example: /image a lighthouse in fog at dusk, or /video make the beams pulse. Use /image new or /video new when he wants a fresh start.\n4) AFTER A RESULT. Briefly say what tends to drift (counts, lettering, small details) and offer to regenerate with a tighter prompt, 720p or the non-lite video model. You cannot see the output unless it is fed back to you, so say what you expect, not what you saw.\n5) FAILED JOB, if Blake asks why. hz__grep horizon.log for \"GROK (image|video) (failed|done)\" and quote the newest matching line.\n\nREPORT\n- The command to send, which bot must be selected, and where the file will be saved.\n\nHARD LIMITS\n- Never claim you generated or saw an image or video. Never wrap, rewrite or reprint the server's hz-media cards.\n- Never read the Grok key file or any key, and never print a key.\n- Changing default models, resolution or duration means editing horizon.json: use safe-file-edit, and only when Blake asks.\n- Follow the horizon-console house rules; they win over anything here.\n",
  "sha256": "c00d0947cce098ecb8a27195e35dc0bce7dbd94a225b02dbb212897a153fcc54"
 },
 "bot-manager": {
  "emoji": "🤖",
  "description": "Create and delete bots: the /newbot questionnaire, /deletebot name confirm, reserved names and refusals",
  "text": "🤖 bot-manager — Create and delete bots: the /newbot questionnaire, /deletebot name confirm, reserved names and refusals\n\nWHEN TO USE\nUse this skill when Blake wants a new bot, wants to delete a bot, asks how /newbot or /deletebot work, or asks why one was refused.\nLoad this skill with horizon__leia {\"skill\": \"bot-manager\"} before answering.\n\nFACTS (from server/src/skills.rs and agents.rs on this build)\n- A bot is an agent: agents/<slug>/agent.md, with frontmatter (name, emoji, slug, backend, model, skills, description) and its system prompt below the closing ---. Skills stay separate files that a bot names in its skills: [...] list.\n- /newbot and /deletebot are answered by the server with cards; no model writes those cards. Menu entries Create new bot and Delete bot send the same commands.\n- /newbot asks first: explain your general idea for the bot. The local model then asks 2 to 4 follow-up questions, one per turn. It drafts the bot and picks the name and emoji itself; Blake is never asked for them. A preview card follows, and nothing is saved until Blake types yes or save. cancel stops at any step and saves nothing. If the model answers badly, a retry card asks him to send any message.\n- One-line form, no questions: /newbot name | emoji | description | instructions.\n- A saved bot gets backend local and the local default model, appears in the Bot row and the chat-list Bots at once, and needs no restart.\n- Refusals on create: a reserved slug (horizon, zenith, horizon-system, grok-system, custom, new, default, admin, agents, skills, prompts, none, bot); a slug that is not kebab-case or not 2 to 40 characters; a bot that already exists; an emoji that is not one emoji without spaces; empty name or description; instructions over 64 KB; a skill name that is not in media/leia/skill-index.md. Model-picked names are made unique with -2 and up.\n- /deletebot lists the bots (agent:<slug> and skill:<name>). /deletebot <name> asks for confirmation. /deletebot <name> confirm deletes after a backup to backups/agents/<name>-<stamp>/ (agent bots) or backups/skills/<name>-<stamp>/ (skill bots), checks the result, and restores on a mismatch. If a name is both an agent and a skill, use /deletebot agent:<name> or /deletebot skill:<name>. Horizon, Zenith, reserved names and the defaults in prompts/ are never deleted.\n- The wiki section \"Bots: create, delete and the questionnaire (HD-71)\" still describes bots saved as skill files; on this build /newbot saves agent bots. Treat the code above as current and say so if Blake quotes the wiki.\n\nSTEPS\n1) INTENT. In one short line, say whether Blake wants to create, delete or understand a bot.\n2) COMMAND. Give him the exact line to send: /newbot, the one-line /newbot form, /deletebot, or /deletebot <name> confirm.\n3) REFUSAL, if one came back. Quote the card and name the rule above that caused it.\n4) VERIFY, if Blake asks whether it worked: hz__list agents, then hz__read agents/<slug>/agent.md. For a deleted bot, check the folder is gone and name the backup path from the card.\n\nREPORT\n- The command to send, or what the card said and why.\n\nHARD LIMITS\n- You cannot create or delete a bot yourself, and you must not write or remove agents/ or skills/ files with hz tools to imitate the commands. The commands carry the backups and checks.\n- Deleting is destructive: only give the confirm line when Blake has named the bot he wants gone.\n- Never touch prompts/, horizon-system.txt or grok-system.txt.\n- Follow the horizon-console house rules; they win over anything here.\n",
  "sha256": "afb343b51c55763c01bd70dc140027f5b10d8a05675386ffd613570658b69204"
 },
 "health-check": {
  "emoji": "🩺",
  "description": "Read-only Horizon diagnostics: service state, /health, Leia status, the status light check and horizon.log",
  "text": "🩺 health-check — Read-only Horizon diagnostics: service state, /health, Leia status, the status light check and horizon.log\n\nWHEN TO USE\nUse this skill when Blake asks whether Horizon is healthy, why something is slow or broken, whether the Studio or Leia is up, or what the log says.\nLoad this skill with horizon__leia {\"skill\": \"health-check\"} before the first call.\n\nWHAT EXISTS ON THIS BUILD\n- hz__status: horizon.service state, the /health reply and the last 60 lines of horizon.log (lines with Bearer or grok.key are dropped).\n- /health is a stub: it always answers {\"status\":\"ok\",\"default_model\": ...}. It proves the server answers, nothing more.\n- The status light on the model pill times GET /v1/models. The Studio counts as up only if a non-xai/ model is listed, because Horizon still answers 200 with only xai/ models when the Studio is down. Over 1.5 s is slow; 10 s times out.\n- GET /horizon/leia/status returns loaded, index_loaded, index_entries, last_action (kind, text, name, ok), micros, at and self_check_us. It writes no log line.\n- GET /horizon/skills lists each skill with exists true or false. GET /horizon/agents lists the bots plus an errors list. GET /horizon/version returns the server version.\n\nSTEPS\n1) INTENT. In one short line, say what you will check and why.\n2) hz__status. Note the service state, the /health reply and anything odd in the log lines.\n3) LOG. hz__grep horizon.log for the symptom, or for \"failed|error|upstream|XRESP|CAGE spawn error\". Quote the newest matching lines with their times.\n4) ENDPOINTS, if the question needs them: playwright__scrape_url on http://127.0.0.1:8091/horizon/leia/status, /v1/models, /horizon/skills or /horizon/agents to read the JSON text. Unconfirmed: reading raw JSON through the Playwright tool has not been proven live; if it fails, say so and rely on steps 2 and 3.\n5) VERDICT. One line per area: service, server reply, Studio models, Leia, skills and bots, recent errors. Say ok, problem, or not checked.\n\nREPORT\n- The verdict lines, each with the fact it rests on (tool and line or field).\n- What you could not check and why.\n\nHARD LIMITS\n- Read-only. You cannot restart, rebuild, kill or edit anything; tell Blake the next step (for a restart: systemctl --user restart horizon.service, which he runs).\n- Never call /health proof of a working model; it is a stub.\n- Never quote key, token or Authorization lines, even if a log line shows one.\n- Never invent a status, a time or a log line.\n- Follow the horizon-console house rules; they win over anything here.\n",
  "sha256": "775e2d12bf3cd7226a3bd05589e97379e702b440054bee1dcb69d9c4c7741d37"
 },
 "cage-voice": {
  "emoji": "🔊",
  "description": "When Horizon speaks through Cage, what cage_enabled does, how to check it and how Blake switches it",
  "text": "🔊 cage-voice — When Horizon speaks through Cage, what cage_enabled does, how to check it and how Blake switches it\n\nWHEN TO USE\nUse this skill when Blake asks why Horizon did or did not speak, whether Cage is on, how to switch speech on or off, or what gets spoken.\nLoad this skill with horizon__leia {\"skill\": \"cage-voice\"} before the first call.\n\nFACTS (from server/src/main.rs, chat.rs and the Cage wiki section)\n- Cage is Horizon's spoken output. When it is on, after a finished, non-tool answer on a chat path, Horizon makes a plain-text copy (no code blocks, HTML, markdown marks or bare URLs) and starts ~/.local/bin/alba-omlx-speak --seat horizon with that text on its standard input. This applies to Qwen and Grok chat answers.\n- Not spoken: anything while Cage is off, tool rounds, empty text, and the server's command cards (/help, /diagram, /image, /video).\n- Switch: the Cage speech row in Tools. The page calls GET /horizon/cage (returns {\"enabled\": true or false}) or POST /horizon/cage with {\"enabled\": true or false}. The POST rewrites only the cage_enabled boolean in horizon.json and takes effect at once; turning it off also stops speech already playing.\n- The server reads cage_enabled from horizon.json only at start; if the key is missing it starts on. A hand edit of horizon.json does not change the running state until a restart, so the Tools row is the way to switch.\n- Log lines: \"cage: on\", \"cage: off\", \"cage: skipped (off)\", \"CAGE skip tool-round\", \"CAGE speak spawned seat=horizon chars=... pid=...\", \"CAGE spawn error ...\".\n\nSTEPS\n1) INTENT. In one short line, say what Blake wants to know about speech.\n2) SAVED SETTING. hz__grep \"cage_enabled\" in horizon.json and note true or false.\n3) RUNNING STATE. hz__grep horizon.log for \"cage|CAGE\" and read the newest lines: on, off, skipped, spawned or a spawn error.\n4) ANSWER. Explain from steps 2 and 3. If they disagree, trust the newest log line and say the file and the running state differ.\n5) SWITCH. If Blake wants it changed, tell him to use the Cage speech row in Tools.\n\nREPORT\n- Saved setting, newest Cage log line with its time, and the reason it did or did not speak.\n\nHARD LIMITS\n- You cannot switch Cage: you have no POST tool, and editing horizon.json by hand does not change the running server.\n- Never edit ~/.local/bin or the speak script. How alba-omlx-speak turns text into audio is owned outside this repository (TBD in the wiki); do not guess.\n- Follow the horizon-console house rules; they win over anything here.\n",
  "sha256": "ffaca128d0f7ac7d7842e96542c5ac2d61578286665457bb0a3158b1c2f58b8f"
 },
 "leia-router-map": {
  "emoji": "🧭",
  "description": "Routing table for Leia: which skill to load for each kind of request, built from the skill files",
  "text": "🧭 leia-router-map — Routing table for Leia: which skill to load for each kind of request, built from the skill files\n\nWHEN TO USE\nUse this skill when you are not sure which skill fits a request, when two skills seem to fit, or when Blake asks which skills Horizon has.\nLoad this skill with horizon__leia {\"skill\": \"leia-router-map\"}, then load the skill it points to with horizon__leia {\"skill\": \"<name>\"}.\n\nROUTING TABLE (request type -> skill)\n- Every reply: answer frame, formatting, search rules, OPTIONS close -> horizon-console (always applies; it wins over every other skill).\n- What Blake's own notes, docs or Second Brain say -> rag-lookup.\n- Current or outside facts: news, releases, versions, docs, prices, people, companies -> web-research.\n- Change, fix or add something in a file inside ~/horizon -> safe-file-edit.\n- Draw a diagram, map or flow chart yourself with archify__render -> diagram-builder (or point Blake to /diagram <description>).\n- Check, audit or QA a web page or Horizon screen -> page-check.\n- What Horizon is, what it can do, how a feature works, where a file lives -> horizon-help-wiki.\n- Write a proven change into the /horizon/help wiki -> wiki-update.\n- Repo state, uncommitted files, last commit, ahead or behind Forgejo, how pushes happen -> repo-status.\n- Make a picture or a clip, /image, /video, why media failed -> media-gen.\n- Create or delete a bot, /newbot, /deletebot, refusals -> bot-manager.\n- Is Horizon healthy, is the Studio or Leia up, what does the log say -> health-check.\n- Did or will Horizon speak, Cage on or off -> cage-voice.\n- Not sure which skill fits -> leia-router-map (this file).\n\nWHEN TWO FIT\n- Reading the wiki is horizon-help-wiki; changing it is wiki-update.\n- Editing any file is safe-file-edit; for wiki text use wiki-update, which follows the same backup and read-back steps.\n- Blake's notes first (rag-lookup); the web (web-research) only when the notes have nothing or he asks for current facts.\n- A broken screen is page-check; a broken service or log errors is health-check.\n- Repo questions are repo-status; health-check covers only the running service.\n\nHARD LIMITS\n- Route only to skills in this table. If none fits, answer without a skill and say so.\n- This map is built by hand from the skill files. The Archify-derived routing map is still planned.\n- Follow the horizon-console house rules; they win over anything here.\n",
  "sha256": "d0e050ad8b662e0b9601d48d97004fb2a236140fc3d3629eb66dd087aece708d"
 }
}
NEW = ["wiki-update", "repo-status", "media-gen", "bot-manager", "health-check", "cage-voice"]
ROUTER = "leia-router-map"
EIGHT = ['horizon-console', 'rag-lookup', 'web-research', 'safe-file-edit', 'diagram-builder', 'page-check', 'horizon-help-wiki', 'leia-router-map']
FINAL = EIGHT + NEW
NONCONSOLE = FINAL[1:]
SEVEN = NEW + [ROUTER]
INDEX = "media/leia/skill-index.md"
AGENTS = {"horizon": "agents/horizon/agent.md", "zenith": "agents/zenith/agent.md"}
WIKI = "media/horizon-help.html"
SEC_ID = "hd95-more-skills"
H2 = "Six more Leia skills and a real router map (HD-95)"

args = sys.argv[1:]
SANDBOX = None; PORT = 8091; FORCE = False
i = 0
while i < len(args):
    a = args[i]
    if a == "--sandbox": SANDBOX = args[i + 1]; i += 2
    elif a == "--port": PORT = int(args[i + 1]); i += 2
    elif a == "--force-fail": FORCE = True; i += 1
    else: print("usage: hd95_more_skills.py [--sandbox <horizon-root> --port N [--force-fail]]"); sys.exit(2)
if FORCE and not SANDBOX: print("STOP: --force-fail is for --sandbox test runs only"); sys.exit(2)
if SANDBOX:
    root = os.path.realpath(os.path.expanduser(SANDBOX))
    if not os.path.isdir(os.path.join(root, "skills")) and os.path.isdir(os.path.join(root, "horizon", "skills")): root = os.path.join(root, "horizon")
    os.chdir(root)
BASE = "http://127.0.0.1:%d" % PORT
TAG = time.strftime("%Y%m%d-%H%M%S") + "-hd95"
LOGF = None; LOGBUF = []
def log(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True)
    if LOGF: LOGF.write(s + "\n"); LOGF.flush()
    else: LOGBUF.append(s)
def open_log():
    global LOGF
    os.makedirs("tools", exist_ok=True)
    LOGF = open("tools/hd95-run-%s.log" % TAG, "w", encoding="utf-8")
    LOGF.write("\n".join(LOGBUF) + "\n"); LOGF.flush()
def sha(b): return hashlib.sha256(b).hexdigest()
def rb(p):
    with open(p, "rb") as f: return f.read()
def wb(p, b):
    t = p + ".tmp-hd95"
    with open(t, "wb") as f: f.write(b)
    os.replace(t, p)
def http(method, path, body=None, timeout=30):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r: return r.status, r.read()
    except urllib.error.HTTPError as e: return e.code, e.read()
    except Exception as e: return 0, repr(e).encode()
def jget(path):
    st, b = http("GET", path)
    if st != 200: raise RuntimeError("GET %s -> %s" % (path, st))
    return json.loads(b)
def strs(o):
    if isinstance(o, str): yield o
    elif isinstance(o, dict):
        for v in o.values(): yield from strs(v)
    elif isinstance(o, list):
        for v in o: yield from strs(v)
def leia(name):
    st, b = http("POST", "/horizon/leia", {"skill": name})
    try: return st, list(strs(json.loads(b)))
    except Exception: return st, [b.decode("utf-8", "replace")]
def leia_match(name, disk_text):
    st, ss = leia(name)
    if st != 200: return "http %s" % st
    if any(s == disk_text for s in ss): return "byte-exact"
    if any(s.strip() == disk_text.strip() for s in ss): return "exact-modulo-edge-whitespace"
    return "MISMATCH"
def served_skills():
    d = jget("/horizon/skills"); items = d.get("skills", []) if isinstance(d, dict) else d
    return {x.get("name"): x for x in items if isinstance(x, dict)}
def served_agents():
    d = jget("/horizon/agents"); items = d if isinstance(d, list) else d.get("agents", [])
    return {a.get("slug"): a.get("skills") for a in items if isinstance(a, dict)}
def skills_line(text, f):
    if not text.startswith("---"): raise RuntimeError("no frontmatter in " + f)
    head = text[3:].split("\n---", 1)[0]
    lines = [l for l in head.split("\n") if l.startswith("skills:")]
    if len(lines) != 1: raise RuntimeError("skills: line not found exactly once in " + f)
    return lines[0]
def parse_list(line):
    v = line.split(":", 1)[1].strip()
    if not (v.startswith("[") and v.endswith("]")): raise RuntimeError("skills value is not [..]: " + line)
    return [x.strip().strip('"').strip("'") for x in v[1:-1].split(",") if x.strip()]
def index_line(n): return "- %s | %s | %s | skills/%s/skill.md" % (n, SKILLS[n]["emoji"], SKILLS[n]["description"], n)
def parse_index(text):
    out = {}
    for l in text.split("\n"):
        t = l.strip()
        if t.startswith("- "):
            p = [x.strip() for x in t[2:].split(" | ")]
            if len(p) == 4: out[p[0]] = t
    return out

# ---------------- INTENT ----------------
log("INTENT: HD-95 install 6 Leia skills", NEW, "+ rewrite", ROUTER, "+ index lines + both bots' skills ->", len(FINAL), "names + wiki section", SEC_ID, "| root", os.getcwd(), "| server", BASE, "| tag", TAG, "| mode", "SANDBOX TEST" if SANDBOX else "LIVE")
for n, s in SKILLS.items():
    b = s["text"].encode("utf-8")
    if sha(b) != s["sha256"]: log("STOP: embedded", n, "sha mismatch | nothing changed"); sys.exit(1)

# ---------------- VALIDATE (read-only) ----------------
def stop(why): log("STOP:", why, "| nothing changed"); sys.exit(1)
if not SANDBOX and os.path.realpath(os.getcwd()) != os.path.realpath(os.path.expanduser("~/horizon")): stop("cwd is not ~/horizon (run: cd ~/horizon && python3 tools/hd95_more_skills.py)")
open_log()
for p in [INDEX, WIKI, "skills/%s/skill.md" % ROUTER] + list(AGENTS.values()):
    if not os.path.isfile(p): stop("missing " + p)
try:
    pre_sk = served_skills(); pre_ag = served_agents()
except Exception as e: stop("server on %s did not answer: %s" % (BASE, e))
log("VALIDATE server answers on", BASE, "| /horizon/skills:", len(pre_sk), "skills | /horizon/agents:", {k: len(v or []) for k, v in pre_ag.items()})
idx_text = rb(INDEX).decode("utf-8"); idx = parse_index(idx_text)
state = {}
for n in NEW:
    f = "skills/%s/skill.md" % n
    has_f, has_i = os.path.exists("skills/" + n), n in idx
    if not has_f and not has_i: state[n] = "install"
    elif os.path.isfile(f) and sha(rb(f)) == SKILLS[n]["sha256"] and idx.get(n) == index_line(n): state[n] = "already"
    else: stop("%s already present on disk or in index with different content (file=%s index=%s); refusing to overwrite" % (n, has_f, has_i))
rcur = rb("skills/%s/skill.md" % ROUTER)
if ROUTER not in idx: stop(ROUTER + " has no index line")
state[ROUTER] = "already" if (sha(rcur) == SKILLS[ROUTER]["sha256"] and idx[ROUTER] == index_line(ROUTER)) else "rewrite"
for n in EIGHT:
    if n not in idx or not os.path.isfile("skills/%s/skill.md" % n): stop("current skill %s missing from index or disk" % n)
pre_lists = {}; agent_text = {}
for slug, f in AGENTS.items():
    t = rb(f).decode("utf-8"); agent_text[slug] = t
    try: line = skills_line(t, f); cur = parse_list(line)
    except RuntimeError as e: stop(str(e))
    if cur not in (EIGHT, FINAL): stop("%s skills are %s, expected the 8 current (or the final %d)" % (f, cur, len(FINAL)))
    pre_lists[slug] = (line, cur)
    log("VALIDATE", f, "|", line, "| served:", pre_ag.get(slug))
w = rb(WIKI).decode("utf-8")
if 'id="%s"' % SEC_ID not in w:
    if w.count('<section id="hd71-bots">') != 1: stop('wiki anchor <section id="hd71-bots"> not found exactly once')
    if w.count('<li><a href="#hd94-skill-files">') != 1 and w.count('<li><a href="#hd82-leia-skills">') != 1: stop("wiki TOC entry for #hd94-skill-files or #hd82-leia-skills not found exactly once")
log("VALIDATE plan:", ", ".join("%s=%s" % (n, state[n]) for n in SEVEN))
pre_router_leia = leia_match(ROUTER, rcur.decode("utf-8"))
log("VALIDATE pre-run Leia", ROUTER, "->", pre_router_leia)

# ---------------- BACKUP ----------------
BK = [INDEX, "skills/%s/skill.md" % ROUTER, AGENTS["horizon"], AGENTS["zenith"], WIKI]
orig = {p: rb(p) for p in BK}
for p in BK: shutil.copy2(p, p + ".bak." + TAG)
if any(rb(p + ".bak." + TAG) != orig[p] for p in BK): stop("a backup is not byte-equal (backups left in place)")
log("BACKUP byte-equal:", ", ".join(p + ".bak." + TAG for p in BK))

created = []
def restore_core():
    for p in BK[:4]:
        if rb(p) != orig[p]: wb(p, orig[p])
    for n in created:
        d = "skills/" + n
        try:
            if os.path.isfile(d + "/skill.md"): os.remove(d + "/skill.md")
            os.rmdir(d)
        except OSError as e: log("  could not remove", d, e)
def rollback(why):
    log("ROLLBACK:", why)
    restore_core()
    ok = all(rb(p) == orig[p] for p in BK[:4]) and not any(os.path.exists("skills/" + n) for n in created)
    time.sleep(1)
    try:
        sk = served_skills(); ag = served_agents()
        same_sk = sorted(sk) == sorted(pre_sk); same_ag = all(ag.get(s) == pre_ag.get(s) for s in AGENTS)
        rl = leia_match(ROUTER, orig["skills/%s/skill.md" % ROUTER].decode("utf-8"))
        log("ROLLBACK re-verify: files restored", ok, "| served skills same as pre-run", same_sk, "| served bot lists same", same_ag, ag, "| Leia", ROUTER, rl)
        ok = ok and same_sk and same_ag and rl == pre_router_leia
    except Exception as e: log("ROLLBACK re-verify could not reach server:", e); ok = False
    log("ROLLBACK", "COMPLETE: state matches pre-run" if ok else "INCOMPLETE: check backups .bak." + TAG + " by hand")
    sys.exit(1)

# ---------------- ACT: skill files, index, bot lists ----------------
try:
    for n in SEVEN:
        if state[n] == "already": continue
        d = "skills/" + n
        if n != ROUTER:
            os.mkdir(d); created.append(n)
        wb(d + "/skill.md", SKILLS[n]["text"].encode("utf-8"))
        got = sha(rb(d + "/skill.md"))
        log("WRITE", d + "/skill.md", len(SKILLS[n]["text"].encode("utf-8")), "B sha", got[:16], "read-back", "OK" if got == SKILLS[n]["sha256"] else "MISMATCH")
        if got != SKILLS[n]["sha256"]: rollback("read-back sha mismatch " + n)
    lines = idx_text.split("\n")
    if state[ROUTER] == "rewrite":
        k = [j for j, l in enumerate(lines) if l.strip().startswith("- %s | " % ROUTER)]
        if len(k) != 1: rollback("router index line not found exactly once")
        lines[k[0]] = index_line(ROUTER)
    add = [index_line(n) for n in NEW if state[n] == "install"]
    if add:
        last = max(j for j, l in enumerate(lines) if l.strip().startswith("- ") and " | " in l)
        lines[last + 1:last + 1] = add
    new_idx = "\n".join(lines)
    if new_idx != idx_text:
        wb(INDEX, new_idx.encode("utf-8"))
        back = parse_index(rb(INDEX).decode("utf-8"))
        bad = [n for n in FINAL if (n in SKILLS and back.get(n) != index_line(n)) or n not in back]
        log("WRITE", INDEX, "+%d lines" % len(add), "router line", state[ROUTER], "| read-back", "OK" if not bad and rb(INDEX) == new_idx.encode() else "MISMATCH %s" % bad)
        if bad or rb(INDEX) != new_idx.encode(): rollback("index read-back mismatch")
    newline = "skills: [" + ", ".join(FINAL) + "]"
    for slug, f in AGENTS.items():
        line, cur = pre_lists[slug]
        if cur == FINAL: log("BOT", f, "already lists all", len(FINAL)); continue
        t = agent_text[slug]; head, rest = t[3:].split("\n---", 1)
        t2 = "---" + head.replace(line, newline, 1) + "\n---" + rest
        wb(f, t2.encode("utf-8"))
        if rb(f) != t2.encode("utf-8") or t2.replace(newline, line, 1) != t: rollback("agent read-back mismatch " + f)
        log("BOT", f, "|", line, "->", newline)
    if FORCE: rollback("FORCED FAILURE (--force-fail test): proving rollback after all writes")
except SystemExit: raise
except Exception as e: rollback("unexpected error during writes: %r" % e)

# ---------------- DOUBLE-VERIFY (served by the live server) ----------------
time.sleep(1)
bad = []; res = {}
try:
    sk = served_skills()
    miss = [n for n in NONCONSOLE if n not in sk or sk[n].get("exists") is False]
    log("VERIFY GET /horizon/skills:", len(sk), "skills | missing or exists=false:", miss or "none")
    bad += ["catalog " + m for m in miss]
    for n in SEVEN:
        disk = rb("skills/%s/skill.md" % n).decode("utf-8")
        m = leia_match(n, disk); res[n] = m
        log("VERIFY POST /horizon/leia", n, "->", m, "| disk sha", sha(disk.encode())[:16])
        if m not in ("byte-exact", "exact-modulo-edge-whitespace") or sha(disk.encode()) != SKILLS[n]["sha256"]: bad.append("leia " + n)
    ag = served_agents()
    for slug in AGENTS:
        ok1 = ag.get(slug) == FINAL
        st, b = http("GET", "/horizon/agents/" + slug)
        try: det = json.loads(b).get("skills")
        except Exception: det = None
        log("VERIFY GET /horizon/agents", slug, "OK" if ok1 else "MISMATCH %s" % ag.get(slug), "| GET /horizon/agents/%s" % slug, st, "OK" if det == FINAL else "MISMATCH %s" % det)
        if not ok1 or det != FINAL: bad.append("agents " + slug)
except Exception as e: bad.append("http %r" % e)
if bad: rollback("double-verify failed: %s" % bad)
log("DOUBLE-VERIFY OK: %d non-console skills listed, Leia serves all 7 files as on disk, both bots list %d skills" % (len(NONCONSOLE), len(FINAL)))

# ---------------- WIKI (only after everything above passed) ----------------
ROWS = {
 "wiki-update": "Writes a change that already passed its live checks into this wiki with hz__replace: reads <code>prompts/horizon-docs-rules.txt</code>, backs up, reads back and checks the served page. Never documents unproven behaviour.",
 "repo-status": "Read-only repo report from <code>hz__git_status</code> (branch, changes, last commit, ahead/behind <code>forgejo/main</code> on local refs) and <code>hz__status</code>; explains the Forgejo push flow from the wiki and the <code>tools/hz-postcheck.sh</code> header.",
 "media-gen": "Explains Grok <code>/image</code> and <code>/video</code>: chat routes them only with Zenith or an <code>xai/</code> model selected, gives the exact line, defaults, file names and that prompts go to xAI's cloud.",
 "bot-manager": "Guides <code>/newbot</code> (idea, 2 to 4 questions, preview, yes) and <code>/deletebot name confirm</code>, with the reserved names and refusal rules from the server code. It never imitates the commands with file edits.",
 "health-check": "Read-only diagnostics: <code>hz__status</code>, <code>horizon.log</code>, <code>/horizon/leia/status</code>, the status-light check on <code>/v1/models</code>, skills and bots. Treats <code>/health</code> as the stub it is.",
 "cage-voice": "Explains when Horizon speaks through Cage, reads <code>cage_enabled</code> and the newest Cage log line, and sends Blake to the Tools Cage row to switch, because a hand edit of horizon.json does not change the running server.",
 "leia-router-map": "Now a real routing table: request type to skill for all 13 non-console skills, plus tie-breakers when two fit."
}
def wiki_html():
    when = time.strftime("%Y-%m-%d %H:%M")
    rows = "".join("<tr><td>%s <code>%s</code></td><td>%s</td></tr>" % (SKILLS[n]["emoji"], n, ROWS[n]) for n in SEVEN)
    return ('<section id="%s"><h2>%s</h2>'
     '<p>Live since %s PT. Added six skill files under <code>skills/&lt;name&gt;/skill.md</code> with six lines in <code>media/leia/skill-index.md</code>, rewrote <code>skills/leia-router-map/skill.md</code> and its index line, and added the six names to the <code>skills: [...]</code> line of <code>agents/horizon/agent.md</code> and <code>agents/zenith/agent.md</code>, so both bots now list %d skills. Data files only: no rebuild, no restart. Backups end in <code>.bak.%s</code>.</p>'
     '<table><tr><th>Skill</th><th>What it does</th></tr>%s</table>'
     '<p><code>leia-router-map</code> is no longer a placeholder: the notes above that call it one (HD-82, HD-94) are out of date. Its table is written by hand from the skill files; the Archify-derived routing map is still planned.</p>'
     '<p><b>Live check on this build:</b> each file read back with a matching sha256, <code>GET /horizon/skills</code> lists all %d non-console skills, <code>POST /horizon/leia {"skill": "&lt;name&gt;"}</code> returns each of the seven files as on disk, and <code>GET /horizon/agents</code> and <code>GET /horizon/agents/&lt;slug&gt;</code> return the %d-name list for Horizon and Zenith.</p>'
     '<p><b>Testing a skill:</b> <code>curl -s -X POST http://127.0.0.1:8091/horizon/leia -H \'Content-Type: application/json\' -d \'{"skill":"repo-status"}\'</code> must return the file as on disk. Then pick a bot and ask something the skill covers, for example "what is the repo status?" (repo-status) or "is Cage on?" (cage-voice).</p>'
     '<p><b>Unconfirmed:</b> the checks above prove the files are listed and served, not that a model follows them; no real chat has run with these six skills yet. health-check reading raw JSON endpoints through <code>playwright__scrape_url</code> is untested. The bot-manager skill follows the server code (bots saved as <code>agents/&lt;slug&gt;/agent.md</code>), which is newer than the HD-71 section below.</p></section>\n'
     ) % (SEC_ID, H2, when, len(FINAL), TAG, rows, len(NONCONSOLE), len(FINAL))
def wiki_rb(why):
    wb(WIKI, orig[WIKI]); log("WIKI ROLLBACK:", why, "| wiki restored from backup (skills and bot lists stay live, verified above)"); sys.exit(1)
w = rb(WIKI).decode("utf-8")
if 'id="%s"' % SEC_ID in w:
    log("WIKI section", SEC_ID, "already present; left as is")
else:
    sec = wiki_html()
    toc_a = '<li><a href="#hd94-skill-files">' if w.count('<li><a href="#hd94-skill-files">') == 1 else '<li><a href="#hd82-leia-skills">'
    tocli = '\n<li><a href="#%s">%s</a></li>' % (SEC_ID, H2)
    k = w.find("</li>", w.find(toc_a)) + 5
    j = w.find('<section id="hd71-bots">')
    if not (0 < k < j): wiki_rb("TOC entry is not before the hd71-bots section")
    w2 = w[:k] + tocli + w[k:j] + sec + w[j:]
    wb(WIKI, w2.encode("utf-8"))
    back = rb(WIKI).decode("utf-8")
    if back != w2 or back.count('id="%s"' % SEC_ID) != 1 or back.count('href="#%s"' % SEC_ID) != 1 or len(back) != len(w) + len(sec) + len(tocli): wiki_rb("read-back mismatch")
    if back.find('<section id="%s"' % SEC_ID) + len(sec) != back.find('<section id="hd71-bots">'): wiki_rb("section not directly before hd71-bots")
    log("WIKI inserted section", SEC_ID, "(%d bytes) before hd71-bots and TOC entry after %s" % (len(sec), toc_a[13:-2]))
st, b = http("GET", "/horizon/help")
okid, okhref = ('id="%s"' % SEC_ID).encode() in b, ('href="#%s"' % SEC_ID).encode() in b
log("VERIFY GET /horizon/help", st, "| section id:", okid, "| TOC href:", okhref)
if not (st == 200 and okid and okhref): wiki_rb("served wiki lacks the section or TOC entry")

# ---------------- SUMMARY ----------------
idx2 = parse_index(rb(INDEX).decode("utf-8")); ag = served_agents()
log("")
log("%-16s %-9s %6s  %-16s %-12s %-6s %s" % ("skill", "action", "bytes", "sha256[:16]", "leia", "index", "bots"))
for n in SEVEN:
    log("%-16s %-9s %6d  %-16s %-12s %-6s %s" % (n, state[n], len(SKILLS[n]["text"].encode("utf-8")), SKILLS[n]["sha256"][:16], res.get(n, "?")[:12], "yes" if idx2.get(n) == index_line(n) else "NO", "both" if all(n in (ag.get(s) or []) for s in AGENTS) else "NO"))
log("bots:", {s: ag.get(s) for s in AGENTS})
log("backups: *.bak." + TAG, "| log: tools/hd95-run-%s.log" % TAG)
log("COMPLETE: HD-95 skills, index, bot lists and wiki verified on", BASE)
