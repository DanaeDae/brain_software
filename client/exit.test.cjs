const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { test } = require('node:test');
const { createBackendExitChannel, createExitRequest } = require('./lifecycle.cjs');

function setup(backend, options) {
  const calls = [];
  const exit = createExitRequest({
    backend: () => backend && { exited: Promise.resolve(), ...backend },
    chooseDirectExit: async tasks => { calls.push(tasks ?? 'unavailable'); return false; },
    showSaveFailure: async () => calls.push('save-failed'),
    showExitError: () => calls.push('exit-error'),
    progress: status => calls.push(status?.state),
    disconnect: async () => {},
    quit: () => calls.push('quit'),
    pause: async () => {},
    ...options,
  });
  return { exit, calls };
}

test('exit with an already stopped backend needs no renderer or dialog', async () => {
  const { exit, calls } = setup(null);
  await exit.request();
  assert.deepEqual(calls.filter(Boolean), ['quit']);
});

test('an idle backend must finish shutting down before Electron quits', async () => {
  let readyToExit;
  let backendExited;
  const committing = new Promise(resolve => { readyToExit = resolve; });
  const stopped = new Promise(resolve => { backendExited = resolve; });
  let disconnected = false;
  const { exit, calls } = setup({
    prepare: async () => ({ state: 'ready' }),
    commit: () => {
      assert.ok(disconnected);
      readyToExit();
      return true;
    },
    exited: stopped,
  }, { disconnect: async () => { disconnected = true; } });
  const pending = exit.request();
  assert.equal(exit.request(), pending);
  await committing;
  assert.ok(!calls.includes('quit'));
  backendExited(true);
  await pending;
  assert.deepEqual(calls.filter(Boolean), ['closing', 'quit']);
});

test('waiting lists the unfinished tasks and quits once they all finish', async () => {
  const replies = [
    { state: 'busy', tasks: ['recording', 'report'] },
    { state: 'busy', tasks: ['saving'] },
    { state: 'ready' },
  ];
  const { exit, calls } = setup({
    prepare: async () => replies.shift(),
    commit: async () => true,
  });
  await exit.request();
  assert.deepEqual(calls.filter(Boolean), [['recording', 'report'], 'busy', 'busy', 'closing', 'quit']);
});

test('direct exit stops the backend only after the operator selects it', async () => {
  const calls = [];
  const { exit } = setup({
    prepare: async () => ({ state: 'busy', tasks: ['firmware'] }),
    force: async () => { calls.push('force'); return true; },
  }, {
    chooseDirectExit: async tasks => { calls.push(tasks); return true; },
    quit: () => calls.push('quit'),
  });
  await exit.request();
  assert.deepEqual(calls, [['firmware'], 'force', 'quit']);
});

test('another tray click lets the operator change a pending wait to direct exit', async () => {
  let paused;
  let proceed;
  let choices = 0;
  const waiting = new Promise(resolve => { paused = resolve; });
  const resume = new Promise(resolve => { proceed = resolve; });
  const { exit, calls } = setup({
    prepare: async () => ({ state: 'busy', tasks: ['impedance'] }),
    force: async () => true,
  }, {
    chooseDirectExit: async () => ++choices === 2,
    pause: () => { paused(); return resume; },
  });
  const pending = exit.request();
  await waiting;
  assert.equal(exit.request(), pending);
  proceed();
  await pending;
  assert.equal(choices, 2);
  assert.deepEqual(calls.filter(Boolean), ['busy', 'closing', 'quit']);
});

test('two unanswered checks offer the operator a choice instead of forcing exit', async () => {
  let tries = 0;
  const { exit, calls } = setup({
    prepare: async () => (++tries < 3 ? { state: 'unavailable' } : { state: 'ready' }),
    commit: async () => true,
  });
  await exit.request();
  assert.equal(tries, 3);
  assert.deepEqual(calls.filter(Boolean), ['unavailable', 'unavailable', 'unavailable', 'closing', 'quit']);
  assert.equal(exit.pending, false);
});

test('a committed shutdown times out, keeps waiting, and allows direct exit from the tray', { timeout: 2000 }, async () => {
  const child = Object.assign(new EventEmitter(), {
    exitCode: null,
    signalCode: null,
    stdin: new EventEmitter(),
  });
  const writes = [];
  child.stdin.write = (line, callback) => {
    const command = JSON.parse(line);
    writes.push(command.action);
    callback();
    if (command.action === 'prepare') channel.receive(JSON.stringify({ id: command.id, state: 'ready' }));
  };
  const signals = [];
  child.kill = signal => { signals.push(signal); return true; };
  const channel = createBackendExitChannel(child);
  const firstChoice = Promise.withResolvers();
  const secondChoice = Promise.withResolvers();
  let choices = 0;
  const { exit, calls } = setup(channel, {
    shutdownTimeoutMs: 1,
    chooseDirectExit: async (_tasks, { timedOut, signal }) => {
      assert.ok(timedOut);
      assert.equal(signal.aborted, false);
      choices += 1;
      if (choices === 1) { firstChoice.resolve(); return false; }
      secondChoice.resolve();
      return true;
    },
  });
  const pending = exit.request();
  await firstChoice.promise;
  await new Promise(setImmediate);
  assert.deepEqual(writes, ['prepare', 'commit']);
  assert.deepEqual(signals, []);
  assert.ok(!calls.includes('quit'));
  assert.equal(exit.request(), pending);
  assert.equal(exit.request(), pending);
  await secondChoice.promise;
  await new Promise(setImmediate);
  assert.deepEqual(signals, ['SIGKILL']);
  assert.ok(!calls.includes('quit'));
  child.signalCode = 'SIGKILL';
  child.emit('exit', null, child.signalCode);
  await pending;
  assert.equal(choices, 2);
  assert.deepEqual(writes, ['prepare', 'commit']);
  assert.deepEqual(calls.filter(Boolean), ['closing', 'shutdown_timeout', 'closing', 'quit']);
});

test('a backend that exits during the timeout dialog still quits automatically', { timeout: 2000 }, async () => {
  const stopped = Promise.withResolvers();
  const choice = Promise.withResolvers();
  const { exit, calls } = setup({
    prepare: async () => ({ state: 'ready' }),
    commit: async () => true,
    exited: stopped.promise,
  }, {
    shutdownTimeoutMs: 1,
    chooseDirectExit: (_tasks, { signal }) => {
      const closed = new Promise(resolve => signal.addEventListener('abort', () => {
        setImmediate(() => { calls.push('dialog-closed'); resolve(false); });
      }, { once: true }));
      choice.resolve(signal);
      return closed;
    },
  });
  const pending = exit.request();
  const signal = await choice.promise;
  stopped.resolve();
  await pending;
  assert.equal(signal.aborted, true);
  assert.deepEqual(calls.filter(Boolean), ['closing', 'shutdown_timeout', 'dialog-closed', 'quit']);
});
