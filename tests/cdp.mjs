// Minimal CDP driver (node built-in WebSocket). Usage: node cdp.mjs
import { spawn } from 'node:child_process';
import fs from 'node:fs';
const PORT = 9333, URL0 = 'http://127.0.0.1:8091/admin/chat';
const prof = fs.mkdtempSync('/tmp/hz-prof-');
const ch = spawn('chromium', ['--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${prof}`,
  '--no-first-run', '--window-size=1280,900', '--disable-gpu', 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let tabs;
for (let i = 0; i < 50; i++) { try { tabs = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json(); if (tabs.length) break; } catch {} await sleep(200); }
const page = tabs.find(t => t.type === 'page');
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise(r => ws.onopen = r);
let id = 0; const pend = new Map(); const logs = [];
ws.onmessage = e => { const m = JSON.parse(e.data);
  if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); }
  else if (m.method === 'Runtime.exceptionThrown') logs.push('EXC ' + (m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text).slice(0, 200));
  else if (m.method === 'Runtime.consoleAPICalled' && ['error'].includes(m.params.type)) logs.push('console.error ' + m.params.args.map(a => a.value ?? a.description).join(' ').slice(0, 200)); };
const send = (method, params = {}) => new Promise(r => { const i = ++id; pend.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async expr => (await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true })).result?.result?.value;
const shot = async f => fs.writeFileSync(f, Buffer.from((await send('Page.captureScreenshot', { format: 'png' })).result.data, 'base64'));
await send('Runtime.enable'); await send('Page.enable');
export { send, ev, shot, sleep, logs, ch, URL0, prof };
const mode = process.argv[2] || 'load';
await send('Page.navigate', { url: URL0 });
await sleep(4000);
const H = '/home/USER/horizon/';
const st = `(() => { const a = Alpine.$data(document.querySelector('[x-data]')); return JSON.stringify({apiKeySet: a.apiKeySet, currentModel: a.currentModel, models: a.availableModels.map(m=>m.id), theme: document.documentElement.dataset.theme, bg: getComputedStyle(document.body).backgroundColor, font: getComputedStyle(document.body).fontFamily, sysPromptLen: (a.systemPrompt||'').length, title: document.title, keyModalVisible: !!document.querySelector('[x-cloak]') && getComputedStyle(document.querySelector('[x-cloak]')).display}); })()`;
console.log('STATE', await ev(st));
await shot(H + 'first-launch.png');
if (mode === 'frame') {
  const reply = fs.readFileSync('/tmp/frame_reply.txt', 'utf8');
  const r = await ev(`(() => { const a = Alpine.$data(document.querySelector('[x-data]')); const h = a.renderMarkdown(${JSON.stringify(reply)}); const d = document.createElement('div'); d.id='frametest'; d.innerHTML = h; document.body.prepend(d); const f = d.querySelector('div'); const bgl = d.querySelector('div div'); return JSON.stringify({hasStyleAttr: !!f?.getAttribute('style'), outerBg: f && getComputedStyle(f).backgroundImage.slice(0,80), innerBgHasData: !!bgl && (bgl.getAttribute('style')||'').includes('data:image/jpeg'), innerBgComputed: bgl && getComputedStyle(bgl).backgroundImage.slice(0,60), fontFamily: f && f.style.fontFamily}); })()`);
  console.log('FRAME', r);
  await ev(`document.getElementById('frametest').style.cssText='position:fixed;top:0;left:0;right:0;z-index:99999;max-height:60vh;overflow:auto'`);
  await sleep(500); await shot(H + 'frame-test.png');
}
if (mode === 'eval') console.log('EVAL', await ev(fs.readFileSync(process.argv[3], 'utf8')));
if (mode === 'eval' && process.argv[4] === 'shot') { await sleep(800); await shot(H + 'send-test.png'); }
console.log('LOGS', JSON.stringify(logs));
ch.kill(); await sleep(1000); try { fs.rmSync(prof, { recursive: true, force: true }); } catch {}; process.exit(0);
