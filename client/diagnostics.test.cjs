const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');

test('client diagnostics rotate and omit unapproved fields', async t => {
  const { createDiagnostics } = require('./diagnostics.cjs');
  const dataDir = await fs.mkdtemp(path.join(os.tmpdir(), 'eeg-logs-'));
  t.after(() => fs.rm(dataDir, { recursive: true, force: true }));
  const writer = createDiagnostics({ dataDir, runId: 'a'.repeat(32), version: '1.0.0', segmentBytes: 300, sourceBytes: 600 });
  for (let i = 0; i < 8; i++) writer.record('client_started', { token: 'private-value' });
  await writer.close();
  const dir = path.join(dataDir, 'logs');
  const files = await fs.readdir(dir);
  const contents = await Promise.all(files.map(file => fs.readFile(path.join(dir, file), 'utf8')));
  assert.ok(contents.length > 0 && contents.reduce((total, value) => total + Buffer.byteLength(value), 0) <= 600);
  assert.ok(contents.every(value => !value.includes('private-value')));
});

test('queue pressure keeps existing faults ahead of routine events', async t => {
  const { createDiagnostics } = require('./diagnostics.cjs');
  const dataDir = await fs.mkdtemp(path.join(os.tmpdir(), 'eeg-logs-'));
  t.after(() => fs.rm(dataDir, { recursive: true, force: true }));
  const writer = createDiagnostics({ dataDir, runId: 'a'.repeat(32), version: '1.0.0' });
  writer.record('client_started');
  writer.record('window_load_failed');
  for (let i = 0; i < 255; i++) writer.record('backend_connected');
  writer.record('backend_exited');
  await writer.close();
  const dir = path.join(dataDir, 'logs');
  const file = (await fs.readdir(dir))[0];
  const codes = (await fs.readFile(path.join(dir, file), 'utf8')).trim().split('\n').map(line => JSON.parse(line).event_code);
  assert.ok(codes.includes('window_load_failed'));
  assert.ok(codes.includes('backend_exited'));
  assert.ok(codes.includes('client_events_dropped'));
});

test('client diagnostics retain approved startup durations and resource snapshots', async t => {
  const { createDiagnostics } = require('./diagnostics.cjs');
  const dataDir = await fs.mkdtemp(path.join(os.tmpdir(), 'eeg-perf-'));
  t.after(() => fs.rm(dataDir, { recursive: true, force: true }));
  const writer = createDiagnostics({ dataDir, runId: 'a'.repeat(32), version: '1.0.0' });
  writer.record('backend_connected', { elapsed_ms: 0, url: 'sensitive' });
  writer.record('client_resources', { process_role: 'renderer', rss_bytes: 1024, cpu_percent: -1, pid: 4 });
  await writer.close();
  const dir = path.join(dataDir, 'logs');
  const [file] = await fs.readdir(dir);
  const rows = (await fs.readFile(path.join(dir, file), 'utf8')).trim().split('\n').map(JSON.parse);
  assert.deepEqual(rows.map(row => row.details), [
    { elapsed_ms: 0 }, { process_role: 'renderer', rss_bytes: 1024 },
  ]);
});

test('Electron resource measurements aggregate renderers and convert working-set KiB to bytes', async t => {
  const { createDiagnostics } = require('./diagnostics.cjs');
  const dataDir = await fs.mkdtemp(path.join(os.tmpdir(), 'eeg-resources-'));
  t.after(() => fs.rm(dataDir, { recursive: true, force: true }));
  const writer = createDiagnostics({ dataDir, runId: 'a'.repeat(32), version: '1.0.0' });
  writer.recordResources([
    { type: 'Browser', memory: { workingSetSize: 7 }, cpu: { percentCPUUsage: 1.4 } },
    { type: 'Tab', memory: { workingSetSize: 4 }, cpu: { percentCPUUsage: 1.8 }, pid: 77 },
    { type: 'Tab', memory: { workingSetSize: 5 }, cpu: { percentCPUUsage: 1.8 } },
  ]);
  await writer.close();
  const dir = path.join(dataDir, 'logs');
  const [file] = await fs.readdir(dir);
  const rows = (await fs.readFile(path.join(dir, file), 'utf8')).trim().split('\n').map(JSON.parse);
  assert.deepEqual(rows.map(row => row.details), [
    { process_role: 'main', cpu_percent: 1, rss_bytes: 7168 },
    { process_role: 'renderer', cpu_percent: 4, rss_bytes: 9216 },
  ]);
});
