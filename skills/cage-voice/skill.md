🔊 cage-voice — When Horizon speaks through Cage, what cage_enabled does, how to check it and how Blake switches it

WHEN TO USE
Use this skill when Blake asks why Horizon did or did not speak, whether Cage is on, how to switch speech on or off, or what gets spoken.
Load this skill with horizon__leia {"skill": "cage-voice"} before the first call.

FACTS (from server/src/main.rs, chat.rs and the Cage wiki section)
- Cage is Horizon's spoken output. When it is on, after a finished, non-tool answer on a chat path, Horizon makes a plain-text copy (no code blocks, HTML, markdown marks or bare URLs) and starts ~/.local/bin/alba-omlx-speak --seat horizon with that text on its standard input. This applies to Qwen and Grok chat answers.
- Not spoken: anything while Cage is off, tool rounds, empty text, and the server's command cards (/help, /diagram, /image, /video).
- Switch: the Cage speech row in Tools. The page calls GET /horizon/cage (returns {"enabled": true or false}) or POST /horizon/cage with {"enabled": true or false}. The POST rewrites only the cage_enabled boolean in horizon.json and takes effect at once; turning it off also stops speech already playing.
- The server reads cage_enabled from horizon.json only at start; if the key is missing it starts on. A hand edit of horizon.json does not change the running state until a restart, so the Tools row is the way to switch.
- Log lines: "cage: on", "cage: off", "cage: skipped (off)", "CAGE skip tool-round", "CAGE speak spawned seat=horizon chars=... pid=...", "CAGE spawn error ...".

STEPS
1) INTENT. In one short line, say what Blake wants to know about speech.
2) SAVED SETTING. hz__grep "cage_enabled" in horizon.json and note true or false.
3) RUNNING STATE. hz__grep horizon.log for "cage|CAGE" and read the newest lines: on, off, skipped, spawned or a spawn error.
4) ANSWER. Explain from steps 2 and 3. If they disagree, trust the newest log line and say the file and the running state differ.
5) SWITCH. If Blake wants it changed, tell him to use the Cage speech row in Tools.

REPORT
- Saved setting, newest Cage log line with its time, and the reason it did or did not speak.

HARD LIMITS
- You cannot switch Cage: you have no POST tool, and editing horizon.json by hand does not change the running server.
- Never edit ~/.local/bin or the speak script. How alba-omlx-speak turns text into audio is owned outside this repository (TBD in the wiki); do not guess.
- Follow the horizon-console house rules; they win over anything here.
