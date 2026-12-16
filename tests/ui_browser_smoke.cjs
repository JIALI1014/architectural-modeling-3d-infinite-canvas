/* Optional real-browser UI smoke test. Technical fixtures, not native/AI proof.
 * Run with Node 22+ and CANVAS_BROWSER pointing to Chromium/Chrome/Edge if needed.
 * Uses its own ephemeral browser profile; never attaches to a user's browser.
 */
'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const zlib = require('node:zlib');
const cp = require('node:child_process');
const assert = require('node:assert/strict');

const html = fs.readFileSync(path.join(__dirname, '../src/architectural_canvas/static/index.html'));
const candidates = [
  process.env.CANVAS_BROWSER,
  process.env['PROGRAMFILES(X86)'] && path.join(process.env['PROGRAMFILES(X86)'], 'Microsoft/Edge/Application/msedge.exe'),
  process.env.PROGRAMFILES && path.join(process.env.PROGRAMFILES, 'Microsoft/Edge/Application/msedge.exe'),
  '/usr/bin/chromium', '/usr/bin/chromium-browser', '/usr/bin/google-chrome',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
].filter(Boolean);
const executable = candidates.find(name => fs.existsSync(name));
if (!executable) {
  process.stdout.write(JSON.stringify({skipped: true, reason: 'No independent Chromium browser found; set CANVAS_BROWSER.'}) + '\n');
  process.exit(0);
}
if (typeof WebSocket !== 'function') throw Error('This optional browser test requires Node.js 22+.');

const liveInput = process.argv.includes('--live') ? JSON.parse(fs.readFileSync(0, 'utf8')) : null;
const liveUrl = liveInput ? new URL(liveInput.url) : null;
if (liveUrl && (liveUrl.protocol !== 'http:' || liveUrl.hostname !== '127.0.0.1' || liveUrl.pathname !== '/' || liveUrl.search || liveUrl.username || liveUrl.password)) throw Error('Live test requires an exact local canvas URL.');
const token = liveUrl ? new URLSearchParams(liveUrl.hash.slice(1)).get('token') : 'd'.repeat(64); // Deliberate local technical fixture, never a user credential.
const ids = ['1'.repeat(32), '2'.repeat(32)];
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'architectural-canvas-ui-'));
const requestedOutput = process.argv.find(arg => arg.startsWith('--output='));
const output = requestedOutput ? path.resolve(requestedOutput.slice('--output='.length)) : null;
if (output) fs.mkdirSync(output, {recursive: true});
function crc32(buffer) {
  let value = 0xffffffff;
  for (const byte of buffer) {
    value ^= byte;
    for (let i = 0; i < 8; i++) value = (value >>> 1) ^ ((value & 1) ? 0xedb88320 : 0);
  }
  return (value ^ 0xffffffff) >>> 0;
}
function chunk(kind, bytes) {
  const name = Buffer.from(kind), length = Buffer.alloc(4), crc = Buffer.alloc(4);
  length.writeUInt32BE(bytes.length); crc.writeUInt32BE(crc32(Buffer.concat([name, bytes])));
  return Buffer.concat([length, name, bytes, crc]);
}
function planPng(variation) {
  const width = 1000, height = 500, raw = Buffer.alloc((width * 4 + 1) * height), ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0); ihdr.writeUInt32BE(height, 4); ihdr[8] = 8; ihdr[9] = 6;
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
    const inset = x > 70 && x < 930 && y > 55 && y < 445;
    const wall = inset && ((x % 120 < 4) || (y % 120 < 4) || (x > 100 && x < 900 && Math.abs(y - 250) < 3));
    const n = y * (width * 4 + 1) + 1 + x * 4;
    const color = wall ? (variation ? [211, 185, 123] : [150, 167, 161]) : inset ? [36, 40, 34] : [20, 23, 19];
    raw[n] = color[0]; raw[n + 1] = color[1]; raw[n + 2] = color[2]; raw[n + 3] = 255;
  }
  return Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}
const images = [planPng(false), planPng(true)];
const state = {
  ok: true, host: {application: 'browser', capture_available: false},
  images: ids.map((id, i) => ({id, width: 1000, height: 500, label: i ? 'Technical material study' : 'Technical floor-plan fixture', x: i * 490, y: 0, parent_id: i ? ids[0] : null})),
  requests: [{id: '3'.repeat(32), image_id: ids[0], prompt: 'Technical UI fixture: compare the diagram colors.', status: 'completed', result_image_id: ids[1]}],
};
let authenticatedRequests = 0, deniedRequests = 0, captureRequests = 0;
const server = http.createServer((request, response) => {
  response.setHeader('Cache-Control', 'no-store');
  if (request.url === '/favicon.ico') { response.writeHead(204).end(); return; }
  if (request.url === '/') { response.setHeader('Content-Type', 'text/html; charset=utf-8'); response.end(html); return; }
  if (request.headers.authorization !== 'Bearer ' + token) { deniedRequests++; response.writeHead(403).end(); return; }
  authenticatedRequests++;
  if (request.url === '/api/state') { response.setHeader('Content-Type', 'application/json'); response.end(JSON.stringify(state)); return; }
  if (request.url.startsWith('/api/image/')) {
    const index = ids.indexOf(request.url.slice('/api/image/'.length));
    if (index < 0) { response.writeHead(404).end(); return; }
    response.setHeader('Content-Type', 'image/png'); response.end(images[index]); return;
  }
  if (request.url === '/api/capture') captureRequests++;
  response.writeHead(400).end(JSON.stringify({ok: false, error: 'Fixture server does not perform mutations.'}));
});
const sleep = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
async function waitFor(callback, timeout = 20000) {
  const start = Date.now();
  while (Date.now() - start < timeout) { const result = await callback(); if (result) return result; await sleep(80); }
  throw Error('Independent browser test timed out.');
}
let child, ws, sequence = 0;
const pending = new Map(), runtimeErrors = [];
function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++sequence, timeout = setTimeout(() => { pending.delete(id); reject(Error('Browser command timed out: ' + method)); }, 20000);
    pending.set(id, {resolve, reject, timeout}); ws.send(JSON.stringify({id, method, params}));
  });
}
async function evaluate(expression) {
  const result = await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
  if (result.exceptionDetails) throw Error('UI script exception in independent browser.');
  return result.result.value;
}
async function screenshot(name) {
  if (!output) return;
  const result = await send('Page.captureScreenshot', {format: 'png', captureBeyondViewport: false});
  fs.writeFileSync(path.join(output, name), Buffer.from(result.data, 'base64'));
}
async function main() {
  if (!liveUrl) await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = liveUrl ? liveUrl.origin : 'http://127.0.0.1:' + server.address().port;
  child = cp.spawn(executable, ['--headless', '--disable-gpu', '--disable-extensions', '--no-first-run', '--no-default-browser-check', '--hide-scrollbars', '--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1', '--user-data-dir=' + temp, 'about:blank'], {windowsHide: true, stdio: 'ignore'});
  const port = await waitFor(() => { try { return fs.readFileSync(path.join(temp, 'DevToolsActivePort'), 'utf8').split('\n')[0]; } catch { return null; } });
  const targets = await (await fetch('http://127.0.0.1:' + port + '/json/list')).json();
  const page = targets.find(item => item.type === 'page');
  assert.ok(page, 'An independent browser page exists');
  ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
  ws.onmessage = event => {
    const message = JSON.parse(event.data);
    if (pending.has(message.id)) {
      const handler = pending.get(message.id); clearTimeout(handler.timeout); pending.delete(message.id);
      if (message.error) handler.reject(Error(message.error.message)); else handler.resolve(message.result || {});
    }
    if (message.method === 'Network.requestWillBeSent' && new URL(message.params.request.url).pathname === '/api/capture') captureRequests++;
    if (message.method === 'Runtime.exceptionThrown') runtimeErrors.push(message.params.exceptionDetails.text);
  };
  await send('Runtime.enable'); await send('Page.enable'); await send('Network.enable');
  const layouts = [];
  for (const [width, height] of [[1440, 900], [1000, 760], [390, 844]]) {
    await send('Emulation.setDeviceMetricsOverride', {width, height, deviceScaleFactor: 1, mobile: width < 700});
    await send('Page.navigate', {url: 'about:blank'});
    await waitFor(() => evaluate("location.href==='about:blank'"));
    await send('Page.navigate', {url: origin + '/#token=' + token});
    await waitFor(() => evaluate("!!(window.ArchitecturalCanvas&&window.ArchitecturalCanvas.diagnostics().image_count===2&&Array.from(document.querySelectorAll('.photo img')).every(i=>i.complete&&i.naturalWidth===1000))"));
    const layout = await evaluate("({width:innerWidth,height:innerHeight,scrollWidth:document.documentElement.scrollWidth,stage:document.getElementById('stage').getBoundingClientRect().toJSON(),editor:document.querySelector('.right').getBoundingClientRect().toJSON(),hashCleared:!location.hash,cards:Array.from(document.querySelectorAll('.card')).map(c=>c.getBoundingClientRect().toJSON()),title:document.title})");
    assert.equal(layout.hashCleared, true); assert.ok(layout.scrollWidth <= width);
    assert.ok(layout.stage.width >= 200 && layout.stage.height >= 200);
    for (const card of layout.cards) {
      assert.ok(card.left >= layout.stage.left - 1 && card.right <= layout.stage.right + 1);
      assert.ok(card.top >= layout.stage.top - 1 && card.bottom <= layout.stage.bottom + 1);
    }
    if (width < 700) assert.ok(Math.abs(layout.stage.bottom - layout.editor.top) < 2);
    await evaluate("document.getElementById('capture').click()");
    assert.match(await evaluate("document.getElementById('notice').textContent"), /plugin/);
    await screenshot('canvas-' + width + '.png');
    await evaluate("document.getElementById('compare').click()");
    await waitFor(() => evaluate("Array.from(document.querySelectorAll('.compare-image img')).every(i=>i.complete&&i.naturalWidth===1000)"));
    const compare = await evaluate("Array.from(document.querySelectorAll('.compare-image')).map(e=>e.getBoundingClientRect().toJSON())");
    for (const pane of compare) assert.ok(pane.height > 50 && pane.width > 100 && pane.bottom <= height + 1);
    await screenshot('compare-' + width + '.png');
    if (liveUrl) {
      await evaluate("document.getElementById('wipeToggle').click()");
      await waitFor(() => evaluate("document.getElementById('wipeLeft').naturalWidth===1000"));
      assert.match(await evaluate("document.getElementById('evidence').textContent"), /24000 protected pixels verified/);
      await screenshot('wipe-' + width + '.png');
      await evaluate("document.getElementById('prepare').click()");
      await waitFor(() => evaluate("document.getElementById('brief').value.length>10"));
      const brief = JSON.parse(await evaluate("document.getElementById('brief').value"));
      assert.equal(brief.native_geometry_write_authorized, false);
      assert.equal(brief.protected_pixels[0].x, 460);
      assert.equal(brief.design_notes.keep, 'Retain the central bay');
      assert.ok(!JSON.stringify(brief).includes(token));
      await evaluate("document.getElementById('branch').click()");
      const after = await evaluate("window.ArchitecturalCanvas.diagnostics()");
      assert.equal(after.selected_image_id, brief.source.card);
      assert.deepEqual(after.protected_regions, brief.protected_pixels);
      await screenshot('protection-' + width + '.png');
    }
    layouts.push({width, height, stageWidth: layout.stage.width, stageHeight: layout.stage.height, cardsVisible: true, horizontalOverflow: false, hashCleared: true});
  }
  assert.equal(captureRequests, 0); assert.equal(deniedRequests, 0); assert.equal(runtimeErrors.length, 0); if (!liveUrl) assert.ok(authenticatedRequests > 0);
  return {ok: true, layouts, runtimeErrors, captureRequests, scope: liveUrl ? 'Independent Chromium with the real standalone CanvasServer and supplied technical image results; no native host or AI generation is certified.' : 'Independent Chromium with synthetic image/state fixtures; no native host or AI generation is certified.'};
}
(async () => {
  try { const report = await main(); if (output) fs.writeFileSync(path.join(output, 'report.json'), JSON.stringify(report, null, 2)); process.stdout.write(JSON.stringify(report) + '\n'); }
  finally {
    if (ws && ws.readyState === 1) { try { await send('Browser.close'); } catch {} ws.close(); }
    for (const handler of pending.values()) clearTimeout(handler.timeout);
    if (child && child.exitCode === null) await Promise.race([new Promise(resolve => child.once('exit', resolve)), sleep(5000)]);
    if (server.listening) { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); }
    const resolved = path.resolve(temp), root = path.resolve(os.tmpdir());
    if (resolved.startsWith(root + path.sep) && path.basename(resolved).startsWith('architectural-canvas-ui-')) {
      try { fs.rmSync(resolved, {recursive: true, force: true, maxRetries: 3, retryDelay: 250}); } catch {}
    }
  }
})().catch(error => { process.stderr.write(error.stack + '\n'); process.exitCode = 1; });
