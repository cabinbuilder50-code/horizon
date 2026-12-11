# Portability

## Backend support

- Local model calls are forwarded as OpenAI-style `/v1/chat/completions` requests to one upstream address, set with the `HORIZON_UPSTREAM` environment variable (host:port). Any reachable server that speaks this API can be pointed to this way.
- `backends` in horizon.json currently holds the xAI (Grok) backend settings: base URL, model list, key file path and related options. It is not yet a general list of interchangeable backends.
- The bot layer is separate from the model server: bot definitions and per-bot settings, the benchmark system, model keepers under `agents/benchmark/profiles/<model>/`, and Leia tool routing.
- Backend-specific parts today:
  - The MCP tool listing and execution are passed through to oMLX endpoints (`/v1/mcp/tools`, `/v1/mcp/execute`).
  - `thinking_budget` and MTP figures come from oMLX/Qwen behaviour; the benchmark reads MTP acceptance from the oMLX log.
  - The xAI backend has its own code path, including `/v1/responses` for xAI server-side tools, image and video options, and a key file.
  - The default upstream address is compiled in and points at the local oMLX server.

## Planned Android port (PLANNED, not built or tested)

- The server is a small Rust binary, and the chat page is plain HTML served locally.
- The intent is a portable console on Android that can connect to any reachable OpenAI-compatible LLM.
- This has not been built, compiled or tested for Android.

## Dual-sandbox development model

- Logic-only work (parsing, math, report formatting, code tests without model calls) runs in an isolated dev sandbox.
- Real-model validation and benchmark dry runs run in a separate local sandbox copy of the server on its own loopback port.
- Neither sandbox touches the live instance.
- Changes go to live only after both pass and the owner explicitly approves.
