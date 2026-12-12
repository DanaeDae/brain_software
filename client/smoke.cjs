const { _electron: electron } = require('playwright');
const { expect } = require('@playwright/test');
const { spawn, spawnSync } = require('node:child_process');
const { once } = require('node:events');
const { createInterface } = require('node:readline');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const assert = require('node:assert/strict');
const { getRuntime } = require('./runtime.cjs');

async function enableDebugMode(page) {
  await page.getByRole('button', { name: '脑电采集工作站', exact: true }).click({ clickCount: 10 });
  const dialog = page.getByRole('dialog', { name: '开启暗门调试模式' });
  const mode = dialog.getByRole('switch', { name: '调试暗门', exact: true });
  await expect(mode).toHaveAttribute('aria-checked', 'false');
  await mode.locator('..').click();
  await expect(mode).toHaveAttribute('aria-checked', 'true');
  await dialog.getByRole('button', { name: '关闭', exact: true }).click();
  await expect(dialog).toBeHidden();
}

(async () => {
  // Data and keys stay beneath this temporary root, never in the user's data dir.
  const testRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'electron-eeg-test-'));
  const dir = path.join(testRoot, 'data');
  const screenshots = path.resolve(__dirname, '..', '.runtime-tools', 'electron-smoke');
  fs.mkdirSync(screenshots, { recursive: true });
  const env = { ...process.env, EEG_ELECTRON_DATA_DIR: dir, EEG_ELECTRON_TEST_DOWNLOADS: '1',
    EEG_DISK_WARNING_BYTES: String(Number.MAX_SAFE_INTEGER) };
  delete env.ELECTRON_RUN_AS_NODE;
  let app;
  let backendKilled = false;
  try {
    const packaged = process.env.EEG_PACKAGED_ELECTRON;
    const launch = () => electron.launch({ ...(packaged ? { executablePath: packaged, args: [] } : { args: [path.join(__dirname, 'main.cjs')] }), env, timeout: 60000 });
    app = await launch();
    let page = await app.firstWindow({ timeout: 60000 });
    await page.getByRole('heading', { name: '欢迎登录工作站', exact: true }).waitFor();
    assert.match(page.url(), /^https:\/\/127\.0\.0\.1:/);
    const getWindowSize = () => app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].getSize());
    const getWindowMinimumSize = () => app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].getMinimumSize());
    const loginSize = await getWindowSize();
    assert.deepEqual(await getWindowMinimumSize(), [480, 320]);
    const desktopCookie = async () => app.evaluate(async ({ session }) =>
      (await session.defaultSession.cookies.get({ name: 'eeg_session' }))[0]);
    const host = await app.evaluate(({ app }) => ({ packaged: app.isPackaged, resources: process.resourcesPath }));
    const runtime = getRuntime(__dirname, process.platform, path, env, host);
    const otherData = path.join(testRoot, 'other-data');
    const other = spawn(runtime.executable, [
      ...runtime.prefix, 'desktop-serve', '--tls', '--port', '8000',
      '--runtime-file', path.join(otherData, 'runtime', 'desktop.json'),
      '--frontend-dir', runtime.frontend,
    ], {
      env: { ...env, EEG_DATA_DIR: otherData, ...(runtime.pythonPath ? { PYTHONPATH: runtime.pythonPath } : {}), PYTHONUTF8: '1' },
      stdio: ['ignore', 'pipe', 'inherit'], windowsHide: true,
    });
    const output = createInterface({ input: other.stdout });
    try {
      const [line] = await once(output, 'line', { signal: AbortSignal.timeout(15000) });
      const { port } = JSON.parse(line);
      assert.notEqual(port, Number(new URL(page.url()).port));
      const failure = await app.evaluate(async ({ session }, port) => {
        try {
          await session.defaultSession.fetch(`https://127.0.0.1:${port}/api/health`, {
            credentials: 'omit', signal: AbortSignal.timeout(5000),
          });
          return null;
        } catch (error) { return error.message; }
      }, port);
      assert.match(failure, /ERR_CERT|ERR_FAILED/);
    } finally {
      output.close();
      if (other.exitCode === null && other.signalCode === null) {
        const exited = once(other, 'exit', { signal: AbortSignal.timeout(10000) });
        other.kill();
        await exited;
      }
    }

    assert.equal(await page.getByRole('button', { name: 'test', exact: true }).count(), 0);
    await page.screenshot({ path: path.join(screenshots, 'login-without-test.png'), animations: 'disabled' });
    assert.equal(await page.evaluate(async () => { try { await window.eegSystem.information(); return true; } catch { return false; } }), false);
    assert.equal(await page.evaluate(async () => { try { await window.eegSystem.disk(); return true; } catch { return false; } }), false);
    assert.deepEqual(await page.evaluate(() => window.eegSystem.saveRecording({
      url: '/api/exports/not-logged-in/download', filename: 'case.edf',
    })), { status: 'failed', code: 'session' });
    assert.deepEqual(await page.evaluate(() => window.eegSystem.chooseRecordingFile('case.edf')), { status: 'failed', code: 'session' });
    // The bridge must also reject attempts to recreate the removed windows.
    for (const name of ['eeg-window-test', 'eeg-window-acquisition']) {
      const code = await page.evaluate(name => new Promise(resolve => {
        const bridge = window.CefClient;
        const id = bridge.SetCallback(code => { bridge.RemoveCallback(id); resolve(Number(code)); });
        bridge.Call(id, 'Browser', 'create', name, `${location.origin}/#/login`);
      }), name);
      assert.ok(code < 0);
    }
    assert.equal(app.windows().length, 1);
    await page.getByLabel('账号', { exact: true }).fill('admin');
    await page.getByLabel('密码', { exact: true }).fill('admin');
    await page.getByRole('button', { name: '登录工作站' }).click();
    await page.waitForURL(/#\/change-password$/);
    await page.getByText('首次登录请修改密码', { exact: true }).waitFor();
    assert.deepEqual(await getWindowMinimumSize(), [480, 320]);
    await page.getByLabel('原密码', { exact: true }).fill('admin');
    await page.getByLabel('新密码', { exact: true }).fill('Test123456');
    await page.getByLabel('确认新密码', { exact: true }).fill('Test123456');
    await page.getByRole('button', { name: '确认修改', exact: true }).click();
    await page.waitForURL(/#\/login$/);
    await page.getByLabel('账号', { exact: true }).fill('admin');
    await page.getByLabel('密码', { exact: true }).fill('Test123456');
    await page.getByRole('button', { name: '登录工作站' }).click();
    await page.waitForURL(/workstation/, { timeout: 30000 });
    await enableDebugMode(page);
    assert.equal((await desktopCookie()).secure, true);
    console.log('PASS HTTPS、Secure Cookie、首次改密及移除子窗口的拒绝检查');

    const header = page.getByRole('banner', { name: '顶部操作栏' });
    const windowControls = header.getByRole('group', { name: '窗口操作', exact: true });
    await windowControls.locator('.titlebar-divider').waitFor();
    const restore = windowControls.getByRole('button', { name: '还原', exact: true });
    const maximize = windowControls.getByRole('button', { name: '最大化', exact: true });
    await restore.waitFor();
    assert.equal(await windowControls.getByRole('button').count(), 4);
    await header.screenshot({ path: path.join(screenshots, 'window-controls-desktop.png'), animations: 'disabled' });
    console.log('PASS 桌面端显示窗口操作及分隔线');
    assert.deepEqual(await getWindowMinimumSize(), [1280, 720]);
    await restore.click();
    await maximize.waitFor();
    const [restoredWidth, restoredHeight] = await getWindowSize();
    assert.ok(restoredWidth >= 1280 && restoredHeight >= 720, `工作站还原后尺寸过小: ${restoredWidth} × ${restoredHeight}`);
    const resized = await app.evaluate(({ BrowserWindow }) => {
      const win = BrowserWindow.getAllWindows()[0];
      win.setSize(900, 600);
      return win.getSize();
    });
    assert.deepEqual(resized, [1280, 720]);
    await maximize.click();
    await restore.waitFor();

    const native = await page.evaluate(async () => ({ info: await window.eegSystem.information(), disk: await window.eegSystem.disk() }));
    assert.ok(native.info.cpu && native.info.memory_bytes && native.info.resolution);
    assert.ok(native.disk && native.disk.total_bytes > 0);
    await page.getByRole('button', { name: '设置', exact: true }).click();
    const settings = page.getByRole('dialog', { name: '系统设置' });
    await settings.getByRole('tab', { name: '系统', exact: true }).click();
    await settings.getByRole('region', { name: '系统信息' }).getByText(native.info.cpu, { exact: true }).waitFor();
    await settings.getByRole('region', { name: '系统控制' }).getByText(/^已用 \d+\.\d{2} GB \/ \d+\.\d{2} GB$/).waitFor();
    await settings.getByRole('button', { name: '关闭', exact: true }).last().click();
    console.log('PASS 系统信息、数据磁盘与权限');

    const bundlePath = path.join(testRoot, 'diagnostics.zip');
    await app.evaluate(({ dialog }, filePath) => {
      dialog.showSaveDialog = async () => ({ canceled: false, filePath });
    }, bundlePath);
    await page.getByRole('button', { name: '管理后台', exact: true }).click();
    assert.deepEqual(await getWindowMinimumSize(), [1280, 720]);
    await page.getByRole('menuitem', { name: '本地服务管理', exact: true }).click();
    const fileAddresses = page.getByRole('region', { name: '文件地址', exact: true });
    await expect(fileAddresses.getByRole('row', { name: /客户端配置目录/ }))
      .toContainText(path.join(fs.realpathSync(dir), 'electron-profile'));
    await expect(fileAddresses.getByRole('row', { name: /桌面服务状态/ }))
      .toContainText(path.join(dir, 'runtime', 'desktop.json'));
    await page.getByRole('menuitem', { name: '日志管理', exact: true }).click();
    await page.getByRole('tab', { name: '全部日志', selected: true }).waitFor();
    const allBundlePath = path.join(testRoot, 'all-logs.zip');
    await app.evaluate(({ dialog }, filePath) => {
      dialog.showSaveDialog = async () => ({ canceled: false, filePath });
    }, allBundlePath);
    await page.getByRole('button', { name: '导出全部日志', exact: true }).click();
    await page.getByText('已保存 all-logs.zip', { exact: true }).waitFor();
    const inspector = getRuntime(__dirname, process.platform, path, env).executable;
    const combined = spawnSync(inspector, ['-c', [
      'import sys, zipfile',
      'with zipfile.ZipFile(sys.argv[1]) as archive:',
      '    assert set(archive.namelist()) == {"eeg-audit.csv", "events.jsonl", "manifest.json"}',
    ].join('\n'), allBundlePath], { encoding: 'utf8', windowsHide: true });
    assert.equal(combined.status, 0, combined.stderr || combined.error);
    await app.evaluate(({ dialog }, filePath) => {
      dialog.showSaveDialog = async () => ({ canceled: false, filePath });
    }, bundlePath);
    await page.getByRole('tab', { name: '系统日志', exact: true }).click();
    await page.getByRole('region', { name: '日志列表', exact: true })
      .getByText('本地服务已就绪', { exact: true }).waitFor();
    await page.getByRole('combobox', { name: '时间范围', exact: true }).press('Enter');
    await page.getByRole('option', { name: '前 N 分钟', exact: true }).click();
    await page.getByRole('spinbutton', { name: '分钟数', exact: true }).fill('15');
    await page.screenshot({ path: path.join(screenshots, 'system-logs.png'), animations: 'disabled' });
    await page.getByRole('button', { name: '导出诊断包', exact: true }).click();
    await page.getByText('已保存 diagnostics.zip', { exact: true }).waitFor();
    await expect(page.getByRole('dialog', { name: '导出诊断包', exact: true })).toBeHidden();
    const sourceRuntime = getRuntime(__dirname, process.platform, path, env);
    const inspected = spawnSync(inspector, ['-c', [
      'import json, sys, zipfile',
      'with zipfile.ZipFile(sys.argv[1]) as archive:',
      '    events = [json.loads(line) for line in archive.read("events.jsonl").splitlines()]',
      '    print(json.dumps([json.loads(archive.read("manifest.json")), events]))',
    ].join('\n'), bundlePath], { encoding: 'utf8', windowsHide: true });
    assert.equal(inspected.status, 0, inspected.stderr || inspected.error);
    const [manifest, logEvents] = JSON.parse(inspected.stdout);
    const clientEvent = logEvents.find(event => event.event_code === 'client_started');
    const backendEvent = logEvents.find(event => event.event_code === 'backend_ready');
    assert.ok(manifest.version && clientEvent && backendEvent);
    assert.equal(Date.parse(manifest.requested_to) - Date.parse(manifest.requested_from), 15 * 60_000);
    assert.equal(clientEvent.run_id, backendEvent.run_id);
    const clientReady = logEvents.find(event => event.event_code === 'backend_connected');
    assert.ok(clientReady?.details.elapsed_ms >= 0 && backendEvent.details.elapsed_ms >= 0);
    assert.ok(logEvents.every(event => Date.parse(manifest.requested_from) <= Date.parse(event.occurred_at)
      && Date.parse(event.occurred_at) < Date.parse(manifest.requested_to)));
    await page.getByRole('button', { name: '返回工作站', exact: true }).click();
    await page.waitForURL(/workstation/);
    console.log('PASS 管理员查询、诊断 ZIP 落盘与跨进程事件关联');
    await header.getByRole('button', { name: '账号菜单', exact: true }).click();
    await page.getByRole('menuitem', { name: '退出登录', exact: true }).click();
    await page.waitForURL(/#\/login$/);
    await expect.poll(getWindowSize).toEqual(loginSize);
    assert.deepEqual(await getWindowMinimumSize(), [480, 320]);
    await page.getByLabel('账号', { exact: true }).fill('admin');
    await page.getByLabel('密码', { exact: true }).fill('Test123456');
    await page.getByRole('button', { name: '登录工作站' }).click();
    await page.waitForURL(/workstation/);
    await restore.waitFor();
    console.log('PASS 工作站与管理后台窗口最小尺寸、缩放及注销还原');

    const api = (url, body) => page.evaluate(async ({ url, body }) => {
      const r = await fetch(url, { method: body ? 'POST' : 'GET', headers: body ? { 'Content-Type': 'application/json', 'X-EEG-Client': 'desktop' } : {}, body: body ? JSON.stringify(body) : undefined });
      const text = await r.text();
      if (!r.ok) throw new Error(`${url} ${r.status} ${text}`);
      return text ? JSON.parse(text) : null;
    }, { url, body });
    const patient = await api('/api/patients', { name: '测试患者', sex: 'male', birth_date: '2000-01-01', disease_type: '待评估', onset_date: '2020-06-01' });
    console.log('PASS 拒绝其他回环证书');
    await page.reload();
    await page.getByText(patient.name, { exact: true }).waitFor();
    console.log('PASS 患者创建与列表读取');

    // Populate test records after the backend releases the isolated database.
    const backendPid = JSON.parse(fs.readFileSync(path.join(dir, 'runtime', 'desktop.json'), 'utf8')).pid;
    const closed = app.waitForEvent('close');
    await app.evaluate(({ app }) => app.quit()).catch(() => {});
    await closed;
    app = undefined;
    let stopped = false;
    for (let i = 0; i < 100; i++) {
      try { process.kill(backendPid, 0); }
      catch (error) { if (error.code === 'ESRCH') { stopped = true; break; } throw error; }
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.ok(stopped, '维护前本地后端未正常退出');
    const seeded = spawnSync(inspector, ['-m', 'backend.tests.playback_fixture', '--owner', 'admin'], {
      cwd: path.resolve(__dirname, '..'),
      env: { ...env, EEG_DATA_DIR: dir, PYTHONPATH: sourceRuntime.pythonPath, PYTHONUTF8: '1' },
      encoding: 'utf8', timeout: 60000, windowsHide: true,
    });
    assert.equal(seeded.error, undefined);
    assert.equal(seeded.status, 0, seeded.stderr || seeded.stdout);
    app = await launch();
    page = await app.firstWindow({ timeout: 60000 });
    await page.getByLabel('账号', { exact: true }).fill('admin');
    await page.getByLabel('密码', { exact: true }).fill('Test123456');
    const loginResponse = page.waitForResponse(response => new URL(response.url()).pathname === '/api/auth/login');
    await page.getByRole('button', { name: '登录工作站' }).click();
    const loggedIn = await loginResponse;
    assert.equal(loggedIn.status(), 200, await loggedIn.text());
    await page.waitForURL(/workstation/, { timeout: 30000 });
    await enableDebugMode(page);
    console.log('PASS 退出后维护与重启数据保留');
    const records = await api(`/api/patients/${patient.id}/records`);
    assert.ok(records.length);
    const record = records[0];
    const sessionId = record.filename.match(/^([a-f0-9-]{36})\.eegrecord\.zip$/)?.[1];
    assert.ok(sessionId, '回放夹具文件名应包含原始会话 ID');
    const messages = await page.evaluate(id => {
      const url = new URL(`/api/acquisition/sessions/${id}/stream`, location.href);
      url.protocol = 'wss:';
      return new Promise((resolve, reject) => {
        const socket = new WebSocket(url);
        const received = [];
        const timeout = setTimeout(() => {
          socket.close();
          reject(new Error('WSS 会话状态接收超时'));
        }, 5000);
        socket.addEventListener('message', event => {
          if (typeof event.data !== 'string') return;
          received.push(JSON.parse(event.data));
          if (!received.some(message => message.type === 'descriptor')
            || !received.some(message => message.type === 'state')) return;
          clearTimeout(timeout);
          resolve(received);
          socket.close();
        });
        socket.addEventListener('close', event => {
          clearTimeout(timeout);
          reject(new Error(`WSS 会话提前关闭 (${event.code})`));
        }, { once: true });
      });
    }, sessionId);
    assert.ok(messages.every(message => message.schema_version === 1 && message.session_id === sessionId));
    const descriptor = messages.find(message => message.type === 'descriptor').payload;
    assert.equal(descriptor.channels.length, record.channel_count);
    assert.equal(descriptor.sample_rate_hz, record.sample_rate);
    const state = messages.find(message => message.type === 'state').payload;
    assert.equal(state.state, 'completed');
    assert.ok(state.sample_count > 0);
    console.log('PASS 已登录 WSS 接收已保存检查的状态和通道描述');
    await page.goto(`${new URL(page.url()).origin}/#/workstation/data-management`);
    const recordFilters = page.getByRole('search', { name: '历史检查筛选' });
    const recordSearch = recordFilters.getByRole('searchbox', { name: '检查号或患者姓名', exact: true });
    const recordTable = page.getByRole('region', { name: '历史检查', exact: true });
    const rowForRecord = number => recordTable.getByRole('row').filter({
      has: page.getByRole('cell', { name: number, exact: true }),
    });
    const filterRecords = async keyword => {
      const response = page.waitForResponse(result => {
        const url = new URL(result.url());
        return url.pathname === '/api/patients/records' && (url.searchParams.get('keyword') ?? '') === keyword;
      });
      await recordSearch.fill(keyword);
      const result = await response;
      assert.equal(result.ok(), true, `检查筛选失败：HTTP ${result.status()}`);
      await result.finished();
      await recordTable.locator('.el-loading-mask').waitFor({ state: 'hidden' });
    };
    await filterRecords(record.eeg_number);
    await rowForRecord(record.eeg_number).getByRole('button', { name: '回放', exact: true }).click();
    const playback = page.getByRole('main', { name: '数据回放', exact: true });
    await playback.getByRole('button', { name: '播放', exact: true }).click();
    await page.waitForFunction(() => Number(document.querySelector('.record-playback [role="slider"]')?.getAttribute('aria-valuenow')) >= 1, null, { timeout: 10000 });
    await playback.getByRole('button', { name: '暂停', exact: true }).click();
    const canvas = playback.locator('canvas');
    await canvas.waitFor();
    assert.ok(await canvas.evaluate(element => element.width > 0 && element.height > 0));
    await page.screenshot({ path: path.join(screenshots, 'historical-playback.png'), animations: 'disabled' });
    await page.getByRole('button', { name: '返回数据管理', exact: true }).click();
    console.log('PASS 历史回放、播放暂停和共享波形');

    const downloads = path.join(dir, 'downloads');
    fs.mkdirSync(downloads, { recursive: true });
    assert.ok(records.length >= 2, '批量导出测试需要至少两个已保存检查');
    await filterRecords('');
    const selectedRecords = records.slice(0, 2);
    const openExport = async count => {
      for (const [index, record] of selectedRecords.entries()) {
        const checkbox = page.getByRole('checkbox', { name: `选择检查 ${record.eeg_number}`, exact: true });
        if (await checkbox.isChecked() !== (index < count)) await checkbox.locator('..').click();
        assert.equal(await checkbox.isChecked(), index < count);
      }
      await page.getByRole('button', { name: '导出', exact: true }).click();
      return page.getByRole('dialog', { name: '数据导出', exact: true });
    };
    await app.evaluate(({ dialog }) => {
      dialog.__recordSaveCount = 0;
      dialog.__recordCancel = false;
      dialog.showOpenDialog = async () => { throw new Error('检查导出不应打开文件夹选择窗口'); };
      dialog.showSaveDialog = async (_win, options) => {
        if (options.title !== '另存为' || !options.properties.includes('showOverwriteConfirmation')
          || !options.defaultPath.endsWith('.' + dialog.__recordExtension)
          || options.filters[0].extensions[0] !== dialog.__recordExtension) throw new Error('未使用正确的原生另存为窗口');
        dialog.__recordSaveCount++;
        return dialog.__recordCancel ? { canceled: true } : { canceled: false, filePath: dialog.__recordTarget };
      };
    });
    const configureSave = (filename, extension, cancel = false) => app.evaluate(({ dialog }, value) => {
      dialog.__recordTarget = value.filename;
      dialog.__recordExtension = value.extension;
      dialog.__recordCancel = value.cancel;
    }, { filename: path.join(downloads, filename), extension, cancel });
    const exportProgress = page.getByRole('dialog', { name: '正在导出检查数据', exact: true });
    const jobRequests = [];
    const countExportJob = request => {
      const pathname = new URL(request.url()).pathname;
      if (request.method() === 'POST' && (pathname === '/api/exports/batch' || /\/records\/[^/]+\/exports$/.test(pathname))) jobRequests.push(pathname);
    };
    page.on('request', countExportJob);
    const runExport = async (count, format, filename) => {
      await configureSave(filename, count > 1 ? 'zip' : format.toLowerCase());
      const beforePickers = await app.evaluate(({ dialog }) => dialog.__recordSaveCount);
      const beforeJobs = jobRequests.length;
      const exportDialog = await openExport(count);
      const formatRadio = exportDialog.getByRole('radio', { name: new RegExp(format) });
      if (!await formatRadio.isChecked()) await formatRadio.locator('..').click();
      assert.equal(await formatRadio.isChecked(), true);
      await exportDialog.getByRole('button', { name: '导出', exact: true }).click();
      await exportProgress.waitFor();
      assert.equal(await exportDialog.isVisible(), false, '格式选择与导出进度应使用独立弹窗');
      await exportProgress.waitFor({ state: 'hidden', timeout: 60000 }).catch(async error => {
        console.error('导出状态:', await exportProgress.innerText());
        console.error('已保存文件:', fs.readdirSync(downloads));
        throw error;
      });
      await page.locator('.el-message--success').filter({ hasText: /文件导出成功/ }).last().waitFor({ timeout: 10000 });
      assert.equal(await app.evaluate(({ dialog }) => dialog.__recordSaveCount), beforePickers + 1, '每次导出只选择一次文件');
      assert.equal(jobRequests.length, beforeJobs + 1, '每次导出只创建一个后台任务');
      if (count > 1) assert.equal(jobRequests.at(-1), '/api/exports/batch');
      else assert.match(jobRequests.at(-1), /\/records\/[^/]+\/exports$/);
      return fs.readFileSync(path.join(downloads, filename));
    };
    let edf;
    await page.route('**/api/health', route => route.fulfill({ status: 503, json: { status: 'unavailable' } }));
    try {
      edf = await runExport(1, 'EDF', 'chosen.edf');
      assert.equal(edf.subarray(0, 8).toString(), '0       ');
      assert.equal(await page.getByRole('status', { name: '应用服务连接状态' }).count(), 0);
      assert.deepEqual(fs.readdirSync(downloads), ['chosen.edf'], '单条直接保存到下载目录根');
      console.log('PASS 运行中就绪接口暂不可用时，EDF 正常导出');
    } finally { await page.unroute('**/api/health'); }
    const bdf = await runExport(1, 'BDF', 'chosen.bdf');
    assert.deepEqual(bdf.subarray(0, 8), Buffer.from([255, 66, 73, 79, 83, 69, 77, 73]));
    for (const format of ['EDF', 'BDF']) {
      const filename = `batch-${format.toLowerCase()}.zip`;
      const bytes = await runExport(2, format, filename);
      assert.equal(bytes.subarray(0, 2).toString(), 'PK');
      const inspected = spawnSync(inspector, ['-c', [
        'import json, sys, zipfile',
        'with zipfile.ZipFile(sys.argv[1]) as archive:',
        ' print(json.dumps([{"name": n, "head": list(archive.read(n)[:8])} for n in archive.namelist()]))',
      ].join('\n'), path.join(downloads, filename)], { encoding: 'utf8', timeout: 30000, windowsHide: true });
      assert.equal(inspected.status, 0, inspected.stderr);
      const entries = JSON.parse(inspected.stdout);
      assert.equal(entries.length, 2, '批量 ZIP 包含两条检查');
      for (const entry of entries) {
        assert.ok(entry.name.endsWith('.' + format.toLowerCase()));
        assert.deepEqual(entry.head, format === 'EDF' ? [48, 32, 32, 32, 32, 32, 32, 32] : [255, 66, 73, 79, 83, 69, 77, 73]);
      }
    }
    await expect.poll(() => {
      const logDir = path.join(dir, 'logs');
      const rows = fs.readdirSync(logDir).filter(file => /^backend-.*\.jsonl$/.test(file))
        .flatMap(file => fs.readFileSync(path.join(logDir, file), 'utf8').split('\n').slice(0, -1))
        .map(JSON.parse);
      const generated = new Set(rows.filter(row => row.event_code === 'export_completed'
        && row.details.elapsed_ms >= 0).map(row => row.details.export_diagnostic_id));
      return rows.some(row => row.event_code === 'browser_performance'
        && row.details.operation === 'export_save' && row.details.outcome === 'saved'
        && generated.has(row.details.export_diagnostic_id));
    }).toBe(true);
    // Generation failure must preserve an existing target selected for overwrite.
    fs.writeFileSync(path.join(downloads, 'chosen.edf'), 'previous user bytes');
    await configureSave('chosen.edf', 'edf');
    const failedDialog = await openExport(1);
    await page.route('**/records/*/exports', route => route.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"导出暂时不可用"}' }));
    await failedDialog.getByRole('button', { name: '导出', exact: true }).click();
    await expect(page.locator('.el-message--error').filter({ hasText: '本地服务暂不可用' })).toBeVisible();
    await expect(exportProgress.getByRole('alert')).toHaveCount(0);
    await page.screenshot({ path: path.join(screenshots, 'record-export-error-message.png'), animations: 'disabled' });
    assert.equal(fs.readFileSync(path.join(downloads, 'chosen.edf'), 'utf8'), 'previous user bytes');
    await exportProgress.getByRole('button', { name: '关闭', exact: true }).last().click();
    await page.unroute('**/records/*/exports');
    assert.deepEqual(await runExport(1, 'EDF', 'chosen.edf'), edf, '确认覆盖后替换用户选择的目标，不添加序号');
    assert.equal(fs.existsSync(path.join(downloads, 'chosen (1).edf')), false);
    const beforeCancel = fs.readdirSync(downloads).sort();
    const beforeCancelJobs = jobRequests.length;
    const beforeCancelPickers = await app.evaluate(({ dialog }) => dialog.__recordSaveCount);
    await configureSave('cancelled.zip', 'zip', true);
    const cancelledDialog = await openExport(2);
    await cancelledDialog.getByRole('button', { name: '导出', exact: true }).click();
    await page.waitForFunction(() => Array.from(document.querySelectorAll('.record-export-dialog button'))
      .some(button => button.textContent.trim() === '导出' && !button.disabled));
    assert.equal(await app.evaluate(({ dialog }) => dialog.__recordSaveCount), beforeCancelPickers + 1);
    assert.deepEqual(fs.readdirSync(downloads).sort(), beforeCancel);
    assert.equal(jobRequests.length, beforeCancelJobs, '取消另存为不应创建导出任务');
    await cancelledDialog.getByRole('button', { name: '关闭', exact: true }).last().click();
    page.off('request', countExportJob);
    const exportRoot = path.join(dir, 'exports');
    for (let i = 0; i < 100 && fs.readdirSync(exportRoot).length; i++) {
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.deepEqual(fs.readdirSync(exportRoot), [], '保存和取消后应清理本次导出临时结果');
    assert.equal(app.windows().length, 1);
    console.log('PASS 单条 EDF/BDF、批量单 ZIP、一次另存为、下载根目录、覆盖、失败保护与取消');

    // An endless body must stop on release and let the main save mutex unlock.
    await configureSave('aborted.edf', 'edf');
    const abortTarget = await page.evaluate(() => window.eegSystem.chooseRecordingFile('abort.edf'));
    assert.equal(abortTarget.status, 'selected');
    await app.evaluate(({ session }) => {
      const network = session.defaultSession;
      network.__recordFetch = network.fetch.bind(network);
      network.__recordBodyCancelled = false;
      network.fetch = (url, options) => {
        if (String(url).endsWith('/api/exports/endless-test/download')) {
          return Promise.resolve(new Response(new ReadableStream({
            start(controller) { controller.enqueue(new TextEncoder().encode('sensitive-partial')); },
            cancel() { network.__recordBodyCancelled = true; },
          }), { headers: { 'Content-Type': 'application/octet-stream' } }));
        }
        return network.__recordFetch(url, options);
      };
    });
    try {
      const activeSave = page.evaluate(saveId => window.eegSystem.saveRecordingToFile({
        saveId, url: '/api/exports/endless-test/download', filename: 'abort.edf',
      }), abortTarget.saveId);
      let partial = false;
      for (let attempt = 0; attempt < 100; attempt++) {
        partial = fs.readdirSync(downloads).some(name => name.startsWith('.eeg-record-') && fs.statSync(path.join(downloads, name)).size > 0);
        if (partial) break;
        await new Promise(resolve => setTimeout(resolve, 10));
      }
      assert.equal(partial, true, '异常流开始写入临时文件');
      await page.evaluate(saveId => window.eegSystem.releaseRecordingFile(saveId), abortTarget.saveId);
      let timeout;
      const stopped = await Promise.race([activeSave, new Promise(resolve => { timeout = setTimeout(() => resolve('still writing'), 3000); })]);
      clearTimeout(timeout);
      assert.deepEqual(stopped, { status: 'failed', code: 'session' });
      assert.equal(await app.evaluate(({ session }) => session.defaultSession.__recordBodyCancelled), true);
      assert.equal(fs.readdirSync(downloads).some(name => name.startsWith('.eeg-record-')), false);
      assert.equal(fs.existsSync(path.join(downloads, 'aborted.edf')), false);
      const nextTarget = await page.evaluate(() => window.eegSystem.chooseRecordingFile('abort.edf'));
      assert.equal(nextTarget.status, 'selected', '终止下载后应释放保存互斥限制');
      await page.evaluate(saveId => window.eegSystem.releaseRecordingFile(saveId), nextTarget.saveId);
    } finally {
      await app.evaluate(({ session }) => { session.defaultSession.fetch = session.defaultSession.__recordFetch; });
    }
    console.log('PASS 授权撤销立即终止无尽流、清理临时文件并解除保存互斥');

    const reportRecord = records.find(item => item.eeg_number.endsWith('-01'));
    assert.ok(reportRecord, '频谱报告测试需要已保存的历史检查');
    await rowForRecord(reportRecord.eeg_number).getByRole('button', { name: '报告', exact: true }).click();
    const report = page.getByRole('dialog', { name: '脑电定量频谱分析报告', exact: true });
    await report.getByText(/^EEG-QAR-\d{8}-\d{5,}$/).waitFor({ timeout: 30000 });
    await report.getByRole('textbox', { name: '报告医师' }).fill('测试医师');
    assert.ok(await report.getByRole('button', { name: '导出 PDF', exact: true }).isDisabled());
    await report.getByRole('textbox', { name: '批注', exact: true }).fill('测试批注');
    await configureSave('spectral-report.pdf', 'pdf');
    const reportPickers = await app.evaluate(({ dialog }) => dialog.__recordSaveCount);
    await report.getByRole('button', { name: '导出 PDF', exact: true }).click();
    await page.getByText('报告已保存', { exact: true }).waitFor({ timeout: 30000 });
    assert.equal(await app.evaluate(({ dialog }) => dialog.__recordSaveCount), reportPickers + 1);
    const reportPdf = fs.readFileSync(path.join(downloads, 'spectral-report.pdf'));
    assert.equal(reportPdf.subarray(0, 5).toString(), '%PDF-');
    await report.getByRole('button', { name: '关闭报告', exact: true }).click();
    console.log('PASS 从已保存检查生成频谱报告并通过原生另存为写入 PDF');

    await page.goto(`${new URL(page.url()).origin}/#/admin/audit`);
    await page.getByRole('heading', { name: '日志管理', exact: true }).waitFor();
    await page.getByRole('tab', { name: '行为日志', selected: true }).waitFor();
    await page.getByRole('cell', { name: '下载导出文件', exact: true }).first().waitFor();
    await page.screenshot({ path: path.join(screenshots, 'security-audit.png'), animations: 'disabled' });
    await page.getByRole('menuitem', { name: '账号管理', exact: true }).click();
    await page.getByRole('menuitem', { name: /消息中心/ }).click();
    await page.getByRole('cell', { name: '数据盘空间不足', exact: true }).waitFor();
    await page.screenshot({ path: path.join(screenshots, 'admin-messages.png'), animations: 'disabled' });
    const currentBackend = JSON.parse(fs.readFileSync(path.join(dir, 'runtime', 'desktop.json'), 'utf8'));
    process.kill(currentBackend.pid, 'SIGKILL');
    backendKilled = true;
    const offline = page.getByRole('status', { name: '应用服务连接状态' });
    await expect(offline).toContainText('本地服务异常，请重新打开工作站');
    await expect(page.getByRole('button', { name: '重新连接', exact: true })).toHaveCount(0);
    const notice = page.getByRole('alert').filter({ has: offline });
    await expect(notice.locator('.el-message__icon')).toHaveCSS('background-image', /data:image\/svg\+xml/);
    await expect(page.getByText('本地服务连接已断开', { exact: true })).toHaveCount(0);
    await notice.screenshot({ path: path.join(screenshots, 'service-exit-message.png'), animations: 'disabled' });
    console.log('PASS 管理员安全审计、磁盘消息与断连提示');
    const logs = path.join(dir, 'logs');
    let abnormalExit = false;
    for (let i = 0; i < 50 && !abnormalExit; i++) {
      abnormalExit = fs.readdirSync(logs).filter(name => name.startsWith('client-')).some(name =>
        fs.readFileSync(path.join(logs, name), 'utf8').includes('"event_code":"backend_exited"'));
      if (!abnormalExit) await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.ok(abnormalExit, '后台强制退出后，客户端日志可从固定目录取件');
    console.log('PASS 后台进程强制退出后日志可取件');
    const exitedAfterBackendFailure = app.waitForEvent('close', { timeout: 15000 });
    void app.evaluate(({ app }) => app.quit()).catch(() => {});
    await exitedAfterBackendFailure;
    app = await launch();
    backendKilled = false;
    page = await app.firstWindow({ timeout: 60000 });
    const restarted = JSON.parse(fs.readFileSync(path.join(dir, 'runtime', 'desktop.json'), 'utf8'));
    assert.equal(restarted.status, 'ready');
    assert.notEqual(restarted.instance_id, currentBackend.instance_id);
    await expect(page.getByRole('button', { name: '登录工作站', exact: true })).toBeEnabled();
    await expect(page.getByRole('img', { name: /本地服务/ })).toHaveCount(0);
    await expect(page.getByRole('status', { name: '应用服务连接状态' })).toHaveCount(0);
    console.log('PASS 重新打开工作站后启动新后端');
    console.log('测试截图:', screenshots);
    console.log('测试数据目录:', testRoot);
  } catch (error) {
    console.error('测试数据目录:', testRoot);
    console.error('Electron 退出状态:', app?.process().exitCode, app?.process().signalCode);
    console.error('SMOKE ERROR', error);
    throw error;
  } finally {
    if (app) {
      const closed = app.waitForEvent('close', { timeout: 5000 }).catch(() => app.process().kill('SIGKILL'));
      if (backendKilled) app.process().kill('SIGKILL');
      else void app.evaluate(({ app }) => app.quit()).catch(() => {});
      await closed;
    }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
