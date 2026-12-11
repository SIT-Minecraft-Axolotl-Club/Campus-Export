// Headless test for the new selection UX: drag a vertex with the left button,
// pan with the right button, and confirm the polygon/view actually change.
import {spawn} from 'node:child_process';
import fsSync from 'node:fs';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BROWSER_CANDIDATES = [
  process.env.CHROME,
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
].filter(Boolean);
const CHROME = BROWSER_CANDIDATES.find((candidate) => fsSync.existsSync(candidate)) || BROWSER_CANDIDATES[0];
const BASE = process.env.BASE || 'http://127.0.0.1:8780/';
const PORT = Number(process.env.CDP_PORT || 9350);
const OUT = path.resolve(process.env.OUT || HERE);
const WORLD = path.resolve(process.env.WORLD || path.join(HERE, 'test-world.zip'));
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

class CDP {
  constructor(url) {
    this.socket = new WebSocket(url);
    this.nextId = 0;
    this.pending = new Map();
    this.ready = new Promise((resolve, reject) => {
      this.socket.onopen = resolve;
      this.socket.onerror = reject;
    });
    this.socket.onmessage = (event) => {
      const message = JSON.parse(event.data);
      if (message.id !== undefined && this.pending.has(message.id)) {
        const entry = this.pending.get(message.id);
        this.pending.delete(message.id);
        message.error ? entry.reject(new Error(message.error.message)) : entry.resolve(message.result);
      }
    };
  }
  send(method, params = {}) {
    return this.ready.then(() => new Promise((resolve, reject) => {
      const id = ++this.nextId;
      this.pending.set(id, {resolve, reject});
      this.socket.send(JSON.stringify({id, method, params}));
    }));
  }
}

const profile = path.join(process.env.LOCALAPPDATA || '.', 'Temp', 'ce-select-' + Date.now());
await fs.mkdir(profile, {recursive: true});
const chrome = spawn(CHROME, [
  '--headless=new', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage', '--hide-scrollbars',
  '--window-size=1400,900', '--remote-debugging-port=' + PORT, '--user-data-dir=' + profile,
  '--no-first-run', '--disable-features=Translate,MediaRouter', 'about:blank',
], {stdio: 'ignore'});

let target = null;
for (let i = 0; i < 200 && !target; i++) {
  try {
    const targets = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
    target = targets.find((item) => item.type === 'page');
  } catch {}
  if (!target) await sleep(150);
}
if (!target) throw new Error('no chrome target');

const cdp = new CDP(target.webSocketDebuggerUrl);
await cdp.ready;
await cdp.send('Page.enable');
await cdp.send('Runtime.enable');
await cdp.send('DOM.enable');

const evaluate = async (expression) => {
  const result = await cdp.send('Runtime.evaluate', {expression, awaitPromise: true, returnByValue: true});
  if (result.exceptionDetails) {
    throw new Error('evaluate failed: ' +
      (result.exceptionDetails.exception?.description || result.exceptionDetails.text));
  }
  return result.result?.value;
};

await cdp.send('Page.navigate', {url: BASE});
await sleep(1200);

const {root} = await cdp.send('DOM.getDocument', {depth: -1});
const {nodeId} = await cdp.send('DOM.querySelector', {nodeId: root.nodeId, selector: '#file'});
await cdp.send('DOM.setFileInputFiles', {files: [WORLD], nodeId});
await evaluate("document.getElementById('btnUpload').click()");

for (let i = 0; i < 120; i++) {
  if (!(await evaluate("document.getElementById('btnBuild').disabled"))) break;
  await sleep(400);
}

let ready = false;
for (let i = 0; i < 100; i++) {
  ready = await evaluate('typeof window.__campusSelection !== "undefined"');
  if (ready) break;
  await sleep(200);
}
if (!ready) throw new Error('window.__campusSelection never appeared');

const info = await evaluate(`(() => {
  const rect = document.getElementById('canvas').getBoundingClientRect();
  const sel = window.__campusSelection;
  const vertex = sel.polygon[0];
  const [sx, sy] = sel.worldToScreen(vertex[0], vertex[1]);
  return {rect: {left: rect.left, top: rect.top, width: rect.width, height: rect.height},
          polygon: sel.polygon, view: sel.view, screen: [sx, sy], image: sel.imageSize};
})()`);
if (!info || !info.image) {
  throw new Error('selection not ready: ' + JSON.stringify(info));
}
console.log('polygon', JSON.stringify(info.polygon), 'image', JSON.stringify(info.image));

const toPage = ([x, y]) => [info.rect.left + x, info.rect.top + y];
const mouse = async (type, [x, y], button, buttons) => {
  await cdp.send('Input.dispatchMouseEvent', {
    type, x, y, button, buttons, clickCount: type === 'mouseMoved' ? 0 : 1,
  });
};

// --- drag vertex 0 by (+70, +45)
const [vx, vy] = toPage(info.screen);
await mouse('mousePressed', [vx, vy], 'left', 1);
for (let step = 1; step <= 6; step++) {
  await mouse('mouseMoved', [vx + (70 * step) / 6, vy + (45 * step) / 6], 'left', 1);
}
await mouse('mouseReleased', [vx + 70, vy + 45], 'left', 0);
await sleep(300);

const afterVertex = await evaluate('window.__campusSelection.polygon');
console.log('after vertex drag', JSON.stringify(afterVertex));
const vertexMoved = afterVertex[0][0] !== info.polygon[0][0] || afterVertex[0][1] !== info.polygon[0][1];

// --- right drag pans the view, selection unchanged
const centre = toPage([info.rect.width / 2, info.rect.height / 2]);
const beforePan = await evaluate('window.__campusSelection.view');
await mouse('mousePressed', centre, 'right', 2);
for (let step = 1; step <= 6; step++) {
  await mouse('mouseMoved', [centre[0] - (90 * step) / 6, centre[1] - (60 * step) / 6], 'right', 2);
}
await mouse('mouseReleased', [centre[0] - 90, centre[1] - 60], 'right', 0);
await sleep(300);
const afterPan = await evaluate('window.__campusSelection.view');
const panMoved = Math.abs(afterPan.ox - beforePan.ox) > 20 || Math.abs(afterPan.oy - beforePan.oy) > 20;
const polygonUnchanged = JSON.stringify(await evaluate('window.__campusSelection.polygon')) === JSON.stringify(afterVertex);
console.log('before pan', JSON.stringify(beforePan), 'after', JSON.stringify(afterPan));

// --- rectangle drag on empty space replaces the polygon
await evaluate("document.querySelector('[data-tool=\\\"rect\\\"]').click()");
const a = toPage([info.rect.width * 0.2, info.rect.height * 0.25]);
const b = toPage([info.rect.width * 0.7, info.rect.height * 0.75]);
await mouse('mousePressed', a, 'left', 1);
for (let step = 1; step <= 6; step++) {
  await mouse('mouseMoved', [a[0] + ((b[0] - a[0]) * step) / 6, a[1] + ((b[1] - a[1]) * step) / 6], 'left', 1);
}
await mouse('mouseReleased', b, 'left', 0);
await sleep(300);
const rectPolygon = await evaluate('window.__campusSelection.polygon');
const rectDrawn = rectPolygon.length === 4 && rectPolygon[0][0] !== afterVertex[0][0];
console.log('rect polygon', JSON.stringify(rectPolygon));

await fs.writeFile(path.join(OUT, 'selection-ux.png'),
  Buffer.from((await cdp.send('Page.captureScreenshot', {format: 'png'})).data, 'base64'));

const problems = [];
if (!vertexMoved) problems.push('vertex drag did not move the point');
if (!panMoved) problems.push('right drag did not pan the view');
if (!polygonUnchanged) problems.push('right drag changed the selection');
if (!rectDrawn) problems.push('left drag did not draw a rectangle');
console.log(problems.length ? 'FAILED: ' + problems.join(' | ') : 'SELECTION OK');
chrome.kill();
process.exit(problems.length ? 1 : 0);
