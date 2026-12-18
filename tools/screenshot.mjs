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
page.on('console', (msg) => {
  if (msg.type() === 'error') logs.push(`console: ${msg.text()}`);
});
page.on('pageerror', (err) => logs.push(`pageerror: ${err.message}`));

await page.goto('http://127.0.0.1:8765/#overview', { waitUntil: 'domcontentloaded' });
await page.waitForFunction(() => {
  const pill = document.querySelector('#summaryCritical');
  return pill && pill.textContent !== '0' && document.querySelector('#connectBtn')?.textContent.includes('已连接');
}, null, { timeout: 30000 });
await page.waitForTimeout(700);
await page.screenshot({ path: path.join(shotDir, 'overview.png') });

const metrics = await page.evaluate(() => ({
  title: document.title,
  bodyScrollWidth: document.documentElement.scrollWidth,
  bodyClientWidth: document.documentElement.clientWidth,
  bodyScrollHeight: document.documentElement.scrollHeight,
  npu: document.querySelector('#npuHealth')?.textContent,
  host: document.querySelector('#hostName')?.textContent,
  snapshot: document.querySelector('#snapshotTime')?.textContent,
  gcc: [...document.querySelectorAll('.dev-item')].map((el) => el.textContent.trim()),
}));
console.log(JSON.stringify(metrics, null, 2));

await page.click('[data-tab="terminal"]');
await page.waitForSelector('#commandInput:not([disabled])', { timeout: 10000 });
async function runCommand(cmd, wait = 1600) {
  await page.fill('#commandInput', cmd);
  await page.press('#commandInput', 'Enter');
  await page.waitForTimeout(wait);
}
await runCommand('uname -a', 900);
await runCommand('npu-smi info', 1800);
await runCommand('cat /etc/os-release', 900);
await runCommand('free -h', 900);
await page.waitForTimeout(400);
await page.screenshot({ path: path.join(shotDir, 'terminal.png') });

await page.click('[data-tab="findings"]');
await page.waitForTimeout(600);
await page.screenshot({ path: path.join(shotDir, 'findings.png') });
await page.locator('.npu-test-card').scrollIntoViewIfNeeded();
await page.waitForTimeout(350);
await page.screenshot({ path: path.join(shotDir, 'npu-tests.png') });
await page.locator('.vision-card').scrollIntoViewIfNeeded();
await page.waitForTimeout(350);
await page.screenshot({ path: path.join(shotDir, 'vision.png') });
await page.screenshot({ path: path.join(shotDir, 'findings-full.png'), fullPage: true });

await page.click('[data-tab="overview"]');
await page.waitForTimeout(400);
await page.screenshot({ path: path.join(shotDir, 'overview-full.png'), fullPage: true });

console.log('LOGS', logs.length ? logs.join('\n') : 'none');
await browser.close();
