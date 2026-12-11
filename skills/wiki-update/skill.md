📝 wiki-update — Turns a change that already passed its live checks into a /horizon/help wiki edit with the hz tools, backup and read-back

WHEN TO USE
Use this skill when Blake asks you to document a Horizon change in the wiki, write it up, or "update the wiki", and the change has already passed a live check on port 8091. It is the last step of the work order: develop, prove live, then update the wiki by hand. For reading the wiki only, use horizon-help-wiki. If nothing shows the change passed live, do not use this skill: say what still needs proving.
Load this skill with horizon__leia {"skill": "wiki-update"} before the first hz call.

STEPS (intent, validate, double-verify, complete)
1) RULES. hz__read prompts/horizon-docs-rules.txt and follow its GROUND RULE for every action (one short intent line, then the call, then report what the call returned).
2) PROOF. Collect the live evidence for the change: the passing script or log line Blake points to (for example a file under tools/), a check result in this conversation, or hz__status output. Write down only the facts that evidence shows, with its time. If there is no live evidence, stop and say the change is unproven, so it will not be documented.
3) FIND. hz__grep media/horizon-help.html for the topic and for "<section id=" to find the section to change, or the section a new one should sit before, and the contents list (the <nav class="toc"> list near the top).
4) READ. hz__read media/horizon-help.html around those lines (use offset and limit) so you have the exact old text.
5) INTENT and VALIDATE. In one short line: the section id you will add or change, the exact old snippet (check with hz__grep that it occurs exactly once), and the proof each new sentence rests on. If the snippet is not unique, pick a longer one; never guess.
6) EDIT. hz__replace with the unique old snippet. It saves a timestamped .bak and returns its path; confirm that path before going on, or stop. Write plain HTML by hand in the style of the neighbouring sections: <section id="..."><h2>Title</h2>, then <p>, <code>, <table> or <h3> as they use. Escape < and > in text as &lt; and &gt;. A new section also needs one contents entry, <li><a href="#the-id">Title</a></li>, added to the nav list with its own hz__replace.
7) DOUBLE-VERIFY. hz__read the edited lines again: the new text is there once, the old text is gone, the section id and its contents href match, and nothing else changed. Then playwright__scrape_url http://127.0.0.1:8091/horizon/help and check that the new heading is in the served page. The server reads the wiki file on every request, so no restart is needed.
8) COMPLETE only when the read-back and the served page both agree with the intent. Otherwise report the difference and the backup path Blake can restore from.

REPORT
- The intent line, the section id and title, each backup path the tool returned, the read-back result and the served-page result.
- Anything you left out because no live check proved it, labelled unconfirmed.

HARD LIMITS
- Never document behaviour that no live check showed. Mark planned or unproven items as planned, TBD or unconfirmed, as the wiki already does.
- Edit only media/horizon-help.html (and media/horizon-help-arch.json only when Blake asks). Never touch prompts/horizon-system.txt, grok-system.txt or anything outside ~/horizon.
- Never put keys, tokens, passwords or key file contents in the wiki.
- You cannot delete files, run shell commands or restart; tell Blake when one is needed.
- Never claim an edit landed unless the read-back showed it.
- Follow the horizon-console house rules; they win over anything here.
