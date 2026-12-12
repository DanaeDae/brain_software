const fs = require('node:fs/promises');
const path = require('node:path');

const levels = {
  client_started: 'info',
  backend_spawned: 'info',
  backend_connected: 'info',
  backend_spawn_failed: 'error',
  backend_connect_failed: 'error',
  backend_exited: 'error',
  backend_stopped: 'info',
  backend_force_stopped: 'warning',
  client_start_failed: 'error',
  client_stopped: 'info',
  window_load_failed: 'error',
  renderer_exited: 'error',
  client_resources: 'info',
  client_events_dropped: 'warning',
};
const finalEvents = new Set(['backend_stopped', 'client_stopped']);
const isRoutine = event => event.level === 'info' && !finalEvents.has(event.event_code);

function safeDetails(eventCode, fields) {
  const details = {};
  if (Number.isInteger(fields.exit_code) && Math.abs(fields.exit_code) < 2 ** 32) {
    details.exit_code = fields.exit_code;
  }
  if (['backend_connected', 'backend_connect_failed'].includes(eventCode)
    && Number.isInteger(fields.elapsed_ms) && fields.elapsed_ms >= 0 && fields.elapsed_ms < 2 ** 32) {
    details.elapsed_ms = fields.elapsed_ms;
  }
  if (eventCode === 'client_resources') {
    if (['main', 'renderer', 'other'].includes(fields.process_role)) details.process_role = fields.process_role;
    if (Number.isSafeInteger(fields.rss_bytes) && fields.rss_bytes >= 0) details.rss_bytes = fields.rss_bytes;
    if (Number.isInteger(fields.cpu_percent) && fields.cpu_percent >= 0 && fields.cpu_percent <= 102400) {
      details.cpu_percent = fields.cpu_percent;
    }
  }
  return details;
}

function dateKey(time) {
  return [time.getFullYear(), time.getMonth() + 1, time.getDate()]
    .map(value => String(value).padStart(2, '0')).join('-');
}

function createDiagnostics({ dataDir, runId, version, segmentBytes = 8 * 1024 ** 2, sourceBytes = 32 * 1024 ** 2 }) {
  const dir = path.join(dataDir, 'logs');
  const pending = [];
  let active, current, currentDay, size = 0, dropped = 0, closed = false;

  async function prune(time, incoming = 0) {
    await fs.mkdir(dir, { recursive: true });
    if (!(await fs.lstat(dir)).isDirectory()) throw new Error('Invalid diagnostics directory');
    const cutoff = new Date(time);
    cutoff.setDate(cutoff.getDate() - 13);
    const files = [];
    for (const entry of await fs.readdir(dir, { withFileTypes: true })) {
      if (!entry.isFile() || !/^client-\d{4}-\d{2}-\d{2}-\d{6}\.jsonl$/.test(entry.name)) continue;
      const stat = await fs.lstat(path.join(dir, entry.name));
      if (stat.isFile()) files.push({ name: entry.name, size: stat.size });
    }
    files.sort((a, b) => a.name.localeCompare(b.name));
    let total = files.reduce((sum, file) => sum + file.size, 0);
    const retained = [];
    for (const file of files) {
      if (file.name.slice(7, 17) < dateKey(cutoff) || (file.name !== current && total + incoming > sourceBytes)) {
        await fs.rm(path.join(dir, file.name), { force: true });
        total -= file.size;
      } else retained.push(file.name);
    }
    return retained;
  }

  async function write(time, event) {
    const line = JSON.stringify(event) + '\n';
    const bytes = Buffer.byteLength(line);
    const day = dateKey(time);
    const rotate = !current || day !== currentDay || size + bytes > segmentBytes;
    if (rotate) current = undefined;
    const names = await prune(time, bytes);
    if (rotate) {
      const latest = names.filter(name => name.startsWith(`client-${day}-`)).at(-1);
      const segment = latest ? Number(latest.slice(-12, -6)) + 1 : 0;
      current = `client-${day}-${String(segment).padStart(6, '0')}.jsonl`;
      currentDay = day;
      size = 0;
    }
    await fs.appendFile(path.join(dir, current), line, { flag: rotate ? 'ax' : 'a', mode: 0o600 });
    size += bytes;
  }

  async function drain() {
    while (pending.length) {
      const { time, event } = pending.shift();
      const lost = dropped;
      dropped = 0;
      try {
        await write(time, event);
        if (lost) await write(time, { ...event, event_code: 'client_events_dropped', level: 'warning', details: { count: lost } });
      } catch {
        current = undefined;
        dropped += lost + 1;
      }
    }
    active = undefined;
  }

  const writer = {
    record(eventCode, fields = {}) {
      if (closed || !Object.hasOwn(levels, eventCode)) return;
      const level = levels[eventCode];
      if (pending.length >= 256) {
        dropped += 1;
        if (isRoutine({ level, event_code: eventCode })) return;
        const routineIndex = pending.findIndex(({ event }) => isRoutine(event));
        pending.splice(Math.max(routineIndex, 0), 1);
      }
      const time = new Date();
      pending.push({ time, event: {
        schema_version: 1, occurred_at: time.toISOString(), version, level, source: 'client',
        event_code: eventCode, run_id: runId, details: safeDetails(eventCode, fields),
      } });
      active ??= drain();
    },
    recordResources(metrics) {
      const groups = new Map();
      for (const metric of metrics) {
        const role = metric.type === 'Browser' ? 'main' : metric.type === 'Tab' ? 'renderer' : 'other';
        const fields = groups.get(role) ?? { process_role: role };
        const cpu = metric.cpu?.percentCPUUsage;
        const memory = metric.memory?.workingSetSize;
        if (Number.isFinite(cpu) && cpu >= 0) fields.cpu_percent = (fields.cpu_percent ?? 0) + cpu;
        if (Number.isSafeInteger(memory) && memory >= 0) fields.rss_bytes = (fields.rss_bytes ?? 0) + memory * 1024;
        groups.set(role, fields);
      }
      for (const fields of groups.values()) {
        if (fields.cpu_percent !== undefined) fields.cpu_percent = Math.round(fields.cpu_percent);
        if (fields.cpu_percent !== undefined || fields.rss_bytes !== undefined) writer.record('client_resources', fields);
      }
    },
    async close() {
      closed = true;
      await active;
    },
  };
  return writer;
}

module.exports = { createDiagnostics };
