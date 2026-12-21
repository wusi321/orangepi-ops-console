/* Orange Pi AI Pro 8T serial dashboard — vanilla JS, no external dependencies. */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const state = {
  status: null,
  report: null,
  reportVersion: -1,
  events: [],
  lastEventId: 0,
  activeTab: 'overview',
  eventsReceived: false,
  statusBusy: false,
  terminalBusy: false,
  terminalBusyKind: null,
  terminalBusyTabId: null,
  interrupting: false,
  terminalTabs: [],
  activeTerminalTab: null,
  terminalSeq: 0,
  terminalInitialized: false,
  terminalTransport: 'serial',
  terminalTransportInitialized: false,
  modeBusy: false,
  connectionTab: 'serial',
  sshConnecting: false,
  sshTabs: [],
  activeSshTab: null,
  sshTabSeq: 0,
  sshBootstrapDone: false,
  wifiNetworks: [],
  wifiSelectedSsid: '',
  wifiCurrent: '',
  wifiScanning: false,
  wifiConnecting: false,
  fanState: null,
  fanBusy: false,
  cameraBusy: false,
  cameraImageAttached: false,
  cameraRotate: true,
  modalResolver: null,
  portsSignature: '',
  formInitialized: false,
  lastSessionState: null,
  reportFetching: false,
  pollTimer: null,
  toastTimer: null,
};

const terminal = document.getElementById('terminalOutput');

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[ch]));
}

function fmtBytes(bytes, digits = 1) {
  if (bytes === null || bytes === undefined || Number.isNaN(Number(bytes))) return '—';
  const value = Number(bytes);
  if (value === 0) return '0 B';
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
  const idx = Math.min(Math.floor(Math.log(Math.abs(value)) / Math.log(1024)), units.length - 1);
  const number = value / Math.pow(1024, idx);
  const precision = idx === 0 ? 0 : digits;
  return `${number.toFixed(precision)} ${units[idx]}`;
}

function fmtDuration(ms) {
  if (ms === null || ms === undefined) return '—';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60000) return `${(ms / 1000).toFixed(1)} s`;
  return `${Math.floor(ms / 60000)}m ${Math.round((ms % 60000) / 1000)}s`;
}

function fmtUptime(seconds) {
  if (seconds === null || seconds === undefined) return '—';
  const s = Math.max(0, Math.floor(Number(seconds)));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m ${s % 60}s`;
}

function fmtTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleTimeString('zh-CN', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function fmtDateTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleString('zh-CN', { hour12: false, month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function fmtBoardDate(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleString('zh-CN', { hour12: false, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function shortVersion(value) {
  if (!value) return '—';
  const text = String(value).trim();
  const versionMatch = text.match(/v?\d+(?:\.\d+)+/);
  if (versionMatch) return versionMatch[0];
  return text;
}

function showToast(message, kind = '') {
  const el = $('#toast');
  if (!el) return;
  el.textContent = message;
  el.className = `toast show ${kind}`;
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => el.classList.remove('show'), 3200);
}

function isOperatorMode() {
  return Boolean(state.status && state.status.read_only === false);
}

function openConfirm({ title, body, confirmText = '确认', kicker = 'CONFIRM ACTION', danger = true }) {
  if (state.modalResolver) finishConfirm(false);
  return new Promise((resolve) => {
    const modal = $('#confirmModal');
    if (!modal) {
      resolve(window.confirm(`${title}\n\n${body}`));
      return;
    }
    state.modalResolver = resolve;
    $('.modal-card', modal).classList.toggle('danger', Boolean(danger));
    $('#modalMark').textContent = danger ? '!' : 'i';
    $('#modalKicker').textContent = kicker;
    $('#modalTitle').textContent = title;
    $('#modalBody').textContent = body;
    $('#modalConfirm').textContent = confirmText;
    modal.hidden = false;
    document.body.classList.add('modal-open');
    setTimeout(() => $('#modalCancel')?.focus(), 30);
  });
}

function finishConfirm(result) {
  const resolver = state.modalResolver;
  state.modalResolver = null;
  const modal = $('#confirmModal');
  if (modal) modal.hidden = true;
  document.body.classList.remove('modal-open');
  if (resolver) resolver(result);
}

function bindModal() {
  const modal = $('#confirmModal');
  if (!modal) return;
  $('#modalCancel').addEventListener('click', () => finishConfirm(false));
  $('#modalConfirm').addEventListener('click', () => finishConfirm(true));
  modal.addEventListener('mousedown', (event) => {
    if (event.target === modal) finishConfirm(false);
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && state.modalResolver) finishConfirm(false);
  });
}

function bytesToBase64(bytes) {
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function base64ToBytes(value) {
  const binary = atob(value);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

function debounce(fn, delay = 120) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delay);
  };
}

function chip(text, cls = '') {
  return `<span class="chip ${cls}">${esc(text)}</span>`;
}

function devItem(iconText, iconClass, name, version) {
  return `<div class="dev-item">
    <span class="dev-ico ${iconClass}">${esc(iconText)}</span>
    <span class="dev-copy"><span class="dev-name">${esc(name)}</span><span class="dev-version" title="${esc(version)}">${esc(version || '—')}</span></span>
  </div>`;
}

function severityLabel(severity) {
  return severity || 'INFO';
}

function renderReportOverview(report) {
  if (!report) return;
  const host = report.host || {};
  const cpu = report.cpu || {};
  const memory = report.memory || {};
  const disk = report.disk || {};
  const network = report.network || {};
  const npu = report.npu || {};
  const dev = report.dev || {};
  const summary = report.summary || {};

  $('#crumbHost').textContent = host.hostname || 'orangepiaipro';
  const driftSeconds = Math.abs(Number(host.time_drift_seconds) || 0);
  const driftLabel = driftSeconds >= 86400
    ? `${(driftSeconds / 86400).toFixed(0)} 天`
    : `${(driftSeconds / 3600).toFixed(1)} 小时`;
  const timeOff = driftSeconds > 300;
  const osText = host.os?.pretty || 'Linux';
  const chips = [];
  chips.push(chip(osText, 'ok'));
  chips.push(chip(`kernel ${host.kernel || '—'}`));
  chips.push(chip(host.arch || '—'));
  if (timeOff) chips.push(chip(`时间慢 ${driftLabel}`, 'bad'));
  const activeNet = (network.interfaces || []).find((iface) => !['lo', 'docker0'].includes(iface.name)
    && (iface.addresses || []).some((addr) => addr.includes('.')));
  if (network.up) chips.push(chip(activeNet?.name === 'wlan0' ? 'WiFi 在线' : '网络在线', 'ok'));
  if (npu.health) chips.push(chip(`NPU ${npu.health}`, npu.health.toLowerCase() === 'alarm' ? 'bad' : 'ok'));
  $('#heroChips').innerHTML = chips.join('');
  $('#hostName').textContent = host.hostname || '—';
  $('#hostUptime').textContent = fmtUptime(host.uptime_seconds);
  const hostTime = $('#hostTime');
  hostTime.textContent = fmtBoardDate(host.date);
  hostTime.classList.toggle('warn-text', timeOff);
  hostTime.title = timeOff ? `与主机时间相差约 ${driftLabel}` : '';
  $('#hostSerial').textContent = `${host.serial || '—'} / ${host.baud || '—'} 8N1`;

  $('#summaryCritical').textContent = summary.critical ?? 0;
  $('#summaryWarnings').textContent = summary.warnings ?? 0;
  $('#summaryInfo').textContent = summary.info ?? 0;
  $('#summaryNote').textContent = summary.headline || '巡检完成';
  $('#summaryDuration').textContent = fmtDuration(report.duration_ms);
  $('#summaryMode').textContent = `${Object.keys(report.commands || {}).length || 23} 项只读命令 · 不修改系统`;
  $('#snapshotTime').textContent = fmtTime(report.generated_at);
  $('#summaryDuration').title = '巡检耗时';

  // CPU
  const physical = cpu.physical || 4;
  const allowed = cpu.allowed ?? physical;
  $('#cpuBig').textContent = String(allowed);
  $('#cpuSub').textContent = `/ ${physical} 核`;
  const allowedSet = new Set(cpu.allowed_cpus || []);
  const segments = [];
  for (let i = 0; i < physical; i += 1) {
    const cls = allowedSet.has(i) ? 'on' : (String(i) === String(cpu.aip_cpus || '') ? 'reserved' : '');
    segments.push(`<i class="${cls}" title="CPU${i}${cls === 'reserved' ? ' · AICPU' : cls === 'on' ? ' · CtrlCPU' : ''}"></i>`);
  }
  $('#cpuCores').innerHTML = segments.join('');
  const load = (cpu.loadavg || []).map((v) => Number(v).toFixed(2)).join(' / ');
  $('#loadavgText').textContent = 'CtrlCPU 0–2 · CPU3 → AICPU';
  $('#loadavgText').title = `load ${load || '—'}（包含内核 D 状态线程，不等于 CPU 利用率）；CtrlCPU 分区限制通用进程最多使用 3 个核心。`;

  // Memory
  $('#memUsed').textContent = fmtBytes(memory.used, 0);
  $('#memSub').textContent = `/ ${fmtBytes(memory.total, 1)}`;
  $('#memBar').style.width = `${Math.min(100, Math.max(2, memory.percent || 0))}%`;
  $('#memPercent').textContent = `${(memory.percent ?? 0).toFixed(1)}% 已用`;
  $('#memAvailable').textContent = fmtBytes(memory.available, 1);

  // Disk
  $('#diskFree').textContent = fmtBytes(disk.available, 1);
  $('#diskSub').textContent = '可用';
  $('#diskBar').style.width = `${Math.min(100, Math.max(2, disk.use_percent || 0))}%`;
  $('#diskPercent').textContent = `${disk.use_percent ?? 0}% 已用 · ${fmtBytes(disk.used, 1)} / ${fmtBytes(disk.blocks, 1)}`;

  // Network
  const networkUp = Boolean(network.up);
  const activeIPv4 = activeNet?.addresses?.find((addr) => addr.includes('.'))?.split('/')[0] || '';
  $('#netState').textContent = networkUp ? '在线' : '离线';
  $('#netState').style.color = networkUp ? 'var(--green)' : 'var(--red)';
  $('#netSub').textContent = networkUp
    ? `${activeNet?.name || '网络'} · ${activeIPv4 || '已获取地址'}`
    : '无默认路由';
  const carriers = network.carriers || {};
  const wanted = ['eth0', 'wlan0', 'docker0'];
  const interfaceChips = wanted.map((name) => {
    const carrier = carriers[name];
    const on = carrier === 1;
    const label = name === 'docker0' ? 'docker0' : `${name} ${on ? 'up' : 'down'}`;
    return `<span class="interface-chip ${on ? 'on' : 'off'}" title="${esc(name)} carrier=${carrier ?? '?'}"><i></i>${esc(label)}</span>`;
  });
  $('#netCarrier').innerHTML = interfaceChips.join('');
  const gateway = (network.route || '').match(/default via\s+(\S+)/)?.[1];
  $('#netFootLeft').textContent = networkUp ? (gateway ? `默认路由 ${gateway}` : '已有路由') : '无默认路由';
  $('#netFootRight').textContent = network.dns_ok ? 'DNS 可用' : 'DNS 不可用';

  // NPU
  $('#npuName').textContent = npu.name || '—';
  $('#npuProduct').textContent = npu.product || '';
  const health = npu.health || 'Unknown';
  const healthEl = $('#npuHealth');
  const healthClass = health.toLowerCase() === 'alarm' ? 'health-alarm' : health.toLowerCase() === 'ok' ? 'health-ok' : 'health-unknown';
  healthEl.className = `health-pill ${healthClass}`;
  healthEl.textContent = health;
  healthEl.title = 'Alarm 与温度无直接关系：日志同时出现 INA226/功耗读取失败';
  const temp = Number(npu.temp ?? 0);
  $('#npuTemp').textContent = Number.isFinite(temp) ? String(Math.round(temp)) : '—';
  const ring = Math.min(100, Math.max(0, temp));
  $('#npuTempRing').style.setProperty('--ring', ring);
  $('#npuTempRing').style.background = `conic-gradient(${health.toLowerCase() === 'alarm' ? '#ff5d6c' : '#3ed7a3'} ${ring}%, rgba(255,255,255,.06) 0)`;
  const memUsed = npu.memory_used;
  const memTotal = npu.memory_total;
  const memPct = memTotal ? Math.min(100, (memUsed / memTotal) * 100) : 0;
  $('#npuMemoryUsed').textContent = (memUsed && memTotal) ? `${memUsed} / ${memTotal} MB` : '—';
  $('#npuMemoryBar').style.width = `${Math.max(2, memPct)}%`;
  $('#npuAicore').textContent = `${npu.aicore ?? '—'}%`;
  $('#npuPower').textContent = `${Number(npu.power ?? 0).toFixed(1)} W`;
  $('#npuFan').textContent = `${npu.fan_duty ?? '—'}% · ${npu.fan_mode || '—'}`;
  $('#npuEcc').textContent = `${npu.ecc_single ?? '—'} / ${npu.ecc_double ?? '—'}`;
  $('#npuEcc').title = '单比特 / 双比特 ECC 错误';
  $('#npuFirmware').textContent = npu.firmware || '—';
  $('#npuDriver').textContent = npu.driver?.version || '—';
  $('#npuCann').textContent = npu.cann?.version || '—';
  if (health.toLowerCase() === 'alarm') {
    $('#npuInsight').textContent = '功耗采样链路异常，不是温度告警';
    $('#npuLog').textContent = `INA226 初始化失败 → Get soc power/current failed；FaultMgr 0x80e3a203 重复上报${npu.fault_count ? `（近期日志 ${npu.fault_count} 次）` : ''}。UEFI 另报 boardId 0x280B 找不到 dtb。`;
  } else if (health.toLowerCase() === 'ok') {
    $('#npuInsight').textContent = 'NPU 当前健康状态为 OK';
    $('#npuLog').textContent = '本次快照未发现新增告警；仍建议完成实际算子/推理测试。';
  } else {
    $('#npuInsight').textContent = 'NPU 状态待确认';
    $('#npuLog').textContent = '未取得有效健康状态。';
  }

  // Development stack
  const tools = dev.tools || {};
  const compilers = dev.compilers || {};
  const ready = Boolean(dev.npu_available);
  const readyEl = $('#devAvailable');
  readyEl.textContent = ready ? 'NPU READY' : 'NPU UNAVAILABLE';
  readyEl.className = `dev-ready ${ready ? '' : 'not-ready'}`;
  const devItems = [
    devItem('PY', 'blue', 'Python', shortVersion(dev.python)),
    devItem('PT', 'orange', 'PyTorch', dev.torch || dev.packages?.torch || '—'),
    devItem('NP', 'orange', 'torch_npu', dev.torch_npu || dev.packages?.['torch-npu'] || '—'),
    devItem('CA', 'violet', 'CANN', npu.cann?.version || '—'),
    devItem('DR', 'green', 'Driver', npu.driver?.version || '—'),
    devItem('CC', 'green', 'GCC', shortVersion(compilers.gcc)),
    devItem('CM', 'blue', 'CMake', shortVersion(compilers.cmake)),
    devItem('CD', 'violet', 'Conda', shortVersion(dev.conda)),
    devItem('R2', 'blue', 'ROS2', 'Humble'),
    devItem('DK', 'green', 'Docker', '25.0.3'),
  ];
  $('#devGrid').innerHTML = devItems.join('');
  const missing = [];
  if (!tools.ninja) missing.push('Ninja 未安装');
  if (!dev.imports?.mindspore) missing.push('MindSpore 未安装');
  if (!dev.imports?.onnx) missing.push('ONNX 未安装');
  if (!dev.imports?.onnxruntime) missing.push('ONNX Runtime 未安装');
  if (!missing.length) missing.push('可选组件齐备');
  missing.push('Node.js / npm 未安装');
  $('#devMissing').innerHTML = missing.map((m) => `<span class="missing-chip ${m.includes('未安装') ? '' : 'ok'}">${esc(m)}</span>`).join('');
  $('#devFooter').textContent = tools.atc && tools.msprof ? 'ATC / msprof 就绪' : 'ATC / msprof 待检查';

  // Summary and previews
  const topFindings = (report.findings || []).slice(0, 3);
  $('#findingsPreview').innerHTML = topFindings.length ? topFindings.map((f) => `
    <div class="finding-row" data-goto="findings" title="${esc(f.next || '')}">
      <span class="sev sev-${esc(severityLabel(f.severity))}">${esc(severityLabel(f.severity))}</span>
      <div class="finding-row-copy">
        <div class="finding-row-title">${esc(f.title)}</div>
        <div class="finding-row-meta">${esc(f.detail)}</div>
      </div>
      <span class="arrow">›</span>
    </div>`).join('') : '<div class="event-empty">本轮巡检未报告需要处理的异常。</div>';
  renderEvents();
}

function renderFindings(report) {
  if (!report) return;
  const findings = report.findings || [];
  const summary = report.summary || {};
  $('#findingCritical').textContent = summary.critical ?? 0;
  $('#findingWarnings').textContent = summary.warnings ?? 0;
  $('#findingInfo').textContent = summary.info ?? 0;
  $('#findingHeadline').textContent = summary.headline || '巡检完成';
  $('#findingGenerated').textContent = `生成于 ${fmtDateTime(report.generated_at)} · ${Object.keys(report.commands || {}).length || 23} 项只读命令 · ${fmtDuration(report.duration_ms)}`;
  $('#findingCards').innerHTML = findings.map((f) => `
    <article class="card finding-card" data-severity="${esc(f.severity)}">
      <div class="finding-card-head">
        <span class="sev sev-${esc(f.severity)}">${esc(severityLabel(f.severity))}</span>
        <span class="finding-code">${esc(f.code || '')}</span>
        ${f.code === 'CPU_PARTITION' ? '<span class="chip">VENDOR PARTITION</span>' : ''}
      </div>
      <h3>${esc(f.title)}</h3>
      <p class="finding-detail">${esc(f.detail)}</p>
      <div class="finding-evidence">${(f.evidence || []).map((e) => `<div>${esc(e)}</div>`).join('')}</div>
      <div class="finding-next">${esc(f.next || '')}</div>
    </article>`).join('') || '<div class="card finding-card"><p class="finding-detail">本轮没有发现项。</p></div>';
}

function eventInfo(event) {
  const kind = event.kind || 'info';
  if (kind === 'state') {
    return { cls: 'info', label: '', text: `串口状态 · ${event.state || event.text}` };
  }
  if (kind === 'info') return { cls: 'info', label: '', text: event.text || '会话信息' };
  if (kind === 'command') return { cls: 'command', label: '', text: `$ ${event.command || event.text}` };
  if (kind === 'result') {
    return { cls: 'ok', label: '', text: `完成 · ${event.command || ''}${event.exit_code !== undefined && event.exit_code !== null ? ` · rc=${event.exit_code}` : ''}` };
  }
  if (kind === 'warning') return { cls: 'err', label: '', text: event.text || '警告' };
  if (kind === 'timeout') return { cls: 'err', label: '', text: `超时 · ${event.command || event.text}` };
  return { cls: '', label: '', text: event.text || '' };
}

function renderEvents() {
  if (!state.report) return;
  const events = state.events || [];
  // Keep the "live activity" list compact and useful: status, info, commands,
  // plus the latest results.  Full output stays in the terminal.
  const visible = events.slice(-100);
  const preview = visible.slice(-5).reverse();
  const previewHtml = preview.length ? preview.map((e) => {
    const info = eventInfo(e);
    return `<div class="event-item">
      <span class="event-time">${esc(fmtTime(new Date(e.ts * 1000).toISOString()))}</span>
      <span class="event-copy ${esc(info.cls)}"><i class="event-pill ${esc(e.kind || 'info')}"></i>${esc(info.text)}</span>
    </div>`;
  }).join('') : '<div class="event-empty">连接串口后，操作记录会出现在这里。</div>';
  const eventPreview = $('#eventPreview');
  if (eventPreview) eventPreview.innerHTML = previewHtml;
  const eventList = $('#eventList');
  if (eventList) {
    eventList.innerHTML = (events.slice(-45).reverse().length ? events.slice(-45).reverse().map((e) => {
      const info = eventInfo(e);
      return `<div class="event-item">
        <span class="event-time">${esc(fmtTime(new Date(e.ts * 1000).toISOString()))}</span>
        <span class="event-copy ${esc(info.cls)}"><i class="event-pill ${esc(e.kind || 'info')}"></i>${esc(info.text)}</span>
      </div>`;
    }).join('') : '<div class="event-empty">暂无会话事件。</div>');
  }
  $('#eventCount').textContent = `${events.length} 条`;
  $('#sideEventCount').textContent = `${events.length} 条`;
}

function updateCollection(status) {
  const banner = $('#collectionBanner');
  if (!banner || !status) return;
  if (!status.collecting) {
    banner.hidden = true;
    $('#refreshReport').classList.remove('spinning');
    return;
  }
  banner.hidden = false;
  const p = status.progress || {};
  const index = Number(p.index || 0);
  const total = Number(p.total || 23);
  $('#collectionLabel').textContent = p.label ? `正在读取 · ${p.label}` : '准备中…';
  $('#collectionCount').textContent = `${index} / ${total}`;
  $('#collectionBar').style.width = `${Math.min(100, Math.round((index / Math.max(total, 1)) * 100))}%`;
  $('#refreshReport').classList.add('spinning');
}

function sshIsConnected() {
  return state.status?.ssh?.state === 'connected';
}

function serialIsConnected() {
  return state.status?.session?.state === 'connected';
}

function updateSshUi(status = state.status) {
  const ssh = status?.ssh || {};
  const sshState = ssh.state || 'disconnected';
  const connected = sshState === 'connected';
  const connecting = Boolean(state.sshConnecting) || sshState === 'connecting';
  const error = sshState === 'error';
  const readOnly = !status || status.read_only !== false;

  const pill = $('#sshStatePill');
  if (pill) {
    pill.className = `state-pill ${connected ? 'state-online ssh-online' : error ? 'state-error ssh-error' : connecting ? 'state-connecting' : 'state-offline'}`;
    $('#sshStateText').textContent = connected ? 'SSH 在线' : connecting ? 'SSH 连接中' : error ? 'SSH 异常' : 'SSH 离线';
  }
  const dot = $('#sshDot');
  if (dot) dot.className = `dot ${connected ? 'dot-on' : error ? 'dot-error' : connecting ? 'dot-connecting' : 'dot-off'}`;
  const label = $('#sshLabel');
  if (label) label.textContent = connected ? '已连接' : error ? '错误' : connecting ? '连接中' : '未连接';
  const host = ssh.host || ($('#sshHostInput')?.value || '').trim() || '192.168.76.200';
  const user = ssh.username || ($('#sshUserInput')?.value || '').trim() || 'root';
  const sshHost = $('#sshHost');
  if (sshHost) {
    sshHost.textContent = connected ? `${user}@${host}` : error ? 'SSH 连接失败' : connecting ? `${user}@${host}` : '未连接';
  }
  const sshDetail = $('#sshDetail');
  if (sshDetail) {
    sshDetail.textContent = connected
      ? `${host}:${ssh.port || 22} · ${ssh.session_count || 0} 个终端`
      : error
        ? (ssh.last_error || '连接失败')
        : connecting
          ? '正在进行 SSH 认证…'
          : '本机 Paramiko SSH 客户端 · 交互终端';
  }

  const locked = connected || connecting;
  const fieldIds = ['sshHostInput', 'sshPortInput', 'sshUserInput', 'sshPasswordInput'];
  fieldIds.forEach((id) => {
    const field = document.getElementById(id);
    if (field) field.disabled = locked;
  });
  const connectBtn = $('#sshConnectBtn');
  if (connectBtn) {
    connectBtn.disabled = readOnly || locked;
    connectBtn.textContent = connected ? '已连接' : connecting ? '连接中…' : 'SSH 登录';
  }
  const disconnectBtn = $('#sshDisconnectBtn');
  if (disconnectBtn) disconnectBtn.disabled = !connected && !error;
  const password = $('#sshPasswordInput');
  if (password) {
    password.placeholder = connected ? '已连接' : '输入 SSH 密码';
    if (connected) password.value = '';
  }
  const hint = $('#sshHint');
  if (hint) {
    hint.textContent = readOnly
      ? '需管理员模式；当前只读，SSH 交互终端已禁用。'
      : connected
        ? '原生交互终端已就绪；切回只读会关闭全部 SSH 会话。'
        : error
          ? 'SSH 连接失败，请检查 IP、端口、网络或密码。'
          : '需管理员模式；登录后打开原生交互终端。';
  }

  if (!connected && !connecting && state.sshTabs.length) {
    closeAllSshTabsLocal();
  }
  if (readOnly && state.connectionTab !== 'ssh') {
    // Keep the login form where the user left it; only the button is gated.
  }
}

function updateTerminalTransportUi() {
  const sshConnected = sshIsConnected();
  const serialConnected = serialIsConnected();
  if (!state.terminalTransportInitialized) {
    state.terminalTransport = sshConnected ? 'ssh' : 'serial';
    state.terminalTransportInitialized = true;
  }
  if (state.terminalTransport === 'ssh' && !sshConnected && serialConnected) {
    state.terminalTransport = 'serial';
  } else if (state.terminalTransport === 'serial' && !serialConnected && sshConnected) {
    state.terminalTransport = 'ssh';
  }

  const sshBtn = $('#sshTransportBtn');
  const serialBtn = $('#serialTransportBtn');
  if (sshBtn) {
    sshBtn.disabled = !sshConnected;
    sshBtn.classList.toggle('active', state.terminalTransport === 'ssh');
  }
  if (serialBtn) {
    serialBtn.disabled = !serialConnected;
    serialBtn.classList.toggle('active', state.terminalTransport === 'serial');
  }
  const hint = $('#transportHint');
  if (hint) {
    hint.textContent = state.terminalTransport === 'ssh'
      ? (sshConnected ? 'SSH 原生终端：每个标签独立 PTY，可直接交互，Ctrl-C 发送到远端。' : 'SSH 未连接：请在左侧 SSH 登录。')
      : (serialConnected ? '串口命令模式：命令通过串口 TTY 串行执行。' : '串口未连接：请先连接串口。');
  }
  const targetChip = $('#terminalTargetChip');
  const linkChip = $('#terminalLinkChip');
  if (targetChip) {
    targetChip.innerHTML = state.terminalTransport === 'ssh'
      ? `<i class="dot dot-green"></i> ${esc(state.status?.ssh?.username || 'root')}@${esc(state.status?.ssh?.host || '192.168.76.200')}`
      : `<i class="dot dot-green"></i> ${esc(state.status?.session?.username || 'root')}@orangepiaipro`;
  }
  if (linkChip) {
    linkChip.textContent = state.terminalTransport === 'ssh'
      ? 'SSH · xterm-256color'
      : `8N1 · ${state.status?.session?.baud || 115200}`;
  }

  const serialCard = $('#serialTerminalCard');
  const sshCard = $('#sshTerminalCard');
  const sshWasHidden = sshCard ? sshCard.hidden : true;
  if (serialCard) serialCard.hidden = state.terminalTransport !== 'serial';
  if (sshCard) sshCard.hidden = state.terminalTransport !== 'ssh';
  if (state.terminalTransport === 'ssh' && sshWasHidden && sshCard && !sshCard.hidden) {
    setTimeout(() => fitActiveSshTab(), 80);
  }

  const sshTitle = $('#sshTerminalTitle');
  if (sshTitle) {
    sshTitle.textContent = sshConnected
      ? `${state.status?.ssh?.username || 'root'}@${state.status?.ssh?.host || '192.168.76.200'} — SSH PTY`
      : 'SSH — native terminal';
  }
  const placeholder = $('#sshTerminalPlaceholder');
  if (placeholder) {
    placeholder.hidden = state.sshTabs.length > 0;
    placeholder.textContent = sshConnected
      ? 'SSH 已连接，点击 + 新建 SSH 终端。'
      : (state.status?.ssh?.state === 'error' ? `SSH 异常：${state.status?.ssh?.last_error || '连接断开'}` : 'SSH 未连接。请在左侧 SSH 登录。');
  }
  updateSshQuickControls();

  if (
    state.terminalTransport === 'ssh' &&
    sshConnected &&
    state.sshTabs.length === 0 &&
    !state.sshBootstrapDone &&
    state.activeTab === 'terminal'
  ) {
    state.sshBootstrapDone = true;
    setTimeout(() => {
      if (state.activeTab === 'terminal' && state.terminalTransport === 'ssh' && sshIsConnected() && state.sshTabs.length === 0) {
        createSshTab();
      }
    }, 120);
  }
}

function setTerminalTransport(transport) {
  if (transport === 'ssh' && !sshIsConnected()) {
    showToast('SSH 尚未连接，请在左侧登录', 'error');
    return;
  }
  if (transport === 'serial' && !serialIsConnected()) {
    showToast('串口尚未连接', 'error');
    return;
  }
  state.terminalTransport = transport;
  state.terminalTransportInitialized = true;
  updateTerminalTransportUi();
  if (transport === 'serial') {
    setTimeout(() => $('#commandInput')?.focus(), 80);
    return;
  }
  if (sshIsConnected() && state.sshTabs.length === 0) {
    state.sshBootstrapDone = true;
    createSshTab();
  } else {
    setTimeout(() => fitActiveSshTab(), 80);
  }
}

function updateSshQuickControls() {
  const tab = getActiveSshTab();
  const blocked = !sshIsConnected() || !tab || tab.closed;
  $$('#sshQuickCommands button').forEach((button) => { button.disabled = blocked; });
  const clear = $('#sshClearTerminal');
  if (clear) clear.disabled = !tab;
}

function setConnectionTab(tab) {
  state.connectionTab = tab === 'ssh' ? 'ssh' : 'serial';
  $$('[data-conn-tab]').forEach((button) => {
    const active = button.dataset.connTab === state.connectionTab;
    button.classList.toggle('active', active);
    button.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  const serialPane = $('#serialConnPane');
  const sshPane = $('#sshConnPane');
  if (serialPane) serialPane.hidden = state.connectionTab !== 'serial';
  if (sshPane) sshPane.hidden = state.connectionTab !== 'ssh';
}

function updateModeUi(status = state.status) {
  const operator = Boolean(status && status.read_only === false);
  const card = $('#modeCard');
  if (card) card.classList.toggle('operator', operator);
  const badge = $('#modeBadge');
  if (badge) {
    badge.textContent = operator ? 'ADMIN' : 'READ ONLY';
    badge.className = `mode-badge ${operator ? 'mode-admin' : 'mode-readonly'}`;
  }
  const desc = $('#modeDesc');
  if (desc) {
    desc.textContent = operator
      ? '管理员模式：串口命令解除过滤，SSH 原生终端、实时摄像头与电源操作解锁；切回只读会停止摄像头并关闭 SSH。'
      : '只允许诊断命令；SSH 交互终端已关闭，高风险管理操作会在服务端被拦截。';
  }
  $$('.mode-btn').forEach((button) => {
    const active = (button.dataset.mode === 'operator') === operator;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', active ? 'true' : 'false');
    button.disabled = state.modeBusy;
  });
  const terminalMode = $('#terminalMode');
  if (terminalMode) {
    terminalMode.textContent = operator ? 'ADMIN MODE' : 'READ ONLY';
    terminalMode.classList.toggle('admin', operator);
  }
  const modeChip = $('#opModeChip');
  if (modeChip) {
    modeChip.textContent = operator ? '管理员模式' : '只读模式';
    modeChip.classList.toggle('admin', operator);
  }
  const powerLock = $('#powerLock');
  if (powerLock) {
    powerLock.textContent = operator ? 'ADMIN READY' : 'ADMIN ONLY';
    powerLock.classList.toggle('ready', operator);
  }
  document.body.classList.toggle('mode-operator', operator);
  updateTerminalControls();
}

function updateTerminalControls() {
  const status = state.status;
  const session = status?.session || {};
  const connected = session.state === 'connected';
  const collecting = Boolean(status?.collecting);
  const busy = Boolean(state.terminalBusy);
  const switching = Boolean(state.modeBusy);
  const operator = isOperatorMode();
  const commandRunning = busy && state.terminalBusyKind === 'command';
  const disabled = !connected || collecting || busy || switching;
  const input = $('#commandInput');
  if (input) {
    input.disabled = disabled;
    if (collecting) input.placeholder = '巡检进行中，稍候…';
    else if (!connected) input.placeholder = '请先连接串口';
    else if (switching) input.placeholder = '切换模式中…';
    else if (state.interrupting) input.placeholder = '正在发送 Ctrl-C…';
    else if (busy) input.placeholder = state.terminalBusyKind === 'power' ? '电源操作进行中…' : '命令执行中… 可点“中断”';
    else if (operator) input.placeholder = '管理员模式：任意单行 root 命令，例如 apt update';
    else input.placeholder = '只读模式：输入诊断命令，例如 npu-smi info';
    input.title = operator
      ? '管理员模式支持任意单行 shell 命令；全屏交互式程序请使用独立串口终端。'
      : '只读模式会拦截写操作与高风险命令。';
  }
  const runBtn = $('#runBtn');
  if (runBtn) runBtn.disabled = disabled;
  const interruptBtn = $('#interruptBtn');
  if (interruptBtn) {
    interruptBtn.disabled = !connected || !commandRunning || Boolean(state.interrupting);
    interruptBtn.classList.toggle('armed', connected && commandRunning && !state.interrupting);
    interruptBtn.textContent = state.interrupting ? '中断中…' : '■ 中断';
  }
  $$('#quickCommands button').forEach((button) => { button.disabled = disabled; });
  const clear = $('#clearTerminal');
  if (clear) clear.disabled = busy;
  const powerTitles = {
    sync: '执行 sync 刷新文件系统缓存',
    poweroff: 'sync + systemctl poweroff',
    reboot: 'sync + systemctl reboot',
    cancel: '执行 shutdown -c 取消已计划的关机',
  };
  $$('[data-power]').forEach((button) => {
    button.disabled = !connected || collecting || busy || switching || !operator;
    button.title = !operator
      ? '请先切换到管理员模式'
      : (busy || collecting || switching ? '等待当前任务完成' : (powerTitles[button.dataset.power] || ''));
  });
}

function updateSessionUi(status) {
  if (!status) return;
  const session = status.session || {};
  const connected = session.state === 'connected';
  const connecting = session.state === 'connecting' || session.state === 'error' && status.report?.ready === false;
  const error = session.state === 'error';

  const pill = $('#statePill');
  if (pill) {
    pill.className = `state-pill ${connected ? 'state-online' : error ? 'state-error' : connecting ? 'state-connecting' : 'state-offline'}`;
    pill.querySelector('span').textContent = connected ? '串口在线' : error ? '串口异常' : connecting ? '连接中' : '串口离线';
  }
  const dot = $('#connDot');
  if (dot) {
    dot.className = `dot ${connected ? 'dot-on' : error ? 'dot-error' : connecting ? 'dot-connecting' : 'dot-off'}`;
  }
  $('#connLabel').textContent = connected ? '已连接' : error ? '错误' : connecting ? '连接中' : '未连接';
  $('#connHost').textContent = connected
    ? `${session.username || 'root'}@${state.report?.host?.hostname || 'orangepiaipro'}`
    : error ? '连接需要处理' : '等待串口连接';
  $('#connDetail').textContent = `${session.port || 'COM10'} · ${session.baud || 115200} 8N1`;
  const connectedLabel = connected ? '已连接' : connecting ? '连接中…' : '连接';
  $('#connectBtn').textContent = connectedLabel;
  $('#connectBtn').disabled = connected || connecting;
  $('#disconnectBtn').disabled = !connected && !connecting;
  $('#refreshReport').disabled = !connected || Boolean(status.collecting);
  const sshConnected = status.ssh?.state === 'connected';
  const sshError = status.ssh?.state === 'error';
  $('#crumbState').textContent = connected ? 'LIVE' : sshConnected ? 'SSH LIVE' : (error || sshError) ? 'ERROR' : 'OFFLINE';
  $('#crumbState').style.color = connected ? 'var(--green)' : sshConnected ? '#c8bcff' : (error || sshError) ? 'var(--red)' : 'var(--faint)';

  // Keep user-entered fields while disconnected and not connected.
  if (!state.formInitialized || (connected && state.lastSessionState !== 'connected')) {
    $('#portSelect').value = session.port || '';
    $('#baudInput').value = session.baud || 115200;
    $('#userInput').value = session.username || 'root';
    state.formInitialized = true;
  }
  state.lastSessionState = session.state;

  $('#savePassHint').textContent = session.has_password
    ? '凭据已由后台注入，密码留空即可复用'
    : '请输入密码；凭据仅保存在后台进程内存中';
  $('#passwordInput').placeholder = session.has_password ? '已注入，留空即可' : '请输入 root 密码';
  $('#passwordInput').disabled = connected;
  $('#portSelect').disabled = connected;
  $('#baudInput').disabled = connected;
  $('#userInput').disabled = connected;

  const banner = $('#errorBanner');
  const message = status.report_error || session.last_error;
  if (message) {
    banner.hidden = false;
    $('#errorText').textContent = message;
  } else {
    banner.hidden = true;
  }

  $('#refreshReport').title = connected ? '重新执行只读巡检' : '连接串口后可巡检';
  const terminalTitle = $('#terminalTitle');
  if (terminalTitle) {
    terminalTitle.textContent = connected
      ? `${session.username || 'root'}@${state.report?.host?.hostname || 'orangepiaipro'} — ${session.port || 'COM10'} @ ${session.baud || 115200}`
      : 'serial console — disconnected';
  }
  updateTerminalControls();
}

function updatePorts(ports) {
  if (!Array.isArray(ports)) return;
  const signature = ports.map((p) => `${p.device}|${p.description}`).join(';');
  if (signature === state.portsSignature) return;
  state.portsSignature = signature;
  const select = $('#portSelect');
  if (!select) return;
  const selected = select.value || state.status?.session?.port || ports[0]?.device || '';
  if (!ports.length) {
    select.innerHTML = '<option value="">无可用串口</option>';
    return;
  }
  select.innerHTML = ports.map((p) => {
    const desc = String(p.description || p.name || 'Serial');
    let shortDesc = desc;
    if (/CH343/i.test(desc)) shortDesc = 'CH343 USB-UART';
    else if (/CH340/i.test(desc)) shortDesc = 'CH340 USB-UART';
    else if (desc.length > 28) shortDesc = `${desc.slice(0, 26)}…`;
    return `<option value="${esc(p.device)}" title="${esc(desc)}">${esc(p.device)} — ${esc(shortDesc)}</option>`;
  }).join('');
  if (ports.some((p) => p.device === selected)) select.value = selected;
  if (!select.value) select.value = ports[0].device;
}

function applyStatus(status) {
  state.status = status;
  updateSessionUi(status);
  updateModeUi(status);
  updateSshUi(status);
  updateTerminalTransportUi();
  updatePeripheralUi();
  updateCameraUi(status);
  updateCollection(status);
  updatePorts(status.ports || []);
  if (status.report?.ready) {
    const currentVersion = Number(status.report_version || 0);
    if (state.reportVersion !== currentVersion) {
      // The report fetch itself decides when views can render.
      fetchReport(currentVersion);
    }
  }
}

function detachCameraImage() {
  const img = $('#cameraStreamImg');
  if (!img) return;
  img.removeAttribute('src');
  img.hidden = true;
  state.cameraImageAttached = false;
}

function updateCameraUi(status = state.status) {
  if (!status) return;
  const cam = status.camera || { state: 'idle' };
  const stateName = cam.state || 'idle';
  const active = stateName === 'starting' || stateName === 'streaming';
  const operator = isOperatorMode();
  const sshOn = status.ssh?.state === 'connected';
  const img = $('#cameraStreamImg');
  const placeholder = $('#cameraPlaceholder');

  const sshChip = $('#cameraSshChip');
  if (sshChip) {
    sshChip.textContent = sshOn ? 'SSH 在线' : 'SSH 离线';
    sshChip.classList.toggle('online', sshOn);
  }
  const modeChip = $('#cameraModeChip');
  if (modeChip) {
    modeChip.textContent = operator ? '管理员模式' : '只读模式';
    modeChip.classList.toggle('admin', operator);
  }
  const stateChip = $('#cameraStateChip');
  if (stateChip) {
    const labels = { idle: '未启动', starting: '启动中', streaming: 'LIVE', error: '已中断' };
    stateChip.textContent = labels[stateName] || '未启动';
    stateChip.className = `camera-state-chip ${stateName}`;
  }
  const title = $('#cameraStreamTitle');
  if (title) {
    title.textContent = stateName === 'streaming' ? 'CAMERA1 · 实时画面'
      : stateName === 'starting' ? '正在连接 CAMERA1…'
        : stateName === 'error' ? '视频流中断' : '等待启动';
  }

  if (img) {
    if (active && !state.cameraImageAttached) {
      img.src = `/api/camera/stream?ts=${Date.now()}`;
      state.cameraImageAttached = true;
    } else if (!active && state.cameraImageAttached) {
      img.removeAttribute('src');
      state.cameraImageAttached = false;
    }
    img.hidden = !active || stateName === 'starting';
    img.classList.toggle('rotate-180', Boolean(state.cameraRotate));
  }
  if (placeholder) {
    placeholder.hidden = stateName === 'streaming';
    let phTitle = '摄像头尚未启动';
    let phText = '切换到管理员并在左侧登录 SSH，然后点击“启动实时画面”。';
    if (stateName === 'starting') {
      phTitle = '正在启动摄像头…';
      phText = '板端正在初始化 CAMERA1 的 IMX219 并等待第一帧。';
    } else if (stateName === 'error') {
      phTitle = '视频流已中断';
      phText = cam.last_error || '请检查 SSH 连接与板端摄像头日志。';
    } else if (!operator) {
      phTitle = '需要管理员模式';
      phText = 'SSH 和实时摄像头只在管理员模式下可用；切回只读会停止视频流。';
    } else if (!sshOn) {
      phTitle = 'SSH 未连接';
      phText = '请先在左侧「SSH 登录」连接板卡，再回来启动摄像头。';
    } else if (stateName === 'idle') {
      phTitle = '摄像头尚未启动';
      phText = 'SSH 已连接，点击“启动实时画面”即可查看 CAMERA1。';
    }
    const phTitleEl = $('#cameraPlaceholderTitle');
    const phTextEl = $('#cameraPlaceholderText');
    if (phTitleEl) phTitleEl.textContent = phTitle;
    if (phTextEl) phTextEl.textContent = phText;
  }

  const busy = Boolean(state.cameraBusy);
  const startBtn = $('#cameraStartBtn');
  const stopBtn = $('#cameraStopBtn');
  const snapBtn = $('#cameraSnapshotBtn');
  if (startBtn) {
    startBtn.disabled = busy || !operator || !sshOn || active;
    startBtn.textContent = busy ? '连接中…' : '启动实时画面';
  }
  if (stopBtn) stopBtn.disabled = busy || !active;
  if (snapBtn) snapBtn.disabled = busy || stateName !== 'streaming' || !cam.frame_count;

  const fps = Number(cam.fps || 0);
  const resolution = `${cam.width || 960} × ${cam.height || 540}`;
  const fpsText = stateName === 'streaming' ? `${fps.toFixed(1)} fps` : '—';
  const meta = $('#cameraStreamMeta');
  if (meta) meta.textContent = stateName === 'streaming' ? `CAMERA1 · IMX219 · ${fpsText}` : (stateName === 'starting' ? '正在等待第一帧…' : '等待启动');
  const fpsBadge = $('#cameraFpsBadge');
  if (fpsBadge) fpsBadge.textContent = stateName === 'streaming' ? fpsText : '— fps';
  const resolutionEl = $('#cameraResolution');
  if (resolutionEl) resolutionEl.textContent = resolution;
  const sideFps = $('#cameraSideFps');
  if (sideFps) sideFps.textContent = fpsText;
  const count = $('#cameraFrameCount');
  if (count) count.textContent = String(cam.frame_count || 0);
  const last = $('#cameraLastFrame');
  if (last) {
    const age = Number(cam.last_frame_age_ms);
    last.textContent = cam.last_frame_age_ms == null ? '—' : (age < 1000 ? `${age} ms 前` : `${(age / 1000).toFixed(1)} s 前`);
  }
  const result = $('#cameraResult');
  if (result) {
    if (stateName === 'error') result.textContent = cam.last_error || '视频流已中断';
    else if (stateName === 'starting') result.textContent = '正在启动 CAMERA1 · IMX219 · MJPEG…';
    else if (stateName === 'streaming') result.textContent = `LIVE · ${resolution} · ${fpsText} · ${cam.frame_count || 0} 帧`;
    else result.textContent = '—';
  }
}

async function fetchReport(version) {
  if (state.reportFetching) return;
  state.reportFetching = true;
  try {
    const response = await fetch('/api/report', { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.report = await response.json();
    state.reportVersion = state.status?.report_version ?? version ?? 0;
    renderReportOverview(state.report);
    renderFindings(state.report);
    initializeTerminal();
  } catch (error) {
    console.warn('report fetch failed', error);
  } finally {
    state.reportFetching = false;
  }
}

async function fetchEvents() {
  try {
    const response = await fetch(`/api/events?after=${state.lastEventId}`, { cache: 'no-store' });
    if (!response.ok) return;
    const data = await response.json();
    const incoming = data.events || [];
    if (incoming.length) {
      state.events.push(...incoming);
      state.lastEventId = incoming[incoming.length - 1].id;
      if (state.events.length > 3000) state.events.splice(0, state.events.length - 3000);
      renderEvents();
    }
  } catch (error) {
    // Polling is retried; do not spam the user for one transient failure.
  }
}

async function refreshStatus(initial = false) {
  if (state.statusBusy) return;
  state.statusBusy = true;
  try {
    const response = await fetch('/api/status', { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const status = await response.json();
    applyStatus(status);
    if (initial) await fetchEvents();
  } catch (error) {
    console.warn('status fetch failed', error);
  } finally {
    state.statusBusy = false;
  }
}

function setActiveTab(tab) {
  state.activeTab = tab;
  $$('.nav-item').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
  $$('.view').forEach((v) => v.classList.toggle('active', v.id === `view-${tab}`));
  if (window.location.hash !== `#${tab}`) {
    history.replaceState(null, '', `#${tab}`);
  }
  if (tab === 'terminal') {
    initializeTerminal();
    updateTerminalTransportUi();
    setTimeout(() => {
      if (state.terminalTransport === 'ssh') {
        const sshTab = getActiveSshTab();
        if (sshTab) {
          fitSshTab(sshTab);
          sshTab.term?.focus();
        }
      } else {
        $('#commandInput')?.focus();
      }
    }, 160);
  }
  if (tab === 'peripherals') {
    loadPeripheralPage();
  }
  if (tab === 'camera') {
    updateCameraUi();
  }
}

function handleNavigation() {
  const hash = window.location.hash.replace('#', '');
  if (['overview', 'terminal', 'camera', 'peripherals', 'findings'].includes(hash)) setActiveTab(hash);
  $$('.nav-item').forEach((button) => {
    button.addEventListener('click', () => setActiveTab(button.dataset.tab));
  });
  document.addEventListener('click', (event) => {
    const target = event.target.closest('[data-goto]');
    if (target) setActiveTab(target.dataset.goto);
  });
  window.addEventListener('hashchange', () => {
    const next = window.location.hash.replace('#', '');
    if (['overview', 'terminal', 'camera', 'peripherals', 'findings'].includes(next) && next !== state.activeTab) setActiveTab(next);
  });
}

const MAX_TERMINAL_TABS = 8;

function terminalHostname() {
  return state.report?.host?.hostname || 'orangepiaipro';
}

function terminalPrompt() {
  return `${state.status?.session?.username || 'root'}@${terminalHostname()}:~#`;
}

function terminalIntroHtml() {
  return '<div class="term-banner"><b>ORANGE PI AI PRO 8T</b> · serial workspace<br>共享串口 TTY · 多标签页隔离显示与历史，shell 状态共享，命令串行执行<br>只读模式仅允许诊断；管理员模式可执行任意单行 root 命令。全屏交互式程序请使用独立串口客户端。</div>';
}

function getTerminalTab(id) {
  return state.terminalTabs.find((tab) => tab.id === id) || null;
}

function getActiveTerminalTab() {
  return getTerminalTab(state.activeTerminalTab);
}

function makeTerminalTab() {
  if (state.terminalTabs.length >= MAX_TERMINAL_TABS) {
    showToast(`最多保留 ${MAX_TERMINAL_TABS} 个终端标签页`);
    return null;
  }
  state.terminalSeq += 1;
  const tab = {
    id: `term-${state.terminalSeq}`,
    title: `终端 ${state.terminalSeq}`,
    lines: [],
    history: [],
    historyIndex: -1,
    running: false,
    draft: '',
  };
  tab.lines.push(terminalIntroHtml());
  tab.lines.push('<div class="term-line"><span class="term-output">输入命令，或点击下方快捷命令。多个标签页共享同一串口 shell。</span></div>');
  state.terminalTabs.push(tab);
  if (!state.activeTerminalTab) state.activeTerminalTab = tab.id;
  return tab;
}

function renderTerminalTabs() {
  const container = $('#terminalTabs');
  if (!container) return;
  const tabs = state.terminalTabs.map((tab) => {
    const active = tab.id === state.activeTerminalTab;
    return `<div class="term-tab-wrap ${active ? 'active' : ''} ${tab.running ? 'running' : ''}">
      <button class="term-tab ${active ? 'active' : ''}" type="button" data-term-tab="${tab.id}" role="tab" aria-selected="${active ? 'true' : 'false'}" title="${esc(tab.title)}">
        <span class="tab-state ${tab.running ? 'running' : ''}"></span><span>${esc(tab.title)}</span>
      </button>
      <button class="term-tab-close" type="button" data-close-term="${tab.id}" aria-label="关闭 ${esc(tab.title)}" title="关闭标签页">×</button>
    </div>`;
  }).join('');
  container.innerHTML = `${tabs}<button class="term-tab-add" type="button" data-add-terminal aria-label="新建终端标签页" title="新建终端标签页">＋</button><span class="terminal-share-note">共享串口 · 命令串行</span>`;
}

function renderActiveTerminal() {
  if (!terminal) return;
  const tab = getActiveTerminalTab();
  if (!tab) {
    terminal.innerHTML = '';
    return;
  }
  terminal.innerHTML = tab.lines.join('');
  terminal.scrollTop = terminal.scrollHeight;
}

function initializeTerminal() {
  if (!state.terminalTabs.length) {
    makeTerminalTab();
    state.terminalInitialized = true;
  }
  renderTerminalTabs();
  renderActiveTerminal();
}

function selectTerminalTab(id) {
  if (!getTerminalTab(id)) return;
  const current = getActiveTerminalTab();
  const input = $('#commandInput');
  if (current && input) current.draft = input.value;
  state.activeTerminalTab = id;
  const next = getActiveTerminalTab();
  if (input) input.value = next?.draft || '';
  renderTerminalTabs();
  renderActiveTerminal();
  updateTerminalControls();
  if (state.activeTab === 'terminal') setTimeout(() => input?.focus(), 40);
}

function addTerminalTab() {
  const current = getActiveTerminalTab();
  const input = $('#commandInput');
  if (current && input) current.draft = input.value;
  const tab = makeTerminalTab();
  if (!tab) return;
  state.activeTerminalTab = tab.id;
  if (input) input.value = '';
  renderTerminalTabs();
  renderActiveTerminal();
  updateTerminalControls();
  setTimeout(() => input?.focus(), 40);
}

function closeTerminalTab(id) {
  const tab = getTerminalTab(id);
  if (!tab) return;
  if (tab.running) {
    showToast('该终端正在执行命令，暂不能关闭');
    return;
  }
  if (state.terminalTabs.length <= 1) {
    showToast('至少保留一个终端标签页');
    return;
  }
  const index = state.terminalTabs.indexOf(tab);
  state.terminalTabs.splice(index, 1);
  if (state.activeTerminalTab === id) {
    const next = state.terminalTabs[Math.min(index, state.terminalTabs.length - 1)];
    state.activeTerminalTab = next.id;
    const input = $('#commandInput');
    if (input) input.value = next.draft || '';
  }
  renderTerminalTabs();
  renderActiveTerminal();
  updateTerminalControls();
  setTimeout(() => $('#commandInput')?.focus(), 40);
}

function clearActiveTerminal() {
  const tab = getActiveTerminalTab();
  if (!tab || tab.running) return;
  tab.lines = [terminalIntroHtml(), '<div class="term-line"><span class="term-output">输入命令，或点击下方快捷命令。多个标签页共享同一串口 shell。</span></div>'];
  tab.draft = '';
  const input = $('#commandInput');
  if (input) input.value = '';
  renderActiveTerminal();
}

function appendTerminalFragment(tab, html) {
  if (!tab) return;
  tab.lines.push(html);
  if (tab.id === state.activeTerminalTab) renderActiveTerminal();
}

function appendTerminalLine(html, className = '', tab = getActiveTerminalTab()) {
  appendTerminalFragment(tab, `<div class="term-line ${className}">${html}</div>`);
}

function appendTerminalCommand(command, tab = getActiveTerminalTab()) {
  appendTerminalFragment(tab, `<div class="term-line term-command"><span class="term-prompt">${esc(terminalPrompt())}</span> ${esc(command)}</div>`);
}

function appendTerminalOutput(output, meta = '', isError = false, tab = getActiveTerminalTab()) {
  if (output) {
    appendTerminalFragment(tab, `<pre class="term-line term-output-block${isError ? ' error' : ''}">${esc(output)}</pre>`);
  }
  if (meta) {
    appendTerminalFragment(tab, `<div class="term-line term-meta">${esc(meta)}</div>`);
  }
}

async function executeCommand(command) {
  const text = String(command || '').trim();
  if (!text || state.terminalBusy) return;
  const tab = getActiveTerminalTab();
  if (!tab) return;
  const session = state.status?.session;
  if (session?.state !== 'connected') {
    showToast('串口尚未连接', 'error');
    return;
  }
  if (state.status?.collecting) {
    showToast('巡检进行中，请稍候再执行命令', 'error');
    return;
  }
  state.terminalBusy = true;
  state.terminalBusyKind = 'command';
  state.terminalBusyTabId = tab.id;
  tab.running = true;
  appendTerminalCommand(text, tab);
  if (tab.history[tab.history.length - 1] !== text) tab.history.push(text);
  tab.historyIndex = tab.history.length;
  tab.draft = '';
  renderTerminalTabs();
  updateTerminalControls();
  try {
    const response = await fetch('/api/command', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ command: text }),
    });
    const result = await response.json();
    if (!response.ok || result.ok === false) {
      appendTerminalOutput(result.error || `请求失败（HTTP ${response.status}）`, '', true, tab);
      showToast(result.error || '命令未执行', 'error');
    } else {
      const meta = result.interrupted
        ? `已中断 · ${fmtDuration(result.duration_ms)}`
        : `rc=${result.exit_code ?? '?'} · ${fmtDuration(result.duration_ms)}${result.timed_out ? ' · TIMEOUT' : ''}`;
      appendTerminalOutput(result.output || (result.interrupted ? '（已中断，无输出）' : '(no output)'), meta, false, tab);
      if (result.interrupted) showToast('命令已中断');
    }
  } catch (error) {
    appendTerminalOutput(String(error), '', true, tab);
  } finally {
    tab.running = false;
    state.terminalBusy = false;
    state.terminalBusyKind = null;
    state.terminalBusyTabId = null;
    state.interrupting = false;
    renderTerminalTabs();
    updateTerminalControls();
    await fetchEvents();
    await refreshStatus();
    if (state.activeTerminalTab === tab.id) $('#commandInput')?.focus();
  }
}

async function interruptCommand() {
  if (!state.terminalBusy || state.terminalBusyKind !== 'command' || state.interrupting) return;
  const tab = getTerminalTab(state.terminalBusyTabId) || getActiveTerminalTab();
  state.interrupting = true;
  updateTerminalControls();
  try {
    const response = await fetch('/api/interrupt', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    const result = await response.json();
    if (!response.ok || result.ok === false) {
      showToast(result.error || '中断失败', 'error');
      if (tab) appendTerminalOutput(result.error || '中断失败', '', true, tab);
    } else {
      showToast('已发送 Ctrl-C，等待 shell 返回');
      if (tab && state.terminalBusy && state.terminalBusyKind === 'command') {
        appendTerminalLine('<span class="term-output">已发送 Ctrl-C，等待 shell 返回…</span>', 'term-meta', tab);
      }
    }
  } catch (error) {
    showToast(`中断请求失败：${error.message}`, 'error');
  } finally {
    state.interrupting = false;
    updateTerminalControls();
  }
}

async function requestMode(mode) {
  if (state.modeBusy) return;
  const operator = isOperatorMode();
  if ((mode === 'operator') === operator) return;
  if (state.terminalBusy) {
    showToast('命令执行中，稍后再切换模式', 'error');
    return;
  }
  if (mode === 'operator') {
    const ok = await openConfirm({
      kicker: 'OPERATOR MODE',
      title: '切换到管理员模式？',
      body: '管理员模式会移除串口命令过滤，并解锁 SSH 原生交互终端（可直接输入命令）与电源操作。\n\n关机/重启仍需二次确认；SSH 终端和模式切换都不会持久化到后台服务重启。',
      confirmText: '切换到管理员',
      danger: true,
    });
    if (!ok) return;
  } else if (sshIsConnected() || state.sshTabs.length) {
    const ok = await openConfirm({
      kicker: 'READ ONLY MODE',
      title: '切回只读巡检？',
      body: '切回只读会立即停止实时摄像头、关闭当前全部 SSH 原生终端，并重新启用串口命令过滤。请确认没有正在执行的交互式安装或长任务。',
      confirmText: '切回只读',
      danger: true,
    });
    if (!ok) return;
  }
  state.modeBusy = true;
  updateModeUi(state.status);
  try {
    if (mode === 'readonly') detachCameraImage();
    const response = await fetch('/api/mode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode, confirm: mode === 'operator' }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    applyStatus(data);
    const tab = getActiveTerminalTab();
    appendTerminalLine(
      `<span class="term-output">${mode === 'operator' ? 'MODE → 管理员终端：命令过滤已解除' : 'MODE → 只读巡检：写操作将再次被拦截'}</span>`,
      'term-meta',
      tab
    );
    showToast(mode === 'operator' ? '已切换到管理员模式' : '已切换回只读巡检模式');
    await fetchEvents();
  } catch (error) {
    showToast(`模式切换失败：${error.message}`, 'error');
    await refreshStatus();
  } finally {
    state.modeBusy = false;
    updateModeUi(state.status);
  }
}

async function performPowerAction(action) {
  if (!isOperatorMode()) {
    showToast('请先切换到管理员模式');
    return;
  }
  if (state.terminalBusy || state.status?.collecting) {
    showToast('当前有命令或巡检正在执行，请稍候', 'error');
    return;
  }
  const specs = {
    sync: { title: '同步磁盘缓存', body: '将执行 sync 刷新文件系统缓存。', confirm: false, command: 'sync' },
    poweroff: {
      title: '确认安全关机？',
      body: '将执行 sync; systemctl poweroff。\n\n串口连接会立即断开，需要人工重新上电。',
      confirm: true,
      command: 'sync; systemctl poweroff',
      confirmText: '关机',
    },
    reboot: {
      title: '确认重启？',
      body: '将执行 sync; systemctl reboot。\n\n串口连接会断开；等待约 30–60 秒后可在面板中重新连接。',
      confirm: true,
      command: 'sync; systemctl reboot',
      confirmText: '重启',
    },
    cancel: { title: '取消定时关机', body: '将执行 shutdown -c 取消已经计划的关机。', confirm: false, command: 'shutdown -c' },
  };
  const spec = specs[action];
  if (!spec) return;
  if (spec.confirm) {
    const ok = await openConfirm({
      kicker: 'POWER ACTION',
      title: spec.title,
      body: spec.body,
      confirmText: spec.confirmText,
      danger: true,
    });
    if (!ok) return;
  }
  const tab = getActiveTerminalTab();
  if (!tab) return;
  state.terminalBusy = true;
  state.terminalBusyKind = 'power';
  state.terminalBusyTabId = tab.id;
  tab.running = true;
  renderTerminalTabs();
  updateTerminalControls();
  try {
    const response = await fetch('/api/power', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, confirm: Boolean(spec.confirm) }),
    });
    const data = await response.json();
    if (!response.ok || data.ok === false) {
      appendTerminalOutput(data.error || `电源操作失败（HTTP ${response.status}）`, '', true, tab);
      showToast(data.error || '电源操作未执行', 'error');
    } else {
      appendTerminalCommand(data.command || spec.command, tab);
      if (data.disconnected) {
        appendTerminalOutput(data.output || '', '', false, tab);
        appendTerminalLine(`<span class="term-output">${esc(data.message || '电源命令已发送，串口连接已关闭')}</span>`, 'term-meta', tab);
        showToast(data.message || '电源命令已发送');
      } else {
        const meta = data.exit_code === undefined
          ? ''
          : `rc=${data.exit_code} · ${fmtDuration(data.duration_ms)}`;
        appendTerminalOutput(data.output || '(no output)', meta, false, tab);
      }
    }
  } catch (error) {
    appendTerminalOutput(String(error), '', true, tab);
  } finally {
    tab.running = false;
    state.terminalBusy = false;
    state.terminalBusyKind = null;
    state.terminalBusyTabId = null;
    state.interrupting = false;
    renderTerminalTabs();
    updateTerminalControls();
    await fetchEvents();
    await refreshStatus();
    if (state.activeTerminalTab === tab.id) $('#commandInput')?.focus();
  }
}

function bindTerminal() {
  initializeTerminal();
  const form = $('#commandForm');
  const input = $('#commandInput');
  if (!form || !input) return;
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const value = input.value;
    input.value = '';
    executeCommand(value);
  });
  input.addEventListener('keydown', (event) => {
    const tab = getActiveTerminalTab();
    if (!tab) return;
    if (event.key === 'ArrowUp') {
      event.preventDefault();
      if (!tab.history.length) return;
      if (tab.historyIndex < 0) tab.historyIndex = tab.history.length;
      tab.historyIndex = Math.max(0, tab.historyIndex - 1);
      input.value = tab.history[tab.historyIndex] || '';
    } else if (event.key === 'ArrowDown') {
      event.preventDefault();
      tab.historyIndex = Math.min(tab.history.length, tab.historyIndex + 1);
      input.value = tab.history[tab.historyIndex] || '';
    }
  });
  $$('#quickCommands button').forEach((button) => {
    button.addEventListener('click', () => executeCommand(button.dataset.command));
  });
  const clear = $('#clearTerminal');
  if (clear) clear.addEventListener('click', clearActiveTerminal);
  const interruptBtn = $('#interruptBtn');
  if (interruptBtn) interruptBtn.addEventListener('click', interruptCommand);
  const tabs = $('#terminalTabs');
  if (tabs) {
    tabs.addEventListener('click', (event) => {
      const closeBtn = event.target.closest('[data-close-term]');
      if (closeBtn) {
        closeTerminalTab(closeBtn.dataset.closeTerm);
        return;
      }
      const tabBtn = event.target.closest('[data-term-tab]');
      if (tabBtn) {
        selectTerminalTab(tabBtn.dataset.termTab);
        return;
      }
      if (event.target.closest('[data-add-terminal]')) addTerminalTab();
    });
  }
}

function bindModeAndPower() {
  const modeCard = $('#modeCard');
  if (modeCard) {
    modeCard.addEventListener('click', (event) => {
      const button = event.target.closest('[data-mode]');
      if (button) requestMode(button.dataset.mode);
    });
  }
  $$('[data-power]').forEach((button) => {
    button.addEventListener('click', () => performPowerAction(button.dataset.power));
  });
}

function getSshTab(id) {
  return state.sshTabs.find((tab) => tab.id === id) || null;
}

function getActiveSshTab() {
  return getSshTab(state.activeSshTab);
}

function renderSshTabs() {
  const container = $('#sshTerminalTabs');
  if (!container) return;
  const tabs = state.sshTabs.map((tab) => {
    const active = tab.id === state.activeSshTab;
    return `<div class="term-tab-wrap ${active ? 'active' : ''} ${tab.closed ? 'closed' : ''}">
      <button class="term-tab ${active ? 'active' : ''}" type="button" data-ssh-tab="${esc(tab.id)}" role="tab" aria-selected="${active ? 'true' : 'false'}" title="${esc(tab.title)}">
        <span class="tab-state ${tab.closed ? 'closed' : ''}"></span><span>${esc(tab.title)}</span>
      </button>
      <button class="term-tab-close" type="button" data-close-ssh-tab="${esc(tab.id)}" aria-label="关闭 ${esc(tab.title)}" title="关闭 SSH 标签页">×</button>
    </div>`;
  }).join('');
  container.innerHTML = `${tabs}<button class="term-tab-add" type="button" data-add-ssh-tab aria-label="新建 SSH 终端" title="新建 SSH 终端" ${sshIsConnected() ? '' : 'disabled'}>＋</button><span class="terminal-share-note">独立 PTY · 原生交互</span>`;
}

function fitSshTab(tab) {
  if (!tab || !tab.fit || !tab.term || !tab.pane || tab.pane.hidden) return;
  if (!tab.pane.offsetParent) return;
  try {
    tab.fit.fit();
  } catch (error) {
    return;
  }
  const cols = tab.term.cols;
  const rows = tab.term.rows;
  if (cols !== tab.lastCols || rows !== tab.lastRows) {
    tab.lastCols = cols;
    tab.lastRows = rows;
    fetch('/api/ssh/resize', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session: tab.id, cols, rows }),
    }).catch(() => {});
  }
}

function fitActiveSshTab() {
  const tab = getActiveSshTab();
  if (!tab || state.terminalTransport !== 'ssh' || !sshIsConnected()) return;
  fitSshTab(tab);
}

function renderActiveSshTab(focus = false) {
  state.sshTabs.forEach((tab) => {
    if (tab.pane) tab.pane.hidden = tab.id !== state.activeSshTab;
  });
  const tab = getActiveSshTab();
  const placeholder = $('#sshTerminalPlaceholder');
  if (placeholder) placeholder.hidden = state.sshTabs.length > 0;
  if (tab && state.terminalTransport === 'ssh') {
    setTimeout(() => {
      fitSshTab(tab);
      if (focus) tab.term?.focus();
    }, 40);
  }
  updateSshQuickControls();
}

function selectSshTab(id) {
  if (!getSshTab(id)) return;
  state.activeSshTab = id;
  renderSshTabs();
  renderActiveSshTab(true);
}

function handleSshTabClosed(tab, reason) {
  if (!tab || tab.closed) return;
  tab.closed = true;
  try { tab.es?.close(); } catch (error) {}
  tab.term?.writeln(`\r\n\x1b[31m[${reason || 'SSH 终端已关闭'}]\x1b[0m`);
  renderSshTabs();
  renderActiveSshTab(false);
}

function queueSshInput(tab, text) {
  if (!tab || tab.closed || !text) return;
  tab.pending += text;
  if (!tab.sending) flushSshInput(tab);
}

async function flushSshInput(tab) {
  if (!tab || tab.closed) return;
  tab.sending = true;
  while (tab.pending && !tab.closed) {
    const text = tab.pending;
    tab.pending = '';
    const encoded = bytesToBase64(new TextEncoder().encode(text));
    try {
      const response = await fetch('/api/ssh/input', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session: tab.id, data: encoded }),
      });
      const result = await response.json();
      if (!response.ok || result.ok === false) {
        showToast(result.error || 'SSH 输入失败', 'error');
        break;
      }
    } catch (error) {
      showToast(`SSH 输入失败：${error.message}`, 'error');
      break;
    }
  }
  tab.sending = false;
  if (tab.pending && !tab.closed) flushSshInput(tab);
}

async function createSshTab() {
  if (state.sshTabs.length >= 8) {
    showToast('最多保留 8 个 SSH 终端标签页');
    return;
  }
  if (!sshIsConnected()) {
    showToast('SSH 尚未连接，请先登录', 'error');
    return;
  }
  if (!window.Terminal || !window.FitAddon?.FitAddon) {
    showToast('xterm.js 资源尚未加载', 'error');
    return;
  }
  if (state.activeTab !== 'terminal') setActiveTab('terminal');
  state.sshBootstrapDone = true;
  state.terminalTransport = 'ssh';
  state.terminalTransportInitialized = true;
  updateTerminalTransportUi();
  await new Promise((resolve) => setTimeout(resolve, 80));

  const hosts = $('#sshTerminalHosts');
  if (!hosts) return;
  const pane = document.createElement('div');
  pane.className = 'ssh-term-pane';
  hosts.appendChild(pane);
  const term = new window.Terminal({
    cursorBlink: true,
    fontFamily: '"Cascadia Mono", "JetBrains Mono", Consolas, "Courier New", monospace',
    fontSize: 13,
    lineHeight: 1.25,
    scrollback: 6000,
    theme: {
      background: '#03070c',
      foreground: '#bfd0e2',
      cursor: '#ff9a54',
      cursorAccent: '#03070c',
      selectionBackground: 'rgba(255, 122, 46, 0.30)',
      black: '#0b1018',
      red: '#ff6b7a',
      green: '#58d6b0',
      yellow: '#ffc66d',
      blue: '#6ca8ff',
      magenta: '#c3a6ff',
      cyan: '#59d6e6',
      white: '#dfe8f5',
      brightBlack: '#53647c',
      brightRed: '#ff8c96',
      brightGreen: '#7fe6c5',
      brightYellow: '#ffd98b',
      brightBlue: '#8db9ff',
      brightMagenta: '#d8c3ff',
      brightCyan: '#82e6f2',
      brightWhite: '#ffffff',
    },
  });
  const fit = new window.FitAddon.FitAddon();
  term.loadAddon(fit);
  term.open(pane);
  fit.fit();

  const cols = term.cols;
  const rows = term.rows;
  let opened;
  try {
    const response = await fetch('/api/ssh/tabs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cols, rows }),
    });
    const data = await response.json();
    if (!response.ok || data.ok === false) throw new Error(data.error || `HTTP ${response.status}`);
    opened = data;
  } catch (error) {
    term.dispose();
    pane.remove();
    showToast(`无法打开 SSH 终端：${error.message}`, 'error');
    return;
  }

  const tab = {
    id: opened.session_id,
    title: opened.title || 'SSH',
    term,
    fit,
    pane,
    es: null,
    pending: '',
    sending: false,
    closed: false,
    lastCols: cols,
    lastRows: rows,
  };
  state.sshTabs.push(tab);
  state.activeSshTab = tab.id;
  renderSshTabs();
  renderActiveSshTab(true);
  updateTerminalTransportUi();

  term.onData((text) => queueSshInput(tab, text));
  const es = new EventSource(`/api/ssh/stream?session=${encodeURIComponent(tab.id)}`);
  tab.es = es;
  es.addEventListener('output', (event) => {
    try {
      tab.term.write(base64ToBytes(event.data));
    } catch (error) {
      handleSshTabClosed(tab, 'SSH 输出解码失败');
    }
  });
  es.addEventListener('closed', (event) => {
    let reason = 'SSH 终端已关闭';
    try {
      reason = JSON.parse(event.data).reason || reason;
    } catch (error) {}
    handleSshTabClosed(tab, reason);
  });
  es.onerror = () => {
    if (tab.closed) return;
    try { es.close(); } catch (error) {}
    handleSshTabClosed(tab, 'SSH 输出流已断开');
  };
}

function clearActiveSshTab() {
  const tab = getActiveSshTab();
  if (!tab) return;
  try { tab.term.clear(); } catch (error) {}
  tab.term.focus();
}

function closeSshTab(id) {
  const tab = getSshTab(id);
  if (!tab) return;
  tab.closed = true;
  try { tab.es?.close(); } catch (error) {}
  try { tab.term?.dispose(); } catch (error) {}
  tab.pane?.remove();
  state.sshTabs = state.sshTabs.filter((item) => item.id !== id);
  if (state.activeSshTab === id) {
    state.activeSshTab = state.sshTabs.length ? state.sshTabs[state.sshTabs.length - 1].id : null;
  }
  fetch('/api/ssh/close', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session: id }),
  }).catch(() => {});
  renderSshTabs();
  renderActiveSshTab(true);
}

function closeAllSshTabsLocal() {
  state.sshTabs.forEach((tab) => {
    tab.closed = true;
    try { tab.es?.close(); } catch (error) {}
    try { tab.term?.dispose(); } catch (error) {}
    tab.pane?.remove();
  });
  state.sshTabs = [];
  state.activeSshTab = null;
  renderSshTabs();
  renderActiveSshTab(false);
}

function sendSshQuick(action, command) {
  const tab = getActiveSshTab();
  if (!tab || tab.closed) {
    showToast('没有可用的 SSH 终端', 'error');
    return;
  }
  if (action === 'ctrl-c') {
    queueSshInput(tab, '\x03');
  } else if (command) {
    queueSshInput(tab, `${command}\r`);
  }
  tab.term.focus();
}

function bindSshTerminal() {
  const tabs = $('#sshTerminalTabs');
  if (tabs) {
    tabs.addEventListener('click', (event) => {
      const closeBtn = event.target.closest('[data-close-ssh-tab]');
      if (closeBtn) {
        closeSshTab(closeBtn.dataset.closeSshTab);
        return;
      }
      const tabBtn = event.target.closest('[data-ssh-tab]');
      if (tabBtn) {
        selectSshTab(tabBtn.dataset.sshTab);
        return;
      }
      if (event.target.closest('[data-add-ssh-tab]')) createSshTab();
    });
  }
  const quick = $('#sshQuickCommands');
  if (quick) {
    quick.addEventListener('click', (event) => {
      const button = event.target.closest('[data-ssh-command], [data-ssh-action]');
      if (!button) return;
      sendSshQuick(button.dataset.sshAction || '', button.dataset.sshCommand || '');
    });
  }
  const clear = $('#sshClearTerminal');
  if (clear) clear.addEventListener('click', clearActiveSshTab);
  window.addEventListener('resize', debounce(fitActiveSshTab, 130));
  const switchBar = document.querySelector('.terminal-switch-bar');
  if (switchBar) {
    switchBar.addEventListener('click', (event) => {
      const button = event.target.closest('[data-terminal-transport]');
      if (button) setTerminalTransport(button.dataset.terminalTransport);
    });
  }
}

async function connectSshFromForm(event) {
  event.preventDefault();
  if (state.sshConnecting) return;
  if (!isOperatorMode()) {
    showToast('请先切换到管理员模式后再使用 SSH 交互终端', 'error');
    return;
  }
  if (state.status?.ssh?.state === 'connected') return;
  const host = $('#sshHostInput')?.value.trim() || '';
  const port = Number($('#sshPortInput')?.value || 22);
  const username = $('#sshUserInput')?.value.trim() || '';
  const password = $('#sshPasswordInput')?.value || '';
  if (!host || !username || !password) {
    showToast('请填写 SSH 主机、用户名和密码', 'error');
    return;
  }
  state.sshConnecting = true;
  updateSshUi(state.status);
  try {
    const response = await fetch('/api/ssh/connect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ host, port, username, password }),
    });
    const data = await response.json();
    if (!response.ok) {
      if (data.status) applyStatus(data.status);
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    const passwordInput = $('#sshPasswordInput');
    if (passwordInput) passwordInput.value = '';
    state.sshBootstrapDone = true;
    state.terminalTransport = 'ssh';
    state.terminalTransportInitialized = true;
    applyStatus(data);
    setConnectionTab('ssh');
    setActiveTab('terminal');
    showToast('SSH 登录成功，正在打开原生终端');
    if (!state.sshTabs.length) await createSshTab();
  } catch (error) {
    showToast(`SSH 登录失败：${error.message}`, 'error');
  } finally {
    state.sshConnecting = false;
    updateSshUi(state.status);
  }
}

function bindConnectionTabs() {
  const card = $('#connectionCard');
  if (!card) return;
  card.addEventListener('click', (event) => {
    const button = event.target.closest('[data-conn-tab]');
    if (button) setConnectionTab(button.dataset.connTab);
  });
}

function bindSshConnection() {
  const form = $('#sshForm');
  if (form) form.addEventListener('submit', connectSshFromForm);
  const disconnect = $('#sshDisconnectBtn');
  if (disconnect) {
    disconnect.addEventListener('click', async () => {
      try {
        detachCameraImage();
        const response = await fetch('/api/ssh/disconnect', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: '{}',
        });
        const data = await response.json();
        closeAllSshTabsLocal();
        state.sshBootstrapDone = false;
        applyStatus(data);
        showToast('SSH 已断开');
        await fetchEvents();
      } catch (error) {
        showToast(`SSH 断开失败：${error.message}`, 'error');
      }
    });
  }
}

function bindConnection() {
  const form = $('#connectForm');
  if (!form) return;
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (state.status?.session?.state === 'connected') return;
    const button = $('#connectBtn');
    button.disabled = true;
    button.textContent = '连接中…';
    try {
      const response = await fetch('/api/connect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          port: $('#portSelect').value,
          baud: Number($('#baudInput').value || 115200),
          username: $('#userInput').value.trim() || 'root',
          password: $('#passwordInput').value,
          collect: true,
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
      $('#passwordInput').value = '';
      showToast('串口连接成功，后台巡检已开始');
      await refreshStatus(true);
    } catch (error) {
      showToast(`连接失败：${error.message}`, 'error');
      button.disabled = false;
      button.textContent = '连接';
      await refreshStatus();
    }
  });
  $('#disconnectBtn').addEventListener('click', async () => {
    try {
      await fetch('/api/disconnect', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      showToast('串口已断开');
      await fetchEvents();
      await refreshStatus();
    } catch (error) {
      showToast(`断开失败：${error.message}`, 'error');
    }
  });
}

function bindReportActions() {
  const refresh = $('#refreshReport');
  if (refresh) {
    refresh.addEventListener('click', async () => {
      if (refresh.disabled) return;
      refresh.classList.add('spinning');
      try {
        const response = await fetch('/api/report/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
        showToast('已提交后台只读巡检');
        await refreshStatus(true);
      } catch (error) {
        refresh.classList.remove('spinning');
        showToast(`巡检失败：${error.message}`, 'error');
      }
    });
  }
  const copy = $('#copySummary');
  if (copy) {
    copy.addEventListener('click', async () => {
      if (!state.report) return;
      const r = state.report;
      const lines = [
        `# Orange Pi AI Pro 8T 诊断摘要`,
        `生成时间: ${r.generated_at}`,
        `主机: ${r.host?.hostname} · ${r.host?.os?.pretty} · ${r.host?.arch} · kernel ${r.host?.kernel}`,
        `NPU: ${r.npu?.product} / ${r.npu?.name} · Health=${r.npu?.health} · Temp=${r.npu?.temp}C · FW=${r.npu?.firmware}`,
        `CANN: ${r.npu?.cann?.version} (${r.npu?.cann?.inner}) · Driver: ${r.npu?.driver?.version}`,
        'NPU 实测: 9 项通过（含 FP16 小型 CNN）；FP32 MaxPool 不支持，ResNet18 未完成；Health Alarm 未消失',
        'APT: 索引刷新成功（0 错误）；未安装/升级包',
        `巡检: 只读；当前操作台: ${isOperatorMode() ? '管理员模式' : '只读模式'}`,
        '',
        ...((r.findings || []).map((f) => `- [${f.severity}] ${f.title}\n  ${f.detail}\n  下一步: ${f.next}`)),
      ];
      try {
        await navigator.clipboard.writeText(lines.join('\n'));
        showToast('诊断摘要已复制到剪贴板');
      } catch (error) {
        showToast('复制失败，浏览器拒绝访问剪贴板', 'error');
      }
    });
  }
}

function renderWifiList() {
  const list = $('#wifiList');
  if (!list) return;
  if (!state.wifiNetworks.length) {
    list.innerHTML = '<div class="empty-state">点击“扫描 WiFi”查看附近网络</div>';
    return;
  }
  list.innerHTML = state.wifiNetworks.map((network) => {
    const selected = network.ssid === state.wifiSelectedSsid;
    const security = network.open ? '开放' : network.security;
    return `<button class="wifi-row ${selected ? 'selected' : ''}" type="button" data-wifi-ssid="${esc(network.ssid)}">
      <span class="wifi-ssid">${esc(network.ssid)}</span>
      ${network.active ? '<span class="wifi-active">当前</span>' : ''}
      <span class="wifi-signal">${Number(network.signal || 0)}%</span>
      <span class="wifi-security ${network.open ? 'wifi-open' : ''}">${esc(security)}</span>
    </button>`;
  }).join('');
}

function updateWifiSelection() {
  const network = state.wifiNetworks.find((item) => item.ssid === state.wifiSelectedSsid) || null;
  const label = $('#wifiSelectedSsid');
  if (label) label.textContent = network ? network.ssid : '未选择';
  const password = $('#wifiPasswordInput');
  if (password) {
    if (!network) password.placeholder = '请先选择网络';
    else if (network.open) {
      password.value = '';
      password.placeholder = '开放网络无需密码';
    } else {
      password.placeholder = '输入 WiFi 密码';
    }
  }
  renderWifiList();
  updatePeripheralUi();
}

async function scanWifi() {
  if (!serialIsConnected()) {
    showToast('WiFi 扫描需要串口连接', 'error');
    return;
  }
  if (state.wifiScanning) return;
  state.wifiScanning = true;
  const result = $('#wifiResult');
  if (result) result.textContent = '正在扫描附近 WiFi（nmcli --rescan yes）…';
  updatePeripheralUi();
  try {
    const response = await fetch('/api/wifi/scan', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    const data = await response.json();
    if (!response.ok || data.ok === false) throw new Error(data.error || `HTTP ${response.status}`);
    state.wifiNetworks = data.networks || [];
    state.wifiCurrent = data.current || '';
    if (!state.wifiNetworks.some((item) => item.ssid === state.wifiSelectedSsid)) {
      state.wifiSelectedSsid = '';
    }
    const current = $('#wifiCurrent');
    if (current) current.textContent = state.wifiCurrent ? `当前：${state.wifiCurrent}` : '未连接 WiFi';
    if (result) result.textContent = data.output || '扫描完成';
    updateWifiSelection();
    showToast(`扫描完成：${state.wifiNetworks.length} 个网络`);
  } catch (error) {
    if (result) result.textContent = String(error.message || error);
    showToast(`WiFi 扫描失败：${error.message}`, 'error');
  } finally {
    state.wifiScanning = false;
    updatePeripheralUi();
  }
}

async function connectSelectedWifi(event) {
  event.preventDefault();
  if (!isOperatorMode()) {
    showToast('请先切换到管理员模式后再连接 WiFi', 'error');
    return;
  }
  if (!serialIsConnected()) {
    showToast('WiFi 连接需要串口连接', 'error');
    return;
  }
  const network = state.wifiNetworks.find((item) => item.ssid === state.wifiSelectedSsid);
  if (!network) {
    showToast('请先扫描并选择一个 WiFi', 'error');
    return;
  }
  const passwordInput = $('#wifiPasswordInput');
  const password = passwordInput?.value || '';
  if (!network.open && !password) {
    showToast('该网络已加密，请输入密码', 'error');
    return;
  }
  if (state.wifiConnecting) return;
  state.wifiConnecting = true;
  const result = $('#wifiResult');
  if (result) result.textContent = `正在连接 ${network.ssid}…`;
  updatePeripheralUi();
  try {
    const response = await fetch('/api/wifi/connect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ssid: network.ssid, password }),
    });
    const data = await response.json();
    if (passwordInput) passwordInput.value = '';
    if (!response.ok || data.ok === false) throw new Error(data.error || (data.output && data.output.trim()) || `HTTP ${response.status}`);
    state.wifiCurrent = network.ssid;
    const current = $('#wifiCurrent');
    if (current) current.textContent = `当前：${network.ssid}`;
    if (result) result.textContent = data.output || `已连接 ${network.ssid}`;
    showToast(`WiFi 已连接：${network.ssid}`);
    await scanWifi();
  } catch (error) {
    if (result) result.textContent = String(error.message || error);
    showToast(`WiFi 连接失败：${error.message}`, 'error');
  } finally {
    state.wifiConnecting = false;
    updatePeripheralUi();
  }
}

function updateFanUi() {
  const data = state.fanState;
  const modeLabel = data?.mode === 'manual' ? '手动' : data?.mode === 'auto' ? '自动' : '—';
  const duty = Number.isFinite(Number(data?.duty)) ? Number(data.duty) : null;
  const current = $('#fanCurrent');
  if (current) current.textContent = data && data.ok && modeLabel !== '—' ? `${modeLabel} · ${duty ?? '—'}%` : '等待读取';
  const modeValue = $('#fanModeValue');
  if (modeValue) modeValue.textContent = modeLabel;
  const dutyValue = $('#fanDutyValue');
  if (dutyValue) dutyValue.textContent = duty === null ? '—' : `${duty}%`;
  const transport = $('#fanTransport');
  if (transport) transport.textContent = data?.transport === 'ssh' ? 'SSH' : data?.transport === 'serial' ? '串口' : '—';
  const range = $('#fanDutyRange');
  if (range && duty !== null) range.value = String(duty);
  const out = $('#fanDutyOutput');
  if (out) out.textContent = range ? `${range.value}%` : '—';
  updatePeripheralUi();
}

async function refreshFanState(silent = false) {
  if (state.fanBusy) return;
  if (!serialIsConnected() && !sshIsConnected()) {
    if (!silent) showToast('请先连接串口或 SSH', 'error');
    return;
  }
  state.fanBusy = true;
  updatePeripheralUi();
  try {
    const response = await fetch('/api/fan/query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    const data = await response.json();
    const result = $('#fanResult');
    if (!response.ok || data.ok === false) throw new Error(data.error || `HTTP ${response.status}`);
    state.fanState = data;
    if (result) result.textContent = data.output || '—';
    updateFanUi();
  } catch (error) {
    state.fanState = null;
    const result = $('#fanResult');
    if (result) result.textContent = String(error.message || error);
    if (!silent) showToast(`读取风扇状态失败：${error.message}`, 'error');
    updateFanUi();
  } finally {
    state.fanBusy = false;
    updatePeripheralUi();
  }
}

async function setFanMode(mode) {
  if (!isOperatorMode()) {
    showToast('请先切换到管理员模式后再修改风扇', 'error');
    return;
  }
  if (state.fanBusy) return;
  state.fanBusy = true;
  updatePeripheralUi();
  try {
    const response = await fetch('/api/fan/mode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode }),
    });
    const data = await response.json();
    const result = $('#fanResult');
    if (!response.ok || data.ok === false) throw new Error(data.error || `HTTP ${response.status}`);
    state.fanState = data;
    if (result) result.textContent = data.set_output || data.output || '—';
    updateFanUi();
    showToast(mode === 0 ? '风扇已切换为手动 PWM' : '风扇已切换为自动调速');
  } catch (error) {
    showToast(`风扇模式修改失败：${error.message}`, 'error');
    const result = $('#fanResult');
    if (result) result.textContent = String(error.message || error);
  } finally {
    state.fanBusy = false;
    updatePeripheralUi();
  }
}

async function setFanDuty(duty) {
  if (!isOperatorMode()) {
    showToast('请先切换到管理员模式后再修改风扇', 'error');
    return;
  }
  if (state.fanBusy) return;
  if (state.fanState?.mode && state.fanState.mode !== 'manual') {
    showToast('请先切换为手动 PWM 模式', 'error');
    return;
  }
  state.fanBusy = true;
  updatePeripheralUi();
  try {
    const response = await fetch('/api/fan/duty', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ duty }),
    });
    const data = await response.json();
    const result = $('#fanResult');
    if (!response.ok || data.ok === false) throw new Error(data.error || `HTTP ${response.status}`);
    state.fanState = data;
    if (result) result.textContent = data.set_output || data.output || '—';
    updateFanUi();
    showToast(`风扇占空比已设置为 ${duty}%`);
  } catch (error) {
    showToast(`风扇占空比修改失败：${error.message}`, 'error');
    const result = $('#fanResult');
    if (result) result.textContent = String(error.message || error);
  } finally {
    state.fanBusy = false;
    updatePeripheralUi();
  }
}

function updatePeripheralUi() {
  const serialConnected = serialIsConnected();
  const operator = isOperatorMode();
  const anyConnected = serialConnected || sshIsConnected();
  const collecting = Boolean(state.status?.collecting);
  const serialChip = $('#peripheralSerialChip');
  if (serialChip) serialChip.textContent = serialConnected ? '串口在线' : '串口离线';
  const modeChip = $('#peripheralModeChip');
  if (modeChip) {
    modeChip.textContent = operator ? '管理员模式' : '只读模式';
    modeChip.classList.toggle('admin', operator);
  }
  const wifiNote = $('#wifiSerialNote');
  if (wifiNote) wifiNote.textContent = serialConnected ? '串口在线 · 扫描/连接走 wlan0' : '需要串口连接';
  const scan = $('#wifiScanBtn');
  if (scan) {
    scan.disabled = !serialConnected || state.wifiScanning || collecting;
    scan.textContent = state.wifiScanning ? '扫描中…' : '扫描 WiFi';
  }
  const wifiRefresh = $('#wifiRefreshBtn');
  if (wifiRefresh) wifiRefresh.disabled = !serialConnected || state.wifiScanning || collecting;
  const connect = $('#wifiConnectBtn');
  if (connect) {
    connect.disabled = !serialConnected || !state.wifiSelectedSsid || !operator || state.wifiConnecting || state.wifiScanning || collecting;
    connect.textContent = state.wifiConnecting ? '连接中…' : '连接所选 WiFi';
  }
  const wifiPassword = $('#wifiPasswordInput');
  if (wifiPassword) wifiPassword.disabled = !serialConnected || !operator || state.wifiConnecting || state.wifiScanning;
  const fanRefresh = $('#fanRefreshBtn');
  if (fanRefresh) fanRefresh.disabled = !anyConnected || state.fanBusy || collecting;
  const fanManual = $('#fanManualBtn');
  if (fanManual) fanManual.disabled = !operator || !anyConnected || state.fanBusy || collecting;
  const fanAuto = $('#fanAutoBtn');
  if (fanAuto) fanAuto.disabled = !operator || !anyConnected || state.fanBusy || collecting;
  const fanDuty = $('#fanDutyBtn');
  if (fanDuty) fanDuty.disabled = !operator || !anyConnected || state.fanBusy || collecting || state.fanState?.mode !== 'manual';
  const fanRange = $('#fanDutyRange');
  if (fanRange) fanRange.disabled = !operator || !anyConnected || state.fanBusy || collecting || state.fanState?.mode !== 'manual';
  $$('.fan-presets button').forEach((button) => {
    button.disabled = !operator || !anyConnected || state.fanBusy || collecting || state.fanState?.mode !== 'manual';
  });
}

function bindPeripheralPage() {
  const scan = $('#wifiScanBtn');
  if (scan) scan.addEventListener('click', scanWifi);
  const refresh = $('#wifiRefreshBtn');
  if (refresh) refresh.addEventListener('click', scanWifi);
  const list = $('#wifiList');
  if (list) {
    list.addEventListener('click', (event) => {
      const row = event.target.closest('[data-wifi-ssid]');
      if (!row) return;
      state.wifiSelectedSsid = row.dataset.wifiSsid || '';
      updateWifiSelection();
    });
  }
  const form = $('#wifiConnectForm');
  if (form) form.addEventListener('submit', connectSelectedWifi);
  const fanRefresh = $('#fanRefreshBtn');
  if (fanRefresh) fanRefresh.addEventListener('click', () => refreshFanState(false));
  const manual = $('#fanManualBtn');
  if (manual) manual.addEventListener('click', () => setFanMode(0));
  const auto = $('#fanAutoBtn');
  if (auto) auto.addEventListener('click', () => setFanMode(1));
  const range = $('#fanDutyRange');
  const output = $('#fanDutyOutput');
  if (range) {
    range.addEventListener('input', () => {
      if (output) output.textContent = `${range.value}%`;
    });
  }
  const apply = $('#fanDutyBtn');
  if (apply) apply.addEventListener('click', () => { if (range) setFanDuty(Number(range.value)); });
  $$('.fan-presets button').forEach((button) => {
    button.addEventListener('click', () => {
      if (range) {
        range.value = button.dataset.fanDuty || '60';
        if (output) output.textContent = `${range.value}%`;
      }
      setFanDuty(Number(button.dataset.fanDuty || 60));
    });
  });
}

async function loadPeripheralPage() {
  updatePeripheralUi();
  if (serialIsConnected() || sshIsConnected()) {
    await refreshFanState(true);
  }
}

function bindCameraPage() {
  const startBtn = $('#cameraStartBtn');
  const stopBtn = $('#cameraStopBtn');
  const rotate = $('#cameraRotateToggle');
  const snapshot = $('#cameraSnapshotBtn');
  if (rotate) {
    rotate.checked = state.cameraRotate;
    rotate.addEventListener('change', () => {
      state.cameraRotate = rotate.checked;
      updateCameraUi();
    });
  }
  if (startBtn) {
    startBtn.addEventListener('click', async () => {
      if (state.cameraBusy) return;
      state.cameraBusy = true;
      updateCameraUi();
      try {
        const response = await fetch('/api/camera/start', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ fps: 15 }),
        });
        const data = await response.json();
        if (!response.ok || !data.ok) throw new Error(data.error || `HTTP ${response.status}`);
        showToast(data.camera?.state === 'streaming' ? '摄像头实时画面已连接' : '摄像头正在启动…');
      } catch (error) {
        showToast(`摄像头启动失败：${error.message}`, 'error');
      } finally {
        state.cameraBusy = false;
        await refreshStatus();
        updateCameraUi();
      }
    });
  }
  if (stopBtn) {
    stopBtn.addEventListener('click', async () => {
      if (state.cameraBusy) return;
      state.cameraBusy = true;
      updateCameraUi();
      try {
        const response = await fetch('/api/camera/stop', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: '{}',
        });
        const data = await response.json();
        if (!response.ok || !data.ok) throw new Error(data.error || `HTTP ${response.status}`);
        $('#cameraStreamImg')?.removeAttribute('src');
        state.cameraImageAttached = false;
        showToast('摄像头实时流已停止');
      } catch (error) {
        showToast(`停止摄像头失败：${error.message}`, 'error');
      } finally {
        state.cameraBusy = false;
        await refreshStatus();
        updateCameraUi();
      }
    });
  }
  if (snapshot) {
    snapshot.addEventListener('click', () => {
      const link = document.createElement('a');
      link.href = `/api/camera/frame.jpg?ts=${Date.now()}`;
      link.download = 'orangepi-camera1.jpg';
      document.body.appendChild(link);
      link.click();
      link.remove();
      showToast('当前帧已保存');
    });
  }
}

async function start() {
  handleNavigation();
  bindModal();
  bindConnectionTabs();
  bindConnection();
  bindSshConnection();
  bindTerminal();
  bindSshTerminal();
  bindModeAndPower();
  bindReportActions();
  bindPeripheralPage();
  bindCameraPage();
  window.addEventListener('beforeunload', () => {
    if (state.pollTimer) clearInterval(state.pollTimer);
  });
  await refreshStatus(true);
  state.pollTimer = setInterval(async () => {
    await refreshStatus(false);
    await fetchEvents();
  }, 1400);
}

start();
