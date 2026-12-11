# Benchmark per-model profiles (HD-100)

Layout: `agents/benchmark/profiles/<model-id>/<bot>/`

- `results.csv`: that bot+model's benchmark rows (collector columns, header plus appended rows). `data/bot-metrics.csv` is still appended as before.
- `settings.json`: model, backend, thinking_budget (from the agent.md frontmatter, null if absent), agent frontmatter, bot_params (always null; live has no bot_params), run_id, timestamp, dry_run.

`<model-id>` is the run's effective model (model override, else the bot's model); allowed `[A-Za-z0-9._-]{1,96}`, no slashes, no `..`.

Written by the native tool `horizon__benchmark`. Real runs save automatically; dry runs save only with `profile_model=<fake id>`. Read back with `{"target": "<bot>", "action": "profile"}`.
Only this README is committed; result data stays on the Desktop.

## Model keepers (HD-107)
agents/benchmark/profiles/<model-id>/ is also the model's keeper: dials.json (starter list when Horizon created it), history.json (regenerated after each sweep), keeper.md (adaptation notes, template agents/benchmark/keeper-template.md), recommendations.json (model-level, proposed, applied=false) and keeper.json (index). Horizon creates missing keeper files for every new local model (startup, model list, horizon.json, agent model fields); existing files are never overwritten; Grok/xai models get none. Keeper files are data and are not committed.
