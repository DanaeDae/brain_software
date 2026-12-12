const { test } = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { handleBeforeQuit, keepWindowsAwake } = require('./lifecycle.cjs');

for (const platform of ['darwin', 'win32']) {
  test(`${platform} native quit checks active operations before stopping the backend`, () => {
    const calls = [];
    handleBeforeQuit({ preventDefault() { calls.push('prevent'); } }, {
      platform, quitting: false, backendReady: true,
      requestExit() { calls.push('request-exit'); },
      shutdown() { calls.push('shutdown'); },
    });
    assert.deepEqual(calls, ['prevent', 'request-exit']);
  });
}
for (const state of [
  { platform: 'darwin', quitting: true, backendReady: true },
  { platform: 'darwin', quitting: false, backendReady: false },
  { platform: 'win32', quitting: true, backendReady: true },
]) {
  test(`shutdown proceeds for ${JSON.stringify(state)}`, () => {
    const calls = [];
    handleBeforeQuit({ preventDefault() { calls.push('prevent'); } }, {
      ...state, requestExit() { calls.push('request-exit'); }, shutdown() { calls.push('shutdown'); },
    });
    assert.deepEqual(calls, ['shutdown']);
  });
}

test('Windows keeps the display and system awake until the application quits', () => {
  const app = new EventEmitter();
  const powerMonitor = new EventEmitter();
  const requests = [];
  const released = [];
  const powerSaveBlocker = {
    start(type) { return requests.push(type) - 1; },
    stop(id) { released.push(id); },
  };

  keepWindowsAwake({ app, platform: 'win32', powerMonitor, powerSaveBlocker });
  assert.deepEqual(requests, ['prevent-display-sleep']);

  app.emit('window-all-closed');
  assert.deepEqual(released, []);

  powerMonitor.emit('resume');
  app.emit('will-quit');
  assert.deepEqual(requests, ['prevent-display-sleep', 'prevent-display-sleep']);
  assert.deepEqual(released, [0]);

  app.emit('quit');
  powerMonitor.emit('resume');
  assert.equal(requests.length, 2);
  assert.deepEqual(released, [0, 1]);
});

test('other platforms make no power requests', () => {
  const powerSaveBlocker = {
    start() { assert.fail('unexpected power request'); },
    stop() { assert.fail('unexpected power request release'); },
  };

  for (const platform of ['darwin', 'linux']) {
    const app = new EventEmitter();
    keepWindowsAwake({ app, platform, powerSaveBlocker });
    app.emit('quit');
  }
});
