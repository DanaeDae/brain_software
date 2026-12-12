const { randomUUID } = require('node:crypto');
const fs = require('node:fs');
const fileOperations = require('node:fs/promises');
const { rename, rm, realpath, lstat } = fileOperations;
const path = require('node:path');
const { Readable, Transform } = require('node:stream');
const { pipeline } = require('node:stream/promises');

const failed = code => ({ status: 'failed', code });
const EXPORT_MAX_BYTES = 2 * 1024 ** 3; // backend domain/exports.py: ExportLimits.max_bytes
const PDF_MAX_BYTES = 16 * 1024 ** 2;
const UUID_SEGMENT = '[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}';
const REPORT_DOWNLOAD = new RegExp(`^/api/spectral-reports/${UUID_SEGMENT}/pdf/${UUID_SEGMENT}/download$`);

function attachmentExtension(filename) {
  if (typeof filename !== 'string' || filename.length > 255
    || /[<>:"/\\|?*\x00-\x1f\x7f]/.test(filename)
    || /^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])[ .]*(?:\.|$)/i.test(filename)
    || !/^.+\.(edf|bdf|zip|pdf)$/i.test(filename)) return;
  return path.extname(filename).toLowerCase();
}

function recordingRequest(request, base) {
  if (!request || typeof request.url !== 'string') return;
  const { filename } = request;
  const extension = attachmentExtension(filename);
  if (!extension) return;
  const pathname = request.url.startsWith(base + '/') ? request.url.slice(base.length) : request.url;
  if (extension === '.pdf') {
    if (!REPORT_DOWNLOAD.test(pathname)) return;
    return { url: base + pathname, filename, maxBytes: PDF_MAX_BYTES, preselected: true, pdf: true };
  }
  if (/^\/api\/exports\/[A-Za-z0-9_-]{1,128}\/download$/.test(pathname)) {
    return { url: base + pathname, filename, maxBytes: EXPORT_MAX_BYTES, preselected: true };
  }
  const legacy = /^\/api\/patients\/([^/?#]+)\/records\/[1-9]\d*\/download$/.exec(pathname);
  if (!legacy) return;
  let patient;
  try { patient = decodeURIComponent(legacy[1]); } catch { return; }
  if (!patient || patient.length > 64 || patient === '.' || patient === '..' || /[/\\?#\x00-\x1f\x7f]/.test(patient)) return;
  return { url: base + pathname, filename, maxBytes: Number.MAX_SAFE_INTEGER };
}

async function authorizeRecordingSender(event, { win, base, currentSession }, { cookieOnly = false, expectedCookie } = {}) {
  const trusted = () => win && !win.isDestroyed() && win.webContents === event.sender
    && event.senderFrame === event.sender.mainFrame && currentSession === event.sender.session
    && base && event.sender.getURL().startsWith(base + '/');
  try {
    if (!trusted()) return { code: 'session' };
    const cookies = await currentSession.cookies.get({ url: base + '/api/auth/me', name: 'eeg_session' });
    const cookie = cookies.length === 1 ? cookies[0].value : undefined;
    if (!cookie || !trusted() || (expectedCookie !== undefined && cookie !== expectedCookie)) return { code: 'session' };
    if (cookieOnly) return { cookie };
    const response = await currentSession.fetch(base + '/api/auth/me', {
      credentials: 'include', redirect: 'error', signal: AbortSignal.timeout(3000),
    });
    if (!response.ok) return { code: 'session' };
    const user = await response.json();
    if (!Number.isSafeInteger(user.id) || user.id <= 0 || user.must_change_password !== false) return { code: 'forbidden' };
    const current = await currentSession.cookies.get({ url: base + '/api/auth/me', name: 'eeg_session' });
    if (!trusted() || current.length !== 1 || current[0].value !== cookie) return { code: 'session' };
    return { cookie, token: `${cookie}:${user.id}` };
  } catch { return { code: 'session' }; }
}

async function saveRecording(request, { base, authorize, selectFile, download, signal,
  validateDestination = async () => {}, finalize = async (temporary, destination) => { await rename(temporary, destination); return destination; } }) {
  const attachment = recordingRequest(request, base);
  if (!attachment) return failed('request');
  let temporary, response;
  let failure = 'download';
  try {
    signal?.throwIfAborted();
    const initial = await authorize();
    if (!initial.token) return failed(initial.code ?? 'session');
    failure = 'save';
    const destination = await selectFile(attachment.filename);
    if (!destination) return { status: 'cancelled' };
    const before = await authorize();
    if (before.token !== initial.token) return failed(before.code ?? 'session');
    await validateDestination();
    failure = 'download';
    response = await download(attachment.url, { signal });
    signal?.throwIfAborted();
    const contentType = response.headers.get('content-type')?.split(';')[0].trim().toLowerCase();
    const length = response.headers.get('content-length');
    const expected = length === null ? undefined : Number(length);
    const mediaTypes = attachment.pdf ? ['application/pdf'] : ['application/octet-stream', 'application/zip'];
    if (response.status !== 200 || !response.body || !mediaTypes.includes(contentType)
      || (attachment.pdf && (!expected || expected < 6))
      || (expected !== undefined && (!Number.isSafeInteger(expected) || expected < 0 || expected > attachment.maxBytes))) {
      await response.body?.cancel();
      return failed(({ 401: 'session', 403: 'forbidden', 404: 'missing', 409: 'unavailable', 429: 'busy' })[response.status] ?? 'download');
    }
    failure = 'save';
    await validateDestination();
    temporary = path.join(path.dirname(destination), `.eeg-record-${randomUUID()}.tmp`);
    let written = 0;
    const limit = new Transform({
      transform(chunk, _encoding, callback) {
        written += chunk.length;
        if (written > attachment.maxBytes || (expected !== undefined && written > expected)) callback(new Error('Recording exceeded expected size'));
        else callback(null, chunk);
      },
    });
    await pipeline(Readable.fromWeb(response.body), limit, fs.createWriteStream(temporary, { flags: 'wx', mode: 0o600 }), { signal });
    if (expected !== undefined && written !== expected) return failed('download');
    const after = await authorize();
    if (after.token !== initial.token) return failed(after.code ?? 'session');
    await validateDestination();
    const saved = await finalize(temporary, destination);
    try {
      await fileOperations.rm(temporary, { force: true });
      temporary = undefined;
    } catch { /* Publication succeeded; finally retries a transient temporary-file lock. */ }
    return { status: 'saved', filename: path.basename(saved) };
  } catch (error) {
    return failed(signal?.aborted ? 'session' : error?.recordingCode ?? failure);
  } finally {
    if (response?.body && !response.body.locked) await response.body.cancel().catch(() => {});
    if (temporary) await rm(temporary, { force: true }).catch(() => {});
  }
}

function createRecordingFileStore({ now = Date.now, ttlMs = 30 * 60 * 1000, maxEntries = 8 } = {}) {
  const targets = new Map();
  const revoke = id => {
    const entry = targets.get(id);
    if (entry) {
      targets.delete(id);
      entry.controller.abort();
    }
  };
  const owned = (entry, context) => entry.sender === context.sender && entry.session === context.session;
  const prune = () => {
    for (const [id, entry] of targets) if (!entry.inUse && now() - entry.created >= ttlMs) revoke(id);
  };
  const sameFile = (a, b) => !a && !b || a && b && a.isFile() && b.isFile()
    && !a.isSymbolicLink() && !b.isSymbolicLink() && a.dev === b.dev && a.ino === b.ino
    && a.size === b.size && a.mtimeMs === b.mtimeMs;
  const targetStat = destination => {
    try { return fs.lstatSync(destination); }
    catch (error) { if (error.code !== 'ENOENT') throw error; }
  };
  const validateTarget = entry => {
    const directory = fs.realpathSync(entry.parent);
    const stat = fs.lstatSync(entry.parent);
    if (directory !== entry.directory || !stat.isDirectory() || stat.isSymbolicLink()
      || stat.dev !== entry.dev || stat.ino !== entry.ino
      || !sameFile(entry.existing, targetStat(entry.destination))) throw new Error('Export target changed');
  };
  return {
    async choose(filename, context) {
      prune();
      const extension = attachmentExtension(filename);
      if (!extension) return failed('request');
      try {
        const initial = await context.authorize({ cookieOnly: extension !== '.pdf' });
        if (!initial.cookie) return failed(initial.code ?? 'session');
        const destination = await context.selectFile(filename);
        if (!destination) return { status: 'cancelled' };
        const confirmed = await context.authorize({ expectedCookie: initial.cookie });
        if (!confirmed.token || (initial.token && confirmed.token !== initial.token)) return failed(confirmed.code ?? 'session');
        if (typeof destination !== 'string' || !path.isAbsolute(destination)) return failed('save');
        const parent = path.dirname(destination);
        const directory = await realpath(parent);
        const stat = await lstat(parent);
        const existing = targetStat(destination);
        if (!stat.isDirectory() || stat.isSymbolicLink() || existing && (!existing.isFile() || existing.isSymbolicLink())) return failed('save');
        while (targets.size >= maxEntries) revoke(targets.keys().next().value);
        const saveId = randomUUID();
        targets.set(saveId, { sender: context.sender, session: context.session, token: confirmed.token,
          destination, parent, directory, existing, extension,
          dev: stat.dev, ino: stat.ino, created: now(), inUse: false, controller: new AbortController() });
        return { status: 'selected', saveId };
      } catch { return failed('save'); }
    },
    async save(request, context) {
      prune();
      if (!request || typeof request.saveId !== 'string'
        || !/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(request.saveId)) return failed('request');
      const entry = targets.get(request.saveId);
      if (!entry || entry.inUse) return failed('request');
      if (!owned(entry, context)) return failed('session');
      entry.inUse = true;
      try {
        const attachment = recordingRequest(request, context.base);
        if (!attachment || Object.keys(request).some(key => !['saveId', 'url', 'filename'].includes(key))
          || path.extname(attachment.filename).toLowerCase() !== entry.extension
          || !attachment.preselected) return failed('request');
        const authorize = async () => {
          const current = await context.authorize();
          if (targets.get(request.saveId) !== entry || current.token !== entry.token) {
            revoke(request.saveId);
            return { code: current.code ?? 'session' };
          }
          return current;
        };
        return await saveRecording(request, {
          base: context.base, authorize, download: context.download, signal: entry.controller.signal,
          selectFile: async () => entry.destination,
          validateDestination: () => validateTarget(entry),
          finalize: async (temporary, destination) => {
            const current = await authorize();
            if (current.token !== entry.token) throw Object.assign(new Error('Export authorization changed'), { recordingCode: current.code ?? 'session' });
            // Keep the last authorization/target check and atomic replacement in one
            // event-loop turn, so cookie/release events cannot interleave publication.
            validateTarget(entry);
            fs.renameSync(temporary, destination);
            return destination;
          },
        });
      } finally { targets.delete(request.saveId); }
    },
    async release(saveId, context) {
      const entry = targets.get(saveId);
      if (entry && owned(entry, context)) revoke(saveId);
    },
    invalidateSender(sender) {
      for (const [id, entry] of targets) if (entry.sender === sender) revoke(id);
    },
    invalidateSession(session) {
      for (const [id, entry] of targets) if (entry.session === session) revoke(id);
    },
  };
}

module.exports = { saveRecording, authorizeRecordingSender, createRecordingFileStore };
