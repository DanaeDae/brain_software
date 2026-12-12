const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');

const range = { from: '2026-11-11T10:00:00Z', to: '2026-11-12T10:00:00Z' };
async function setup(t) {
  const { saveDiagnostics } = require('./diagnostics-save.cjs');
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'eeg-diagnostics-'));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'diagnostics.zip');
  const call = (overrides = {}) => saveDiagnostics(range, {
    authorize: async () => ({ token: 'current' }),
    selectFile: async () => file,
    download: async () => new Response('zip contents', { headers: { 'Content-Type': 'application/zip' } }),
    ...overrides,
  });
  return { dir, file, call };
}

test('cancel leaves no file', async t => {
  const { dir, call } = await setup(t);
  assert.deepEqual(await call({ selectFile: async () => undefined }), { status: 'cancelled' });
  assert.deepEqual(await fs.readdir(dir), []);
});

test('failed download preserves an existing file', async t => {
  const { file, dir, call } = await setup(t);
  await fs.writeFile(file, 'existing');
  const body = new ReadableStream({ start(controller) { controller.error(new Error('interrupted')); } });
  const result = await call({ download: async () => new Response(body, { headers: { 'Content-Type': 'application/zip' } }) });
  assert.equal(result.status, 'failed');
  assert.equal(await fs.readFile(file, 'utf8'), 'existing');
  assert.deepEqual(await fs.readdir(dir), ['diagnostics.zip']);
});

test('unauthorized sender cannot save', async t => {
  const { call } = await setup(t);
  const result = await call({ authorize: async () => ({ code: 'forbidden' }), selectFile: async () => assert.fail() });
  assert.deepEqual(result, { status: 'failed', code: 'forbidden' });
});

test('session expiry discards partial download', async t => {
  const { dir, call } = await setup(t);
  let count = 0;
  const result = await call({ authorize: async () => (++count <= 2 ? { token: 'current' } : { code: 'session' }) });
  assert.deepEqual(result, { status: 'failed', code: 'session' });
  assert.deepEqual(await fs.readdir(dir), []);
});

test('returns saved only after the file exists', async t => {
  const { file, call } = await setup(t);
  assert.deepEqual(await call(), { status: 'saved', filename: 'diagnostics.zip', missingSources: [] });
  assert.equal(await fs.readFile(file, 'utf8'), 'zip contents');
});

test('save never rewrites the selected name to an existing neighboring ZIP', async t => {
  const { dir, call } = await setup(t);
  const selected = path.join(dir, 'case');
  const other = selected + '.zip';
  await fs.writeFile(other, 'existing');
  const result = await call({ selectFile: async () => selected });
  assert.equal(result.status, 'saved');
  assert.equal(await fs.readFile(other, 'utf8'), 'existing');
  assert.equal(await fs.readFile(selected, 'utf8'), 'zip contents');
});
