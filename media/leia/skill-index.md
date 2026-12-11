# Leia skill index

Leia's third mode: horizon__leia {"skill": "<name>"} returns skills/<name>/skill.md byte for byte.
One line per skill: - name | emoji | description | path. Written by /newbot and /deletebot (and POST /horizon/skills/new, /delete).

- horizon-console | 🛰️ | Horizon house rules: answer frame, formatting, search discipline, OPTIONS close, code, diagrams and the dev file map | skills/horizon-console/skill.md
- rag-lookup | 📚 | Answers from Blake's Second Brain RAG store with sources, using the three RAG read tools only | skills/rag-lookup/skill.md
- web-research | 🔎 | Sourced web research: localweb search, then scrape, then Playwright for pages that need JavaScript | skills/web-research/skill.md
- safe-file-edit | 🛠️ | Safe edits inside ~/horizon with the hz tools: intent, validate, backup, edit, read-back, check | skills/safe-file-edit/skill.md
- diagram-builder | 🗺️ | Turns a description into an Archify spec and renders it with archify__render | skills/diagram-builder/skill.md
- page-check | 📸 | Read-only audit of a web page or Horizon screen with a screenshot and page metadata | skills/page-check/skill.md
- horizon-help-wiki | 📖 | Answers what Horizon is or can do from the help wiki and its Archify spec, never from memory | skills/horizon-help-wiki/skill.md
- leia-router-map | 🧭 | Routing table for Leia: which skill to load for each kind of request, built from the skill files | skills/leia-router-map/skill.md
- wiki-update | 📝 | Turns a change that already passed its live checks into a /horizon/help wiki edit with the hz tools, backup and read-back | skills/wiki-update/skill.md
- repo-status | 🌿 | Read-only report on the ~/horizon git repo and its Forgejo mirror with hz__git_status and hz__status | skills/repo-status/skill.md
- media-gen | 🎨 | Grok image and video: which bot makes them, the exact /image and /video lines, defaults, files and limits | skills/media-gen/skill.md
- bot-manager | 🤖 | Create and delete bots: the /newbot questionnaire, /deletebot name confirm, reserved names and refusals | skills/bot-manager/skill.md
- health-check | 🩺 | Read-only Horizon diagnostics: service state, /health, Leia status, the status light check and horizon.log | skills/health-check/skill.md
- cage-voice | 🔊 | When Horizon speaks through Cage, what cage_enabled does, how to check it and how Blake switches it | skills/cage-voice/skill.md
- lan-rag | 🗄️ | Answers from the LAN copy of the Hermes Chroma store with the three read-only hzrag tools and local Qwen3-Embedding-0.6B embeddings | skills/lan-rag/skill.md
- benchmark-runner | 🧪 | Runs the settings sweep on a bot and posts its Archify start-to-peak ranges. Triggers: benchmark <bot>, run the sweep on <bot>, tune <bot> | skills/benchmark-runner/skill.md
