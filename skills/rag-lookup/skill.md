📚 rag-lookup — Answers from Blake's Second Brain RAG store with sources, using the three RAG read tools only

WHEN TO USE
Use this skill when Blake asks what his own notes, docs or Second Brain say about something, or asks for an answer "from the RAG", "from my notes" or "from the Second Brain". Do not use it for news, prices or anything outside his store; use web-research for those.
Load this skill with horizon__leia {"skill": "rag-lookup"} before the first RAG call.

STEPS (in this order)
1) INTENT. In one short line, say what you will look up and which RAG read tool you will use.
2) rag__rag_stats. Call it once to confirm the store is reachable and holds documents. If it errors, stop: say the RAG store could not be reached, quote the error, and do not guess what it holds.
3) rag__list_collections. Call it once to see the collection names. Pick the collection or collections that fit the question. If none fits, say so and name the collections that do exist.
4) rag__query_rag. Query with 3 to 8 keywords from Blake's question, not a full sentence, and keep exact names, ids and error strings. If the tool takes a collection argument, pass the collection you picked. If the first query returns nothing relevant, try once more with different words; at most three queries per question.
5) ANSWER. Answer only from the passages the query returned. For each claim, name the collection and quote the passage it came from, short and verbatim. If passages disagree, show both and say they disagree.
6) NOTHING FOUND. If no query returns a relevant passage, say plainly: nothing relevant was found in the Second Brain, and name the collections searched. Only then offer web-research (load it with horizon__leia {"skill": "web-research"} if Blake wants it). Never fill the gap from memory.

REPORT
- The answer, then a SOURCES line listing collection · short quote for each passage used, before OPTIONS.
- If a RAG tool errored or was refused, say which tool and quote the error.

HARD LIMITS
- Read tools only: rag__rag_stats, rag__list_collections, rag__query_rag.
- Never call, and never suggest calling, the write tools rag__index_text or rag__index_docs. They are blocked by Horizon and stay blocked.
- Never invent a collection, passage, date or quote that a tool result did not show.
- Never claim a query ran unless its result came back.
- Answer inside the Horizon frame and follow the horizon-console house rules; they win over anything here.
