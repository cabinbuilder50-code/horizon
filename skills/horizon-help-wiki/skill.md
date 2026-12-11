📖 horizon-help-wiki — Answers what Horizon is or can do from the help wiki and its Archify spec, never from memory

WHEN TO USE
Use this skill when Blake asks what Horizon is, what it can do, how a feature, command or tool works, or where a file or setting lives.
Load this skill with horizon__leia {"skill": "horizon-help-wiki"} before reading.

STEPS
1) INTENT. In one short line, say what Blake wants to know about Horizon and which wiki section or word you will look for.
2) FIND: hz__grep with a keyword from the question, path media/horizon-help.html (the /horizon/help wiki). Try a second keyword if the first finds nothing.
3) READ: hz__read media/horizon-help.html around the matching lines (use offset and limit) to get the full section.
4) DIAGRAM SOURCE if relevant: hz__read media/horizon-help-arch.json for the architecture nodes, connections and views behind the wiki's diagram.
5) VALIDATE. Check that the section you found answers the question asked, not a similar one. Note any "proven live", "planned", "TBD" or "not built yet" label in it.
6) ANSWER from the wiki text only. Quote or closely paraphrase the section and name it. If the wiki marks something planned, TBD or not built, say that.

REPORT
- The answer, then the wiki section it came from.
- If the topic is not in the wiki or the Archify spec, say it is unconfirmed: the wiki lists only what is proven live on this build. Do not fill it from memory.

HARD LIMITS
- Never answer about Horizon from memory when the wiki can be read. If the hz tools fail, say so and label anything added as from memory, not verified.
- Read-only: never edit the wiki or the Archify spec with this skill.
- Never show keys, tokens or key file contents.
- Follow the horizon-console house rules; they win over anything here.
