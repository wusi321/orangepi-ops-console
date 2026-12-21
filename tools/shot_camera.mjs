import { chromium } from 'playwright-core';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const shotDir = path.join(root, 'shots');
fs.mkdirSync(shotDir, { recursive: true });

const browser = await chromium.launch({
  executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  headless: true,
  args: ['--disable-gpu', '--hide-scrollbars', '--force-device-scale-factor=1'],
});
const context = await browser.newContext({
  viewport: { width: 1600, height: 1100 },
  deviceScaleFactor: 1,
  locale: 'zh-CN',
  timezoneId: 'Asia/Shanghai',
});
const page = await context.newPage();
const logs = [];
page.on('console', (msg) => { if (msg.type() === 'error') logs.push(`console: ${msg.text()}`); });
page.on('pageerror', (err) => logs.push(`pageerror: ${err.message}`));

await page.goto('http://127.0.0.1:8765/#camera', { waitUntil: 'domcontentloaded' });
await page.waitForFunction(() => {
  const chip = document.querySelector('#cameraStateChip');
  const img = document.querySelector('#cameraStreamImg');
  return chip?.textContent === 'LIVE' && img && !img.hidden && img.naturalWidth > 0;
}, null, { timeout: 20000 });
await page.waitForTimeout(1200);
const before = await page.evaluate(() => ({
  chip: document.querySelector('#cameraStateChip')?.textContent,
  frames: document.querySelector('#cameraFrameCount')?.textContent,
  fps: document.querySelector('#cameraSideFps')?.textContent,
  img: (() => { const i = document.querySelector('#cameraStreamImg'); return i ? { w: i.naturalWidth, h: i.naturalHeight, hidden: i.hidden, src: i.getAttribute('src'), cls: i.className } : null; })(),
  placeholderHidden: document.querySelector('#cameraPlaceholder')?.hidden,
  startDisabled: document.querySelector('#cameraStartBtn')?.disabled,
  stopDisabled: document.querySelector('#cameraStopBtn')?.disabled,
}));
await page.waitForTimeout(5000);
const after = await page.evaluate(() => ({
  frames: document.querySelector('#cameraFrameCount')?.textContent,
  fps: document.querySelector('#cameraSideFps')?.textContent,
  age: document.querySelector('#cameraLastFrame')?.textContent,
}));
await page.screenshot({ path: path.join(shotDir, 'camera-live.png') });
console.log(JSON.stringify({ before, after, logs }, null, 2));
await browser.close();
