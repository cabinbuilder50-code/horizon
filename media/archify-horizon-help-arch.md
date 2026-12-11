# Horizon architecture

Type: architecture
Source: media/archify-horizon-help-arch.json

## Nodes
- prompts/ (database; id prompts): legacy fallback: horizon + grok
- horizon.json (database; id config): models, MCP, Cage
- Archify CLI (backend; id archify): node archify.mjs
- media/ (database; id media): archify-*.html, grok-*
- Browser chat page (frontend; id browser): Bot row, bot pill, Tools
- horizon-server (backend; id server): 127.0.0.1:8091, /horizon/agents
- Studio oMLX (backend; id studio): <STUDIO_LAN_IP>:8000, Qwen
- SearXNG (external; id searx): localweb MCP search
- api.x.ai (cloud; id xai): Grok chat, media, search, code
- alba-omlx-speak (backend; id alba): Cage, --seat horizon
- Playwright MCP (backend; id playwright): mcp/playwright, Chromium
- hz-dev MCP (backend; id hzdev): hz__ file tools, hz__git_status
- Olive options menu (frontend; id optmenu): model popover + Tools strip
- Add new model (frontend; id addmodel): item in the Tools strip
- Roadmap page (database; id roadmap): add-model plan (planned)
- Leia (security; id leia): MCP tool gate
- skills/ (security; id skills): skill.md + skill-index.md
- agents/ (agent.md) (database; id agents): 🌅 Horizon, ☁️ Zenith

## Connections
1. Browser chat page → horizon-server: chat, /help
2. horizon-server → Studio oMLX: Qwen chat, MCP
3. Studio oMLX → SearXNG: localweb search
4. horizon-server → api.x.ai: xai/ models
5. horizon-server → Archify CLI: /diagram
6. Archify CLI → media/: writes HTML
7. horizon-server → alba-omlx-speak: Cage
8. Leia → Playwright MCP: local MCP
9. horizon-server → prompts/: reads
10. horizon-server → horizon.json: reads
11. Leia → hz-dev MCP: hz__
12. Olive options menu → Add new model: lists
13. Add new model → Roadmap page: opens (planned)
14. horizon-server → Leia: tool calls
15. Leia → skills/: skill mode
16. agents/ (agent.md) → skills/: skills: [horizon-console]

## Notes
- Inside horizon-server: router, slash intercepts: /image /video /diagram /help; prompt loader, MCP filter, Responses bridge; Cage spawner, media server
- Reading this map: dashed: read or optional; red: leaves the LAN (api.x.ai); wiki: /horizon/help; planned: roadmap page, not built yet
