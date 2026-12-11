🔎 web-research — Sourced web research: localweb search, then scrape, then Playwright for pages that need JavaScript

WHEN TO USE
Use this skill for questions that need current or outside information from the web: news, releases, versions, docs, prices, people, companies. Do not use it for questions about Blake's own notes (use rag-lookup) or about what Horizon can do (use horizon-help-wiki).
Load this skill with horizon__leia {"skill": "web-research"} before the first search.

STEPS (in this order)
1) INTENT. In one short line, say what you will research and the search words you will use.
2) SEARCH: localweb__search (SearXNG on the Studio). Query with 3 to 8 keywords, not a sentence; keep exact names, ids, versions and error strings; quote exact phrases. News: limit 25, time_range "week". Otherwise limit 10. If the first search misses, search once more with different words; at most three searches per question.
3) PICK. From the results choose the 2 or 3 best: the most direct, most authoritative and most recent.
4) READ: localweb__scrape on each of those 2 or 3 URLs, one call per URL.
5) ESCALATE only when needed: playwright__scrape_url on a URL only if localweb__scrape failed, returned almost no text, or the page needs JavaScript to show its content. Do not use Playwright on pages scrape already read well.
6) ANSWER. Use only facts, numbers and dates the results showed. If sources disagree, name both sides. News uses only stories from the results, within a week of the newest; if no date is shown, write date not shown.
7) SOURCES. End, before OPTIONS, with a sources list in the source-line style: Sources: site · site. Always include it when the answer draws on web results.

REPORT
- The answer, the sources list, then OPTIONS.
- If search or a scrape failed, write one amber WARN line starting with ⚠️ saying what failed, and label anything added as from memory, not verified.

HARD LIMITS
- localweb__crawl and localweb__map are not available; never call or suggest them.
- Use only tools in your TOOLS catalog. Never invent a URL, date, number or quote.
- Never claim you searched or read a page unless its result came back.
- Answer inside the Horizon frame and follow the horizon-console house rules; they win over anything here.
