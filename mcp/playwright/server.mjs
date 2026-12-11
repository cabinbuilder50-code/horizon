#!/usr/bin/env node
// Horizon local Playwright MCP server. Plain Node, stdio JSON-RPC 2.0, newline-delimited.
// Only dependency: playwright@1.65.2 (exact). Uses system Chromium; never downloads browsers.
import { chromium } from 'playwright';
import { createInterface } from 'node:readline';
import { mkdirSync, writeFileSync } from 'node:fs';
import { randomBytes } from 'node:crypto';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

process.env.PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = '1';
const HERE = dirname(fileURLToPath(import.meta.url));
const SHOTS = join(HERE, 'shots');
const CHROMIUM = process.env.HZ_CHROMIUM || '/usr/bin/chromium';
const NAV_TIMEOUT_MS = 20000;
const CALL_TIMEOUT_MS = 40000;
const TEXT_DEFAULT = 20000;
const TEXT_MAX = 100000;
const INLINE_PNG_MAX = 200 * 1024;
const MAX_DIM = 3840;
const PROTOCOL = '2025-06-18';

const log = (...a) => process.stderr.write('[playwright-mcp] ' + a.join(' ') + '\n');

const TOOLS = [
  {
    name: 'scrape_url',
    description: 'Render a public http(s) page in headless Chromium and return its visible text (innerText), final URL and title.',
    inputSchema: {
      type: 'object',
      properties: {
        url: { type: 'string', description: 'http or https URL' },
        max_chars: { type: 'integer', minimum: 1, maximum: TEXT_MAX, description: `default ${TEXT_DEFAULT}, max ${TEXT_MAX}` },
      },
      required: ['url'],
      additionalProperties: false,
    },
  },
  {
    name: 'screenshot_url',
    description: 'Render a public http(s) page and save a PNG under ~/horizon/mcp/playwright/shots/. Returns the path; inlines the image only when small.',
    inputSchema: {
      type: 'object',
      properties: {
        url: { type: 'string' },
        full_page: { type: 'boolean', default: false },
        width: { type: 'integer', minimum: 200, maximum: MAX_DIM, default: 1280 },
        height: { type: 'integer', minimum: 200, maximum: MAX_DIM, default: 800 },
      },
      required: ['url'],
      additionalProperties: false,
    },
  },
  {
    name: 'get_page_metadata',
    description: 'Return title, meta description, og:* tags, published time (article:published_time / JSON-LD datePublished), canonical URL, and caption/subtitle/transcript links.',
    inputSchema: {
      type: 'object',
      properties: { url: { type: 'string' } },
      required: ['url'],
      additionalProperties: false,
    },
  },
];

function checkUrl(raw) {
  if (typeof raw !== 'string' || raw.length > 4096) throw new Error('url must be a string under 4096 chars');
  let u;
  try { u = new URL(raw); } catch { throw new Error('invalid url'); }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') throw new Error(`refused scheme ${u.protocol} (http/https only)`);
  if (u.username || u.password) throw new Error('refused: credentials in url');
  return u.toString();
}

function clampInt(v, def, lo, hi) {
  const n = Number.isInteger(v) ? v : def;
  return Math.min(hi, Math.max(lo, n));
}

async function withPage(url, viewport, fn) {
  const browser = await chromium.launch({
    executablePath: CHROMIUM,
    headless: true,
    args: ['--disable-gpu', '--disable-dev-shm-usage', '--no-first-run', '--disable-extensions', '--disable-sync'],
  });
  try {
    const context = await browser.newContext({
      acceptDownloads: false,
      viewport,
      javaScriptEnabled: true,
      serviceWorkers: 'block',
      permissions: [],
    });
    // Refuse any non-http(s) request the page tries to make at the network layer.
    await context.route('**/*', (route) => {
      const p = new URL(route.request().url()).protocol;
      if (p === 'http:' || p === 'https:') return route.continue();
      return route.abort();
    });
    const page = await context.newPage();
    page.setDefaultNavigationTimeout(NAV_TIMEOUT_MS);
    page.setDefaultTimeout(NAV_TIMEOUT_MS);
    page.on('download', (d) => d.cancel().catch(() => {}));
    const resp = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: NAV_TIMEOUT_MS });
    await page.waitForLoadState('load', { timeout: 5000 }).catch(() => {});
    const finalUrl = page.url();
    const fp = new URL(finalUrl).protocol;
    if (fp !== 'http:' && fp !== 'https:') throw new Error(`refused: navigated to ${fp}`);
    const out = await fn(page, resp);
    await context.close();
    return out;
  } finally {
    await browser.close().catch(() => {});
  }
}

async function scrapeUrl(args) {
  const url = checkUrl(args.url);
  const max = clampInt(args.max_chars, TEXT_DEFAULT, 1, TEXT_MAX);
  return withPage(url, { width: 1280, height: 800 }, async (page, resp) => {
    const text = await page.evaluate(() => (document.body ? document.body.innerText : ''));
    const t = String(text || '');
    return {
      url: page.url(),
      status: resp ? resp.status() : null,
      title: await page.title(),
      chars: Math.min(t.length, max),
      truncated: t.length > max,
      text: t.slice(0, max),
    };
  });
}

async function screenshotUrl(args) {
  const url = checkUrl(args.url);
  const width = clampInt(args.width, 1280, 200, MAX_DIM);
  const height = clampInt(args.height, 800, 200, MAX_DIM);
  const fullPage = args.full_page === true;
  mkdirSync(SHOTS, { recursive: true });
  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\..*/, '');
  const file = join(SHOTS, `shot-${stamp}-${randomBytes(3).toString('hex')}.png`);
  const res = await withPage(url, { width, height }, async (page) => {
    const buf = await page.screenshot({ fullPage, type: 'png', timeout: NAV_TIMEOUT_MS });
    writeFileSync(file, buf);
    return { url: page.url(), title: await page.title(), bytes: buf.length, buf };
  });
  const out = { path: file, url: res.url, title: res.title, bytes: res.bytes, width, height, full_page: fullPage };
  const image = res.bytes <= INLINE_PNG_MAX ? res.buf.toString('base64') : null;
  return { out, image };
}

async function pageMetadata(args) {
  const url = checkUrl(args.url);
  return withPage(url, { width: 1280, height: 800 }, async (page) => {
    const meta = await page.evaluate(() => {
      const abs = (h) => { try { return new URL(h, location.href).toString(); } catch { return null; } };
      const m = (sel) => document.querySelector(sel)?.getAttribute('content') || null;
      const og = {};
      document.querySelectorAll('meta[property^="og:"], meta[name^="og:"]').forEach((el) => {
        const k = el.getAttribute('property') || el.getAttribute('name');
        if (k && !(k in og)) og[k] = el.getAttribute('content');
      });
      const ld = [];
      const walk = (n) => {
        if (!n || typeof n !== 'object') return;
        if (Array.isArray(n)) return n.forEach(walk);
        for (const k of ['datePublished', 'uploadDate', 'dateModified']) {
          if (typeof n[k] === 'string') ld.push({ key: k, type: n['@type'] || null, value: n[k] });
        }
        if (n['@graph']) walk(n['@graph']);
      };
      document.querySelectorAll('script[type="application/ld+json"]').forEach((s) => {
        try { walk(JSON.parse(s.textContent)); } catch {}
      });
      const tracks = Array.from(document.querySelectorAll('track'))
        .filter((t) => /^(captions|subtitles)$/i.test(t.getAttribute('kind') || ''))
        .map((t) => ({ kind: t.getAttribute('kind'), srclang: t.getAttribute('srclang'), label: t.getAttribute('label'), src: abs(t.getAttribute('src') || '') }))
        .slice(0, 20);
      const transcripts = Array.from(document.querySelectorAll('a[href]'))
        .filter((a) => /transcript|captions|subtitles/i.test((a.textContent || '') + ' ' + a.getAttribute('href')))
        .map((a) => ({ text: (a.textContent || '').trim().slice(0, 120), href: abs(a.getAttribute('href')) }))
        .filter((x) => x.href && /^https?:/.test(x.href))
        .slice(0, 20);
      return {
        title: document.title || null,
        description: m('meta[name="description"]'),
        canonical: abs(document.querySelector('link[rel="canonical"]')?.getAttribute('href') || '') || null,
        og,
        article_published_time: m('meta[property="article:published_time"]') || m('meta[name="article:published_time"]'),
        jsonld_dates: ld.slice(0, 20),
        caption_tracks: tracks,
        transcript_links: transcripts,
      };
    });
    meta.date_published = meta.article_published_time || meta.jsonld_dates.find((d) => d.key === 'datePublished')?.value || null;
    meta.url = page.url();
    return meta;
  });
}

function withTimeout(p, ms) {
  let t;
  return Promise.race([p, new Promise((_, rej) => { t = setTimeout(() => rej(new Error(`tool timed out after ${ms}ms`)), ms); })])
    .finally(() => clearTimeout(t));
}

async function callTool(name, args) {
  args = args && typeof args === 'object' ? args : {};
  switch (name) {
    case 'scrape_url': {
      const r = await withTimeout(scrapeUrl(args), CALL_TIMEOUT_MS);
      return { content: [{ type: 'text', text: JSON.stringify(r) }], isError: false };
    }
    case 'screenshot_url': {
      const { out, image } = await withTimeout(screenshotUrl(args), CALL_TIMEOUT_MS);
      const content = [{ type: 'text', text: JSON.stringify({ ...out, inlined: !!image }) }];
      if (image) content.push({ type: 'image', data: image, mimeType: 'image/png' });
      return { content, isError: false };
    }
    case 'get_page_metadata': {
      const r = await withTimeout(pageMetadata(args), CALL_TIMEOUT_MS);
      return { content: [{ type: 'text', text: JSON.stringify(r) }], isError: false };
    }
    default:
      throw Object.assign(new Error(`unknown tool: ${name}`), { code: -32602 });
  }
}

function send(msg) { process.stdout.write(JSON.stringify(msg) + '\n'); }

let queue = Promise.resolve();
async function handle(msg) {
  const { id, method, params } = msg;
  const isReq = id !== undefined && id !== null;
  try {
    if (method === 'initialize') {
      return isReq && send({ jsonrpc: '2.0', id, result: {
        protocolVersion: (params && typeof params.protocolVersion === 'string') ? params.protocolVersion : PROTOCOL,
        capabilities: { tools: { listChanged: false } },
        serverInfo: { name: 'horizon-playwright', version: '0.1.0' },
      } });
    }
    if (method === 'notifications/initialized' || (method && method.startsWith('notifications/'))) return;
    if (method === 'ping') return isReq && send({ jsonrpc: '2.0', id, result: {} });
    if (method === 'tools/list') return isReq && send({ jsonrpc: '2.0', id, result: { tools: TOOLS } });
    if (method === 'tools/call') {
      const name = params && params.name;
      try {
        const result = await callTool(name, params && params.arguments);
        return isReq && send({ jsonrpc: '2.0', id, result });
      } catch (e) {
        if (e && e.code === -32602) return isReq && send({ jsonrpc: '2.0', id, error: { code: -32602, message: e.message } });
        log('tool error', name, String(e && e.message || e).slice(0, 300));
        return isReq && send({ jsonrpc: '2.0', id, result: { content: [{ type: 'text', text: String(e && e.message || e).slice(0, 2000) }], isError: true } });
      }
    }
    if (isReq) send({ jsonrpc: '2.0', id, error: { code: -32601, message: `method not found: ${method}` } });
  } catch (e) {
    if (isReq) send({ jsonrpc: '2.0', id, error: { code: -32603, message: String(e && e.message || e) } });
  }
}

const rl = createInterface({ input: process.stdin, crlfDelay: Infinity });
rl.on('line', (line) => {
  line = line.trim();
  if (!line) return;
  if (line.length > 1024 * 1024) return send({ jsonrpc: '2.0', id: null, error: { code: -32600, message: 'request too large' } });
  let msg;
  try { msg = JSON.parse(line); } catch { return send({ jsonrpc: '2.0', id: null, error: { code: -32700, message: 'parse error' } }); }
  if (!msg || msg.jsonrpc !== '2.0' || typeof msg.method !== 'string') {
    return send({ jsonrpc: '2.0', id: msg && msg.id !== undefined ? msg.id : null, error: { code: -32600, message: 'invalid request' } });
  }
  // One call at a time: at most one browser alive.
  queue = queue.then(() => handle(msg)).catch(() => {});
});
rl.on('close', () => { queue.then(() => process.exit(0)); });
