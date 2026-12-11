#!/usr/bin/env python3
"""HD-99: allow rag__query_rag in horizon.json mcp_allowed_tools; keep list_collections + RAG writes blocked; verify live."""
import json, os, re, shutil, sys, urllib.request
from datetime import datetime
os.chdir(os.path.expanduser("~/horizon")); TAG = datetime.now().strftime("%Y%m%d-%H%M%S") + "-hd99"
CFG = "horizon.json"; BAK = f"{CFG}.bak.{TAG}"; LOC = "http://127.0.0.1:8091"; ADD = "rag__query_rag"
WRITE = re.compile(r"rag__.*(add|write|delete|remove|ingest|upsert|update|create|clear|reset|index)", re.I)
def http(m, path, body=None, t=60):
    r = urllib.request.Request(LOC + path, data=json.dumps(body).encode() if body is not None else None, method=m, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=t) as x: return x.status, x.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e: return e.code, e.read().decode("utf-8", "replace")
    except Exception as e: return 0, str(e)
print(f"INTENT: add {ADD} to {CFG} mcp_allowed_tools (read-only RAG query); rag__list_collections and RAG write tools stay out; verify via Leia + one query on agent-memory | {TAG}")
cfg = json.load(open(CFG)); before = list(cfg.get("mcp_allowed_tools", []))
print("BEFORE mcp_allowed_tools:", before)
print("VALIDATE mcp_passthrough:", cfg.get("mcp_passthrough"))
bad = [t for t in before if t == "rag__list_collections" or WRITE.search(t)]
if bad: print("NOTE already present before this run (not touched):", bad)
c, b = http("GET", "/v1/mcp/tools")
tools = json.loads(b) if c == 200 else {}
items = tools if isinstance(tools, list) else tools.get("tools", tools.get("data", []))
def nm(t): return t.get("name") or t.get("function", {}).get("name") or ""
names = [nm(t) for t in items]
rag = [n for n in names if n.startswith("rag__")]
print(f"VALIDATE /v1/mcp/tools {c}: rag tools offered upstream/listed = {rag}")
schema = next((t for t in items if nm(t) == ADD), None)
if schema: print("VALIDATE", ADD, "schema:", json.dumps(schema.get("input_schema") or schema.get("inputSchema") or schema.get("parameters") or schema.get("function", {}).get("parameters"))[:400])
else: print(f"VALIDATE {ADD} not in the current listing (listing may hide non-allowed tools; continuing)")
if ADD in before: print(f"SKIP: {ADD} already allowed")
else:
    shutil.copy2(CFG, BAK); assert open(BAK, "rb").read() == open(CFG, "rb").read(); print("BACKUP byte-equal ->", BAK)
    cfg["mcp_allowed_tools"] = before + [ADD]
    tmp = CFG + ".tmp-hd99"; open(tmp, "w").write(json.dumps(cfg, indent=2) + "\n")
    try: json.load(open(tmp))
    except Exception as e: os.remove(tmp); print("STOP: new config does not parse:", e); sys.exit(1)
    os.replace(tmp, CFG)
after = json.load(open(CFG))["mcp_allowed_tools"]
print("AFTER mcp_allowed_tools:", after, "| parses: yes")
blocked_ok = "rag__list_collections" not in after and not [t for t in after if WRITE.search(t)]
print("CHECK rag__list_collections and RAG write tools absent from allow-list:", blocked_ok)
def rollback(why):
    print("ROLLBACK:", why); shutil.copy2(BAK, CFG); print("restored", BAK); sys.exit(1)
# live pickup
c, b = http("GET", "/v1/mcp/tools"); items2 = json.loads(b) if c == 200 else {}
items2 = items2 if isinstance(items2, list) else items2.get("tools", items2.get("data", []))
listed = ADD in [nm(t) for t in items2]; print(f"LIVE /v1/mcp/tools {c}: {ADD} listed now: {listed}")
sch = next((t for t in items2 if nm(t) == ADD), schema) or {}
props = ((sch.get("input_schema") or sch.get("inputSchema") or sch.get("parameters") or sch.get("function", {}).get("parameters") or {}).get("properties") or {})
args = {}
qk = next((k for k in ("query", "question", "q", "text") if k in props), "query"); args[qk] = "Horizon Forgejo"
ck = next((k for k in ("collection", "collection_name", "name") if k in props), None)
if ck: args[ck] = "agent-memory"
nk = next((k for k in ("n_results", "top_k", "k", "limit") if k in props), None)
if nk: args[nk] = 2
c, b = http("POST", "/v1/mcp/execute", {"tool_name": "horizon__leia", "arguments": {"name": ADD}})
print(f"LEIA load {ADD}: {c} {b[:200].replace(chr(10),' ')}")
c, b = http("POST", "/v1/mcp/execute", {"tool_name": ADD, "arguments": args}, t=90)
print(f"QUERY {ADD} args={args}: HTTP {c}")
print("QUERY result (first 900 chars):", b[:900].replace("\n", " "))
if c == 403 and "not allowed" in b: rollback("server still refuses after edit (allow-list not picked up)")
c2, b2 = http("POST", "/v1/mcp/execute", {"tool_name": "rag__list_collections", "arguments": {}})
print(f"CHECK rag__list_collections still blocked: HTTP {c2} {b2[:120]}")
print("backup:", BAK if os.path.exists(BAK) else "none (no change)")
print("COMPLETE" if c == 200 else f"DONE WITH ISSUE: query returned HTTP {c}")
