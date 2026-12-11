🧪 benchmark-runner — Runs the settings sweep on a bot and posts its Archify start-to-peak ranges. Triggers: benchmark <bot>, run the sweep on <bot>, tune <bot>

WHEN TO USE
Use this skill when Blake asks to benchmark a bot, run the sweep on a bot, tune a bot's settings, or re-check a new bot (for example "benchmark scout", "run the sweep on librarian", "tune horizon"). Load it with horizon__leia {"skill": "benchmark-runner"} before the first step.

STEPS
1) INTENT. In one short line, say the target bot and any overrides. Get the target from Blake's message and confirm it is a real bot slug with GET http://127.0.0.1:8091/horizon/agents (hz tools or Leia); If no target is given, or Blake says benchmark all / run the sweep / sweep all bots / benchmark new bots, discover the roster live (AUTO-DISCOVERY below) and loop steps 2 to 7 over every discovered bot except benchmark; xai bots run twice (GROK VERSION COMPARISON). If a named target is unknown, ask. Overrides may only use: temperature, top_p, top_k, min_p, presence_penalty, frequency_penalty, repetition_penalty, max_tokens, thinking_budget, reasoning_effort (low, medium or high only), chat_template_kwargs. Refuse anything else.
2) COST CHECK. A local (Qwen) target is LAN only. A Grok (xai) target spends xAI credits: state how many runs you plan and wait for Blake's go for that exact run. No go, no run.
3) RUN. The sweep sends tests/sweep/sweep-prompt.md (or the prompt Blake supplied) to the target through Horizon's own path: POST http://127.0.0.1:8091/v1/chat/completions with horizon_agent set to the target slug, one dial changed per run. Run it with horizon__benchmark (see HD-99 BENCHMARK TOOL below); it waits for the reply and runs the collector itself.
4) READ METRICS. hz__read data/bot-metrics.csv and take only that run's rows (columns include timestamp, bot, model, thinking_budget, ttfb_seconds, generation_seconds, tokens_per_second, prompt_tokens, output_tokens). If the file or tools/bot-metrics-collect.py does not exist yet, say "the metrics collector is not installed yet" and stop here with the exact collector command for Blake: python3 ~/horizon/tools/bot-metrics-collect.py --dry-run.
5) ARCHIFY DOC. Build a markdown document in the tools/sweep-archive.py format: "# Title", a blank line, Type:, Source:, Summary: lines, then one "## <dial>" section per dial with tested range, start value (first visible change), peak value and the target's operating point (read its bot_params entry in horizon.json with hz__read; "not set" if none). Write "not run yet" for anything not measured. Optionally render it with archify__render for a visual.
6) POST. Give the document as your answer in this chat inside the frame, followed by a short list of proposed settings. Proposals only: never write horizon.json, agent.md or prompts. Do not save the document to disk unless Blake asks.
7) DOUBLE-VERIFY. Every number in the document must come from a row you read. If a dial has no rows, say so.

AUTO-DISCOVERY (no hardcoded bot list)
- The bot roster is never written down here. At the start of every benchmark, GET http://127.0.0.1:8091/horizon/agents (or hz__list agents/) and treat every folder in ~/horizon/agents/ that has an agent.md as a bot. Leave out benchmark itself.
- A bot Blake adds later is picked up on the next run automatically, with no config change.
- Trigger: a message with no target, or "benchmark all", "run the sweep", "sweep all bots", "benchmark new bots" means run the Stage 2 sweep (tests/sweep/sweep-prompt.md) against every discovered bot, one after another. "benchmark new bots" limits it to bots with no rows yet in data/bot-metrics.csv.
- Before a batch, list the discovered bots with their backend (local or xai) and run counts. Local Qwen bots run straight away. xai bots spend credits, so ask once for a single go covering the whole xai part of the batch; no go, skip them and say so.

GROK VERSION COMPARISON
- Every discovered bot whose agent.md says backend: xai (always read it live) gets the same sweep prompt twice: once with model grok-4.3 (the house default) and once with model grok-4.7, passed as the request's model override with everything else unchanged.
- Before running, confirm both ids are in horizon.json backends.xai.models; if one is missing, run only the one that is there and say which.
- Report the two runs side by side per bot: ttfb_seconds, generation_seconds, tokens_per_second, output_tokens and answer quality notes, labelled grok-4.3 and grok-4.7, plus cost at list price (grok-4.3 $1.25 in / $2.50 out, grok-4.7 $2.00 in / $6.00 out per 1M tokens, xAI pricing page 2026-12-08). Count both runs in the xai cost go.
- "compare grok versions" or "grok 4.3 vs 4.7" runs only this comparison.

COLLECTOR USAGE (installed 2026-12-10)
- Sweep prompt: agents/benchmark/sweep-prompt.md (also at tests/sweep/sweep-prompt.md). Collector: agents/benchmark/bot-metrics-collect.py (also at tools/bot-metrics-collect.py).
- horizon__benchmark runs the collector itself after each run (fixed args, --studio for local bots). Manual fallback only if the tool is unavailable: python3 ~/horizon/tools/bot-metrics-collect.py --bot <slug> --run-id <slug>-<model> --since <run start epoch> --studio
- Columns: timestamp, run_id, bot, model, thinking_budget, ttfb_seconds, prefill_seconds, prefill_source, generation_seconds, tokens_per_second, prompt_tokens, output_tokens, cached_tokens, cache_hit_pct, mtp_accept_pct, mtp_lines, context_window, context_used_pct, studio_match. Blank means the logs did not carry that figure.
- MTP acceptance and oMLX prefill come only from the read-only Studio log (--studio, local Qwen bots). Cache hit rate is reliable for Grok bots; local only if oMLX logs cached tokens. Local context window 262144 is unconfirmed.

REPORT
- Target bot, model id, prompt used (sweep-prompt.md or supplied), number of runs.
- The Archify document, then proposed settings as proposals.
- What you could not do and the exact command Blake would run.

STANDING JOB
Re-run this sweep for every new bot added to Horizon (found automatically by AUTO-DISCOVERY) so each has a start-to-peak range and an operating point on record.

HARD LIMITS
- Propose, never apply. No image or video calls. LAN only.
- Never spend xAI credits without Blake's go for that exact run.
- Follow the horizon-console house rules; they win over anything here.

## HD-99 BENCHMARK TOOL (2026-12-10)
horizon__benchmark runs one sweep step server-side: it sends agents/benchmark/sweep-prompt.md to the target through Horizon's own chat path, waits, then runs bot-metrics-collect.py with fixed arguments and returns the new CSV row(s).
1) Load: horizon__leia {"name": "horizon__benchmark"}.
2) Dry run (no model call, no spend, temp CSV): horizon__benchmark {"target": "<slug>", "dry_run": true, "run_id": "<slug>-dry"}. Expect rows=1.
3) Local bot real run: horizon__benchmark {"target": "<slug>", "run_id": "<slug>-r1"}. The tool adds --studio for local bots (read-only Studio log for MTP and prefill).
4) Grok bot real run (costs money): ask Blake once ("Run the Grok sweep on <bots> with grok-4.3 and grok-4.7? It spends xAI credit."). Only after his yes: horizon__benchmark {"target": "<slug>", "model": "grok-4.3", "run_id": "<slug>-grok-4.3-r1", "confirm_spend": true}, then the same with grok-4.7.
5) "benchmark all" (or no target named): horizon__leia {"name": "horizon__benchmark"}, then horizon__benchmark {"target": "list"} for the roster (slugs with backend and model, benchmark excluded), then loop those slugs one call at a time (dry runs first if asked); collect every returned row into the report.
Refusals (REFUSED ...): unknown target, benchmark itself, model not in backends.xai.models, bad run_id, Grok target without confirm_spend, another run in progress. Report them; do not retry around them.

## HD-100 ROSTER (2026-12-10)
Bot discovery goes through horizon__benchmark only:
1) horizon__leia {"name": "horizon__benchmark"}.
2) horizon__benchmark {"target": "list"} -> JSON {"roster": true, "bots": [{"slug", "backend", "model", "profile"}], "count": N}, every bot in agents/ except benchmark. No model call, no spend.
3) "benchmark all" or no target: loop the roster slugs one call at a time: dry runs if Blake asked for a dry run, else real runs (Grok/xai bots need Blake's one spend go, then confirm_spend=true).
Never use hz__list (it lists dev tools, not bots), localweb__scrape, or HTTP fetches to find bots. If the roster call is refused, report the refusal; do not look elsewhere.

## HD-100 SINGLE BOT (2026-12-10)
"benchmark <name>" (for example "benchmark Zenith"): lowercase the name to a slug (Zenith -> zenith; target is case-insensitive) and check it against the roster from horizon__benchmark {"target": "list"}.
- In the roster: run ONLY that bot and leave the others untouched: a dry run first (dry_run=true), then a real run if Blake wants it. If it is a Grok/xai bot, ask Blake once for the spend go before the real run, then confirm_spend=true.
- Not in the roster: say "<name> is not a Horizon bot" and show the roster list. Never guess a slug and never fall back to another bot or to benchmark all.
Use single-bot mode when Blake adds a new bot and wants just that one measured.

## HD-100 PROFILES (2026-12-10)
Each run is saved per bot and per model under agents/benchmark/profiles/<model-id>/<bot>/:
- results.csv: that bot+model's rows (header plus appended rows). data/bot-metrics.csv is still appended as before.
- settings.json: model, backend, thinking_budget (from the agent.md frontmatter, null if absent), agent frontmatter, run_id, timestamp, dry_run.
<model-id> is the run's effective model (the model override, else the bot's model). Real runs save automatically. A dry run saves nothing to a profile unless you pass profile_model="<fake id>" (for tests).
Read a profile back: horizon__benchmark {"target": "<slug>", "action": "profile", "model": "<model id, optional>", "last_n": 10} -> settings plus the newest rows. The roster shows each bot's profile path.
Model ids must match [A-Za-z0-9._-]{1,96} with no slashes and no ".."; anything else is REFUSED.

## HD-101 LEIA ORDER (mandatory)
- Step 1, on its own: call horizon__leia {"name": "horizon__benchmark"} as the ONLY tool call in that turn. Never put horizon__benchmark in the same batch as the Leia call; parallel calls run before Leia finishes and get refused.
- Step 2, after Leia's result comes back: call horizon__benchmark {"target": "list"} (or the single bot).
- If horizon__benchmark is refused with "not loaded through horizon__leia", do Step 1 again, then retry once. Do not give up after one refusal.
- A Leia "not loaded" refusal is NOT the agents endpoint failing. Never report it as "HTTP 403 on /horizon/agents"; never try hz__list, localweb__scrape or HTTP fetches instead.

## HD-102 LOCALS ONLY (Blake, 2026-12-10, overrides every Grok/xai line above)
- Benchmark sweeps LOCAL bots only. Grok (backend xai) bots such as studio and zenith are out of scope: never sweep them, never ask Blake for Grok spend, never pass confirm_spend.
- From horizon__benchmark {"target": "list"}, keep only bots with "backend": "local". "benchmark all" loops those only.
- "benchmark <name>" for a Grok bot: reply that Grok bots are out of Benchmark's scope and show the local list. Do not run it, not even a dry run.
- The GROK VERSION COMPARISON section and "compare grok versions" trigger are retired.

## HD-103 BACKGROUND RUNS (2026-12-10)
A real run no longer blocks. horizon__benchmark {"target": "<slug>"} (dry_run not true) starts a background worker and returns at once: {"started": true, "run_id": "...", "target": "...", "model": "...", "status_hint": "<the exact status call to make>"}.
1) Tell Blake "started, run id X".
2) Check horizon__benchmark {"action": "status", "run_id": "X"} every ~30-60 s, or whenever Blake asks, until the status is done or failed. With no run_id it reports the current or last run. running = elapsed_s; done = rows, profile path, chat_s; failed = error.
3) When done, report the rows (and the profile path). When failed, report the error plainly.
4) "benchmark all": run the local bots one after another. Start the next only after the previous one is done (a second start while one runs returns BUSY at once and starts nothing; wait and check status).
5) Never treat a chat page timeout as a failure: the run keeps going on the server. Check status before saying anything went wrong.
6) Dry runs (dry_run=true) stay instant and synchronous; no status call needed.
7) Grok (xai) bots are refused in every mode (locals only); confirm_spend is ignored. This supersedes any earlier spend-go wording above.

## HD-104 SERVER SWEEP (2026-12-10)
"benchmark all" is ONE call: horizon__benchmark {"target": "all"} (load it through horizon__leia first). The server runs the whole local roster by itself, one bot after another, and saves each bot's rows and profile as it finishes. This SUPERSEDES step 4 of HD-103 BACKGROUND RUNS (starting the bots one by one yourself): you only act when Blake sends a message, so a bot-by-bot sweep stalls after the first bot.
1) Call {"target": "all"}. Optional: "only": ["scout", "librarian"] to sweep just those, "skip": ["horizon"] to leave some out. Grok (xai) bots are refused; Benchmark itself is never swept.
2) The reply is at once: {"started": true, "sweep_id": "...", "bots": [...], "model": "...", "status_hint": ...}. Tell Blake "started, sweep id X, bots a, b, c".
3) NEVER start the bots one by one for a sweep, and NEVER ask Blake to say "continue". A single-bot start while a sweep runs just returns BUSY naming the sweep: that is not an error, it means the sweep is working.
4) Check horizon__benchmark {"action": "status", "sweep_id": "X"} (no id = the current or last run) when Blake asks, and on any later turn of yours. It returns the overall state (running, done, failed or cancelled) and a per-bot list: pending, running (with elapsed seconds), done (rows, profile, chat_s) or failed (error), plus current_bot. A failed bot does not stop the sweep.
5) The server cannot push a message into the chat by itself. When the sweep is done, the link shows up on your next status check or on Blake's next message. Then post the report link and the archive path in the chat: the status carries report_url (a ready markdown link to the HTML report, served at /horizon/media/...), report_path and archive_csv (every raw row of the sweep, agents/benchmark/profiles/<model-id>/archive/sweep-<timestamp>-<sweep id>.csv). Say plainly that the report is generated from the profile data.
6) {"action": "cancel", "sweep_id": "X"} stops the sweep after the current bot (the rest are marked cancelled; archive and report are still written). If Horizon restarts mid-sweep the sweep shows failed (interrupted) and keeps the bots finished so far.
7) One bot only ("benchmark scout") and dry runs work exactly as before (HD-103). A real single-bot run is still polled with action=status and its run_id.

## HD-105 TIGHTENED RANGES (2026-12-10)
Superseded by HD-106 AUTONOMOUS CHAIN below: plain "benchmark all" now runs the dial chain by itself; single-bot runs without dials are unchanged (one baseline request).
1) Dial sweep: horizon__benchmark {"target": "scout", "dials": ["temperature", "top_p"]} or {"target": "all", "dials": [...], "only": [...]}. Dials: temperature, top_p, top_k, thinking_budget (the default set, see HD-106); min_p and repetition_penalty only when Blake names them. For each dial the server sends the sweep prompt once per grid value (5 values) with that one dial set in the request body, in order, one request at a time. Wide defaults (the server's own table, nowhere else): temperature 0-1.2, top_p 0.5-1.0, top_k 1-100, min_p 0-0.2, repetition_penalty 1.0-1.5, thinking_budget 0-16384.
2) When the sweep ends the server applies a fixed rule per bot, dial and model, using tokens/s (or time to first token when no tokens/s was measured): floor = the last value before the metric first moves more than 5% from its start value; ceiling = the first value after which every later point changes less than 3%; the band is widened by a 10% margin and clamped to the wide range. Fewer than 3 measured points, a flat curve, or a curve that is still climbing over the whole range keeps the wide range and says why. No data, no range: nothing is ever invented.
3) It saves agents/benchmark/profiles/<model-id>/<bot>/ranges.json per dial: source sweep_id, timestamp, method, wide range, proposed range (null when kept wide), status, reason and the (value, metric) points used. Other dials already in the file are kept.
4) The next dial sweep uses a saved tightened band automatically: its 5 grid values are spread evenly inside the band. {"ranges": "wide"} ignores the saved ranges and uses the wide grid. A pass over a saved band that finds nothing tighter keeps the saved band (status kept-saved). {"action": "ranges", "target": "scout"} shows the wide defaults and that bot's saved ranges.json.
5) The report (the status reply carries report_url and archive_csv as before) shows, per dial, the wide discovery curve with the proposed band shaded, plus a "next pass" table (wide range, range used, proposed range, status, why, next grid). The archive CSV has two extra columns, dial and value, so every row records the swept setting and value. The profile results.csv keeps its old columns (changing them would rotate the collector CSV).
6) Say plainly: the proposed range is from speed numbers (tokens/s or first-token time); it does not say anything about answer quality. Cancel stops after the current point.
7) ATTRIBUTION FIX: the metrics collector now takes only the request of THIS run: the target's own model AND the sweep prompt as the last user message. Benchmark's own Grok chat calls and any other chat in the log are ignored (an overlapping request is paired by nesting, noted in the collector output). Rows saved before HD-105 that say model grok-4.3 and cost n/a (grok) under a local bot's profile came from the old time-window scrape and are contaminated; they are not rewritten.

## HD-106 AUTONOMOUS CHAIN (2026-12-10)
"benchmark all" (also "benchmark everything", "run the benchmark on all bots") = exactly ONE call, no follow-up questions: load horizon__benchmark through horizon__leia, then horizon__benchmark {"target": "all"}. Do not ask which dials, bots, ranges or passes; do not hand commands to Blake.
1) DIALS. With no dials given, each bot's dials come from agents/benchmark/profiles/<model-id>/dials.json (a JSON list). Missing or invalid file = the built-in default: temperature, top_p, top_k, thinking_budget, plus a warning in the log and a note in status. dials=[...] in the call overrides both. Status and report show dial_source: model-file, default, explicit or mixed. Report and recommendations cover only the dials actually swept.
2) CHAIN. Pass 1 = 5 values per dial. After each pass the server tightens the ranges and starts the next pass by itself: 3 values per dial inside the new band, and only for dials whose range still moved by converge_pct (default 10 percent of its width) or more; settled dials are frozen. A band never shrinks below 10 percent of the wide range. Stops with stop_reason converged, max_passes (default 3, 1-10), request_cap (max_total_requests, default 180, 1-500; a pass that would cross it is not started), failed or cancelled. Per pass at most 100 requests.
3) START REPLY. The call returns at once with sweep_id, bots, dials, dial_source, requests_per_pass, worst_case_requests and worst_case_hours_at_3min. Tell Blake in one line: started, sweep id, up to N requests (about H hours worst case).
4) POLL YOURSELF. Check {"action": "status", "sweep_id": "<id>"} on every turn you get until it is no longer running; report pass k of max_passes and each dial's change_pct. When done: stop_reason, pass count, report_url, archive_csv. Never ask Blake to say continue or to start the next pass.
5) RECOMMENDATIONS. The report updates after every pass (per-pass table: low, high, change %) and ends each bot with "Recommended settings (proposed, not applied)": one value per swept dial with a one-line reason, from the plateau or peak of the speed curve (tokens/s, or time to first token when tokens/s is missing). Flat curve or fewer than 3 points = keep current. Also saved as recommendations.json next to ranges.json (applied: false). Basis is speed only: quality is NOT measured, never call a value better quality. Nothing is written to bot settings; Blake decides.
6) BASELINE ONLY. "quick benchmark" or "baseline" = {"target": "all", "baseline": true} (quick=true or dials=[] work too): one request per bot with its own settings, no chain.
7) FRESH CHAT. Every sweep request is standalone: one user message (the sweep prompt), no history, no conversation id; Horizon adds only its system prompt. Each point's log line says fresh_chat=true messages=1 roles=user conv=none.
8) COST at defaults, 4 local bots x 4 default dials: pass 1 = 80, passes 2 and 3 at most 48 each, worst case 176 requests (about 8.8 hours at 3 minutes per request), under the 180 cap.
9) {"action": "cancel"} stops the whole chain after the current point.

## HD-107 MODEL KEEPERS (2026-12-10)
Every local model has a keeper folder, agents/benchmark/profiles/<model-id>/ (the same profile folder as before):
- dials.json: the dials you sweep for that model when Blake names none. A model Horizon just discovered gets a starter list (temperature, top_p, top_k, thinking_budget) marked "starter": true; status then says dial_source keeper-starter. A plain list (like Qwen's) is dial_source model-file.
- history.json: sweep-history summary (newest sweeps, archive count, per-bot data), refreshed by the server after every sweep.
- keeper.md: the model-adaptation notes (for Qwen: dial rules, model facts, prompt style). Read it before you explain results for that model.
- recommendations.json: the model-level latest recommended settings, aggregated from each bot's recommendations.json. Always proposed, applied=false.
- keeper.json: index of those files.
1) Horizon creates missing keeper files by itself when it sees a new local model (at startup, on every model-list load, from horizon.json and from agent model fields). Existing files are never overwritten. Grok (xai) models get no keeper (locals only).
2) Read keepers with horizon__benchmark {"action": "keepers"} (list, read only). The roster shows each bot's keeper path; sweep status shows "keepers".
3) Proposals only: never write to a keeper, never apply a recommendation. Blake decides.
