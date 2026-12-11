🤖 bot-manager — Create and delete bots: the /newbot questionnaire, /deletebot name confirm, reserved names and refusals

WHEN TO USE
Use this skill when Blake wants a new bot, wants to delete a bot, asks how /newbot or /deletebot work, or asks why one was refused.
Load this skill with horizon__leia {"skill": "bot-manager"} before answering.

FACTS (from server/src/skills.rs and agents.rs on this build)
- A bot is an agent: agents/<slug>/agent.md, with frontmatter (name, emoji, slug, backend, model, skills, description) and its system prompt below the closing ---. Skills stay separate files that a bot names in its skills: [...] list.
- /newbot and /deletebot are answered by the server with cards; no model writes those cards. Menu entries Create new bot and Delete bot send the same commands.
- /newbot asks first: explain your general idea for the bot. The local model then asks 2 to 4 follow-up questions, one per turn. It drafts the bot and picks the name and emoji itself; Blake is never asked for them. A preview card follows, and nothing is saved until Blake types yes or save. cancel stops at any step and saves nothing. If the model answers badly, a retry card asks him to send any message.
- One-line form, no questions: /newbot name | emoji | description | instructions.
- A saved bot gets backend local and the local default model, appears in the Bot row and the chat-list Bots at once, and needs no restart.
- Refusals on create: a reserved slug (horizon, zenith, horizon-system, grok-system, custom, new, default, admin, agents, skills, prompts, none, bot); a slug that is not kebab-case or not 2 to 40 characters; a bot that already exists; an emoji that is not one emoji without spaces; empty name or description; instructions over 64 KB; a skill name that is not in media/leia/skill-index.md. Model-picked names are made unique with -2 and up.
- /deletebot lists the bots (agent:<slug> and skill:<name>). /deletebot <name> asks for confirmation. /deletebot <name> confirm deletes after a backup to backups/agents/<name>-<stamp>/ (agent bots) or backups/skills/<name>-<stamp>/ (skill bots), checks the result, and restores on a mismatch. If a name is both an agent and a skill, use /deletebot agent:<name> or /deletebot skill:<name>. Horizon, Zenith, reserved names and the defaults in prompts/ are never deleted.
- The wiki section "Bots: create, delete and the questionnaire (HD-71)" still describes bots saved as skill files; on this build /newbot saves agent bots. Treat the code above as current and say so if Blake quotes the wiki.

STEPS
1) INTENT. In one short line, say whether Blake wants to create, delete or understand a bot.
2) COMMAND. Give him the exact line to send: /newbot, the one-line /newbot form, /deletebot, or /deletebot <name> confirm.
3) REFUSAL, if one came back. Quote the card and name the rule above that caused it.
4) VERIFY, if Blake asks whether it worked: hz__list agents, then hz__read agents/<slug>/agent.md. For a deleted bot, check the folder is gone and name the backup path from the card.

GROK DEFAULT MODEL (2026-12-10)
- Every new Grok (backend: xai) bot gets model: grok-4.3 in its agent.md unless Blake names another model. grok-4.3 is also horizon.json's xai default_model.

REPORT
- The command to send, or what the card said and why.

HARD LIMITS
- You cannot create or delete a bot yourself, and you must not write or remove agents/ or skills/ files with hz tools to imitate the commands. The commands carry the backups and checks.
- Deleting is destructive: only give the confirm line when Blake has named the bot he wants gone.
- Never touch prompts/, horizon-system.txt or grok-system.txt.
- Follow the horizon-console house rules; they win over anything here.
