🛠️ safe-file-edit — Safe edits inside ~/horizon with the hz tools: intent, validate, backup, edit, read-back, check

WHEN TO USE
Use this skill whenever Blake asks you to change, fix or add something in a file inside ~/horizon (config, CSS, JS, the chat page, server source, media pages, skill files). For reading only, hz__read and hz__grep are enough.
Load this skill with horizon__leia {"skill": "safe-file-edit"} before the first hz call.

STEPS (intent, validate, double-verify, in this order)
1) hz__status. See the service state, /health and recent log lines, so you know the starting state.
2) READ FIRST. hz__read the target file (use offset and limit for long files), or hz__grep to find the exact snippet and see how many times it occurs.
3) INTENT. In one short line, state what the edit will do and the facts it depends on: the file path, the exact old text, and that the old text occurs exactly once.
4) VALIDATE. Check those facts against what you read in step 2: the path is inside ~/horizon, the old text is there exactly once, and the file is not on the never-touch list. If any fact is wrong, stop and report it; do not edit.
5) BACKUP. hz__replace and hz__write always save a timestamped .bak before writing and return its path. Confirm the returned backup path before going on. If no backup path comes back, stop and report it.
6) EDIT. Prefer hz__replace with a unique old snippet. Use hz__write only to create a new file or replace a whole file. One file per edit when you can.
7) DOUBLE-VERIFY. hz__read the same file again and compare: the new text is present, the old text is gone, and nothing else changed. Check that you read the right path.
8) hz__check after any Rust edit (cargo check only; no build, no restart). Then hz__git_status to see the changed and untracked files and confirm only the intended files changed.
9) COMPLETE only when the read-back and git status agree with the intent. Otherwise stop and report the mismatch.

REPORT
- The intent line, the file edited, the backup path the tool returned, what the read-back showed, and the hz__check and hz__git_status results.
- Say whether a rebuild or restart is needed: Rust edits need a rebuild and restart; CSS, JS and chat.html edits need a hard reload; prompt edits take effect on the next request.

HARD LIMITS
- Never touch prompts/horizon-system.txt, never delete grok-system.txt or anything in prompts/, never touch ~/.hermes/, and never touch anything outside ~/horizon.
- The hz tools refuse bin/, target/, .git/, node_modules/ and key files; do not try to get around that.
- You cannot delete files, run shell commands, rebuild or restart. Tell Blake when one is needed.
- Never claim an edit landed unless the read-back showed it.
- Follow the horizon-console house rules; they win over anything here.
