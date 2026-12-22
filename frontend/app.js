/**
 * Process Lifecycle & CPU Scheduling Simulator — frontend controller.
 * Talks to the Flask API in /backend/app.py.
 */
'use strict';

/* ── Constants ─────────────────────────────────────────────── */
const API_BASE = (location.protocol === 'file:' ? 'http://localhost:5000' : '') + '/api';

const STATE_HEX = {
  FUTURE: '#64748b',
  NEW: '#60a5fa',
  READY: '#fbbf24',
  RUNNING: '#34d399',
  WAITING: '#fb923c',
  SUSPENDED: '#c084fc',
  TERMINATED: '#fb7185',
  DISPATCHING: '#facc15',
};

const STATE_NAMES = ['FUTURE', 'NEW', 'READY', 'RUNNING', 'WAITING', 'SUSPENDED', 'TERMINATED'];

const GANTT_UNIT = 22;
const GANTT_LABEL_W = 88;
const GANTT_PAD = 6;
const LOG_LIMIT = 300;

const ACTION_LABELS = {
  kill: '✖ Kill',
  suspend: '⏸ Suspend',
  resume: '▶ Resume',
  preempt: '⏭ Preempt',
  wait: '⏳ Wait',
};
const WAIT_TICKS = 3;

/* ── Runtime state ─────────────────────────────────────────── */
let sim = null;                 // latest snapshot
let playTimer = null;
let speedMs = 800;
let inflight = false;           // serialises step/action requests
let summaryDismissed = false;
let lastGanttTime = -1;
let logSeen = new Set();
let logClearedThrough = null;   // {time, message} baseline after "Clear"
const animatedDots = new Set();

const $ = (id) => document.getElementById(id);

/* ── Small helpers ─────────────────────────────────────────── */
function esc(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function colorSafe(value, fallback = '#64748b') {
  return /^#[0-9a-fA-F]{3,8}$/.test(String(value || '')) ? value : fallback;
}

function hexToRgba(hex, alpha) {
  const clean = colorSafe(hex).replace('#', '');
  const full = clean.length === 3 ? clean.split('').map((c) => c + c).join('') : clean;
  const r = parseInt(full.slice(0, 2), 16);
  const g = parseInt(full.slice(2, 4), 16);
  const b = parseInt(full.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function fmtNum(value, decimals = 2) {
  if (value === null || value === undefined || value === '') return '—';
  const n = Number(value);
  if (!Number.isFinite(n)) return '—';
  return Number.isInteger(n) ? String(n) : n.toFixed(decimals);
}

function fmtInt(value) {
  if (value === null || value === undefined || value === '') return '—';
  const n = Number(value);
  return Number.isFinite(n) ? String(Math.round(n)) : '—';
}

function clampInt(raw, min, max) {
  const n = parseInt(raw, 10);
  if (!Number.isFinite(n) || n < min || n > max) return null;
  return n;
}

function debounce(fn, ms) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
}

/* ── Toasts ────────────────────────────────────────────────── */
const TOAST_ICONS = { error: '⛔', success: '✅', info: 'ℹ️', warning: '⚠️' };

function toast(message, type = 'info') {
  const container = $('toast-container');
  if (!container) return;

  const node = document.createElement('div');
  node.className = `toast ${type}`;
  node.innerHTML = `<span class="toast-icon">${TOAST_ICONS[type] || TOAST_ICONS.info}</span>
                    <span class="toast-body">${esc(message)}</span>`;
  container.appendChild(node);

  const dismiss = () => {
    if (!node.parentNode) return;
    node.classList.add('exiting');
    setTimeout(() => node.remove(), 240);
  };
  const timer = setTimeout(dismiss, 4200);
  node.addEventListener('click', () => {
    clearTimeout(timer);
    dismiss();
  });

  while (container.children.length > 4) container.firstElementChild.remove();
}

/* ── Connection badge ──────────────────────────────────────── */
function setConn(status) {
  const badge = $('conn-status');
  if (!badge) return;
  badge.className = `conn-status ${status}`;
  const label = badge.querySelector('.conn-label');
  if (label) {
    label.textContent =
      status === 'online' ? 'connected' : status === 'offline' ? 'offline' : 'working…';
  }
}

/* ── API layer ─────────────────────────────────────────────── */
async function api(path, options = {}, btn = null) {
  if (btn) {
    btn.dataset.origText = btn.textContent;
    btn.disabled = true;
  }

  try {
    const opts = { ...options };
    if (opts.body && !(opts.body instanceof FormData)) {
      opts.headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
    }
    const res = await fetch(API_BASE + path, opts);

    let data = null;
    try {
      data = await res.json();
    } catch (err) {
      data = null;
    }

    if (!res.ok) {
      setConn('online');
      toast((data && data.error) || `Request failed (HTTP ${res.status})`, 'error');
      return null;
    }

    setConn('online');
    return data;
  } catch (err) {
    setConn('offline');
    toast('Cannot reach the backend. Is the Flask server running on port 5000?', 'error');
    return null;
  } finally {
    if (btn) {
      btn.disabled = false;
      if (btn.dataset.origText) btn.textContent = btn.dataset.origText;
    }
  }
}

function post(path, body = {}, btn = null) {
  return api(path, { method: 'POST', body: JSON.stringify(body) }, btn);
}

/* ── Master render ─────────────────────────────────────────── */
function renderAll(snapshot) {
  if (!snapshot) return;
  sim = snapshot;

  renderScenario(snapshot);
  renderHeader(snapshot);
  renderAlerts(snapshot);
  renderStateDiagram(snapshot);
  renderGantt(snapshot);
  renderReadyQueue(snapshot);
  renderMemory(snapshot);
  renderMetrics(snapshot);
  renderProcessTable(snapshot);
  renderWorkbook(snapshot.workbook);
  renderEventLog(snapshot);
  renderConfig(snapshot);
  handlePhase(snapshot);
}

/* ── Header & workload ─────────────────────────────────────── */
function renderScenario(s) {
  const titleEl = $('scenario-title');
  const blurbEl = $('scenario-blurb');
  if (titleEl) titleEl.textContent = s.scenario ? s.scenario.title : 'Custom workload';
  if (blurbEl) blurbEl.textContent = s.scenario ? s.scenario.blurb : '';
}

function renderHeader(s) {
  const timeEl = $('time-display');
  const phaseEl = $('phase-display');
  const headlineEl = $('headline');

  if (timeEl) timeEl.textContent = `t = ${fmtInt(s.time)}`;
  if (phaseEl) {
    const phase = String(s.phase || 'live').toLowerCase();
    phaseEl.textContent = phase.toUpperCase();
    phaseEl.className = `phase-badge phase-${phase}`;
  }
  if (headlineEl) headlineEl.textContent = s.headline || 'Press Step or Play to start the clock.';
}

/* ── Alerts ────────────────────────────────────────────────── */
function setAlert(id, msgId, show, text) {
  const box = $(id);
  const msg = $(msgId);
  if (!box || !msg) return;
  box.hidden = !show;
  msg.textContent = show ? text : '';
}

function renderAlerts(s) {
  const alerts = s.alerts || {};

  setAlert('alert-convoy', 'alert-convoy-msg', !!alerts.convoy, alerts.convoyText || '');
  setAlert(
    'alert-starvation',
    'alert-starvation-msg',
    Array.isArray(alerts.starving) && alerts.starving.length > 0,
    alerts.starvationText || ''
  );
  setAlert('alert-admission', 'alert-admission-msg', !!s.admissionBlocked, s.admissionText || '');
  setAlert('alert-stall', 'alert-stall-msg', s.phase === 'stalled', s.stallReason || '');
}

/* ── State diagram ─────────────────────────────────────────── */
function renderStateDiagram(s) {
  const q = s.queues || {};
  const counts = {
    FUTURE: (q.future || []).length,
    NEW: (q.new || []).length,
    READY: (q.ready || []).length,
    RUNNING: (q.running ? 1 : 0) + (q.dispatching ? 1 : 0),
    WAITING: (q.waiting || []).length,
    SUSPENDED: (q.suspended || []).length,
    TERMINATED: (q.terminated || []).length,
  };

  for (const name of STATE_NAMES) {
    const countEl = $(`count-${name}`);
    if (countEl) countEl.textContent = counts[name];
    const group = $(`state-${name}`);
    if (group) group.classList.toggle('has-items', counts[name] > 0);
  }

  const transitions = s.transitions || [];
  transitions.forEach((tr, index) => {
    const key = `${s.time}|${tr.from}|${tr.to}|${tr.pid}|${index}`;
    if (animatedDots.has(key)) return;
    animatedDots.add(key);
    if (animatedDots.size > 800) animatedDots.clear();

    animateTransition(tr);
  });
}

function animateTransition(tr) {
  const group = $(`trans-${tr.from}-${tr.to}`);
  const path = $(`path-${tr.from}-${tr.to}`);
  const layer = $('transition-dots');
  if (!group || !path || !layer) return;

  group.classList.add('active');
  setTimeout(() => group.classList.remove('active'), 750);

  for (const name of [tr.from, tr.to]) {
    const node = $(`state-${name}`);
    if (!node) continue;
    node.classList.add('flash');
    setTimeout(() => node.classList.remove('flash'), 600);
  }

  const NS = 'http://www.w3.org/2000/svg';
  const color = STATE_HEX[tr.to] || '#e2e8f0';

  const dot = document.createElementNS(NS, 'circle');
  dot.setAttribute('r', '4.5');
  dot.setAttribute('fill', color);
  dot.setAttribute('stroke', '#ffffff');
  dot.setAttribute('stroke-width', '1');

  const motion = document.createElementNS(NS, 'animateMotion');
  motion.setAttribute('dur', '0.7s');
  motion.setAttribute('fill', 'freeze');

  const mpath = document.createElementNS(NS, 'mpath');
  mpath.setAttribute('href', `#${path.id}`);
  motion.appendChild(mpath);
  dot.appendChild(motion);
  layer.appendChild(dot);

  motion.addEventListener('endEvent', () => dot.remove());
  setTimeout(() => dot.remove(), 900);
}

/* ── Gantt ─────────────────────────────────────────────────── */
function pickTickStep(maxTime) {
  if (maxTime <= 24) return 2;
  if (maxTime <= 60) return 5;
  if (maxTime <= 150) return 10;
  if (maxTime <= 400) return 25;
  return 50;
}

function ganttSegment(left, width, extraClass, style, title, label) {
  return `<div class="g-seg ${extraClass}" style="left:${left}px;width:${width}px;${style}"
               title="${esc(title)}">${label ? `<span class="g-seg-label">${esc(label)}</span>` : ''}</div>`;
}

function renderGantt(s) {
  const wrap = $('gantt-scroll-wrapper');
  const container = $('gantt-container');
  if (!wrap || !container) return;

  const gantt = s.gantt || [];
  const lanes = s.lanes || [];
  const hasData = gantt.length > 0 || lanes.some((l) => (l.segments || []).length > 0);

  if (!hasData) {
    container.innerHTML = '<div class="gantt-placeholder">Run the simulation to see the timeline.</div>';
    return;
  }

  let maxTime = Math.max(s.time || 0, 1);
  for (const seg of gantt) maxTime = Math.max(maxTime, seg.end || 0);
  for (const lane of lanes) {
    for (const seg of lane.segments || []) maxTime = Math.max(maxTime, seg.end || 0);
  }
  maxTime += 1;

  const trackWidth = Math.max(maxTime * GANTT_UNIT, 240);
  const parts = [];

  // CPU row
  parts.push('<div class="g-row g-row-cpu"><div class="g-label">CPU</div>');
  parts.push(`<div class="g-track" style="width:${trackWidth}px">`);
  for (const seg of gantt) {
    const left = (seg.start || 0) * GANTT_UNIT;
    const width = Math.max(((seg.end || 0) - (seg.start || 0)) * GANTT_UNIT - 1, 2);
    if (seg.kind === 'idle') {
      parts.push(ganttSegment(left, width, 'kind-idle', '', `idle ${seg.start}–${seg.end}`, ''));
    } else if (seg.kind === 'overhead') {
      parts.push(ganttSegment(left, width, 'kind-overhead', '', `context switch ${seg.start}–${seg.end}`, width > 18 ? 'CS' : ''));
    } else {
      const bg = `background:${colorSafe(seg.color)};color:#06111f;`;
      parts.push(ganttSegment(left, width, 'state-running', bg, `${seg.pid} running ${seg.start}–${seg.end}`, seg.pid));
    }
  }
  parts.push('</div></div>');

  // Per-process lanes
  for (const lane of lanes) {
    const segments = (lane.segments || []).filter((seg) => seg.state && seg.state !== 'FUTURE');
    if (!segments.length) continue;

    const dot = `<span class="g-dot" style="background:${colorSafe(lane.color)}"></span>`;
    parts.push(`<div class="g-row"><div class="g-label" title="${esc(`${lane.pid} · ${lane.name}`)}">${dot}${esc(lane.pid)}</div>`);
    parts.push(`<div class="g-track" style="width:${trackWidth}px">`);

    for (const seg of segments) {
      const left = (seg.start || 0) * GANTT_UNIT;
      const width = Math.max(((seg.end || 0) - (seg.start || 0)) * GANTT_UNIT - 1, 2);
      const state = String(seg.state || '').toLowerCase();
      let style = '';
      if (state === 'running') style = `background:${colorSafe(lane.color)};`;
      if (state === 'future') style = 'opacity:.25;';
      parts.push(
        `<div class="g-seg state-${esc(state)}" style="left:${left}px;width:${width}px;${style}"
              title="${esc(`${lane.pid} ${seg.state} ${seg.start}–${seg.end}`)}"></div>`
      );
    }
    parts.push('</div></div>');
  }

  // Time axis
  const step = pickTickStep(maxTime);
  parts.push('<div class="g-axis"><div class="g-axis-spacer"></div>');
  parts.push(`<div class="g-axis-track" style="width:${trackWidth}px">`);
  for (let t = 0; t <= maxTime; t += step) {
    parts.push(`<div class="g-tick" style="left:${t * GANTT_UNIT}px"><span>${t}</span></div>`);
  }
  parts.push('</div></div>');

  // Playhead
  const playX = GANTT_LABEL_W + GANTT_PAD + (s.time || 0) * GANTT_UNIT;
  parts.push(`<div class="g-playhead" style="left:${playX}px"></div>`);

  container.innerHTML = parts.join('');

  const previous = lastGanttTime;
  lastGanttTime = s.time;
  if (s.time !== previous) {
    const nearEnd = wrap.scrollWidth - wrap.clientWidth - wrap.scrollLeft < 160;
    if (nearEnd || previous < 0) wrap.scrollLeft = wrap.scrollWidth;
  }
}

/* ── Ready queue ───────────────────────────────────────────── */
function renderReadyQueue(s) {
  const container = $('ready-queue');
  const note = $('ready-note');
  if (!container) return;

  const cfg = s.config || {};
  const ready = (s.queues && s.queues.ready) || [];
  const threshold = cfg.starvationThreshold || 0;

  if (note) {
    if (cfg.algorithm === 'RR') note.textContent = `Round Robin · quantum ${cfg.quantum}`;
    else if (cfg.algorithm === 'SJF') note.textContent = 'SJF · shortest burst first (non-preemptive)';
    else note.textContent = 'FCFS · first in, first out';
  }

  let ordered = ready.slice();
  if (cfg.algorithm === 'SJF') {
    ordered.sort((a, b) => (a.burst ?? 0) - (b.burst ?? 0) || a.arrival - b.arrival);
  }

  if (!ordered.length) {
    container.innerHTML = `<span class="queue-empty">${
      s.queues && s.queues.running ? 'CPU is executing — Ready queue is empty.' : 'Queue is empty.'
    }</span>`;
    return;
  }

  const html = ordered.map((p) => {
    const next = s.nextPid && p.pid === s.nextPid;
    const starved = p.starved || (threshold > 0 && p.wait >= threshold);
    const waitWarn = threshold > 0 && p.wait >= Math.max(1, Math.floor(threshold * 0.7));
    const color = colorSafe(p.color);

    return `
      <div class="process-chip${starved ? ' is-starved' : ''}${next ? ' is-next' : ''}"
           style="border-left-color:${color};background:${hexToRgba(color, 0.12)}"
           title="${esc(`${p.pid} · ${p.name} · remaining ${p.remaining} · waited ${p.wait}`)}">
        ${next ? '<span class="chip-next-tag">NEXT</span>' : ''}
        <span class="chip-pid" style="color:${color}">${esc(p.pid)}</span>
        <span class="chip-name">${esc(p.name)}</span>
        <span class="chip-stat">rem ${fmtInt(p.remaining)}</span>
        <span class="chip-stat${waitWarn ? ' chip-stat-warn' : ''}">w ${fmtInt(p.wait)}</span>
      </div>`;
  }).join('');

  container.innerHTML = html;
}

/* ── Memory map ────────────────────────────────────────────── */
function renderMemory(s) {
  const container = $('memory-map');
  if (!container) return;

  const memory = s.memory || { used: 0, degree: 0, pids: [] };
  const pids = memory.pids || [];
  const degree = Math.max(memory.degree || 0, pids.length);
  const names = new Map(((s.processes) || []).map((p) => [p.pid, p.name]));

  const used = $('memory-used');
  const degreeEl = $('memory-degree');
  if (used) used.textContent = pids.length;
  if (degreeEl) degreeEl.textContent = degree;

  const tiles = [];
  for (const slot of pids) {
    const stateClass = slot.state === 'RUNNING' || slot.state === 'DISPATCHING'
      ? 'is-running'
      : slot.state === 'WAITING'
        ? 'is-waiting'
        : '';
    tiles.push(
      `<div class="mem-slot ${stateClass}" style="background:${colorSafe(slot.color)}"
            title="${esc(`${slot.pid} · ${names.get(slot.pid) || slot.pid} · ${slot.state}`)}">${esc(slot.pid)}</div>`
    );
  }
  for (let i = pids.length; i < degree; i += 1) {
    tiles.push('<div class="mem-slot mem-free" title="Free memory slot">+</div>');
  }
  container.innerHTML = tiles.join('');

  const q = s.queues || {};
  const setCount = (id, value) => {
    const node = $(id);
    if (node) node.textContent = value;
  };
  setCount('mem-waiting', (q.waiting || []).length);
  setCount('mem-suspended', (q.suspended || []).length);
  setCount('mem-new', (q.new || []).length);
  setCount('mem-future', (q.future || []).length);
}

/* ── Metrics ───────────────────────────────────────────────── */
function renderMetrics(s) {
  const m = s.metrics || {};
  const set = (id, value) => {
    const node = $(id);
    if (node) node.textContent = value;
  };

  set('metric-cpu-util', `${fmtNum(m.utilization, 1)}%`);
  set('metric-useful-util', `${fmtNum(m.usefulUtilization, 1)}%`);
  set('metric-elapsed', fmtInt(m.elapsed));
  set('metric-throughput', fmtNum(m.throughput, 3));
  set('metric-ctx-switches', fmtInt(m.contextSwitches));
  set('metric-avg-ct', fmtNum(m.avgCompletion, 2));
  set('metric-avg-wait', fmtNum(m.avgWait, 2));
  set('metric-avg-tat', fmtNum(m.avgTurnaround, 2));
  set('metric-avg-response', fmtNum(m.avgResponse, 2));
  set('metric-idle-time', fmtInt(m.idle));
  set('metric-overhead-time', fmtInt(m.overheadTime));
  set('metric-convoy-time', fmtInt(m.convoyTime));
  set('metric-completed', fmtInt(m.completed));
  set('metric-killed', fmtInt(m.killed));
  set('metric-starved', fmtInt(m.starvedCount));
}

/* ── Process table ─────────────────────────────────────────── */
function actionButtons(p) {
  const actions = Array.isArray(p.actions) ? p.actions : [];
  return actions
    .filter((a) => ACTION_LABELS[a])
    .map(
      (a) =>
        `<button type="button" class="btn-action" data-action="${a}" data-pid="${esc(p.pid)}"
                 title="${a === 'wait' ? `wait ${WAIT_TICKS} ticks for an event` : esc(a) + ' ' + esc(p.pid)}">${ACTION_LABELS[a]}</button>`
    )
    .join('');
}

function renderProcessTable(s) {
  const tbody = $('process-table-body');
  const tfoot = $('process-table-foot');
  if (!tbody) return;

  const processes = s.processes || [];
  const m = s.metrics || {};

  if (!processes.length) {
    tbody.innerHTML = '<tr><td colspan="10" class="table-empty">No processes yet. Import a sheet or add processes.</td></tr>';
    if (tfoot) tfoot.innerHTML = '';
    return;
  }

  tbody.innerHTML = processes.map((p) => {
    const state = String(p.state || '').toLowerCase();
    const killed = p.killed ? ' row-killed' : '';
    const starved = p.starved
      ? '<span class="starv-badge" title="Waited past the starvation threshold">starved</span>'
      : '';

    return `
      <tr class="${killed.trim()}">
        <td class="pid-cell">${esc(p.pid)}</td>
        <td>
          <span class="name-cell" title="${esc(p.name)}">
            <span class="color-dot" style="background:${colorSafe(p.color)};color:${colorSafe(p.color)}"></span>
            <span>${esc(p.name)}</span>
          </span>${starved}
        </td>
        <td><span class="state-badge state-${esc(state)}" title="${p.state === 'WAITING' ? `event wait: ${fmtInt(p.waitRemaining)} tick(s) left` : ''}">${esc(p.state)}</span></td>
        <td>${fmtInt(p.arrival)}</td>
        <td>${fmtInt(p.burst)}</td>
        <td>${fmtInt(p.completion)}</td>
        <td>${fmtInt(p.turnaround)}</td>
        <td>${fmtInt(p.wt)}</td>
        <td>${fmtInt(p.response)}</td>
        <td><div class="action-btns">${actionButtons(p)}</div></td>
      </tr>`;
  }).join('');

  if (tfoot) {
    tfoot.innerHTML = `
      <tr class="avg-row">
        <td colspan="5">Average of completed processes</td>
        <td>${fmtNum(m.avgCompletion, 2)}</td>
        <td>${fmtNum(m.avgTurnaround, 2)}</td>
        <td>${fmtNum(m.avgWait, 2)}</td>
        <td>${fmtNum(m.avgResponse, 2)}</td>
        <td></td>
      </tr>`;
  }
}

/* ── Event log ─────────────────────────────────────────────── */
function resetLogView() {
  const log = $('event-log');
  if (log) log.innerHTML = '';
  logSeen.clear();
  logClearedThrough = null;
}

function renderEventLog(s) {
  const log = $('event-log');
  if (!log) return;

  const events = s.events || [];
  if (!events.length) return;

  let start = 0;
  if (logClearedThrough) {
    const idx = events.findIndex(
      (e) => e.time === logClearedThrough.time && e.message === logClearedThrough.message
    );
    if (idx >= 0) {
      start = idx + 1;
    } else {
      start = events.findIndex((e) => (e.time || 0) > (logClearedThrough.time || 0));
      if (start < 0) start = events.length;
    }
  }

  const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;

  for (let i = start; i < events.length; i += 1) {
    const ev = events[i];
    const key = `${ev.time}|${ev.kind}|${ev.message}`;
    if (logSeen.has(key)) continue;
    logSeen.add(key);

    const entry = document.createElement('div');
    entry.className = `log-entry log-${String(ev.kind || 'info').toLowerCase()}`;
    entry.innerHTML =
      `<span class="log-time">t=${esc(ev.time)}</span>` +
      `<span class="log-msg">${esc(ev.message)}</span>`;
    log.appendChild(entry);
  }

  while (log.children.length > LOG_LIMIT) log.removeChild(log.firstChild);
  if (atBottom) log.scrollTop = log.scrollHeight;
}

/* ── Config sync ───────────────────────────────────────────── */
function setInputValue(node, value) {
  if (!node || value === undefined || value === null) return;
  if (document.activeElement === node) return;
  node.value = value;
}

function renderConfig(s) {
  const cfg = s.config || {};

  document.querySelectorAll('input[name="algorithm"]').forEach((radio) => {
    radio.checked = radio.value.toUpperCase() === String(cfg.algorithm || '').toUpperCase();
  });

  const quantumGroup = $('quantum-group');
  if (quantumGroup) quantumGroup.hidden = cfg.algorithm !== 'RR';

  const qRange = $('quantum-range');
  if (qRange) {
    qRange.value = Math.min(Number(cfg.quantum) || 1, Number(qRange.max) || 50);
  }
  setInputValue($('quantum-input'), cfg.quantum);
  const qDisplay = $('quantum-display');
  if (qDisplay) qDisplay.textContent = fmtInt(cfg.quantum);

  const overheadToggle = $('overhead-toggle');
  if (overheadToggle) overheadToggle.checked = !!cfg.overheadEnabled;

  const overheadValue = $('overhead-value');
  if (overheadValue) {
    setInputValue(overheadValue, cfg.overhead);
    overheadValue.disabled = !cfg.overheadEnabled;
  }
  const overheadGroup = $('overhead-value-group');
  if (overheadGroup) overheadGroup.hidden = !cfg.overheadEnabled;

  const degreeSlider = $('degree-slider');
  if (degreeSlider) degreeSlider.value = cfg.degree;
  const degreeDisplay = $('degree-display');
  if (degreeDisplay) degreeDisplay.textContent = fmtInt(cfg.degree);

  setInputValue($('starvation-threshold'), cfg.starvationThreshold);

  const autoSwap = $('auto-swap-toggle');
  if (autoSwap) autoSwap.checked = !!cfg.autoSwap;
}

const queueConfig = debounce(async (patch) => {
  const snap = await post('/configure', patch);
  if (snap) renderAll(snap);
}, 320);

/* ── Phase / summary ───────────────────────────────────────── */
function renderSummaryGantt(s) {
  const wrap = $('summary-gantt-wrap');
  const container = $('summary-gantt');
  if (!wrap || !container) return;

  const gantt = s.gantt || [];
  const lanes = s.lanes || [];
  let total = Math.max(s.time || 0, 1);
  for (const seg of gantt) total = Math.max(total, seg.end || 0);

  const activeLanes = [];
  for (const lane of lanes) {
    const segments = (lane.segments || []).filter((seg) => seg.state && seg.state !== 'FUTURE');
    if (!segments.length) continue;
    for (const seg of segments) total = Math.max(total, seg.end || 0);
    activeLanes.push({ lane, segments });
  }

  if (!gantt.length && !activeLanes.length) {
    wrap.hidden = true;
    container.innerHTML = '';
    return;
  }

  const pct = (value) => `${(Math.max(value, 0) / total) * 100}%`;
  const parts = [];

  // CPU row
  parts.push('<div class="sg-row sg-row-cpu"><div class="sg-label">CPU</div><div class="sg-track">');
  for (const seg of gantt) {
    const start = seg.start || 0;
    const end = seg.end || 0;
    if (end <= start) continue;
    const left = pct(start);
    const width = pct(end - start);
    if (seg.kind === 'idle') {
      parts.push(`<div class="sg-seg kind-idle" style="left:${left};width:${width}" title="${esc(`idle ${start}–${end}`)}"></div>`);
    } else if (seg.kind === 'overhead') {
      parts.push(
        `<div class="sg-seg kind-overhead" style="left:${left};width:${width}" title="${esc(`context switch ${start}–${end}`)}">${
          end - start >= 1 ? '<span class="sg-seg-label">CS</span>' : ''
        }</div>`
      );
    } else {
      parts.push(
        `<div class="sg-seg state-running" style="left:${left};width:${width};background:${colorSafe(seg.color)}" title="${esc(`${seg.pid} running ${start}–${end}`)}"><span class="sg-seg-label">${esc(seg.pid)}</span></div>`
      );
    }
  }
  parts.push('</div></div>');

  // Per-process lanes
  for (const { lane, segments } of activeLanes) {
    const dot = `<span class="g-dot" style="background:${colorSafe(lane.color)}"></span>`;
    parts.push(`<div class="sg-row"><div class="sg-label" title="${esc(`${lane.pid} · ${lane.name}`)}">${dot}${esc(lane.pid)}</div><div class="sg-track">`);
    for (const seg of segments) {
      const start = seg.start || 0;
      const end = seg.end || 0;
      if (end <= start) continue;
      const state = String(seg.state || '').toLowerCase();
      const background = state === 'running' ? `background:${colorSafe(lane.color)};` : '';
      parts.push(
        `<div class="sg-seg state-${esc(state)}" style="left:${pct(start)};width:${pct(end - start)};${background}" title="${esc(`${lane.pid} ${seg.state} ${start}–${end}`)}"></div>`
      );
    }
    parts.push('</div></div>');
  }

  // Time axis
  const step = pickTickStep(total);
  parts.push('<div class="sg-axis"><div class="sg-axis-spacer"></div><div class="sg-axis-track">');
  for (let t = 0; t <= total; t += step) {
    const align = t === total && t !== 0 ? 'transform:translateX(-100%);' : '';
    parts.push(`<div class="sg-tick" style="left:${pct(t)};${align}"><span>${t}</span></div>`);
  }
  parts.push('</div></div>');

  container.innerHTML = parts.join('');
  wrap.hidden = false;
}

function handlePhase(s) {
  if (s.phase === 'finished') {
    stopPlay();
    if (!summaryDismissed) {
      summaryDismissed = true;
      showSummary(s);
    }
  } else if (s.phase === 'stalled') {
    stopPlay();
  }
}

function hideSummary() {
  const modal = $('summary-modal');
  if (modal) modal.hidden = true;
}

function showSummary(s) {
  const modal = $('summary-modal');
  if (!modal) return;

  const m = s.metrics || {};
  const rows = [
    ['Elapsed time', fmtInt(m.elapsed)],
    ['CPU utilisation (busy)', `${fmtNum(m.utilization, 1)}%`],
    ['Useful CPU utilisation', `${fmtNum(m.usefulUtilization, 1)}%`],
    ['Throughput', `${fmtNum(m.throughput, 3)} / tick`],
    ['Context switches', fmtInt(m.contextSwitches)],
    ['Idle time', fmtInt(m.idle)],
    ['Overhead time', fmtInt(m.overheadTime)],
    ['Convoy time', fmtInt(m.convoyTime)],
    ['Avg completion', fmtNum(m.avgCompletion, 2)],
    ['Avg wait (TAT − BT)', fmtNum(m.avgWait, 2)],
    ['Avg turnaround', fmtNum(m.avgTurnaround, 2)],
    ['Avg response', fmtNum(m.avgResponse, 2)],
    ['Completed', fmtInt(m.completed)],
    ['Killed', fmtInt(m.killed)],
    ['Starved', fmtInt(m.starvedCount)],
  ];

  const sub = $('summary-sub');
  if (sub) sub.textContent = s.scenario ? s.scenario.title : 'Custom workload';

  const grid = $('summary-grid');
  if (grid) {
    grid.innerHTML = rows
      .map(([label, value]) => `<div class="summary-stat"><label>${esc(label)}</label><strong>${esc(value)}</strong></div>`)
      .join('');
  }

  renderSummaryGantt(s);
  modal.hidden = false;
}

/* ── Controls ──────────────────────────────────────────────── */
async function doStep() {
  if (inflight) return;
  inflight = true;
  try {
    const snap = await post('/step');
    if (snap) renderAll(snap);
  } finally {
    inflight = false;
  }
}

function setPlayLabel(playing) {
  const btn = $('btn-play');
  if (!btn) return;
  btn.textContent = playing ? '⏸ Pause' : '▶ Play';
  btn.classList.toggle('is-playing', playing);
}

async function playTick() {
  if (inflight) return;
  if (!sim || sim.phase !== 'live') {
    stopPlay();
    return;
  }
  await doStep();
  if (!sim || sim.phase !== 'live') stopPlay();
}

function startPlay() {
  if (playTimer) return;
  if (!sim || sim.phase !== 'live') {
    toast('Nothing to play. Import a workbook or add a process first.', 'info');
    return;
  }
  playTimer = setInterval(playTick, speedMs);
  setPlayLabel(true);
  playTick();
}

function stopPlay() {
  if (playTimer) {
    clearInterval(playTimer);
    playTimer = null;
  }
  setPlayLabel(false);
}

function togglePlay() {
  if (playTimer) stopPlay();
  else startPlay();
}

async function resetRun(btn = null) {
  stopPlay();
  summaryDismissed = false;
  hideSummary();

  const snap = await post('/reset', {}, btn);
  if (!snap) return;
  lastGanttTime = -1;
  animatedDots.clear();
  resetLogView();
  renderAll(snap);
  toast('Simulation reset.', 'info');
}

/* ── Process actions ───────────────────────────────────────── */
async function runAction(action, pid) {
  if (inflight) return;

  const routes = {
    kill: '/process/kill',
    suspend: '/process/suspend',
    resume: '/process/resume',
    preempt: '/process/preempt',
    wait: '/process/wait',
  };
  const route = routes[action];
  if (!route) return;

  inflight = true;
  try {
    const body = action === 'wait' ? { pid, ticks: WAIT_TICKS } : { pid };
    const snap = await post(route, body);
    if (snap) renderAll(snap);
  } finally {
    inflight = false;
  }
}

/* ── Add process ───────────────────────────────────────────── */
async function addProcess(btn) {
  const name = ($('proc-name')?.value || '').trim();
  const pid = ($('proc-pid')?.value || '').trim();
  const arrival = clampInt($('proc-arrival')?.value ?? 0, 0, 500);
  const burst = clampInt($('proc-burst')?.value, 1, 200);

  if (arrival === null || burst === null) {
    toast('Arrival must be 0–500 and burst must be 1–200.', 'error');
    return;
  }

  const body = {
    name: name || undefined,
    pid: pid || undefined,
    arrival,
    burst,
  };

  const knownPids = new Set((sim?.processes || []).map((p) => p.pid));
  const snap = await post('/process/add', body, btn);
  if (!snap) return;

  summaryDismissed = false;
  hideSummary();
  renderAll(snap);
  const added = (snap.processes || []).find((p) => !knownPids.has(p.pid));
  toast(`${added ? `${added.pid} (${added.name})` : 'Process'} added at t=${snap.time}; workbook updated.`, 'success');

  const nameInput = $('proc-name');
  const pidInput = $('proc-pid');
  if (nameInput) nameInput.value = '';
  if (pidInput) pidInput.value = '';
  const arrivalInput = $('proc-arrival');
  if (arrivalInput) arrivalInput.value = sim ? sim.time : 0;
}

/* ── Excel import & workbook ───────────────────────────────── */
function renderWorkbook(rows) {
  const wrapper = $('import-table-wrapper');
  const tbody = $('import-table-body');
  const count = $('import-count');
  const download = $('download-workbook-btn');
  if (!wrapper || !tbody) return;

  if (download) download.disabled = !rows || !rows.length;

  if (!rows || !rows.length) {
    wrapper.hidden = true;
    tbody.innerHTML = '';
    if (count) count.textContent = '0';
    return;
  }

  wrapper.hidden = false;
  if (count) count.textContent = String(rows.length);
  tbody.innerHTML = rows
    .map(
      (p) => `<tr>
        <td class="pid-cell">${esc(p.pid)}</td>
        <td>${esc(p.name)}</td>
        <td>${esc(p.arrival)}</td>
        <td>${esc(p.burst)}</td>
      </tr>`
    )
    .join('');
}

async function downloadWorkbook(btn) {
  if (!sim || !sim.workbook || !sim.workbook.length) {
    toast('No workbook yet. Import a sheet or add a process first.', 'error');
    return;
  }

  const label = btn ? btn.textContent : '';
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Building…';
  }
  try {
    const res = await fetch(`${API_BASE}/workbook`);
    if (!res.ok) {
      let data = null;
      try {
        data = await res.json();
      } catch (err) {
        data = null;
      }
      toast((data && data.error) || 'Could not build the workbook.', 'error');
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'process_workbook.xlsx';
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast(`Workbook downloaded (${sim.workbook.length} process(es)).`, 'success');
  } catch (err) {
    toast('Download failed: cannot reach the backend.', 'error');
  } finally {
    if (btn) {
      btn.textContent = label;
      btn.disabled = !sim || !sim.workbook || !sim.workbook.length;
    }
  }
}

async function downloadReport(btn) {
  if (!sim || !sim.workbook || !sim.workbook.length) {
    toast('No workbook yet. Import a sheet or add a process first.', 'error');
    return;
  }

  const label = btn ? btn.textContent : '';
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Building…';
  }
  try {
    const res = await fetch(`${API_BASE}/report.pdf`);
    if (!res.ok) {
      let data = null;
      try {
        data = await res.json();
      } catch (err) {
        data = null;
      }
      toast((data && data.error) || 'Could not build the PDF report.', 'error');
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'simulation_report.pdf';
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast('PDF report downloaded (input table, Gantt chart, summary, results).', 'success');
  } catch (err) {
    toast('Download failed: cannot reach the backend.', 'error');
  } finally {
    if (btn) {
      btn.textContent = label;
      btn.disabled = !sim || !sim.workbook || !sim.workbook.length;
    }
  }
}

async function importExcel(btn) {
  const input = $('excel-file');
  if (!input || !input.files || !input.files.length) {
    toast('Choose an .xlsx file first.', 'error');
    return;
  }

  const form = new FormData();
  form.append('file', input.files[0]);

  stopPlay();
  setConn('working');
  if (btn) btn.disabled = true;

  try {
    const res = await fetch(`${API_BASE}/import`, { method: 'POST', body: form });
    let data = null;
    try {
      data = await res.json();
    } catch (err) {
      data = null;
    }

    if (!res.ok) {
      setConn('online');
      toast((data && data.error) || 'Import failed.', 'error');
      return;
    }

    setConn('online');
    summaryDismissed = false;
    hideSummary();
    lastGanttTime = -1;
    animatedDots.clear();
    resetLogView();
    renderAll(data);

    const imported = (data.importedProcesses || []).length;
    const skipped = data.importSkipped || [];
    const sheets = data.importSheets || [];
    const sheetText = sheets.length ? ` from ${sheets.join(', ')}` : '';
    if (skipped.length) {
      const first = skipped[0];
      const where = first.row ? `${first.sheet}!${first.row}` : first.sheet;
      toast(
        `Imported ${imported} process(es)${sheetText}. Skipped ${skipped.length} row(s), e.g. ${where}: ${first.reason}.`,
        'warning'
      );
    } else {
      toast(
        `Imported ${imported} process(es)${sheetText}. All calculations use this workbook.`,
        'success'
      );
    }
  } catch (err) {
    setConn('offline');
    toast('Import failed: cannot reach the backend.', 'error');
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* ── Theme ─────────────────────────────────────────────────── */
function applyTheme(light) {
  document.documentElement.classList.toggle('light', light);
  const icon = $('theme-icon');
  const label = $('theme-label');
  if (icon) icon.textContent = light ? '☀️' : '🌙';
  if (label) label.textContent = light ? 'Light' : 'Dark';
}

function toggleTheme() {
  const next = !document.documentElement.classList.contains('light');
  applyTheme(next);
  try {
    localStorage.setItem('sim-theme', next ? 'light' : 'dark');
  } catch (err) {
    /* storage disabled */
  }
}

/* ── Bindings ──────────────────────────────────────────────── */
function currentAlgorithm() {
  const checked = document.querySelector('input[name="algorithm"]:checked');
  return checked ? checked.value : 'FCFS';
}

function bindConfigControls() {
  document.querySelectorAll('input[name="algorithm"]').forEach((radio) => {
    radio.addEventListener('change', () => {
      if (!radio.checked) return;
      const quantumGroup = $('quantum-group');
      if (quantumGroup) quantumGroup.hidden = radio.value !== 'RR';
      post('/configure', { algorithm: radio.value }).then((snap) => {
        if (snap) renderAll(snap);
      });
    });
  });

  const qRange = $('quantum-range');
  const qInput = $('quantum-input');
  const qDisplay = $('quantum-display');

  const applyQuantum = (value) => {
    const quantum = clampInt(value, 1, 50);
    if (quantum === null) return;
    if (qRange && document.activeElement !== qRange) qRange.value = quantum;
    if (qInput && document.activeElement !== qInput) qInput.value = quantum;
    if (qDisplay) qDisplay.textContent = quantum;
    queueConfig({ quantum });
  };

  qRange?.addEventListener('input', () => applyQuantum(qRange.value));
  qInput?.addEventListener('input', () => applyQuantum(qInput.value));

  const overheadToggle = $('overhead-toggle');
  overheadToggle?.addEventListener('change', () => {
    const group = $('overhead-value-group');
    if (group) group.hidden = !overheadToggle.checked;
    const valueInput = $('overhead-value');
    if (valueInput) valueInput.disabled = !overheadToggle.checked;
    post('/configure', { overhead_enabled: overheadToggle.checked }).then((snap) => {
      if (snap) renderAll(snap);
    });
  });

  $('overhead-value')?.addEventListener('input', (e) => {
    const overhead = clampInt(e.target.value, 0, 20);
    if (overhead === null) return;
    queueConfig({ overhead: overhead });
  });

  const degreeSlider = $('degree-slider');
  degreeSlider?.addEventListener('input', () => {
    const degree = clampInt(degreeSlider.value, 1, 16);
    if (degree === null) return;
    const label = $('degree-display');
    if (label) label.textContent = degree;
    queueConfig({ degree });
  });

  $('starvation-threshold')?.addEventListener('input', (e) => {
    const threshold = clampInt(e.target.value, 1, 200);
    if (threshold === null) return;
    queueConfig({ starvation_threshold: threshold });
  });

  $('auto-swap-toggle')?.addEventListener('change', (e) => {
    post('/configure', { auto_swap: e.target.checked }).then((snap) => {
      if (snap) renderAll(snap);
    });
  });

  $('apply-config-btn')?.addEventListener('click', async (e) => {
    const quantum = clampInt($('quantum-input')?.value, 1, 50) ?? 2;
    const overhead = clampInt($('overhead-value')?.value, 0, 20);
    const degree = clampInt($('degree-slider')?.value, 1, 16);
    const threshold = clampInt($('starvation-threshold')?.value, 1, 200);

    if (overhead === null || degree === null || threshold === null) {
      toast('Check the configuration values (overhead 0–20, degree 1–16, threshold 1–200).', 'error');
      return;
    }

    const snap = await post(
      '/configure',
      {
        algorithm: currentAlgorithm(),
        quantum,
        overhead_enabled: !!$('overhead-toggle')?.checked,
        overhead,
        degree,
        starvation_threshold: threshold,
        auto_swap: !!$('auto-swap-toggle')?.checked,
      },
      e.currentTarget
    );

    if (snap) {
      renderAll(snap);
      toast('Configuration applied.', 'success');
    }
  });
}

function bindStaticControls() {
  $('btn-step')?.addEventListener('click', () => doStep());
  $('btn-play')?.addEventListener('click', togglePlay);
  $('btn-reset')?.addEventListener('click', (e) => resetRun(e.currentTarget));

  $('speed-select')?.addEventListener('change', (e) => {
    speedMs = Math.max(60, parseInt(e.target.value, 10) || 800);
    if (playTimer) {
      stopPlay();
      startPlay();
    }
  });

  $('theme-toggle')?.addEventListener('click', toggleTheme);

  $('add-process-btn')?.addEventListener('click', (e) => addProcess(e.currentTarget));
  $('import-btn')?.addEventListener('click', (e) => importExcel(e.currentTarget));
  $('download-workbook-btn')?.addEventListener('click', (e) => downloadWorkbook(e.currentTarget));
  $('summary-download')?.addEventListener('click', (e) => downloadWorkbook(e.currentTarget));
  $('summary-pdf')?.addEventListener('click', (e) => downloadReport(e.currentTarget));

  $('excel-file')?.addEventListener('change', (e) => {
    const file = e.target.files && e.target.files[0];
    const drop = e.currentTarget.closest('.file-drop');
    const label = $('file-drop-label');
    if (file) {
      if (label) label.textContent = file.name;
      drop?.classList.add('has-file');
    } else {
      if (label) label.textContent = 'Choose an .xlsx file';
      drop?.classList.remove('has-file');
    }
  });

  $('process-table-body')?.addEventListener('click', (e) => {
    const btn = e.target.closest('.btn-action');
    if (!btn) return;
    runAction(btn.dataset.action, btn.dataset.pid);
  });

  $('clear-log-btn')?.addEventListener('click', () => {
    if (sim && sim.events && sim.events.length) {
      const last = sim.events[sim.events.length - 1];
      logClearedThrough = { time: last.time, message: last.message };
    }
    const log = $('event-log');
    if (log) log.innerHTML = '';
    logSeen.clear();
  });

  $('summary-close')?.addEventListener('click', hideSummary);
  $('summary-reset')?.addEventListener('click', (e) => resetRun(e.currentTarget));

  $('summary-modal')?.addEventListener('click', (e) => {
    if (e.target === e.currentTarget) hideSummary();
  });
}

function bindKeyboard() {
  document.addEventListener('keydown', (e) => {
    const tag = (document.activeElement && document.activeElement.tagName || '').toLowerCase();
    if (['input', 'textarea', 'select'].includes(tag)) return;

    if (e.code === 'Space') {
      e.preventDefault();
      doStep();
    } else if (e.code === 'KeyP') {
      togglePlay();
    } else if (e.code === 'KeyR') {
      resetRun();
    } else if (e.code === 'KeyT') {
      toggleTheme();
    } else if (e.code === 'Escape') {
      hideSummary();
    }
  });
}

/* ── Boot ──────────────────────────────────────────────────── */
async function init() {
  applyTheme(document.documentElement.classList.contains('light'));
  bindStaticControls();
  bindConfigControls();
  bindKeyboard();
  setConn('working');

  const snap = await api('/snapshot');
  if (snap) {
    resetLogView();
    renderAll(snap);
  }
}

document.addEventListener('DOMContentLoaded', init);