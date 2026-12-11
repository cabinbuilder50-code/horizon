#!/usr/bin/env python3
"""hz-dev-mcp: Horizon dev tools for the local model (stdio MCP, python3 stdlib only).

Every path is confined to realpath under /home/USER/horizon. No delete, no shell, no restart.
Edits always save a timestamped .bak first. Registered in horizon.json as mcp_local_servers.hz.
"""
import json, os, re, shutil, subprocess, sys, time, urllib.request

ROOT = "/home/USER/horizon"
MAX_BYTES = 512 * 1024
BLOCKED_DIRS = {"target", ".git", "node_modules"}
NO_EDIT = {"bin"}  # bin/horizon-server and its backups are never edited


class Refused(Exception):
    pass


def resolve(path, must_exist=True):
    if not isinstance(path, str) or not path.strip():
        path = "."
    raw = path.strip()
    if "grok.key" in raw or "/.horizon" in raw or raw.startswith(".horizon"):
        raise Refused("refused: key files are off limits")
    if any(c == ".." for c in raw.replace("\\", "/").split("/")):
        raise Refused("refused: '..' is not allowed")
    full = raw if os.path.isabs(raw) else os.path.join(ROOT, raw)
    real = os.path.realpath(full)
    if real != ROOT and not real.startswith(ROOT + "/"):
        raise Refused(f"refused: {raw} is outside {ROOT}")
    rel = os.path.relpath(real, ROOT)
    parts = [] if rel == "." else rel.split("/")
    if any(p in BLOCKED_DIRS for p in parts):
        raise Refused(f"refused: {rel} is inside a blocked directory (target/, .git/, node_modules/)")
    if "grok.key" in real:
        raise Refused("refused: key files are off limits")
    if must_exist and not os.path.exists(real):
        raise Refused(f"not found: {rel}")
    return real, rel


def editable(path):
    real, rel = resolve(path, must_exist=False)
    parts = rel.split("/")
    if parts[0] in NO_EDIT:
        raise Refused("refused: bin/ (the installed binary) is never edited; rebuild from server/ instead")
    if rel == "." or os.path.isdir(real):
        raise Refused("refused: not a file")
    if not os.path.isdir(os.path.dirname(real)):
        raise Refused(f"refused: parent folder of {rel} does not exist")
    return real, rel


def backup(real):
    if not os.path.exists(real):
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    b = f"{real}.bak.{stamp}"
    n = 1
    while os.path.exists(b):
        b = f"{real}.bak.{stamp}-{n}"
        n += 1
    shutil.copy2(real, b)
    return b


def write_atomic(real, text):
    data = text.encode("utf-8")
    if len(data) > MAX_BYTES:
        raise Refused(f"refused: content is {len(data)} bytes, cap is {MAX_BYTES}")
    tmp = f"{real}.hz-tmp-{os.getpid()}"
    with open(tmp, "wb") as f:
        f.write(data)
    if os.path.exists(real):
        shutil.copymode(real, tmp)
    os.replace(tmp, real)
    return len(data)


def read_text(real):
    if os.path.getsize(real) > MAX_BYTES:
        raise Refused(f"refused: file is over {MAX_BYTES} bytes")
    with open(real, "rb") as f:
        b = f.read()
    if b"\0" in b[:4096]:
        raise Refused("refused: binary file")
    return b.decode("utf-8", errors="replace")


# ---------- tools ----------

def t_list(a):
    real, rel = resolve(a.get("path", "."))
    if not os.path.isdir(real):
        return f"{rel} is a file ({os.path.getsize(real)} bytes)"
    out = [f"{rel}/"]
    for name in sorted(os.listdir(real)):
        if name in BLOCKED_DIRS or "grok.key" in name:
            continue
        p = os.path.join(real, name)
        if os.path.isdir(p):
            out.append(f"  {name}/")
        else:
            out.append(f"  {name}  {os.path.getsize(p)}b  {time.strftime('%m-%d %H:%M', time.localtime(os.path.getmtime(p)))}")
    return "\n".join(out[:400])


def t_read(a):
    real, rel = resolve(a.get("path", ""))
    if os.path.isdir(real):
        raise Refused(f"{rel} is a folder; use hz__list")
    lines = read_text(real).split("\n")
    off = max(int(a.get("offset") or 1), 1)
    lim = min(max(int(a.get("limit") or 400), 1), 2000)
    chunk = lines[off - 1: off - 1 + lim]
    body = "\n".join(f"{i:>5}|{l}" for i, l in enumerate(chunk, start=off))
    rest = len(lines) - (off - 1 + lim)
    more = f"\n... {rest} more lines (next offset={off + lim})" if rest > 0 else ""
    return f"{rel} ({len(lines)} lines)\n{body}{more}"


def t_grep(a):
    pat = a.get("pattern") or ""
    try:
        rx = re.compile(pat)
    except re.error as e:
        raise Refused(f"bad pattern: {e}")
    real, rel = resolve(a.get("path", "."))
    files = []
    if os.path.isfile(real):
        files = [real]
    else:
        for d, dirs, fs in os.walk(real):
            dirs[:] = sorted(x for x in dirs if x not in BLOCKED_DIRS)
            for f in sorted(fs):
                if "grok.key" in f or ".bak." in f or f.endswith(".bak"):
                    continue
                files.append(os.path.join(d, f))
    hits = []
    for f in files:
        try:
            if os.path.getsize(f) > MAX_BYTES:
                continue
            with open(f, "rb") as fh:
                b = fh.read()
            if b"\0" in b[:4096]:
                continue
            for i, line in enumerate(b.decode("utf-8", errors="replace").split("\n"), 1):
                if rx.search(line):
                    hits.append(f"{os.path.relpath(f, ROOT)}:{i}: {line[:240]}")
                    if len(hits) >= 200:
                        return "\n".join(hits) + "\n... capped at 200 matches"
        except OSError:
            continue
    return "\n".join(hits) if hits else "no matches"


def t_write(a):
    real, rel = editable(a.get("path", ""))
    content = a.get("content")
    if not isinstance(content, str):
        raise Refused("content must be a string")
    b = backup(real)
    n = write_atomic(real, content)
    return f"wrote {rel} ({n} bytes). backup: {b or 'none (new file)'}"


def t_replace(a):
    real, rel = editable(a.get("path", ""))
    old, new = a.get("old"), a.get("new")
    if not isinstance(old, str) or not old or not isinstance(new, str):
        raise Refused("old (non-empty) and new must be strings")
    if not os.path.exists(real):
        raise Refused(f"not found: {rel}")
    text = read_text(real)
    c = text.count(old)
    if c != 1:
        raise Refused(f"refused: old text matches {c} times in {rel}; it must match exactly once (read the file and include more context)")
    b = backup(real)
    n = write_atomic(real, text.replace(old, new, 1))
    return f"replaced 1 match in {rel} ({n} bytes). backup: {b}"


def t_check(a):
    try:
        p = subprocess.run(["cargo", "check", "--offline", "--message-format", "short"], cwd=os.path.join(ROOT, "server"),
                           capture_output=True, text=True, timeout=25)
    except subprocess.TimeoutExpired:
        return "cargo check still running after 25s (another build may hold the lock); try again shortly"
    except FileNotFoundError:
        return "cargo not found on PATH"
    lines = [l for l in (p.stdout + p.stderr).splitlines()
             if l.strip() and not l.strip().startswith(("Checking", "Compiling", "Blocking"))]
    tail = "\n".join(lines[-80:])
    return f"cargo check exit={p.returncode} ({'OK' if p.returncode == 0 else 'FAILED'})\n{tail}"


def t_status(a):
    try:
        act = subprocess.run(["systemctl", "--user", "is-active", "horizon.service"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception as e:
        act = f"unknown ({e})"
    try:
        with urllib.request.urlopen("http://127.0.0.1:8091/health", timeout=5) as r:
            health = f"{r.status} {r.read(300).decode('utf-8', 'replace')}"
    except Exception as e:
        health = f"error {e}"
    try:
        with open(os.path.join(ROOT, "horizon.log"), "rb") as f:
            f.seek(0, 2)
            f.seek(max(f.tell() - 64 * 1024, 0))
            log = f.read().decode("utf-8", "replace").splitlines()[-60:]
    except OSError as e:
        log = [f"log unreadable: {e}"]
    log = [l for l in log if "grok.key" not in l and "Bearer" not in l]
    return f"horizon.service: {act}\n/health: {health}\nlast {len(log)} log lines:\n" + "\n".join(log)


GIT_ENV = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_PAGER="cat", LC_ALL="C")
GIT_HIDE = (".secrets", "grok.key", ".horizon")


def _git(*args):
    p = subprocess.run(["git", "--no-pager", *args], cwd=ROOT, capture_output=True, text=True, timeout=10, env=GIT_ENV)
    return p.returncode, p.stdout.strip("\n"), p.stderr.strip()


def _git_lines(text, cap):
    lines = [l for l in text.splitlines() if not any(h in l for h in GIT_HIDE)]
    more = len(lines) - cap
    lines = lines[:cap]
    if more > 0:
        lines.append(f"... {more} more")
    return lines


def t_git_status(a):
    """Read-only. Fixed git argv only: status, diff, rev-parse, log, rev-list on local refs. No fetch, no network, no writes."""
    try:
        out = []
        rc, branch, _ = _git("rev-parse", "--abbrev-ref", "HEAD")
        out.append(f"BRANCH: {branch if rc == 0 else '?'}")
        rc, st, er = _git("status", "--short")
        sl = _git_lines(st, 60) if rc == 0 else [f"error: {er[:120]}"]
        out.append(f"STATUS (git status --short): {'clean' if not sl else str(len(sl)) + ' lines'}")
        out += ["  " + l for l in sl]
        rc, nm, er = _git("diff", "--name-only")
        nl = _git_lines(nm, 40) if rc == 0 else [f"error: {er[:120]}"]
        out.append(f"DIFF NAMES (git diff --name-only): {'none' if not nl else str(len(nl))}")
        out += ["  " + l for l in nl]
        rc, ds, er = _git("diff", "--stat")
        out.append("DIFF STAT: " + ((ds.splitlines() or ["no unstaged changes"])[-1] if rc == 0 else f"error: {er[:120]}"))
        rc, lg, er = _git("log", "-1", "--format=%h %ci %s")
        out.append("LAST COMMIT: " + (lg if rc == 0 else f"error: {er[:120]}"))
        rc, ab, er = _git("rev-list", "--left-right", "--count", "HEAD...refs/remotes/forgejo/main")
        if rc == 0 and len(ab.split()) == 2:
            x, y = ab.split()
            out.append(f"FORGEJO main (local refs, no fetch): ahead {x}, behind {y}")
        else:
            out.append("FORGEJO main: ref refs/remotes/forgejo/main not found locally (no fetch done)")
        text = "\n".join(out)
    except subprocess.TimeoutExpired:
        return "git timed out after 10s"
    except FileNotFoundError:
        return "git not found on PATH"
    if len(text.encode("utf-8")) > 4000:
        text = text.encode("utf-8")[:3950].decode("utf-8", "ignore") + "\n... truncated at ~4 KB"
    return text


def S(props, req):
    return {"type": "object", "properties": props, "required": req}


P = {"type": "string", "description": "Path relative to /home/USER/horizon (or absolute inside it)"}
TOOLS = [
    ("list", "List one folder inside ~/horizon (names, sizes, mtimes). target/ and .git/ are hidden.",
     S({"path": P}, []), t_list),
    ("read", "Read a text file inside ~/horizon with line numbers. offset is the 1-based first line, limit the line count (default 400).",
     S({"path": P, "offset": {"type": "integer"}, "limit": {"type": "integer"}}, ["path"]), t_read),
    ("grep", "Regex search (Python re) over text files under a path inside ~/horizon. Skips target/, .git/ and .bak files. Max 200 matches.",
     S({"pattern": {"type": "string"}, "path": P}, ["pattern"]), t_grep),
    ("write", "Replace a whole file inside ~/horizon (or create one). Saves a timestamped .bak first and returns its path. bin/ is refused. Max 512 KB. Prefer hz__replace.",
     S({"path": P, "content": {"type": "string"}}, ["path", "content"]), t_write),
    ("replace", "Edit a file inside ~/horizon: replace text old with new; old must match exactly once. Saves a timestamped .bak first and returns its path.",
     S({"path": P, "old": {"type": "string"}, "new": {"type": "string"}}, ["path", "old", "new"]), t_replace),
    ("check", "Run cargo check in ~/horizon/server and return errors and warnings. Does not build, install or restart.",
     S({}, []), t_check),
    ("status", "Horizon status: horizon.service state, /health, last 60 lines of horizon.log.",
     S({}, []), t_status),
    ("git_status", "Read-only git state of ~/horizon: git status --short, changed file names, diff summary, last commit, and ahead/behind vs forgejo/main (local refs only, no fetch, no network). Takes no arguments. Output is capped near 4 KB.",
     S({}, []), t_git_status),
]
BY_NAME = {t[0]: t for t in TOOLS}


def handle(msg):
    m = msg.get("method")
    if m == "initialize":
        return {"protocolVersion": (msg.get("params") or {}).get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}}, "serverInfo": {"name": "hz-dev-mcp", "version": "0.1"}}
    if m == "tools/list":
        # parameters duplicates inputSchema because the Horizon chat page reads `parameters`.
        return {"tools": [{"name": n, "description": d, "inputSchema": s, "parameters": s} for n, d, s, _ in TOOLS]}
    if m == "tools/call":
        p = msg.get("params") or {}
        t = BY_NAME.get(p.get("name"))
        if not t:
            return {"content": [{"type": "text", "text": f"unknown tool {p.get('name')}"}], "isError": True}
        try:
            text, err = t[3](p.get("arguments") or {}), False
        except Refused as e:
            text, err = str(e), True
        except Exception as e:
            text, err = f"error: {type(e).__name__}: {e}", True
        sys.stderr.write(f"[hz-dev-mcp] {p.get('name')} {'REFUSED/ERR' if err else 'ok'}\n")
        return {"content": [{"type": "text", "text": text}], "isError": err}
    raise KeyError(m)


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if "id" not in msg:
            continue
        try:
            out = {"jsonrpc": "2.0", "id": msg["id"], "result": handle(msg)}
        except KeyError as e:
            out = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": f"method not found: {e}"}}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
