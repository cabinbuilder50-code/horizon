# Local LLM setup: Studio oMLX and Horizon

Status key: VERIFIED (date, source) or UNCONFIRMED. Written 2026-12-10 by Horizon-Dev. No keys or tokens are in this file.

## Model
- **Qwen4-35B-A3B-oQ4e-mtp**. VERIFIED: Horizon's `default_model` in horizon.json (lab copy, read 2026-12-10). Live horizon.json was not re-read for this doc.

## Where it runs
- Studio oMLX at <STUDIO_LAN_IP>:8000 on the **M1 Max, 32 GB Mac Studio**. VERIFIED 2026-12-06.
- Port 8020 is the old Laya port, not oMLX.

## Serving
- oMLX server version: **UNCONFIRMED**. Horizon's page is a fork of oMLX 0.8.5's chat page, which does not establish the server version.
- Streaming: the server.log `Chat completion` line carries `stream_model_ttft` and `stream_visible_ttft` only on streamed requests. Response usage includes `time_to_first_token`, `prompt_eval_duration`, `generation_tokens_per_second` and `cached_tokens`. VERIFIED 2026-12-10 by the oMLX bot.
- Log path: /Users/USER/.omlx/logs/server.log, rotated daily to server.log.YYYY-MM-DD.

## Context window
- 262,144 tokens: **UNCONFIRMED** (earlier Horizon report), pending the log parse.
- `max_tokens=131072` appears as a field in the server.log `Chat completion` line. VERIFIED as a server log field (2026-12-10). The log-parse check is still pending.

## Thinking control
- `enable_thinking` defaults to true. The forced `chat_template_kwargs` was removed 2026-12-10 11:59 PT by the oMLX bot.
- To turn thinking off, send `chat_template_kwargs.enable_thinking=false`. VERIFIED: the oMLX bot's test returned 0 reasoning tokens.
- `thinking_budget` is read from the top-level field only and replaces the model's 8100. There is no oMLX ceiling; Horizon caps it at 65536. `max_tokens` must be greater than the budget. VERIFIED 2026-12-10, oMLX bot.
- `force_sampling` is false and `presence_penalty` is 0.0 live. VERIFIED 2026-12-10, oMLX bot.

## Sampling templates
From Qwen's published guidance for Qwen3. **UNCONFIRMED for Qwen4.**

| mode | temperature | top_p | top_k | min_p |
|---|---|---|---|---|
| thinking | 0.6 | 0.95 | 20 | 0 |
| non-thinking | 0.7 | 0.8 | 20 | 0 |

- `presence_penalty`: Qwen suggests 0 to 2 if repetition occurs. Live is 0.0.

### Horizon's proposed per-bot table (v3): PROPOSED, not applied
Taken from the staged botparams compute.py on the box (2026-12-10). Not live.

| bot | backend | thinking | thinking_budget | max_tokens | temperature | top_p | top_k | min_p | presence_penalty |
|---|---|---|---|---|---|---|---|---|---|
| archivist | local Qwen | on | 2048 | 8192 | 0.6 | 0.95 | 20 | 0 | 0.0 |
| scout | local Qwen | on | 4096 | 12288 | 1.0 | 0.95 | 20 | 0 | 0.0 |
| horizon | local Qwen | on | 8192 | 24576 | 1.0 | 0.95 | 20 | 0 | 0.0 |
| librarian | local Qwen | off | n/a | 8192 | 0.7 | 0.8 | 20 | 0 | 0.0 |

Grok (xAI) bots in the same staged file keep only temperature, top_p 0.95 and max_tokens: zenith 0.7 / 8192, studio 0.8 / 4096.

## MTP (multi-token prediction)
- Log line: `MTP[N] finish=... tok/cycle=... accept=a/b (pct%)`.
- Baseline acceptance 80 to 86 percent, from the 2026-12-10 logs (oMLX bot).
- The drafter was enabled by Blake on 2026-12-08.

## Memory guard
- Custom ceiling 30 (`memory_guard_custom_ceiling_gb 30.0`, tier custom), counted in GiB and logged as 32.2 GB.
- Set by Blake on 2026-12-10, live with no restart.

## Embedding
- Qwen3-Embedding-0.6B (full precision) replaced bge-m3. Decision by Blake, 2026-12-10 4:26 AM PT.
- Re-embedding of the 1024-dim Chroma collections is planned.
- Blake states it runs on the Desktop CPU: location **UNCONFIRMED**.

## Ownership
- **oMLX bot:** server settings, model load, MTP, memory guard, chat template kwargs defaults, mcp.json.
- **Horizon:** per-request params (temperature, top_p, max_tokens, thinking_budget caps, bot_params once live), mcp_passthrough and allowed tools (only localweb__search passed through), prompts, UI.
- **RAG bot:** Chroma store and embeddings.
- **Desktop bot:** the machine.

## Security
- Nothing leaves the LAN. No keys or tokens in this file.
