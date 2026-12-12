const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { saveRecording, authorizeRecordingSender } = require('./record-save.cjs');
const base = 'https://127.0.0.1:8000';
const request = { url: '/api/exports/550e8400-e29b-41d4-a716-446655440000/download', filename: '检查.edf' };
async function setup(t) {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'eeg-record-save-'));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'chosen.edf');
  const call = (overrides = {}, input = request) => saveRecording(input, {
    base, authorize: async () => ({ token: 'current' }), selectFile: async () => file,
    download: async () => new Response(Buffer.from([0, 1, 255, 65]), { headers: { 'Content-Type': 'application/octet-stream', 'Content-Length': '4' } }),
    ...overrides,
  });
  return { dir, file, call };
}

test('cancelling the save dialog fetches nothing and writes nothing', async t => {
  const { dir, call } = await setup(t);
  assert.deepEqual(await call({ selectFile: async () => undefined, download: () => assert.fail('cancel fetched data') }), { status: 'cancelled' });
  assert.deepEqual(await fs.readdir(dir), []);
});

test('success atomically replaces bytes, returns only basename, and each repeated save selects again', async t => {
  const { dir, file, call } = await setup(t);
  await fs.writeFile(file, 'previous');
  let dialogs = 0;
  for (let i = 0; i < 2; i++) {
    const result = await call({ selectFile: async suggested => { dialogs++; assert.equal(suggested, '检查.edf'); return file; } });
    assert.deepEqual(result, { status: 'saved', filename: 'chosen.edf' });
    assert.deepEqual(await fs.readFile(file), Buffer.from([0, 1, 255, 65]));
  }
  assert.equal(dialogs, 2);
  assert.deepEqual(await fs.readdir(dir), ['chosen.edf']);
});

test('only local record attachment endpoints and basename EDF/BDF/ZIP suggestions are accepted', async t => {
  const { call, dir } = await setup(t);
  for (const url of ['https://evil.test/api/exports/job/download', 'file:///tmp/a.edf', '//evil.test/api/exports/job/download', '/api/admin/diagnostics/bundle', '/api/exports/job/download?path=/tmp/a', '/api/exports/job/download#fragment', '/api/patients/a/records/0/download', '/api/patients/a%2fb/records/1/download', '/api/exports/../auth/download']) {
    assert.deepEqual(await call({ selectFile: () => assert.fail(url) }, { ...request, url }), { status: 'failed', code: 'request' }, url);
  }
  for (const filename of ['../case.edf', 'C:\\case.edf', 'case.exe', 'case.edf\n', '']) {
    assert.deepEqual(await call({ selectFile: () => assert.fail(filename) }, { ...request, filename }), { status: 'failed', code: 'request' });
  }
  assert.deepEqual(await fs.readdir(dir), []);
  for (const input of [{ url: base + request.url, filename: 'case.bdf' }, { url: '/api/patients/patient-1/records/12/download', filename: 'case.eegrecord.zip' }]) {
    assert.equal((await call({}, input)).status, 'saved');
  }
});

for (const status of [401, 403, 404, 409, 500]) test(`HTTP ${status} preserves the selected existing file`, async t => {
  const { file, dir, call } = await setup(t);
  await fs.writeFile(file, 'previous');
  assert.equal((await call({ download: async () => new Response('failure', { status }) })).status, 'failed');
  assert.equal(await fs.readFile(file, 'utf8'), 'previous');
  assert.deepEqual(await fs.readdir(dir), ['chosen.edf']);
});

test('interrupted streaming removes temporary bytes without replacing an existing file', async t => {
  const { file, dir, call } = await setup(t);
  await fs.writeFile(file, 'previous');
  const body = new ReadableStream({ pull(controller) { controller.enqueue(new Uint8Array([1, 2])); controller.error(new Error('interrupted')); } });
  assert.deepEqual(await call({ download: async () => new Response(body, { headers: { 'Content-Type': 'application/octet-stream' } }) }), { status: 'failed', code: 'save' });
  assert.equal(await fs.readFile(file, 'utf8'), 'previous');
  assert.deepEqual(await fs.readdir(dir), ['chosen.edf']);
});

for (const changedAt of [1, 2, 3]) test(`session change at authorization ${changedAt} never publishes or fetches too early`, async t => {
  const { file, dir, call } = await setup(t);
  await fs.writeFile(file, 'previous');
  let checks = 0;
  const result = await call({ authorize: async () => { checks++; return checks >= changedAt ? { code: 'session' } : { token: 'current' }; },
    ...(changedAt <= 2 ? { download: () => assert.fail('stale session downloaded') } : {}),
  });
  assert.deepEqual(result, { status: 'failed', code: 'session' });
  assert.equal(await fs.readFile(file, 'utf8'), 'previous');
  assert.deepEqual(await fs.readdir(dir), ['chosen.edf']);
});

test('a different authenticated identity after dialog or stream is rejected', async t => {
  const { call } = await setup(t);
  for (const changedAt of [2, 3]) {
    let checks = 0;
    assert.deepEqual(await call({ authorize: async () => ({ token: ++checks >= changedAt ? 'another' : 'original' }) }), { status: 'failed', code: 'session' });
  }
});

test('export response size and declared length are enforced without publishing bad data', async t => {
  const { call, dir } = await setup(t);
  for (const headers of [{ 'Content-Type': 'text/html' }, { 'Content-Type': 'application/octet-stream', 'Content-Length': String(2 * 1024 ** 3 + 1) }, { 'Content-Type': 'application/octet-stream', 'Content-Length': '6' }]) {
    assert.equal((await call({ download: async () => new Response('small', { headers }) })).status, 'failed');
    assert.deepEqual(await fs.readdir(dir), []);
  }
});

function senderFixture() {
  let cookie = 'cookie';
  const currentSession = { cookies: { get: async () => [{ value: cookie }] }, fetch: async () => new Response(JSON.stringify({ id: 2, role: 'doctor', must_change_password: false })) };
  const sender = { session: currentSession, getURL: () => base + '/#/workstation', mainFrame: {} };
  const win = { isDestroyed: () => false, webContents: sender };
  const event = { sender, senderFrame: sender.mainFrame };
  const authorize = options => authorizeRecordingSender(event, { win, base, currentSession }, options);
  return { currentSession, sender, event, authorize, setCookie: value => { cookie = value; } };
}
test('native authorization permits doctors but rejects untrusted frames, forced password changes, and changed cookies', async () => {
  const f = senderFixture();
  const { authorize } = f;
  assert.equal(typeof (await authorize()).token, 'string');
  f.event.senderFrame = {};
  assert.deepEqual(await authorize(), { code: 'session' });
  f.event.senderFrame = f.sender.mainFrame;
  f.currentSession.fetch = async () => new Response(JSON.stringify({ id: 2, role: 'doctor', must_change_password: true }));
  assert.deepEqual(await authorize(), { code: 'forbidden' });
  f.currentSession.fetch = async () => { f.setCookie('changed'); return new Response(JSON.stringify({ id: 2, role: 'doctor', must_change_password: false })); };
  assert.deepEqual(await authorize(), { code: 'session' });
});

const { createRecordingFileStore } = require('./record-save.cjs');
async function targetSetup(t, options = {}, filename = '检查.edf') {
  const { dir } = await setup(t);
  const downloads = path.join(dir, 'Downloads');
  await fs.mkdir(downloads);
  const file = path.join(downloads, 'chosen' + path.extname(filename));
  const store = createRecordingFileStore(options);
  const steps = [];
  const context = { sender: {}, session: {}, base, authorize: async ({ cookieOnly } = {}) => {
    if (cookieOnly) return { cookie: 'cookie' };
    steps.push('authorize');
    return { cookie: 'cookie', token: 'current' };
  }, selectFile: async () => { steps.push('picker'); return file; },
    download: async () => new Response('data', { headers: { 'Content-Type': 'application/octet-stream', 'Content-Length': '4' } }) };
  const selected = await store.choose(filename, context);
  assert.equal(selected.status, 'selected');
  assert.match(selected.saveId, /^[a-f0-9-]{36}$/);
  assert.deepEqual(Object.keys(selected).sort(), ['saveId', 'status']);
  const save = (input = {}, overrides = {}) => store.save({ ...request, filename, saveId: selected.saveId, ...input }, { ...context, ...overrides });
  return { dir, downloads, file, store, context, selected, save, steps };
}

test('cancelling the export picker skips backend authorization and creates no file', async t => {
  const { dir } = await setup(t);
  const store = createRecordingFileStore();
  const { sender, currentSession, authorize } = senderFixture();
  const fetch = currentSession.fetch;
  let checks = 0;
  currentSession.fetch = () => { checks++; return fetch(); };
  assert.deepEqual(await store.choose('检查.edf', { sender, session: currentSession, authorize,
    selectFile: async () => undefined }), { status: 'cancelled' });
  assert.equal(checks, 0);
  assert.deepEqual(await fs.readdir(dir), []);
});

for (const extension of ['edf', 'bdf', 'zip']) test(`preselected ${extension} saves directly in Downloads with one-use capability`, async t => {
  const { file, downloads, save, steps } = await targetSetup(t, {}, `检查.${extension}`);
  assert.deepEqual(steps, ['picker', 'authorize']);
  assert.deepEqual(await save(), { status: 'saved', filename: `chosen.${extension}` });
  assert.equal(await fs.readFile(file, 'utf8'), 'data');
  assert.deepEqual(await fs.readdir(downloads), [`chosen.${extension}`]);
  assert.deepEqual(await save({}, { download: () => assert.fail('capability reused') }), { status: 'failed', code: 'request' });
});

test('explicitly selected existing target is replaced exactly and failed download preserves its bytes', async t => {
  const { store, context, file, downloads } = await targetSetup(t);
  await fs.writeFile(file, 'previous');
  const choose = () => store.choose('检查.edf', context);
  const first = await choose();
  assert.equal((await store.save({ ...request, saveId: first.saveId }, { ...context, download: async () => new Response('failed', { status: 500 }) })).status, 'failed');
  assert.equal(await fs.readFile(file, 'utf8'), 'previous');
  assert.deepEqual(await store.save({ ...request, saveId: first.saveId }, context), { status: 'failed', code: 'request' });
  const second = await choose();
  assert.deepEqual(await store.save({ ...request, saveId: second.saveId }, context), { status: 'saved', filename: 'chosen.edf' });
  assert.equal(await fs.readFile(file, 'utf8'), 'data');
  assert.deepEqual(await fs.readdir(downloads), ['chosen.edf']);
});

test('preselection rejects unsafe suggestions before opening a picker', async t => {
  const { store, context } = await targetSetup(t);
  for (const filename of ['../a.edf', 'C:\\a.edf', 'CON.edf', 'LPT³.bdf', 'a.exe', 'a.edf\n', '', null]) {
    assert.deepEqual(await store.choose(filename, { ...context, selectFile: () => assert.fail('unsafe picker') }), { status: 'failed', code: 'request' });
  }
});

test('invalid requests never fetch or redirect the selected target', async t => {
  for (const input of [{ saveId: '../tmp' }, { saveId: '550e8400-e29b-41d4-a716-446655440000' }, { filename: '../x.edf' },
    { filename: 'CON.edf' }, { filename: 'x.zip' }, { url: '/api/patients/patient/records/1/download' },
    { url: 'https://evil.test/api/exports/job/download' }, { url: request.url + '?path=/tmp/a' }, { destination: '/tmp/a.edf' }]) {
    const { save, downloads } = await targetSetup(t);
    assert.deepEqual(await save(input, { download: () => assert.fail('invalid request fetched') }), { status: 'failed', code: 'request' });
    assert.deepEqual(await fs.readdir(downloads), []);
  }
});

test('target capability binds exact sender and session without allowing a foreign caller to revoke it', async t => {
  const { save } = await targetSetup(t);
  for (const overrides of [{ sender: {} }, { session: {} }]) {
    assert.deepEqual(await save({}, { ...overrides, download: () => assert.fail('foreign fetched') }), { status: 'failed', code: 'session' });
  }
  assert.equal((await save()).status, 'saved');
});

test('identity change after preselection rejects download and permanently consumes the capability', async t => {
  const { save, downloads } = await targetSetup(t);
  assert.deepEqual(await save({}, { authorize: async () => ({ token: 'other' }), download: () => assert.fail('stale identity fetched') }), { status: 'failed', code: 'session' });
  assert.deepEqual(await save(), { status: 'failed', code: 'request' });
  assert.deepEqual(await fs.readdir(downloads), []);
});

test('identity change while choosing discards target before returning an authorization', async t => {
  const { store, file } = await targetSetup(t);
  const { sender, currentSession, authorize, setCookie } = senderFixture();
  assert.deepEqual(await store.choose('检查.edf', { sender, session: currentSession, authorize,
    selectFile: async () => { setCookie('changed'); return file; } }), { status: 'failed', code: 'session' });
});

for (const action of ['identity', 'release', 'sender', 'session']) test(`${action} invalidation during streaming never publishes bytes`, async t => {
  const { store, context, selected, downloads, save } = await targetSetup(t);
  let token = 'current';
  assert.deepEqual(await save({}, { authorize: async () => ({ token }), download: async () => {
    if (action === 'identity') token = 'other';
    if (action === 'release') await store.release(selected.saveId, context);
    if (action === 'sender') store.invalidateSender(context.sender);
    if (action === 'session') store.invalidateSession(context.session);
    return new Response('data', { headers: { 'Content-Type': 'application/octet-stream' } });
  } }), { status: 'failed', code: 'session' });
  assert.deepEqual(await fs.readdir(downloads), []);
});

test('release is sender-bound and same sender release prevents writing', async t => {
  const { store, context, selected, save } = await targetSetup(t);
  await store.release(selected.saveId, { ...context, sender: {} });
  await store.release(selected.saveId, context);
  assert.deepEqual(await save({}, { download: () => assert.fail('released fetched') }), { status: 'failed', code: 'request' });
});

test('preselected targets expire and stay bounded', async t => {
  let now = 0;
  const { store, context, save } = await targetSetup(t, { now: () => now, ttlMs: 100, maxEntries: 1 });
  now = 101;
  assert.deepEqual(await save(), { status: 'failed', code: 'request' });
  const second = await store.choose('检查.edf', context);
  await store.choose('检查.edf', context);
  assert.deepEqual(await store.save({ ...request, saveId: second.saveId }, context), { status: 'failed', code: 'request' });
});

for (const replacement of ['symlink', 'directory']) test(`replaced parent ${replacement} cannot redirect a preselected file`, async t => {
  const { downloads, save, dir } = await targetSetup(t);
  await fs.rename(downloads, path.join(dir, 'original'));
  if (replacement === 'symlink') await fs.symlink(path.join(dir, 'original'), downloads);
  else await fs.mkdir(downloads);
  assert.equal((await save({}, { download: () => assert.fail('replaced parent fetched') })).status, 'failed');
  assert.deepEqual(await fs.readdir(path.join(dir, 'original')), []);
});

test('unconfirmed new or symlink targets are preserved', async t => {
  for (const symlink of [false, true]) {
    const { file, dir, save } = await targetSetup(t);
    if (symlink) {
      await fs.writeFile(path.join(dir, 'other.edf'), 'foreign');
      await fs.symlink(path.join(dir, 'other.edf'), file);
    } else await fs.writeFile(file, 'foreign');
    assert.equal((await save({}, { download: () => assert.fail('unconfirmed target fetched') })).status, 'failed');
    assert.equal(await fs.readFile(file, 'utf8'), 'foreign');
  }
});

test('concurrent use cannot download twice', async t => {
  const { save } = await targetSetup(t);
  let unblock;
  const ready = new Promise(resolve => { unblock = resolve; });
  const first = save({}, { download: async () => { await ready; return new Response('data', { headers: { 'Content-Type': 'application/octet-stream' } }); } });
  assert.deepEqual(await save({}, { download: () => assert.fail('concurrent fetched') }), { status: 'failed', code: 'request' });
  unblock();
  assert.equal((await first).status, 'saved');
});

for (const invalidate of ['release', 'sender', 'session']) test(`${invalidate} aborts an endless active body and removes partial bytes promptly`, async t => {
  const { store, context, downloads, file } = await targetSetup(t);
  await fs.writeFile(file, 'previous user bytes');
  const selected = await store.choose('检查.edf', context);
  let bodyController, cancelled = false;
  const body = new ReadableStream({
    start(controller) { bodyController = controller; controller.enqueue(new TextEncoder().encode('sensitive-partial')); },
    cancel() { cancelled = true; },
  });
  const active = store.save({ ...request, saveId: selected.saveId }, { ...context, download: async () => new Response(body, { headers: { 'Content-Type': 'application/octet-stream' } }) });
  try {
    for (let attempt = 0; attempt < 100; attempt++) {
      const temporary = (await fs.readdir(downloads)).find(name => name.startsWith('.eeg-record-'));
      if (temporary && (await fs.stat(path.join(downloads, temporary))).size > 0) break;
      await new Promise(resolve => setTimeout(resolve, 5));
    }
    assert.ok((await fs.readdir(downloads)).some(name => name.startsWith('.eeg-record-')), 'body started writing');
    if (invalidate === 'release') await store.release(selected.saveId, context);
    if (invalidate === 'sender') store.invalidateSender(context.sender);
    if (invalidate === 'session') store.invalidateSession(context.session);
    let timeout;
    const result = await Promise.race([active, new Promise(resolve => { timeout = setTimeout(() => resolve('still writing'), 500); })]);
    clearTimeout(timeout);
    assert.deepEqual(result, { status: 'failed', code: 'session' });
    assert.equal(cancelled, true, 'source transport is cancelled without waiting for EOF');
    assert.deepEqual(await fs.readdir(downloads), ['chosen.edf']);
    assert.equal(await fs.readFile(file, 'utf8'), 'previous user bytes');
  } finally {
    // Failure cleanup only: the regression must settle before transport EOF.
    if (!cancelled) bodyController.error(new Error('test cleanup'));
    await active;
  }
});

test('release aborts a fetch still waiting for response headers', async t => {
  const { store, context, selected, downloads, save } = await targetSetup(t);
  let began, cleanup;
  const started = new Promise(resolve => { began = resolve; });
  const active = save({}, { download: (_url, options) => new Promise((_resolve, reject) => {
    cleanup = reject;
    options?.signal?.addEventListener('abort', () => reject(options.signal.reason), { once: true });
    began();
  }) });
  try {
    await started;
    await store.release(selected.saveId, context);
    let timeout;
    const result = await Promise.race([active, new Promise(resolve => { timeout = setTimeout(() => resolve('still fetching'), 500); })]);
    clearTimeout(timeout);
    assert.deepEqual(result, { status: 'failed', code: 'session' });
    assert.deepEqual(await fs.readdir(downloads), []);
  } finally { cleanup(new Error('test cleanup')); await active; }
});

test('report PDFs require the authenticated spectral report attachment path and PDF MIME', async t => {
  const { call, dir } = await setup(t);
  const url = '/api/spectral-reports/550e8400-e29b-41d4-a716-446655440000/pdf/550e8400-e29b-41d4-a716-446655440001/download';
  const filename = 'EEG-QAR-20261123-00001.pdf';
  const destination = path.join(dir, filename);
  const input = { url, filename };
  const download = async () => new Response('%PDF-1.4\n', { headers: { 'Content-Type': 'application/pdf', 'Content-Length': '9' } });
  assert.deepEqual(await call({ selectFile: async () => destination, download }, input), { status: 'saved', filename });
  assert.equal(await fs.readFile(destination, 'utf8'), '%PDF-1.4\n');
  assert.deepEqual(await call({}, input), { status: 'failed', code: 'download' });
  assert.deepEqual(await call({}, { ...input, url: request.url }), { status: 'failed', code: 'request' });
  assert.deepEqual(await call({}, { ...input, filename: 'eeg.edf' }), { status: 'failed', code: 'request' });
  const selected = await targetSetup(t, {}, filename);
  assert.deepEqual(await selected.save({ url }, { download }), { status: 'saved', filename: 'chosen.pdf' });
  assert.equal(await fs.readFile(selected.file, 'utf8'), '%PDF-1.4\n');
});
