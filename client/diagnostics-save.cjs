const { randomUUID } = require('node:crypto');
const fs = require('node:fs');
const { rename, rm } = require('node:fs/promises');
const path = require('node:path');
const { Readable, Transform } = require('node:stream');
const { pipeline } = require('node:stream/promises');

const DATE_TIME = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)$/;
const failed = code => ({ status: 'failed', code });

async function saveDiagnostics(range, { authorize, selectFile, download }) {
  if (!range || ![range.from, range.to].every(value => typeof value === 'string' && DATE_TIME.test(value))) {
    return failed('range');
  }
  const from = Date.parse(range.from), to = Date.parse(range.to);
  if (!(from < to) || to - from > 15 * 86400 * 1000) return failed('range');

  let temporary;
  let failure = 'generate';
  try {
    const initial = await authorize();
    if (!initial.token) return failed(initial.code);
    const destination = await selectFile();
    if (!destination) return { status: 'cancelled' };
    const before = await authorize();
    if (before.token !== initial.token) return failed(before.code ?? 'session');
    const response = await download(new URLSearchParams({ from: range.from, to: range.to }));
    if (!response.ok || !response.body || response.headers.get('content-type') !== 'application/zip') {
      await response.body?.cancel();
      const codes = { 401: 'session', 403: 'forbidden', 422: 'range', 429: 'busy' };
      return failed(codes[response.status] ?? 'generate');
    }
    const missingSources = (response.headers.get('X-EEG-Diagnostics-Missing-Sources') ?? '')
      .split(',').filter(source => source === 'client' || source === 'backend');
    failure = 'save';
    temporary = path.join(path.dirname(destination), `.eeg-diagnostics-${randomUUID()}.tmp`);
    let written = 0;
    const limit = new Transform({
      transform(chunk, _encoding, callback) {
        written += chunk.length;
        if (written > 70 * 1024 ** 2) callback(new Error('Diagnostic bundle exceeded limit'));
        else callback(null, chunk);
      },
    });
    await pipeline(Readable.fromWeb(response.body), limit, fs.createWriteStream(temporary, { flags: 'wx', mode: 0o600 }));
    const after = await authorize();
    if (after.token !== initial.token) return failed(after.code ?? 'session');
    await rename(temporary, destination);
    temporary = undefined;
    const auditIncomplete = response.headers.get('X-EEG-Audit-Incomplete') === '1';
    return {
      status: 'saved', filename: path.basename(destination), missingSources,
      ...(auditIncomplete ? { auditIncomplete } : {}),
    };
  } catch {
    return failed(failure);
  } finally {
    if (temporary) await rm(temporary, { force: true }).catch(() => {});
  }
}

module.exports = { saveDiagnostics };
