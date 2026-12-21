import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';
import process from 'node:process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const base = 'http://127.0.0.1:8765';
const password = process.env.BOARD_PASS || '';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

async function post(path, body) {
  const response = await fetch(base + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await response.json();
  return { data, response };
}

for (let i = 0; i < 50; i += 1) {
  const status = await (await fetch(base + '/api/status')).json();
  if (status.session?.state === 'connected' && !status.collecting) break;
  await new Promise((resolve) => setTimeout(resolve, 500));
}
await post('/api/mode', { mode: 'readonly', confirm: true });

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
  acceptDownloads: true,
});
const page = await context.newPage();
const pageLogs = [];
page.on('console', (msg) => { if (msg.type() === 'error') pageLogs.push(`console: ${msg.text()}`); });
page.on('pageerror', (error) => pageLogs.push(`pageerror: ${error.message}`));

try {
  await page.goto(base + '/#camera', { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => document.querySelector('#cameraModeChip')?.textContent === '只读模式');
  assert.equal(await page.locator('#cameraStartBtn').isDisabled(), true);
  assert.equal(await page.locator('#cameraPlaceholderTitle').textContent(), '需要管理员模式');
  assert.equal(await page.locator('#cameraStreamImg').isHidden(), true);

  await post('/api/mode', { mode: 'operator', confirm: true });
  await page.waitForFunction(() => document.querySelector('#cameraModeChip')?.textContent === '管理员模式');
  let r = await post('/api/ssh/connect', { host: '192.168.76.200', port: 22, username: 'root', password });
  assert.equal(r.response.ok, true, JSON.stringify(r.data));
  await page.waitForFunction(() => document.querySelector('#cameraSshChip')?.textContent === 'SSH 在线');
  await page.waitForFunction(() => !document.querySelector('#cameraStartBtn')?.disabled, null, { timeout: 10000 });

  await page.click('#cameraStartBtn');
  await page.waitForFunction(() => document.querySelector('#cameraStateChip')?.textContent === 'LIVE', null, { timeout: 20000 });
  await page.waitForFunction(() => {
    const img = document.querySelector('#cameraStreamImg');
    return img && !img.hidden && img.naturalWidth === 960 && img.naturalHeight === 540;
  }, null, { timeout: 15000 });
  assert.equal(await page.locator('#cameraPlaceholder').isHidden(), true);
  assert.equal(await page.locator('#cameraStopBtn').isEnabled(), true);
  await page.waitForTimeout(3500);
  const status1 = await (await fetch(base + '/api/camera/status')).json();
  assert.equal(status1.state, 'streaming');
  assert.ok(status1.frame_count > 10, `frame_count=${status1.frame_count}`);
  assert.ok(status1.fps >= 8, `fps=${status1.fps}`);
  assert.ok(status1.last_frame_age_ms < 1000, `age=${status1.last_frame_age_ms}`);
  const framesBefore = status1.frame_count;
  await page.waitForTimeout(1600);
  const status2 = await (await fetch(base + '/api/camera/status')).json();
  assert.ok(status2.frame_count > framesBefore, 'frame counter did not advance');

  await page.uncheck('#cameraRotateToggle');
  assert.equal(await page.locator('#cameraStreamImg').evaluate((el) => el.classList.contains('rotate-180')), false);
  await page.check('#cameraRotateToggle');
  assert.equal(await page.locator('#cameraStreamImg').evaluate((el) => el.classList.contains('rotate-180')), true);

  await page.screenshot({ path: path.join(root, 'shots', 'camera-live.png') });

  const [download] = await Promise.all([
    page.waitForEvent('download', { timeout: 10000 }),
    page.click('#cameraSnapshotBtn'),
  ]);
  await download.saveAs(path.join(root, 'logs', 'camera-live-download.jpg'));
  assert.ok(fs.statSync(path.join(root, 'logs', 'camera-live-download.jpg')).size > 5000);

  await page.click('#cameraStopBtn');
  await page.waitForFunction(() => document.querySelector('#cameraStateChip')?.textContent === '未启动', null, { timeout: 15000 });
  assert.equal(await page.locator('#cameraStreamImg').isHidden(), true);
  assert.equal(await page.locator('#cameraPlaceholder').isVisible(), true);
  const stopped = await (await fetch(base + '/api/camera/status')).json();
  assert.equal(stopped.state, 'idle');

  await page.click('#cameraStartBtn');
  await page.waitForFunction(() => document.querySelector('#cameraStateChip')?.textContent === 'LIVE', null, { timeout: 20000 });
  await page.evaluate(() => detachCameraImage());
  await post('/api/mode', { mode: 'readonly', confirm: true });
  await page.waitForFunction(() => document.querySelector('#cameraStateChip')?.textContent === '未启动', null, { timeout: 20000 });
  assert.equal(await page.locator('#cameraStreamImg').isHidden(), true);
  assert.equal(await page.locator('#cameraStartBtn').isDisabled(), true);
  const finalStatus = await (await fetch(base + '/api/status')).json();
  assert.equal(finalStatus.camera.state, 'idle');
  assert.equal(finalStatus.ssh.state, 'disconnected');
  assert.equal(finalStatus.mode, 'readonly');

  assert.deepEqual(pageLogs, []);
  console.log(JSON.stringify({
    ok: true,
    framesBefore,
    streamingFps: status2.fps,
    frameCount: status2.frame_count,
    downloadBytes: fs.statSync(path.join(root, 'logs', 'camera-live-download.jpg')).size,
    stateAfterReadonly: finalStatus.camera.state,
    pageLogs,
  }, null, 2));
} finally {
  await browser.close();
}
