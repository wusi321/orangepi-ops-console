import { chromium } from 'playwright-core';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');
const shots = path.join(root, 'shots');
fs.mkdirSync(shots, { recursive: true });
const base = 'http://127.0.0.1:8765';

async function post(pathname, body) {
  const response = await fetch(`${base}${pathname}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(`${pathname}: ${data.error || response.status}`);
  return data;
}

for (let i = 0; i < 60; i += 1) {
  const status = await (await fetch(`${base}/api/status`)).json();
  if (status.session?.state === 'connected' && !status.collecting) break;
  await new Promise((resolve) => setTimeout(resolve, 700));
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

try {
  await page.goto(`${base}/#terminal`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#commandInput:not([disabled])', { timeout: 15000 });
  await page.waitForFunction(() => document.querySelector('#modeBadge')?.textContent === 'READ ONLY');

  await page.click('[data-mode="operator"]');
  await page.waitForSelector('#confirmModal:not([hidden])');
  await page.waitForTimeout(250);
  await page.screenshot({ path: path.join(shots, 'mode-confirm.png') });
  await page.click('#modalConfirm');
  await page.waitForFunction(() => document.querySelector('#modeBadge')?.textContent === 'ADMIN');

  await page.waitForSelector('#commandInput:not([disabled])');
  await page.fill('#commandInput', 'uname -a');
  await page.press('#commandInput', 'Enter');
  await page.waitForFunction(() => document.querySelector('#terminalOutput')?.textContent.includes('Linux orangepiaipro'));

  await page.locator('[data-add-terminal]').click();
  await page.waitForFunction(() => document.querySelectorAll('#terminalTabs .term-tab').length === 2);
  await page.waitForSelector('#commandInput:not([disabled])');
  await page.fill('#commandInput', 'npu-smi info');
  await page.press('#commandInput', 'Enter');
  await page.waitForFunction(() => {
    const text = document.querySelector('#terminalOutput')?.textContent || '';
    return text.includes('npu-smi 23.0.0') && text.includes('Health');
  });
  await page.waitForSelector('#commandInput:not([disabled])');
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(350);
  await page.screenshot({ path: path.join(shots, 'terminal-tabs.png') });

  // Capture the interrupt button armed while a long command is running.
  await page.fill('#commandInput', 'sleep 30');
  await page.press('#commandInput', 'Enter');
  await page.waitForSelector('#interruptBtn:not([disabled])', { timeout: 5000 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(250);
  await page.screenshot({ path: path.join(shots, 'terminal-interrupt.png') });
  await page.click('#interruptBtn');
  await page.waitForFunction(() => document.querySelector('#terminalOutput')?.textContent.includes('已中断'), null, { timeout: 12000 });
  await page.waitForSelector('#commandInput:not([disabled])', { timeout: 12000 });
  console.log('captured clean admin tabs + interrupt screenshots');
} finally {
  try { await post('/api/interrupt', {}); } catch {}
  await new Promise((resolve) => setTimeout(resolve, 300));
  try { await post('/api/mode', { mode: 'readonly', confirm: true }); } catch {}
  await browser.close();
}
