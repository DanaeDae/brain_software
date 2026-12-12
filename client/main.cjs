const { app, BrowserWindow, ipcMain, Tray, Menu, dialog, session, screen, powerMonitor, powerSaveBlocker } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { randomUUID, X509Certificate } = require('node:crypto');
const { createDiagnostics } = require('./diagnostics.cjs');
const { saveDiagnostics } = require('./diagnostics-save.cjs');
const { saveRecording, authorizeRecordingSender, createRecordingFileStore } = require('./record-save.cjs');
const { readInformation, readDisk, readInstallationTime } = require('./system-information.cjs');
const { handleBeforeQuit, createBackendExitChannel, createExitRequest, keepWindowsAwake } = require('./lifecycle.cjs');
const root = __dirname;
const runtime = require('./runtime.cjs').getRuntime(root, process.platform, path, process.env, { packaged: app.isPackaged, resources: process.resourcesPath });
const appIcon = process.platform === 'darwin' ? undefined : path.join(root, 'icon.ico');
const trayIcon = process.platform === 'darwin' ? path.join(root, 'trayTemplate.png') : appIcon;
const loginMinimum = { width: 480, height: 320 };
const workstationMinimum = { width: 1280, height: 720 };
const data = runtime.data;
const stateFile = path.join(data, 'runtime', 'desktop.json');
const frontend = runtime.frontend;
const executable = runtime.executable;
const windows = new Map();
const recordingFiles = createRecordingFileStore();
let processRef, backendExitChannel, tray, quitting = false, base = '';
const runId = randomUUID().replaceAll('-', '');
let diagnostics, resourceTimer, diagnosticsClosed = false;
const events = new Map();
app.setName(app.isPackaged ? '数字化脑电图机控制软件' : 'EEG-Electron-Validation');
let profileError;
try {
  app.setPath('userData', path.join(data, 'electron-profile'));
} catch (error) {
  profileError = error;
}
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function startBackend() {
  const started = performance.now();
  try {
    const origin = await launchBackend();
    diagnostics.record('backend_connected', { elapsed_ms: Math.round(performance.now() - started) });
    return origin;
  } catch (error) {
    diagnostics.record('backend_connect_failed', { elapsed_ms: Math.round(performance.now() - started) });
    throw error;
  }
}
async function launchBackend() {
  fs.mkdirSync(path.dirname(stateFile), { recursive: true });
  try { fs.unlinkSync(stateFile); } catch (e) { if (e.code !== 'ENOENT') throw e; }
  const child = processRef = spawn(executable, [...runtime.prefix, 'desktop-serve', '--tls', '--parent-stdio', '--port', '8000', '--runtime-file', stateFile, '--frontend-dir', frontend], {
    cwd: app.isPackaged ? process.resourcesPath : root, windowsHide: true, env: { ...process.env, EEG_DATA_DIR: data, EEG_DIAGNOSTIC_RUN_ID: runId, ...(runtime.pythonPath ? { PYTHONPATH: runtime.pythonPath } : {}), PYTHONUTF8: '1' }, stdio: ['pipe', 'pipe', 'ignore']
  });
  const exitChannel = backendExitChannel = createBackendExitChannel(child);
  let spawnError, identity, output = '', ready = false;
  child.stdout.setEncoding('utf8');
  child.stdout.on('data', chunk => {
    if (spawnError) return;
    output += chunk;
    let newline;
    while ((newline = output.indexOf('\n')) >= 0) {
      const line = output.slice(0, newline);
      output = output.slice(newline + 1);
      if (identity) {
        exitChannel.receive(line);
        continue;
      }
      try {
        const value = JSON.parse(line);
        if (line.length > 4096 || value.product !== 'aible-digital-eeg' || value.protocol !== 1
          || !Number.isInteger(value.port) || value.port < 1 || value.port > 65535
          || typeof value.instance_id !== 'string' || !/^[0-9a-f]{32}$/.test(value.instance_id)
          || typeof value.tls_fingerprint !== 'string' || !/^[0-9a-f]{64}$/.test(value.tls_fingerprint)) {
          throw new Error('本地服务身份信息无效');
        }
        identity = value;
      } catch (error) {
        spawnError = error;
        return;
      }
    }
    if (output.length > 4096) {
      if (!identity) spawnError = new Error('本地服务身份信息无效');
      output = '';
    }
  });
  child.stdout.on('error', error => { spawnError = error; });
  child.once('spawn', () => diagnostics.record('backend_spawned'));
  child.on('error', e => {
    spawnError = e;
    diagnostics.record('backend_spawn_failed');
  });
  child.once('exit', code => {
    const forced = exitChannel.exitMode === 'forced';
    const expected = quitting || forced || (exitChannel.exitMode === 'graceful' && code === 0);
    const event = forced ? 'backend_force_stopped' : expected ? 'backend_stopped' : 'backend_exited';
    diagnostics.record(event, { exit_code: code });
    if (expected || desktopExit.pending || !base || !ready) return;
    const win = windows.get('脑机接口工作站');
    if (win && !win.isDestroyed() && win.webContents.getURL().startsWith(base + '/')) {
      win.webContents.send('backend-process-exited');
    }
  });
  const deadline = Date.now() + 45000;
  const network = session.defaultSession;
  let origin;
  while (Date.now() < deadline) {
    if (spawnError) throw spawnError;
    if (child.exitCode !== null || child.signalCode !== null) throw new Error('本地服务已退出。请查看运行数据目录中的 logs 文件夹。');
    if (identity && !origin) {
      origin = `https://127.0.0.1:${identity.port}`;
      const fingerprint = identity.tls_fingerprint;
      network.setCertificateVerifyProc(({ hostname, certificate }, callback) => {
        if (hostname !== '127.0.0.1') return callback(-3);
        let verified = false;
        try {
          const peer = new X509Certificate(certificate.data);
          const now = Date.now();
          verified = peer.fingerprint256.replaceAll(':', '').toLowerCase() === fingerprint
            && peer.checkIP(hostname) === hostname
            && Date.parse(peer.validFrom) <= now && now < Date.parse(peer.validTo);
        } catch { /* Reject invalid certificates. */ }
        callback(verified ? 0 : -2);
      });
    }
    if (origin) {
      try {
        const response = await network.fetch(`${origin}/api/health`, {
          credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(1500),
        });
        const health = await response.json();
        if (response.ok && health.status === 'ok' && health.instance_id === identity.instance_id
          && health.product === identity.product && health.protocol === identity.protocol
          && health.backend_url === origin) {
          ready = true;
          return origin;
        }
      } catch { /* The child can report readiness just before the socket begins serving. */ }
    }
    await wait(200);
  }
  throw new Error('本地服务启动超时。请查看运行数据目录中的 logs 文件夹。');
}
function createWindow(name, url) {
  const win = new BrowserWindow({ width: 1120, height: 720, minWidth: loginMinimum.width, minHeight: loginMinimum.height,
    show: false, frame: false, icon: appIcon, webPreferences: { preload: path.join(root, 'preload.cjs'), contextIsolation: true, sandbox: true, nodeIntegration: false } });
  windows.set(name, win);
  const contentsId = win.webContents.id;
  const contents = win.webContents;
  win.once('ready-to-show', () => win.show());
  function updateMinimumSize(target) {
    if (!target.startsWith(base + '/')) return;
    const inWorkstation = /^#\/(?:workstation|admin)(?:[/?#]|$)/.test(new URL(target).hash);
    const { width, height } = inWorkstation ? workstationMinimum : loginMinimum;
    const [minWidth, minHeight] = win.getMinimumSize();
    if (minWidth !== width || minHeight !== height) win.setMinimumSize(width, height);
  }
  contents.on('did-navigate', (_event, target) => updateMinimumSize(target));
  contents.on('did-navigate-in-page', (_event, target, isMainFrame) => {
    if (isMainFrame) updateMinimumSize(target);
  });
  win.webContents.on('dom-ready', () => { void win.webContents.insertCSS('.login-drag-region, .titlebar-drag-region { -webkit-app-region: drag; }'); });
  win.on('closed', () => { recordingFiles.invalidateSender(contents); windows.delete(name); events.delete(contentsId); });
  contents.on('destroyed', () => recordingFiles.invalidateSender(contents));
  for (const [event, code] of [['minimize',6], ['maximize',7], ['unmaximize',8], ['restore',8]]) win.on(event, () => {
    const id = events.get(win.webContents.id); if (id) win.webContents.send('host-event', id, code, '');
  });
  win.on('close', e => { if (!quitting) { e.preventDefault(); const id=events.get(win.webContents.id); if(id) win.webContents.send('host-event', id, 10, ''); else win.hide(); } });
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', (e, target) => { if (!target.startsWith(base + '/')) e.preventDefault(); });
  win.webContents.on('render-process-gone', (_event, details) => {
    recordingFiles.invalidateSender(contents);
    if (!quitting && details.reason !== 'clean-exit') diagnostics.record('renderer_exited', { exit_code: details.exitCode });
  });
  void win.loadURL(url).catch(() => diagnostics.record('window_load_failed'));
  return win;
}
function reply(code=0, data='') { return { code, data }; }
function isBackendRunning() {
  return Boolean(processRef?.pid && processRef.exitCode === null && processRef.signalCode === null);
}

const exitTaskNames = {
  preparing: '采集准备',
  recording: '脑电采集',
  paused: '暂停中的脑电采集',
  saving: '采集记录保存',
  firmware: '采集盒固件操作',
  impedance: '阻抗检测',
  export: '检查记录导出',
  report: '频谱报告生成',
};
const trayTooltip = '脑机接口工作站 - Electron 验证版';
function exitTaskList(tasks) {
  return tasks.map(task => Object.hasOwn(exitTaskNames, task) ? exitTaskNames[task] : '后台任务').join('、');
}
let exitProgress = trayTooltip;
function showExitProgress(status) {
  let message = trayTooltip;
  if (status?.state === 'busy') message = `等待${exitTaskList(status.tasks)}完成…`;
  if (status?.state === 'closing') message = '正在退出工作站…';
  if (status?.state === 'shutdown_timeout') message = '本地服务退出超时';
  if (status?.state === 'unavailable') message = '正在等待本地服务响应…';
  if (!tray || tray.isDestroyed() || message === exitProgress) return;
  exitProgress = message;
  tray.setToolTip(message);
}
function showExitDialog(options) {
  const win = windows.get('脑机接口工作站');
  return win && !win.isDestroyed() && win.isVisible()
    ? dialog.showMessageBox(win, options)
    : dialog.showMessageBox(options);
}
function showExitError() {
  dialog.showErrorBox(app.getName(), '退出时发生错误，请重试。');
}
const desktopExit = createExitRequest({
  backend: () => isBackendRunning() ? backendExitChannel : null,
  shutdownTimeoutMs: process.platform === 'win32' ? 20_000 : undefined,
  async chooseDirectExit(tasks, { timedOut = false, signal } = {}) {
    let message = tasks ? `${exitTaskList(tasks)}正在进行。` : '本地服务暂未响应。';
    const detail = [];
    if (timedOut) {
      message = '本地服务退出超时。';
      detail.push('继续等待会在本地服务退出后自动关闭工作站。直接退出将中断本地服务的收尾。');
    } else {
      detail.push('继续等待会在后台任务结束后自动退出。直接退出将中断未完成的任务。');
    }
    if (!timedOut && (!tasks || tasks.some(task => ['recording', 'paused', 'saving'].includes(task)))) {
      detail.push('尚未保存的采集数据可能丢失。');
    }
    if (!timedOut && (!tasks || tasks.includes('firmware'))) {
      detail.push('固件写入被中断时，采集盒可能无法正常使用。');
    }
    const { response } = await showExitDialog({
      type: 'warning', title: '退出工作站', message, detail: detail.join('\n'),
      buttons: ['继续等待', '直接退出'], defaultId: 0, cancelId: 0, signal,
    });
    return response === 1;
  },
  showSaveFailure: () => showExitDialog({
    type: 'warning', message: '采集记录未能完成保存。请检查采集记录后重试退出。', buttons: ['确定'],
  }),
  showExitError,
  progress: showExitProgress,
  disconnect: () => session.defaultSession.closeAllConnections(),
  quit: () => { quitting = true; app.quit(); },
});
function requestExit() {
  if (quitting) return;
  const wasPending = desktopExit.pending;
  const result = desktopExit.request();
  if (!wasPending) void result.catch(showExitError);
}

let reconnecting;
ipcMain.handle('reconnect-backend', async event => {
  const win = windows.get('脑机接口工作站');
  const frame = event.senderFrame;
  if (quitting || desktopExit.pending || !base || !win || win.isDestroyed() || win.webContents !== event.sender
    || !frame || frame !== event.sender.mainFrame || frame.origin !== base) return 'failed';
  if (reconnecting) return reconnecting;
  if (isBackendRunning()) return 'running';

  const hash = new URL(frame.url).hash || '#/login';
  reconnecting = (async () => {
    let origin;
    try {
      origin = await startBackend();
    } catch {
      // A failed launch can leave a child that never completed verification.
      if (isBackendRunning()) processRef.kill();
      return 'failed';
    }
    if (quitting || !isBackendRunning()) return 'failed';
    base = origin;
    if (!win.isDestroyed()) {
      recordingFiles.invalidateSender(win.webContents);
      try {
        await win.loadURL(`${base}/${hash}`);
      } catch {
        diagnostics.record('window_load_failed');
        return 'failed';
      }
    }
    return 'restarted';
  })().finally(() => { reconnecting = undefined; });
  return reconnecting;
});
async function authorisedSystemSender(event) {
  const sender = BrowserWindow.fromWebContents(event.sender);
  if (!sender || !base || !event.sender.getURL().startsWith(base + '/')) return false;
  try {
    const response = await event.sender.session.fetch(base + '/api/auth/me', { credentials: 'include', signal: AbortSignal.timeout(3000) });
    if (!response.ok) return false;
    const user = await response.json();
    return !user.must_change_password;
  } catch { return false; }
}
ipcMain.handle('system-information', async event => {
  if (!await authorisedSystemSender(event)) throw new Error('请先登录');
  return { ...readInformation(undefined, screen), installed_at: await readInstallationTime({
    platform: process.platform, packaged: app.isPackaged, executable: app.getPath('exe'),
  }) };
});
ipcMain.handle('system-disk', async event => {
  if (!await authorisedSystemSender(event)) throw new Error('请先登录');
  return readDisk(data);
});
let savingDiagnostics = false;
ipcMain.handle('save-diagnostics-bundle', async (event, range, kind = 'system') => {
  const win = windows.get('脑机接口工作站');
  const trusted = () => win && !win.isDestroyed() && win.webContents === event.sender
    && event.senderFrame === event.sender.mainFrame && base
    && event.sender.getURL().startsWith(base + '/');
  if (!trusted()) return { status: 'failed', code: 'forbidden' };
  if (kind !== 'system' && kind !== 'all') return { status: 'failed', code: 'range' };
  if (savingDiagnostics) return { status: 'failed', code: 'busy' };
  savingDiagnostics = true;
  const currentSession = event.sender.session;
  const combined = kind === 'all';
  const endpoint = combined ? 'logs' : 'diagnostics';
  try {
    return await saveDiagnostics(range, {
      authorize: async () => {
        if (!trusted()) return { code: 'session' };
        const cookies = await currentSession.cookies.get({ url: base + '/api/auth/me', name: 'eeg_session' });
        if (cookies.length !== 1) return { code: 'session' };
        const response = await currentSession.fetch(base + '/api/auth/me', {
          credentials: 'include', redirect: 'error', signal: AbortSignal.timeout(3000),
        });
        if (!response.ok) return { code: 'session' };
        const user = await response.json();
        if (user.role !== 'admin' || user.must_change_password) return { code: 'forbidden' };
        const current = await currentSession.cookies.get({ url: base + '/api/auth/me', name: 'eeg_session' });
        return current[0]?.value === cookies[0].value ? { token: cookies[0].value } : { code: 'session' };
      },
      selectFile: async () => {
        const selected = await dialog.showSaveDialog(win, {
          title: combined ? '导出全部日志' : '导出诊断包',
          defaultPath: `EEG-${combined ? '全部日志' : '诊断'}-${new Date().toISOString().slice(0, 10)}.zip`,
          filters: [{ name: 'ZIP 文件', extensions: ['zip'] }],
        });
        return selected.canceled ? undefined : selected.filePath;
      },
      download: params => currentSession.fetch(`${base}/api/admin/${endpoint}/bundle?${params}`, {
        credentials: 'include', redirect: 'error', signal: AbortSignal.timeout(60000),
      }),
    });
  } finally {
    savingDiagnostics = false;
  }
});
let savingRecording = false;
function recordingContext(event) {
  const currentSession = event.sender.session;
  return {
    sender: event.sender, session: currentSession, base,
    authorize: options => authorizeRecordingSender(event, { win: windows.get('脑机接口工作站'), base, currentSession }, options),
    download: (url, { signal } = {}) => currentSession.fetch(url, { credentials: 'include', redirect: 'error', signal }),
  };
}
async function selectRecordingFile(filename) {
  const extension = path.extname(filename).slice(1).toLowerCase();
  const selected = await dialog.showSaveDialog(windows.get('脑机接口工作站'), {
    title: '另存为', defaultPath: path.join(app.getPath('downloads'), filename),
    filters: [{ name: `${extension.toUpperCase()} 文件`, extensions: [extension] }],
    properties: ['showOverwriteConfirmation'],
  });
  return selected.canceled ? undefined : selected.filePath;
}
ipcMain.handle('choose-recording-file', async (event, filename) => {
  if (savingRecording) return { status: 'failed', code: 'busy' };
  savingRecording = true;
  try { return await recordingFiles.choose(filename, { ...recordingContext(event), selectFile: selectRecordingFile }); }
  finally { savingRecording = false; }
});
ipcMain.handle('save-recording-to-file', async (event, request) => {
  if (savingRecording) return { status: 'failed', code: 'busy' };
  savingRecording = true;
  try { return await recordingFiles.save(request, recordingContext(event)); }
  finally { savingRecording = false; }
});
ipcMain.handle('release-recording-file', async (event, saveId) => {
  await recordingFiles.release(saveId, { sender: event.sender, session: event.sender.session });
});
ipcMain.handle('save-recording', async (event, request) => {
  if (savingRecording) return { status: 'failed', code: 'busy' };
  savingRecording = true;
  const currentSession = event.sender.session;
  try {
    return await saveRecording(request, {
      base,
      authorize: () => authorizeRecordingSender(event, {
        win: windows.get('脑机接口工作站'), base, currentSession,
      }),
      selectFile: selectRecordingFile,
      download: (url, { signal } = {}) => currentSession.fetch(url, { credentials: 'include', redirect: 'error', signal }),
    });
  } finally {
    savingRecording = false;
  }
});
ipcMain.handle('host-call', async (event, id, plugin, method, args) => {
  const sender = BrowserWindow.fromWebContents(event.sender);
  if (!sender || !event.sender.getURL().startsWith(base + '/')) return reply(-1);
  if (plugin === 'Utils' && method === 'key_read') return reply(0, ({product:'脑机接口工作站',topmost:'0',maximize:'0'})[args[3]] ?? '');
  if (plugin !== 'Browser') return reply(-1);
  if (method === 'bind_window') { events.set(event.sender.id, id); return null; }
  if (method === 'bind_frame' || method === 'send_msg') return null;
  const [name, ...rest] = args;
  if (name === '#internal#-entrance' && method === 'close') {
    if (quitting || desktopExit.pending) return reply();
    if (isBackendRunning()) {
      try {
        const response = await event.sender.session.fetch(base + '/api/acquisition/sessions/exit-status', {
          credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(3000),
        });
        if (!response.ok) throw new Error('状态检查失败');
        const status = await response.json();
        if (status.active) {
          let message = '正在采集，请先停止记录并等待保存完成，再退出客户端。';
          if (status.firmware) message = '采集盒正在进行固件操作，请等待操作完成后再退出客户端。';
          else if (status.impedance) message = '正在检测阻抗，请等待检测结束后再退出客户端。';
          await dialog.showMessageBox(sender, { type:'info', message, buttons:['确定'] });
          return reply();
        }
      } catch {
        if (isBackendRunning()) {
          await dialog.showMessageBox(sender, { type:'warning', message:'无法确认采集状态，请检查本地服务后重试。', buttons:['确定'] });
          return reply();
        }
      }
    }
    requestExit();
    return reply();
  }
  const win = windows.get(name);
  if (!win || win.isDestroyed()) return reply(-2);
  switch (method) {
    case 'show': win.show(); win.focus(); break;
    case 'hide': win.hide(); break;
    case 'close': setTimeout(() => { if (!win.isDestroyed()) win.close(); }, 100); break;
    case 'minimize': win.minimize(); break;
    case 'maximize': win.maximize(); break;
    case 'restore': win.unmaximize(); win.restore(); break;
    case 'topmost': win.setAlwaysOnTop(Boolean(rest[0])); break;
    case 'resize': win.setSize(Number(rest[0]), Number(rest[1])); break;
    case 'grid_view': win.center(); break;
    case 'load_url': if (!String(rest[0]).startsWith(base + '/')) return reply(-1); await win.loadURL(rest[0]); break;
    case 'drag': break;
    default: return reply(-1);
  }
  return reply();
});
if (!app.requestSingleInstanceLock()) app.quit();
else {
  diagnostics = createDiagnostics({ dataDir: data, runId, version: app.getVersion() });
  diagnostics.record('client_started');
  app.on('activate', () => {
    const main = windows.get('脑机接口工作站');
    if (main) { main.show(); main.focus(); }
    else if (base) createWindow('脑机接口工作站', `${base}/#/login`);
  });
  app.on('second-instance', () => { const w=windows.get('脑机接口工作站'); if(w) { w.show(); w.focus(); } });
  app.whenReady().then(async () => {
    try {
      if (profileError) throw profileError;
      // Electron measures CPU between consecutive reads. The first read seeds the interval.
      try { app.getAppMetrics(); } catch { /* Resource telemetry is optional. */ }
      resourceTimer = setInterval(() => {
        try { diagnostics.recordResources(app.getAppMetrics()); } catch { /* Skip an unavailable sample. */ }
      }, 60_000).unref();
      keepWindowsAwake({ app, platform: process.platform, powerMonitor, powerSaveBlocker });
      session.defaultSession.cookies.on('changed', (_event, cookie) => {
        if (cookie.name === 'eeg_session') recordingFiles.invalidateSession(session.defaultSession);
      });
      if (process.env.EEG_ELECTRON_TEST_DOWNLOADS === '1') {
        session.defaultSession.on('will-download', (_event, item) => {
          const dir = path.join(data, 'downloads'); fs.mkdirSync(dir, {recursive:true});
          item.setSavePath(path.join(dir, path.basename(item.getFilename())));
        });
      }
      base = await startBackend();
      createWindow('脑机接口工作站', `${base}/#/login`);
      tray = new Tray(trayIcon);
      tray.setToolTip(trayTooltip);
      tray.setContextMenu(Menu.buildFromTemplate([
        { label: '打开', click: () => windows.get('脑机接口工作站')?.show() },
        { label: '退出', click: requestExit },
      ]));
      tray.on('double-click', () => windows.get('脑机接口工作站')?.show());
    } catch (error) {
      diagnostics.record('client_start_failed');
      const message = ['ENOSPC', 'EACCES', 'EPERM'].includes(error.code)
        ? '请检查磁盘剩余空间和运行数据目录权限。'
        : '本地服务未能启动。请查看运行数据目录中的 logs 文件夹。';
      dialog.showErrorBox('启动失败', message);
      quitting = true;
      app.quit();
    }
  });
  app.on('window-all-closed', () => { if (quitting) app.quit(); });
  app.on('before-quit', event => handleBeforeQuit(event, {
    quitting, backendReady: Boolean(base) && isBackendRunning(),
    requestExit,
    shutdown: () => {
      quitting = true;
      if (!base && isBackendRunning()) processRef.kill(); // Clean up a child that failed startup.
    },
  }));
  app.on('will-quit', event => {
    clearInterval(resourceTimer);
    if (diagnosticsClosed) return;
    event.preventDefault();
    diagnostics.record('client_stopped');
    const timeout = setTimeout(() => { diagnosticsClosed = true; app.quit(); }, 1500);
    void diagnostics.close().finally(() => {
      clearTimeout(timeout);
      if (!diagnosticsClosed) { diagnosticsClosed = true; app.quit(); }
    });
  });
}
