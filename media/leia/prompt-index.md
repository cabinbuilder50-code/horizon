# Leia prompt index

Leia's catalog of Horizon prompts, styled like the TOOLS catalog in prompts/horizon-system.txt: one entry per prompt,
keyed by its exact file name (the "## name" heading), with a short multi-word description and when_to_use line.
Leia matches a new prompt's description, purpose and model against description, when_to_use and background by word
overlap (lowercase words, split on non-alphanumerics, stopwords dropped; no model call, no embeddings). Archived
entries are never matched; entries for the same model (or "any") are preferred. The /newprompt wizard appends an entry
for every prompt it saves. Fields: file, model, description, when_to_use, background, status (live or archived).

## _rules
- ground_rule: read live from prompts/horizon-docs-rules.txt (the one line that starts with GROUND RULE); always included
- lan_rule: Nothing leaves the LAN. Never print keys or tokens.

## horizon-system.txt
- file: prompts/horizon-system.txt
- model: qwen
- description: general chat
- when_to_use: everyday general chat, questions, quick answers and web search on the local Qwen model
- background: Horizon's local Qwen chat: answers go inside the olive answer frame and end with the OPTIONS line; tools come from the one-line TOOLS catalog and are loaded through Leia before first use, with localweb__search always attached.
- status: live

## grok-system.txt
- file: prompts/grok-system.txt
- model: grok
- description: general chat
- when_to_use: general chat, research and longer answers when Blake picks the Grok model
- background: Horizon's Grok chat, used only when Blake picks Grok: same olive answer frame and OPTIONS line; Grok receives full tool schemas without Leia trimming, so keep its context lean.
- status: live

## horizon-docs-rules.txt
- file: prompts/horizon-docs-rules.txt
- model: any
- description: documentation rules
- when_to_use: writing or checking Horizon docs, the wiki and Archify specs
- background: Source of the ground rule line (intent, validate, double-verify, complete) and of the rule that Leia is always described with her exact definition.
- status: live

## horizon-system.v1-original.txt
- file: prompts/horizon-system.v1-original.txt
- model: qwen
- description: general chat (archived copy)
- when_to_use: history only; never matched
- background: Older copy of horizon-system.txt kept for reference.
- status: archived

## horizon-system.v2-violet-20261206-180904.txt
- file: prompts/horizon-system.v2-violet-20261206-180904.txt
- model: qwen
- description: general chat (archived copy)
- when_to_use: history only; never matched
- background: Older copy of horizon-system.txt kept for reference.
- status: archived
