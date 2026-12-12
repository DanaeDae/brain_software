const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { getRuntime } = require('./runtime.cjs');
test('uses repository frontend and Python source in an isolated desktop data directory', () => {
  const r = getRuntime('C:\\project\\client', 'win32', path.win32, {});
  assert.equal(r.frontend, 'C:\\project\\frontend\\dist');
  assert.equal(r.executable, 'C:\\project\\backend\\.venv\\Scripts\\python.exe');
  assert.deepEqual(r.prefix, ['-m','eeg_backend.cli']);
  assert.equal(r.data, 'C:\\project\\.runtime-tools\\electron-data');
  assert.equal(r.pythonPath, 'C:\\project\\backend\\src');
});
test('allows explicitly supplied isolated test data', () => {
  const r = getRuntime('C:\\project\\client', 'win32', path.win32, {EEG_ELECTRON_DATA_DIR:'D:\\tests'});
  assert.equal(r.data, 'D:\\tests');
});
test('packaged Windows runtime uses bundled backend and frontend with a separate data directory', () => {
  const r = getRuntime('C:\\unused', 'win32', path.win32, { ProgramData: 'C:\\ProgramData' }, { packaged: true, resources: 'C:\\Program Files\\EEG\\resources' });
  assert.equal(r.frontend, 'C:\\Program Files\\EEG\\resources\\frontend');
  assert.equal(r.executable, 'C:\\Program Files\\EEG\\resources\\backend\\eeg-backend.exe');
  assert.deepEqual(r.prefix, []);
  assert.equal(r.data, 'C:\\ProgramData\\Aible\\DigitalEEG\\data');
  assert.equal(r.pythonPath, undefined);
});
test('packaged runtime accepts explicit isolated data directory for tests', () => {
  const r = getRuntime('C:\\unused', 'win32', path.win32, { EEG_ELECTRON_DATA_DIR: 'D:\\isolated' }, { packaged: true, resources: 'C:\\app\\resources' });
  assert.equal(r.data, 'D:\\isolated');
});
test('packaged runtime fails clearly when shared data directory cannot be resolved', () => {
  assert.throws(() => getRuntime('C:\\unused', 'win32', path.win32, {}, { packaged: true, resources: 'C:\\app\\resources' }), /数据目录/);
});
test('packaged macOS runs the bundled backend and keeps data outside the app', () => {
  const r = getRuntime('/Applications/EEG.app/Contents/Resources/app.asar', 'darwin', path.posix, { HOME: '/Users/doctor' }, { packaged: true, resources: '/Applications/EEG.app/Contents/Resources' });
  assert.equal(r.executable, '/Applications/EEG.app/Contents/Resources/backend/eeg-backend');
  assert.equal(r.frontend, '/Applications/EEG.app/Contents/Resources/frontend');
  assert.equal(r.data, '/Users/doctor/Library/Application Support/Aible/DigitalEEG/data');
  assert.deepEqual(r.prefix, []);
  assert.equal(r.pythonPath, undefined);
});
test('packaged macOS accepts isolated data without a home directory', () => {
  const r = getRuntime('/app', 'darwin', path.posix, { EEG_ELECTRON_DATA_DIR: '/tmp/eeg-test' }, { packaged: true, resources: '/app/Resources' });
  assert.equal(r.data, '/tmp/eeg-test');
});
test('packaged macOS rejects unresolved home and missing resources', () => {
  assert.throws(() => getRuntime('/app', 'darwin', path.posix, {}, { packaged: true, resources: '/app/Resources' }), /数据目录/);
  assert.throws(() => getRuntime('/app', 'darwin', path.posix, { HOME: '/Users/doctor' }, { packaged: true }), /资源目录/);
});
