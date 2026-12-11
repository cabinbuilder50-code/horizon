# Horizon Sequence Diagram

Type: sequence
Source: media/archify-1796908048058-horizon-flow.json

## Nodes
- User (external; id user)
- Web Page (frontend; id frontend)
- Horizon Server (backend; id backend)
- Qwen Model (backend; id model)

## Connections
1. User → Web Page: Send prompt
2. Web Page → Horizon Server: POST /v1/chat/completions
3. Horizon Server → Qwen Model: Prompt with context
4. Qwen Model → Horizon Server: Generated response
5. Horizon Server → Web Page: Rendered reply
6. Web Page → User: Display result
