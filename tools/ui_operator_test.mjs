import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';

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

async function waitReport() {
  for (let i = 0; i < 50; i += 1) {
    const status = await (await fetch(`${base}/api/status`)).json();
    if (status.session?.state === 'connected' && !status.collecting) return status;
    await new Promise((r) => setTimeout(r, 700));
  }
  throw new Error('inspection did not finish');
}

await waitReport();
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
const logs = [];
page.on('console', (msg) => { if (msg.type() === 'error') logs.push(`console: ${msg.text()}`); });
page.on('pageerror', (error) => logs.push(`pageerror: ${error.message}`));

async function runCommand(command) {
  await page.waitForSelector('#commandInput:not([disabled])', { timeout: 12000 });
  await page.fill('#commandInput', command);
  await page.press('#commandInput', 'Enter');
}

async function waitOutput(needle, absent = false) {
  await page.waitForFunction(
    ({ needle: value, absent: missing }) => {
      const text = document.querySelector('#terminalOutput')?.textContent || '';
      return missing ? !text.includes(value) : text.includes(value);
    },
    { needle, absent },
    { timeout: 15000 }
  );
}

try {
  await page.goto(`${base}/#terminal`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#commandInput:not([disabled])', { timeout: 15000 });
  await page.waitForFunction(() => document.querySelector('#modeBadge')?.textContent === 'READ ONLY');
  assert.equal(await page.locator('#modeBadge').textContent(), 'READ ONLY');
  assert.equal(await page.locator('[data-power="poweroff"]').isDisabled(), true);
  assert.equal((await page.locator('#terminalTabs .term-tab').count()), 1);

  // Mode switch requires confirmation; cancelling must keep read-only.
  await page.click('[data-mode="operator"]');
  await page.waitForSelector('#confirmModal:not([hidden])');
  assert.equal(await page.locator('#modalTitle').textContent(), '切换到管理员模式？');
  await page.click('#modalCancel');
  await page.waitForSelector('#confirmModal', { state: 'hidden' });
  assert.equal(await page.locator('#modeBadge').textContent(), 'READ ONLY');

  await page.click('[data-mode="operator"]');
  await page.waitForSelector('#confirmModal:not([hidden])');
  await page.click('#modalConfirm');
  await page.waitForFunction(() => document.querySelector('#modeBadge')?.textContent === 'ADMIN');
  await page.waitForSelector('#commandInput:not([disabled])');
  assert.equal(await page.locator('[data-power="sync"]').isDisabled(), false);
  assert.equal(await page.locator('#interruptBtn').isDisabled(), true);

  // Interrupt button: Ctrl-C must stop a long command and free the shell.
  await runCommand('sleep 20');
  await page.waitForSelector('#interruptBtn:not([disabled])', { timeout: 5000 });
  const interruptStart = Date.now();
  await page.click('#interruptBtn');
  await waitOutput('已中断');
  await page.waitForSelector('#commandInput:not([disabled])', { timeout: 12000 });
  const interruptMs = Date.now() - interruptStart;
  assert.ok(interruptMs < 9000, `interrupt took ${interruptMs} ms`);
  await runCommand("echo AFTER-$(printf 'INT')");
  await waitOutput('AFTER-INT');

  // Multi-tab: independent output buffers on a shared TTY.
  await page.locator('[data-add-terminal]').click();
  await page.waitForFunction(() => document.querySelectorAll('#terminalTabs .term-tab').length === 2);
  await runCommand("echo TAB2-$(printf 'OK')");
  await waitOutput('TAB2-OK');
  await page.click('[data-term-tab="term-1"]');
  await page.waitForTimeout(250);
  assert.equal((await page.locator('#terminalOutput').textContent()).includes('TAB2-OK'), false);
  await runCommand("echo TAB1-$(printf 'OK')");
  await waitOutput('TAB1-OK');
  await page.click('[data-term-tab="term-2"]');
  await page.waitForTimeout(250);
  const tab2Text = await page.locator('#terminalOutput').textContent();
  assert.equal(tab2Text.includes('TAB2-OK'), true);
  assert.equal(tab2Text.includes('TAB1-OK'), false);

  // Command output must route back to the tab that launched it, even if the user switched away.
  await page.click('[data-term-tab="term-1"]');
  await waitOutput('TAB1-OK');
  await runCommand("sleep 2; echo SLOW-$((1+1))");
  await page.click('[data-term-tab="term-2"]');
  await page.waitForTimeout(2600);
  await page.click('[data-term-tab="term-1"]');
  await waitOutput('SLOW-2');

  // Per-tab history.
  await page.waitForSelector('#commandInput:not([disabled])');
  await page.press('#commandInput', 'ArrowUp');
  assert.equal(await page.locator('#commandInput').inputValue(), "sleep 2; echo SLOW-$((1+1))");

  // Operator mode: write operation succeeds (read-only would block it).
  await runCommand("touch /tmp/dsh_ui_operator_test && ls /tmp/dsh_ui_operator_test && rm -f /tmp/dsh_ui_operator_test");
  await waitOutput('/tmp/dsh_ui_operator_test');

  // Power modal exists but cancel must never send the action.
  await page.click('[data-power="poweroff"]');
  await page.waitForSelector('#confirmModal:not([hidden])');
  assert.equal(await page.locator('#modalTitle').textContent(), '确认安全关机？');
  await page.click('#modalCancel');
  await page.waitForSelector('#confirmModal', { state: 'hidden' });
  assert.equal(await page.locator('#modeBadge').textContent(), 'ADMIN');
  assert.equal((await (await fetch(`${base}/api/status`)).json()).session.state, 'connected');

  // Safe power button path.
  await page.click('[data-power="sync"]');
  await page.waitForFunction(() => document.querySelector('#terminalOutput')?.textContent.includes('sync'));

  // Return to read-only from the UI without a modal.
  await page.click('[data-mode="readonly"]');
  await page.waitForFunction(() => document.querySelector('#modeBadge')?.textContent === 'READ ONLY');
  await page.waitForSelector('#commandInput:not([disabled])');
  assert.equal(await page.locator('[data-power="poweroff"]').isDisabled(), true);

  // A write command must be rejected again in read-only and leave no file.
  await runCommand('touch /tmp/dsh_ui_block_test');
  await page.waitForFunction(() => document.querySelector('#terminalOutput')?.textContent.includes('已拦截高风险操作'));
  await runCommand('ls /tmp/dsh_ui_block_test');
  await page.waitForFunction(() => document.querySelector('#terminalOutput')?.textContent.includes('No such file or directory'));

  console.log(JSON.stringify({
    ok: true,
    tabs: await page.locator('#terminalTabs .term-tab').count(),
    mode: await page.locator('#modeBadge').textContent(),
    inputDisabledWhileReadOnly: await page.locator('#commandInput').isDisabled(),
    pageLogs: logs,
  }, null, 2));
} finally {
  try { await post('/api/interrupt', {}); } catch {}
  await new Promise((resolve) => setTimeout(resolve, 400));
  try { await post('/api/mode', { mode: 'readonly', confirm: true }); } catch {}
  await browser.close();
}
