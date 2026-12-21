import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';
import process from 'node:process';

const base = 'http://127.0.0.1:8765';
const password = process.env.BOARD_PASS || '';

async function post(path, body) {
  const response = await fetch(base + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(`${path}: ${data.error || response.status}`);
  return data;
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
});
const page = await context.newPage();
const pageLogs = [];
page.on('console', (msg) => { if (msg.type() === 'error') pageLogs.push(`console: ${msg.text()}`); });
page.on('pageerror', (error) => pageLogs.push(`pageerror: ${error.message}`));

const visibleRows = () => page.evaluate(() => {
  const rows = document.querySelector('.ssh-term-pane:not([hidden]) .xterm-rows');
  return rows?.textContent || '';
});

try {
  await page.goto(base + '/#terminal', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#commandInput:not([disabled])', { timeout: 15000 });
  assert.equal(await page.locator('#sshConnectBtn').isDisabled(), true);

  await post('/api/mode', { mode: 'operator', confirm: true });
  await page.waitForFunction(() => document.querySelector('#modeBadge')?.textContent === 'ADMIN');
  await page.click('#sshConnTab');
  await page.fill('#sshPasswordInput', password);
  await page.click('#sshConnectBtn');
  await page.waitForSelector('#sshTerminalCard:not([hidden])', { timeout: 15000 });
  await page.waitForFunction(() => document.querySelectorAll('#sshTerminalTabs .term-tab').length === 1, null, { timeout: 15000 });
  await page.waitForTimeout(1500);

  await page.click('[data-ssh-command="uname -a"]');
  await page.waitForFunction(() => {
    const pane = document.querySelector('.ssh-term-pane:not([hidden]) .xterm-rows');
    return pane && pane.textContent.includes('Linux orangepiaipro');
  }, null, { timeout: 10000 });

  await page.locator('[data-add-ssh-tab]').click();
  await page.waitForFunction(() => document.querySelectorAll('#sshTerminalTabs .term-tab').length === 2, null, { timeout: 15000 });
  await page.waitForTimeout(800);
  await page.locator('.ssh-term-pane:not([hidden]) .xterm-screen').click();
  await page.keyboard.type("echo TAB$((1+1))");
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => {
    const pane = document.querySelector('.ssh-term-pane:not([hidden]) .xterm-rows');
    return pane && pane.textContent.includes('TAB2');
  }, null, { timeout: 10000 });
  await page.locator('#sshTerminalTabs [data-ssh-tab]').first().click();
  await page.waitForTimeout(400);
  const firstText = await visibleRows();
  assert.match(firstText, /Linux orangepiaipro/);
  assert.equal(firstText.includes('TAB2'), false);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(250);
  await page.screenshot({ path: 'shots/ssh-terminal.png' });

  await page.click('[data-mode="readonly"]');
  await page.waitForSelector('#confirmModal:not([hidden])');
  assert.equal(await page.locator('#modalTitle').textContent(), '切回只读巡检？');
  await page.click('#modalConfirm');
  await page.waitForFunction(() => document.querySelector('#modeBadge')?.textContent === 'READ ONLY');
  await page.waitForFunction(() => document.querySelectorAll('#sshTerminalTabs .term-tab').length === 0, null, { timeout: 10000 });
  await page.waitForFunction(() => document.querySelector('#sshStateText')?.textContent === 'SSH 离线');

  await page.click('[data-tab="peripherals"]');
  await page.waitForFunction(() => document.querySelector('#fanModeValue')?.textContent === '手动', null, { timeout: 20000 });
  // The board/firmware can bump the manual duty while the NPU is hot; the UI
  // just has to show a real percentage.  This test later sets the same
  // manual-60 state that the user prefers.
  await page.waitForFunction(() => /^\d+%$/.test(document.querySelector('#fanDutyValue')?.textContent || ''));
  await page.waitForSelector('#wifiScanBtn:not([disabled])');
  assert.equal(await page.locator('#fanDutyBtn').isDisabled(), true);
  await page.click('#wifiScanBtn');
  await page.waitForFunction(() => document.querySelectorAll('#wifiList .wifi-row').length >= 1, null, { timeout: 30000 });
  const currentRow = page.locator('.wifi-row').filter({ hasText: '网络不可用' }).first();
  assert.equal(await currentRow.count(), 1);
  await currentRow.click();
  assert.equal(await page.locator('#wifiSelectedSsid').textContent(), '网络不可用');
  assert.equal(await page.locator('#wifiConnectBtn').isDisabled(), true);
  const readonlyWifiText = await page.locator('#wifiResult').textContent();

  await page.click('[data-mode="operator"]');
  await page.waitForSelector('#confirmModal:not([hidden])');
  await page.click('#modalConfirm');
  await page.waitForFunction(() => document.querySelector('#modeBadge')?.textContent === 'ADMIN');
  await page.waitForSelector('#wifiConnectBtn:not([disabled])');
  await page.waitForSelector('#fanManualBtn:not([disabled])');
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(300);
  await page.screenshot({ path: 'shots/peripherals.png' });

  const [modeResponse] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith('/api/fan/mode') && response.request().method() === 'POST'),
    page.click('#fanManualBtn'),
  ]);
  assert.equal(modeResponse.status(), 200);
  const modeData = await modeResponse.json();
  assert.equal(modeData.ok, true);
  assert.equal(modeData.mode, 'manual');
  await page.waitForSelector('#fanManualBtn:not([disabled])', { timeout: 10000 });
  const [dutyResponse] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith('/api/fan/duty') && response.request().method() === 'POST'),
    page.click('.fan-presets button[data-fan-duty="60"]'),
  ]);
  assert.equal(dutyResponse.status(), 200);
  const dutyData = await dutyResponse.json();
  assert.equal(dutyData.ok, true);
  assert.equal(dutyData.duty, 60);
  await page.waitForSelector('#fanDutyBtn:not([disabled])', { timeout: 10000 });
  assert.match(await page.locator('#fanCurrent').textContent(), /手动 · 60%/);

  await page.click('[data-mode="readonly"]');
  await page.waitForFunction(() => document.querySelector('#modeBadge')?.textContent === 'READ ONLY');
  assert.equal(await page.locator('#wifiConnectBtn').isDisabled(), true);
  const wifiRows = await page.locator('#wifiList .wifi-row').count();
  const ssid = await page.locator('#wifiSelectedSsid').textContent();
  const fanAfter = await page.locator('#fanCurrent').textContent();
  console.log(JSON.stringify({
    ok: true,
    sshTabsClosed: await page.locator('#sshTerminalTabs .term-tab').count(),
    wifiRows,
    selectedWifi: ssid,
    wifiResultPreview: readonlyWifiText.slice(0, 120),
    fanAfter,
    pageLogs,
  }, null, 2));
} finally {
  try { await post('/api/mode', { mode: 'readonly', confirm: true }); } catch {}
  await browser.close();
}
