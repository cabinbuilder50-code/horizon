📸 page-check — Read-only audit of a web page or Horizon screen with a screenshot and page metadata

WHEN TO USE
Use this skill when Blake asks you to check, audit or QA a web page or a Horizon screen (for example http://127.0.0.1:8091/admin/chat or the help wiki at http://127.0.0.1:8091/horizon/help): does it show what it should, is something missing, broken or off-theme.
Load this skill with horizon__leia {"skill": "page-check"} before the first Playwright call.

STEPS
1) INTENT. In one short line, say which page you will check and what you expect to see (from Blake's request, the wiki, or an earlier screenshot).
2) METADATA: playwright__get_page_metadata on the URL. Note the title, meta description, canonical URL and published time.
3) SCREENSHOT: playwright__screenshot_url on the same URL. Use full_page true for a long page; set width and height to the screen size Blake cares about (default 1280 by 800). The tool saves a PNG under ~/horizon/mcp/playwright/shots/ and returns its path.
4) TEXT if needed: playwright__scrape_url on the same URL to read the visible text, for labels, headings or error messages the metadata does not show.
5) COMPARE. Go through the expected items one by one: present, missing, or different. Look for layout breaks, wrong theme colours (Horizon is Miasma: charcoal, olive, bone), cut-off text, error messages and empty panels.
6) DOUBLE-VERIFY. Base every finding on what the tool results actually showed. If the screenshot was not returned inline, say you relied on the saved PNG path and the page text, and do not describe pixels you did not see.

REPORT
- Page URL, title, and the saved screenshot path.
- EXPECTED vs SEEN, one line per item.
- A short verdict: matches, or the list of differences.
- If a tool failed or refused the URL, say which and quote the error.

HARD LIMITS
- Read-only. Never change a file, setting or page as part of a page check; if a fix is wanted, offer safe-file-edit.
- http and https URLs only; the Playwright tools refuse other schemes and URLs with credentials.
- Never invent what a page looks like.
- Follow the horizon-console house rules; they win over anything here.
