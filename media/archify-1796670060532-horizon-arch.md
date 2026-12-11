# Horizon Architecture

Type: architecture
Source: media/archify-1796670060532-horizon-arch.json

## Nodes
- Browser (frontend; id browser): Omarchy Desktop
- Horizon Server (backend; id horizon): Rust · 8091
- Studio oMLX (external; id studio): Qwen · M1 Max

## Connections
1. Browser → Horizon Server: HTTP /admin/chat
2. Horizon Server → Studio oMLX: POST /v1/chat/completions
