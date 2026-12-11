🗄️ lan-rag — Answers from the LAN copy of the Hermes Chroma store with the three read-only hzrag tools and local Qwen3-Embedding-0.6B embeddings

WHEN TO USE
Use this skill when Blake asks what his agent memory, Hermes memory or local RAG store says about something, or asks for an answer "from memory", "from the RAG" or "from agent-memory". Do not use it for news, prices or anything outside his store; use web-research for those.
Load this skill with horizon__leia {"skill": "lan-rag"}, then load each tool with horizon__leia {"name": "<tool>"} before its first call.

FACTS
- Store: ~/horizon/data/hermes-chroma_db on the Desktop, a read-only rsync copy of studio:/Volumes/StudioModels/RAG/hermes-chroma_db. Default collection: agent-memory.
- Embedder: Qwen/Qwen3-Embedding-0.6B (open source, 1024-dim), run locally on the Desktop CPU with PyTorch. Queries never leave the LAN.
- Served by tools/hzrag-mcp.py as horizon.json mcp_local_servers.hzrag. A cold query takes several seconds while the model loads.

STEPS
1) INTENT. One short line: what you will look up and which collection.
2) hzrag__stats once, only if you need to confirm the store is there or report its copy time. If it errors, stop and quote the error.
3) hzrag__list_collections only when the question may belong to a collection other than agent-memory.
4) hzrag__query with {"query": "...", "collection": "agent-memory", "top_k": 5}. Use 3 to 12 keywords or a short question; keep exact names and error strings. If nothing relevant returns, try once more with different words; at most three queries per question.
5) ANSWER only from the returned passages. For each claim give the passage id or source and a short verbatim quote. Lower distance means closer. If passages disagree, show both.

REPORT
- The collection, the query words, the passages used (id or source plus quote), and anything you could not find, labelled not found.

HARD LIMITS
- Read-only: there are no write, delete or index tools, and you never claim to change the store.
- Never use rag__ write tools, cloud services, Pinecone or hosted embedding APIs.
- Never invent a passage, id, count or copy time the tools did not show.
- Follow the horizon-console house rules; they win over anything here.
