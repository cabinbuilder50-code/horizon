🌿 repo-status — Read-only report on the ~/horizon git repo and its Forgejo mirror with hz__git_status and hz__status

WHEN TO USE
Use this skill when Blake asks for the repo status: what changed, what is uncommitted, the last commit, the branch, or whether Horizon is ahead of or behind Forgejo. Also when he asks how changes get pushed to Forgejo.
Load this skill with horizon__leia {"skill": "repo-status"}, then load the tool with horizon__leia {"name": "hz__git_status"}, before the first call.

STEPS
1) INTENT. In one short line, say what Blake wants to know about the repo and which tool you will call.
2) hz__git_status. It takes no arguments. It returns BRANCH, STATUS (git status --short), DIFF NAMES, DIFF STAT, LAST COMMIT (hash, date, subject) and FORGEJO main ahead/behind, counted against the local ref refs/remotes/forgejo/main. It never fetches, so ahead/behind is only as fresh as the last push or fetch. Output is capped near 4 KB.
3) hz__status, only when Blake also wants the service state: horizon.service state, the /health reply and the last 60 lines of horizon.log.
4) FORGEJO FLOW, only when asked how changes reach Forgejo. hz__grep "Forgejo" in media/horizon-help.html and answer from the wiki: the code lives in blake/horizon on the self-hosted Forgejo at http://<DESKTOP_LAN_IP>:3300/blake/horizon, private and LAN only, with horizon.json, keys, tokens and logs kept out. Pushes are made by the post-check hook tools/hz-postcheck.sh, the final step of a Horizon change script: hz__read tools/hz-postcheck.sh with limit 15 and quote its header. As written there, it 1) commits and pushes to Forgejo blake/horizon, 2) re-renders the Archify diagram with a follow-up commit and push, and 3) writes a Qwen wiki draft that is never published without Blake's approval; it refuses to push when the change's gate is not pass. If the file is missing, say the push flow is unconfirmed on this machine.
5) ANSWER from the tool output only.

REPORT
- Branch; clean, or the number of changed and untracked files with their names; the diff stat line; the last commit; ahead and behind with "(local refs, no fetch)".
- If a tool errored or was refused, say which and quote the error.

HARD LIMITS
- Read-only. You cannot commit, push, pull, fetch, reset or delete. If Blake wants a commit command, suggest git commit --only with the exact paths, never git add -A.
- Never read .secrets/, the Forgejo token, the Grok key or any key file, and never show a token. Do not read hook output logs; the header is enough.
- Never invent a hash, a count or a push that the tool output did not show.
- Follow the horizon-console house rules; they win over anything here.
