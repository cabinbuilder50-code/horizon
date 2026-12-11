# Model keeper: Qwen4-35B-A3B-oQ4e-mtp

Written by the HD-107 install (2026-12-10). Local Qwen on the Studio oMLX, used by Horizon, Archivist, Librarian and Scout. Labels: [verified] seen live, [Blake] Blake's rule, [proxy] from the Qwen3 family card, [heuristic] unproven.

## Dials
- dials.json lists temperature, top_p, top_k, thinking_budget. It was written by HD-106 and is left as it is. [verified]
- presence_penalty is not swept. Keep it at 0 in thinking mode. [Blake, 2026-12-10]
- min_p and repetition_penalty are swept only when Blake names them. [Blake]

## Model facts
- It runs on Studio oMLX 0.8.6rc1 with the MTP drafter on. On 2026-12-10 at 3:01 PM PT the TurboQuant KV profile "TurboQuant affine8 + MTP" (tq-affine8-mtp) was turned on, and a test reply still had MTP active. [verified 2026-12-10; re-check before relying on it]
- Horizon's context meter is set to 65536 tokens (horizon.json context_meter). [verified in config]
- There is no Qwen4-35B model card. The Qwen3 family suggests temperature 0.6, top_p 0.95, top_k 20, min_p 0 in thinking mode, and 0.7 / 0.8 / 20 / 0 with thinking off. [proxy, unverified for this model]

## How it reads prompts
1. Short numbered steps, one fixed output line per format, trigger words in parentheses, one worked example of done, few negations. [heuristic, from the Qwen3 card's advice to standardize output format]
2. A/B on 2026-12-10 at 16:08 PT: the drafts written this way scored higher on format checks for Horizon, Librarian and Archivist, and Scout matched. That checked format only, one test per bot. [verified, format only]
3. Borrowed prompts written for Claude are rewritten in this style, never pasted. [Blake]

## Recommendations
recommendations.json holds the latest proposed settings from Benchmark sweeps of this model, aggregated from each bot's file. Basis: speed only (tokens/s or time to first token). Quality is not measured. Proposed, not applied: Blake decides.
