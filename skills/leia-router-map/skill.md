🧭 leia-router-map — Routing table for Leia: which skill to load for each kind of request, built from the skill files

WHEN TO USE
Use this skill when you are not sure which skill fits a request, when two skills seem to fit, or when Blake asks which skills Horizon has.
Load this skill with horizon__leia {"skill": "leia-router-map"}, then load the skill it points to with horizon__leia {"skill": "<name>"}.

ROUTING TABLE (request type -> skill)
- Every reply: answer frame, formatting, search rules, OPTIONS close -> horizon-console (always applies; it wins over every other skill).
- What Blake's own notes, docs or Second Brain say -> rag-lookup.
- Current or outside facts: news, releases, versions, docs, prices, people, companies -> web-research.
- Change, fix or add something in a file inside ~/horizon -> safe-file-edit.
- Draw a diagram, map or flow chart yourself with archify__render -> diagram-builder (or point Blake to /diagram <description>).
- Check, audit or QA a web page or Horizon screen -> page-check.
- What Horizon is, what it can do, how a feature works, where a file lives -> horizon-help-wiki.
- Write a proven change into the /horizon/help wiki -> wiki-update.
- Repo state, uncommitted files, last commit, ahead or behind Forgejo, how pushes happen -> repo-status.
- Make a picture or a clip, /image, /video, why media failed -> media-gen.
- Create or delete a bot, /newbot, /deletebot, refusals -> bot-manager.
- Is Horizon healthy, is the Studio or Leia up, what does the log say -> health-check.
- Did or will Horizon speak, Cage on or off -> cage-voice.
- Not sure which skill fits -> leia-router-map (this file).

WHEN TWO FIT
- Reading the wiki is horizon-help-wiki; changing it is wiki-update.
- Editing any file is safe-file-edit; for wiki text use wiki-update, which follows the same backup and read-back steps.
- Blake's notes first (rag-lookup); the web (web-research) only when the notes have nothing or he asks for current facts.
- A broken screen is page-check; a broken service or log errors is health-check.
- Repo questions are repo-status; health-check covers only the running service.

HARD LIMITS
- Route only to skills in this table. If none fits, answer without a skill and say so.
- This map is built by hand from the skill files. The Archify-derived routing map is still planned.
- Follow the horizon-console house rules; they win over anything here.
- benchmark-runner: runs the settings sweep on a named bot and posts its Archify start-to-peak range document; triggers: benchmark <bot>, run the sweep on <bot>, tune <bot>, benchmark all, run the sweep, sweep all bots, benchmark new bots, compare grok versions (auto-discovers every bot) HD-100: discover bots only with horizon__benchmark {"target": "list"} (after horizon__leia {"name": "horizon__benchmark"}); "benchmark <bot>" = that bot only; "benchmark all" or no target = every roster bot; triggers: benchmark <bot>, benchmark all, run the sweep on <bot>, tune <bot>.
- HD-102: benchmark-runner is LOCALS ONLY (backend local). Grok/xai bots are out of scope; "compare grok versions" is retired.
