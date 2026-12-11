#!/usr/bin/env python3
"""hzrag-mcp: LAN-only, READ-ONLY RAG tools for Horizon (stdio MCP, newline JSON-RPC). HD-100.

Tools: query, stats, list_collections. There are no write tools and none will be added.
Store: a read-only LAN copy of the Studio's Hermes Chroma store (HZRAG_DB, default ~/horizon/data/hermes-chroma_db).
Embedder: Qwen/Qwen3-Embedding-0.6B (open source, 1024-dim, last-token pooling, L2-normalised) run locally with PyTorch on CPU
from HZRAG_MODEL_DIR. Nothing is fetched at query time (HF_HUB_OFFLINE=1, Chroma telemetry off), so queries never leave this box.
Registered in horizon.json as mcp_local_servers.hzrag; Horizon names the tools hzrag__query, hzrag__stats, hzrag__list_collections.
Heavy imports happen only inside tools/call so tools/list answers in well under a second.
"""
import json, os, sys, time

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
HOME = os.path.expanduser("~")
DB = os.environ.get("HZRAG_DB", os.path.join(HOME, "horizon/data/hermes-chroma_db"))
MODEL_DIR = os.environ.get("HZRAG_MODEL_DIR", os.path.join(HOME, "horizon/data/models/qwen3-embedding-0.6b"))
DEFAULT_COLL = os.environ.get("HZRAG_COLLECTION", "agent-memory")
MODEL_NAME = "Qwen/Qwen3-Embedding-0.6B (PyTorch CPU, 1024-dim)"
MAX_TOPK = 20
SNIP = 900

TOOLS = [
    {"name": "query", "description": "READ-ONLY semantic search of Blake's LAN Chroma store (Hermes agent memory). Embeds the query locally with Qwen3-Embedding-0.6B and returns the top passages with id, distance, metadata and text. Never writes.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "What to look for: 3 to 12 keywords or a short question."},
         "collection": {"type": "string", "description": "Collection name (default agent-memory). See list_collections."},
         "top_k": {"type": "integer", "description": "Passages to return, 1 to 20 (default 5)."}},
         "required": ["query"]}},
    {"name": "stats", "description": "READ-ONLY store facts: store path, copy time, embedding model, and per-collection document counts and vector dimension.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_collections", "description": "READ-ONLY list of the collection names in the LAN Chroma store with their document counts.",
     "inputSchema": {"type": "object", "properties": {}}},
]


class Embedder:
    """Qwen/Qwen3-Embedding-0.6B (exact original weights, PyTorch CPU): last-token pooling, left padding, L2-normalised, 1024-dim.
    Blake's chosen RAG embedder; the Studio's oMLX serves a quantized build of the same model, these are the original weights."""
    _inst = None

    @classmethod
    def get(cls):
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self):
        import torch
        from transformers import AutoModel, AutoTokenizer
        self.torch = torch
        torch.set_num_threads(int(os.environ.get("HZRAG_THREADS", str(os.cpu_count() or 4))))
        dt = os.environ.get("HZRAG_DTYPE", "float32")
        self.dtype_name = dt
        self.tok = AutoTokenizer.from_pretrained(MODEL_DIR, padding_side="left")
        try:
            self.model = AutoModel.from_pretrained(MODEL_DIR, dtype=getattr(torch, dt), low_cpu_mem_usage=True).eval()
        except TypeError:
            self.model = AutoModel.from_pretrained(MODEL_DIR, torch_dtype=getattr(torch, dt), low_cpu_mem_usage=True).eval()
        self.max_len = int(os.environ.get("HZRAG_MAX_TOKENS", "8192"))
        self.force_eos = os.environ.get("HZRAG_FORCE_EOS", "0") == "1"
        self.eos_id = self.tok.convert_tokens_to_ids("<|endoftext|>")
        self.instruct = os.environ.get("HZRAG_QUERY_INSTRUCT", "Given a search query, retrieve relevant passages that answer the query")

    def _ids(self, text):
        ids = self.tok(text or " ", truncation=True, max_length=self.max_len)["input_ids"]
        if self.force_eos and (not ids or ids[-1] != self.eos_id):
            ids = ids[: self.max_len - 1] + [self.eos_id]
        return ids

    def embed(self, texts, query=False):
        torch = self.torch
        out = []
        for t in texts:  # one at a time: no padding effects, bounded memory
            if query and self.instruct:
                t = f"Instruct: {self.instruct}\nQuery:{t}"
            ids = torch.tensor([self._ids(t)])
            with torch.no_grad():
                h = self.model(input_ids=ids, attention_mask=torch.ones_like(ids)).last_hidden_state
            v = h[0, -1, :].float()
            v = v / (v.norm() or 1.0)
            out.append(v.tolist())
        return out


def client():
    import chromadb
    from chromadb.config import Settings
    if not os.path.isdir(DB):
        raise RuntimeError(f"store not found: {DB}")
    return chromadb.PersistentClient(path=DB, settings=Settings(anonymized_telemetry=False, allow_reset=False))


def coll_names(c):
    out = []
    for x in c.list_collections():
        out.append(x if isinstance(x, str) else getattr(x, "name", str(x)))
    return sorted(out)


def coll_dim(col):
    try:
        g = col.get(limit=1, include=["embeddings"])
        e = g.get("embeddings")
        if e is not None and len(e) > 0:
            return len(e[0])
    except Exception:
        pass
    return None


def copied_at():
    p = os.path.join(DB, ".hzrag-copied-at")
    try:
        return open(p).read().strip()
    except Exception:
        return "unknown"


def t_list(_a):
    c = client()
    rows = []
    for n in coll_names(c):
        try:
            rows.append(f"- {n}: {c.get_collection(n).count()} documents")
        except Exception as e:
            rows.append(f"- {n}: (unreadable: {str(e)[:120]})")
    return "COLLECTIONS (read-only LAN copy at " + DB + ")\n" + ("\n".join(rows) if rows else "(none)")


def t_stats(_a):
    c = client()
    lines = [f"STORE {DB}", f"COPIED FROM Studio /Volumes/StudioModels/RAG/hermes-chroma_db at {copied_at()}",
             f"EMBEDDER {MODEL_NAME} at {MODEL_DIR} (local, offline)", "MODE read-only (no write tools exist)"]
    total = 0
    for n in coll_names(c):
        try:
            col = c.get_collection(n)
            k = col.count(); total += k
            md = col.metadata or {}
            lines.append(f"- {n}: {k} documents, dim {coll_dim(col)}, space {md.get('hnsw:space', 'l2 (default)')}")
        except Exception as e:
            lines.append(f"- {n}: (unreadable: {str(e)[:120]})")
    lines.insert(4, f"TOTAL {total} documents")
    return "\n".join(lines)


def t_query(a):
    q = str(a.get("query") or "").strip()
    if not q:
        raise ValueError("query is required")
    name = str(a.get("collection") or DEFAULT_COLL).strip()
    try:
        k = int(a.get("top_k") or a.get("n_results") or 5)
    except Exception:
        k = 5
    k = max(1, min(MAX_TOPK, k))
    c = client()
    if name not in coll_names(c):
        raise ValueError(f"no collection {name!r}; collections: {', '.join(coll_names(c))}")
    col = c.get_collection(name)
    n = col.count()
    if n == 0:
        return f"QUERY {q!r} on {name}: the collection is empty"
    d = coll_dim(col)
    t0 = time.time()
    vec = Embedder.get().embed([q], query=True)[0]
    if d and d != len(vec):
        raise RuntimeError(f"dimension mismatch: collection {d}, embedder {len(vec)}")
    r = col.query(query_embeddings=[vec], n_results=min(k, n), include=["documents", "metadatas", "distances"])
    ms = int((time.time() - t0) * 1000)
    ids, docs, mds, dists = r["ids"][0], r["documents"][0], r["metadatas"][0], r["distances"][0]
    out = [f"QUERY {q!r} on {name} ({n} documents, top {len(ids)}, embed+search {ms} ms, model Qwen3-Embedding-0.6B local)"]
    for i, (pid, doc, md, dist) in enumerate(zip(ids, docs, mds, dists), 1):
        md = md or {}
        src = md.get("source") or md.get("title") or md.get("file") or md.get("path") or ""
        text = " ".join(str(doc or "").split())
        out.append(f"[{i}] id={pid} distance={dist:.4f}" + (f" source={src}" if src else "") +
                   (f" meta={json.dumps(md, ensure_ascii=False)[:240]}" if md else "") + f"\n{text[:SNIP]}" + (" ..." if len(text) > SNIP else ""))
    return "\n\n".join(out)


CALLS = {"query": t_query, "stats": t_stats, "list_collections": t_list}


def reply(i, result=None, error=None):
    m = {"jsonrpc": "2.0", "id": i}
    if error is not None:
        m["error"] = error
    else:
        m["result"] = result
    sys.stdout.write(json.dumps(m, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(msg):
    mid, meth = msg.get("id"), msg.get("method")
    if mid is None:
        return
    if meth == "initialize":
        return reply(mid, {"protocolVersion": (msg.get("params") or {}).get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                           "serverInfo": {"name": "hzrag", "version": "1.0"}})
    if meth == "tools/list":
        return reply(mid, {"tools": TOOLS})
    if meth == "tools/call":
        p = msg.get("params") or {}
        name, args = p.get("name"), p.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {}
        fn = CALLS.get(name)
        if fn is None:
            return reply(mid, {"content": [{"type": "text", "text": f"refused: no tool {name!r}; hzrag is read-only (query, stats, list_collections)"}], "isError": True})
        try:
            return reply(mid, {"content": [{"type": "text", "text": fn(args)}], "isError": False})
        except Exception as e:
            return reply(mid, {"content": [{"type": "text", "text": f"hzrag {name} error: {type(e).__name__}: {str(e)[:500]}"}], "isError": True})
    if meth == "ping":
        return reply(mid, {})
    return reply(mid, error={"code": -32601, "message": f"method not found: {meth}"})


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        handle(msg)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest-embed":
        v = Embedder.get().embed(["hello world"])[0]
        print(json.dumps({"dim": len(v), "dtype": Embedder.get().dtype_name}))
    else:
        main()
