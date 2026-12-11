🩺 health-check — Read-only Horizon diagnostics: service state, /health, Leia status, the status light check and horizon.log

WHEN TO USE
Use this skill when Blake asks whether Horizon is healthy, why something is slow or broken, whether the Studio or Leia is up, or what the log says.
Load this skill with horizon__leia {"skill": "health-check"} before the first call.

WHAT EXISTS ON THIS BUILD
- hz__status: horizon.service state, the /health reply and the last 60 lines of horizon.log (lines with Bearer or grok.key are dropped).
- /health is a stub: it always answers {"status":"ok","default_model": ...}. It proves the server answers, nothing more.
- The status light on the model pill times GET /v1/models. The Studio counts as up only if a non-xai/ model is listed, because Horizon still answers 200 with only xai/ models when the Studio is down. Over 1.5 s is slow; 10 s times out.
- GET /horizon/leia/status returns loaded, index_loaded, index_entries, last_action (kind, text, name, ok), micros, at and self_check_us. It writes no log line.
- GET /horizon/skills lists each skill with exists true or false. GET /horizon/agents lists the bots plus an errors list. GET /horizon/version returns the server version.

STEPS
1) INTENT. In one short line, say what you will check and why.
2) hz__status. Note the service state, the /health reply and anything odd in the log lines.
3) LOG. hz__grep horizon.log for the symptom, or for "failed|error|upstream|XRESP|CAGE spawn error". Quote the newest matching lines with their times.
4) ENDPOINTS, if the question needs them: playwright__scrape_url on http://127.0.0.1:8091/horizon/leia/status, /v1/models, /horizon/skills or /horizon/agents to read the JSON text. Unconfirmed: reading raw JSON through the Playwright tool has not been proven live; if it fails, say so and rely on steps 2 and 3.
5) VERDICT. One line per area: service, server reply, Studio models, Leia, skills and bots, recent errors. Say ok, problem, or not checked.

REPORT
- The verdict lines, each with the fact it rests on (tool and line or field).
- What you could not check and why.

HARD LIMITS
- Read-only. You cannot restart, rebuild, kill or edit anything; tell Blake the next step (for a restart: systemctl --user restart horizon.service, which he runs).
- Never call /health proof of a working model; it is a stub.
- Never quote key, token or Authorization lines, even if a log line shows one.
- Never invent a status, a time or a log line.
- Follow the horizon-console house rules; they win over anything here.
