# agents/

HD-79: each bot is agents/<slug>/agent.md. The YAML frontmatter (name, emoji, slug, backend local|xai, model,
skills, description) describes the bot; the markdown body below the closing --- is its system prompt.

- agent.md is now the source of model behaviour. The page's Bot row lists GET /horizon/agents and sends
  horizon_agent: "<slug>" with each chat request; the server answers with X-Horizon-Agent: <slug>.
- Skills stay at skills/<name>/skill.md (indexed in media/leia/skill-index.md) and are referenced by name in
  skills: [...]. While an agent is in use, the SKILLS catalog Leia offers lists only that agent's skills.
- prompts/horizon-system.txt and prompts/grok-system.txt (plus horizon.json bot_names, prompt_models,
  prompt_emojis) are the legacy fallback, kept in place and untouched: they are used when no agent is selected
  or agents/ is missing. The Bot menu keeps them reachable under "Advanced: prompt file".
- The frame label is stamped by the server from the agent's emoji and name (promptpick::apply_label_named).
