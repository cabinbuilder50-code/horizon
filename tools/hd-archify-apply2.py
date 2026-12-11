#!/usr/bin/env python3
"""HD archify native tool, part 2: horizon.json allow, chat.html tool timeout, prompts, /help page.
Backups were taken at 10:52 (suffix 20261207-105240-archify)."""
import json, re, sys
H = "/home/USER/horizon/"

def once(text, old, new, what):
    n = text.count(old)
    if n != 1:
        sys.exit(f"ABORT {what}: anchor found {n} times")
    return text.replace(old, new)

edits = {}

# 1) horizon.json: allow archify__render (textual insert, everything else byte-for-byte)
t = open(H + "horizon.json").read()
if "archify__render" not in t:
    m = re.search(r'^([ \t]*)"hz__status"', t, re.M)
    if not m:
        sys.exit("ABORT horizon.json: hz__status not found")
    ind = m.group(1)
    t = t[:m.end()] + ',\n' + ind + '"archify__render"' + t[m.end():]
    json.loads(t)
edits["horizon.json"] = t

# 2) chat page: per-tool timeout 30 s -> 60 s
t = open(H + "rendered/chat.html").read()
t = once(t, "TOOL_TIMEOUT_MS: 30000,      // Per-tool execution timeout (ms)",
         "TOOL_TIMEOUT_MS: 60000,      // Per-tool execution timeout (ms); Horizon: 60 s so archify__render can finish",
         "chat.html TOOL_TIMEOUT_MS")
edits["rendered/chat.html"] = t

# 3) Qwen prompt
t = open(H + "prompts/horizon-system.txt").read()
t = once(t, "Your only tool is localweb__search; never call any other.",
         "For search use localweb__search (and localweb__scrape on one or two urls when snippets fall short). Your other tools are the hz__ tools under HORIZON DEV FILE MAP and archify__render under DIAGRAM; never call a tool the page did not list.",
         "Qwen SEARCH line")
t = once(t, "</SEARCH>\n", "</SEARCH>\n<DIAGRAM>\nWhen Blake asks for a diagram, map or flow chart of a system or flow, call archify__render with a full Archify spec: architecture by default, sequence for ordered messages between participants; the tool description lists the fields. Call it with no frame text. If it returns an error, fix the spec as the error says and call again, at most twice. Then answer in the frame with a one-line summary and the returned link written as <a href=\"/horizon/media/archify-…html\" target=\"_blank\" style=\"color:#78824b;\">Open diagram</a>; this link is the only place an a tag is allowed. Never invent a link the tool did not return. Blake can also type /diagram followed by a description himself.\n</DIAGRAM>\n", "Qwen DIAGRAM section")
t = once(t, "server/src/diagram.rs — /diagram Archify render", "server/src/diagram.rs — /diagram Archify render and the native archify__render tool", "Qwen file map diagram.rs")
edits["prompts/horizon-system.txt"] = t

# 4) Grok prompt
t = open(H + "prompts/grok-system.txt").read()
t = once(t, "Horizon's own function tools (localweb__search, hz__*)", "Horizon's own function tools (localweb__search, hz__*, archify__render)", "Grok tool list")
t = once(t, "\nHORIZON DEV\nBlake may ask", "\nDIAGRAMS\nWhen Blake asks for a diagram, map or flow chart, call archify__render with a full Archify spec (architecture by default, sequence for ordered messages; the tool description lists the fields). Horizon renders it on Blake's Desktop and returns a link; only the spec you write passes through xAI. Call it without frame text; if it returns an error, fix the spec and call again, at most twice. Then give a one-line summary and the returned link as <a href=\"/horizon/media/archify-…html\" target=\"_blank\" style=\"color:#78824b;\">Open diagram</a>. Never invent a link. Blake can also type /diagram followed by a description.\n\nHORIZON DEV\nBlake may ask", "Grok DIAGRAMS section")
edits["prompts/grok-system.txt"] = t

# 5) /help wiki
t = open(H + "media/horizon-help.html").read()
if "hz-back-bar" not in t:
    sys.exit("ABORT help: Back to chat bar missing before edit")
t = once(t, '<tr><td><code>hz__list / hz__read / hz__grep</code></td>',
         '<tr><td><code>archify__render</code></td><td>Native Horizon tool: the model writes an Archify spec, Horizon validates and renders it on this Desktop and returns an Open link.</td><td>Qwen or Grok, via tools</td><td><code>ask: draw a diagram of browser to server to model</code></td></tr>\n<tr><td><code>hz__list / hz__read / hz__grep</code></td>', "help quick ref")
t = once(t, "                          -&gt; localweb__* on the Studio, Playwright MCP, or hz-dev MCP",
         "                          -&gt; localweb__* on the Studio, Playwright MCP, hz-dev MCP, or native archify__render", "help flow pre")
t = once(t, "<li>Playwright tools, when the page offers them (see the empty-parameters bug).</li>",
         "<li>Playwright tools, when the page offers them.</li>\n<li><code>archify__render</code>: a native Horizon tool that renders an interactive Archify diagram on this Desktop and returns a link.</li>", "help compare Qwen can")
t = once(t, "<li>The same hz__ tools, <code>localweb__search</code>, and Playwright tools when the page offers them.</li>",
         "<li>The same hz__ tools, <code>archify__render</code>, <code>localweb__search</code>, and Playwright tools when the page offers them.</li>", "help compare Grok can")
t = once(t, "<tr><td>Playwright tools</td><td>Allowed; empty-parameters bug on the page</td><td>Same, when listed</td></tr>",
         "<tr><td>Playwright tools</td><td>Allowed; the empty-parameters bug is fixed</td><td>Same, when listed</td></tr>\n<tr><td><code>archify__render</code> (native diagram tool)</td><td>Yes, spec and render stay on the LAN</td><td>Yes; the spec Grok writes goes through api.x.ai, the render runs on this Desktop</td></tr>", "help table playwright row")
t = once(t, "<li>The Qwen SEARCH section still says its only tool is <code>localweb__search</code>, while the later HORIZON DEV FILE MAP tells it to use the hz__ tools. The live allowlist is broader still (scrape and Playwright). Treat the table below as what is wired; the prompt is not a perfect mirror of the allowlist.</li>",
         "<li>Fixed on 2026-12-07: the Qwen SEARCH section no longer says <code>localweb__search</code> is its only tool. It now names local search and scrape, the hz__ tools and <code>archify__render</code>, and both prompts have a diagram section. Treat the table below as what is wired.</li>", "help prompt tension note")
t = once(t, "<li>Playwright tools can reach the page with empty parameter forms. That is a known, unfixed bug: the chat page reads a <code>parameters</code> field, which Playwright's listing does not set. The hz-dev server works around this by sending both <code>inputSchema</code> and <code>parameters</code>.</li>",
         "<li><b>Fixed:</b> Playwright tools used to reach the page with empty parameter forms, because the chat page reads a <code>parameters</code> field that Playwright's listing did not set. Horizon now copies <code>inputSchema</code> into <code>parameters</code> for every listed tool. Shipped 4:38 AM on 2026-12-07; a live page-scrape test passed at 10:32 AM.</li>", "help mcp playwright bug")
t = once(t, "It also hosts local stdio MCP servers: Playwright and hz-dev.</p>",
         "It also hosts local stdio MCP servers (Playwright and hz-dev) and one native tool, <code>archify__render</code>, that runs inside the Horizon server itself.</p>", "help mcp intro")
t = once(t, "<li>The empty-<code>parameters</code> bug on the chat page (see MCP passthrough) can make these tools hard to fill in from the UI.</li>",
         "<li>The empty-<code>parameters</code> bug is fixed (shipped 4:38 AM, live test passed 10:32 AM on 2026-12-07; see MCP passthrough).</li>", "help playwright limits")
t = once(t, "The same tool renders this wiki's architecture diagram.</p>",
         "The same tool renders this wiki's architecture diagram. The model can also draw on its own: <code>archify__render</code> is a native Horizon tool (built into the server, no separate MCP process) offered to Qwen and Grok through the normal tool list.</p>", "help archify what")
t = once(t, "Plain words do not trigger <code>/diagram</code>.</p>",
         "Plain words do not trigger <code>/diagram</code>, but asking either model for a diagram in plain words lets it call <code>archify__render</code>; the answer ends with an Open diagram link. The tool is on only while <code>archify__render</code> is in <code>mcp_allowed_tools</code>.</p>", "help archify how")
t = once(t, "<li>The Back to chat bar on the help diagram is a hand-applied HTML patch.",
         "<li><code>archify__render</code>: the page lists it from <code>GET /v1/mcp/tools</code> (source <code>native</code>, with <code>parameters</code>) and runs it with <code>POST /v1/mcp/execute</code>. Horizon takes the spec (an object, or JSON text), normalises it with the same rules as <code>/diagram</code>, validates, renders, and returns the link. If Archify rejects the spec, its errors go back to the model as the tool result so it can fix the spec and call again.</li><li>The Back to chat bar on the help diagram is a hand-applied HTML patch.", "help archify flow")
t = once(t, "<ul><li><code>server/src/diagram.rs</code></li>",
         "<ul><li><code>server/src/diagram.rs</code> (<code>/diagram</code>, plus <code>render_tool</code> and <code>tool_def</code> for <code>archify__render</code>)</li><li><code>server/src/main.rs</code> (<code>mcp_tools</code>, <code>mcp_execute</code>)</li><li><code>horizon.json</code> <code>mcp_allowed_tools</code> entry <code>archify__render</code></li>", "help archify files")
t = once(t, "<li>Everything is rendered on this machine; nothing leaves the LAN except the model call if a Grok model is selected.</li></ul>",
         "<li>Everything is rendered on this machine; nothing leaves the LAN except the model call if a Grok model is selected.</li><li>The chat page waits up to 60 s per tool call (<code>TOOL_TIMEOUT_MS</code>, raised from 30 s on 2026-12-07). Archify validate and render each have their own 60 s cap; a normal diagram takes a few seconds.</li></ul>", "help archify limits")
if "hz-back-bar" not in t:
    sys.exit("ABORT help: Back to chat bar lost")
edits["media/horizon-help.html"] = t

for rel, txt in edits.items():
    open(H + rel, "w").write(txt)
print("EDITED", ", ".join(edits))
