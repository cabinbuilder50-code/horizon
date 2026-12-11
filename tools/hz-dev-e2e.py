#!/usr/bin/env python3
"""HD-31 end-to-end test: Qwen via Horizon /v1/chat/completions, tools executed via /v1/mcp/execute (same loop the chat page runs)."""
import json, sys, urllib.request, subprocess
H = "http://127.0.0.1:8091"

def post(path, body, timeout=300):
    r = urllib.request.Request(H + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return json.load(f)

def tools():
    with urllib.request.urlopen(H + "/v1/mcp/tools", timeout=60) as f:
        listed = json.load(f)["tools"]
    hz = [t for t in listed if t["name"].startswith(("hz__", "localweb__search"))]
    src = "listing"
    if not hz:  # listing cache predates hz (no restart yet): ask the server itself, same shape
        src = "stdio"
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
        out = subprocess.run(["python3", "/home/USER/horizon/tools/hz-dev-mcp.py"], input="\n".join(map(json.dumps, msgs)) + "\n", capture_output=True, text=True).stdout
        hz = [dict(t, name="hz__" + t["name"]) for t in json.loads(out.splitlines()[-1])["result"]["tools"]]
    defs = [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""), "parameters": t.get("parameters") or {"type": "object", "properties": {}}}} for t in hz]
    return defs, src

def run(q, rounds=8):
    defs, src = tools()
    print(f"tools from {src}: {[d['function']['name'] for d in defs]}")
    msgs = [{"role": "user", "content": q}]
    for _ in range(rounds):
        r = post("/v1/chat/completions", {"model": __import__("os").environ.get("HZ_MODEL", "Qwen4-35B-A3B-oQ4e-mtp"), "messages": msgs, "tools": defs, "stream": False})
        m = r["choices"][0]["message"]
        tcs = m.get("tool_calls") or []
        if not tcs:
            print("FINAL:", (m.get("content") or "")[:8000])
            return
        msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": tcs})
        for tc in tcs:
            name = tc["function"]["name"]
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except ValueError:
                args = {}
            ex = post("/v1/mcp/execute", {"tool_name": name, "arguments": args}, timeout=60)
            text = json.dumps(ex.get("result", ex))
            print(f"TOOL {name} {json.dumps(args)[:200]} -> {text[:300]}")
            msgs.append({"role": "tool", "tool_call_id": tc.get("id", ""), "content": text})
    print("stopped after max rounds")

if __name__ == "__main__":
    run(sys.argv[1])
