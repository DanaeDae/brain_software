const { setTimeout: delay } = require('node:timers/promises');

// Native Quit waits for the same shutdown sequence as the tray menu.
function handleBeforeQuit(event, { quitting, backendReady, requestExit, shutdown }) {
  if (!quitting && backendReady) {
    event.preventDefault();
    requestExit();
    return;
  }
  shutdown();
}

function createBackendExitChannel(child, timeoutMs = 3000) {
  let nextId = 0;
  let pending;
  let exitMode;
  const hasExited = () => child.exitCode !== null || child.signalCode !== null;
  const exited = new Promise(resolve => child.once('exit', () => {
    pending?.finish({ state: 'exited' });
    resolve();
  }));
  // A child that dies during a write can also emit EPIPE on stdin.
  child.stdin.on('error', () => {});

  function write(message) {
    if (hasExited() || child.stdin.destroyed) return Promise.resolve(false);
    return new Promise(resolve => {
      child.stdin.write(JSON.stringify(message) + '\n', error => resolve(!error));
    });
  }

  return {
    exited,
    get exitMode() { return exitMode; },
    receive(line) {
      let response;
      try { response = JSON.parse(line); } catch { return; }
      if (pending && response?.id === pending.id && (
        ['ready', 'save_failed', 'unavailable'].includes(response.state)
        || (response.state === 'busy' && Array.isArray(response.tasks)
          && response.tasks.length > 0 && response.tasks.every(task => typeof task === 'string'))
      )) pending.finish(response);
    },
    prepare() {
      if (hasExited()) return Promise.resolve({ state: 'exited' });
      return new Promise(resolve => {
        const id = ++nextId;
        const finish = result => {
          if (pending?.id !== id) return;
          clearTimeout(timer);
          pending = undefined;
          resolve(result);
        };
        const unavailable = () => finish({ state: hasExited() ? 'exited' : 'unavailable' });
        const timer = setTimeout(unavailable, timeoutMs);
        pending = { id, finish };
        void write({ action: 'prepare', id })
          .then(written => { if (!written) unavailable(); });
      });
    },
    cancel() { void write({ action: 'cancel' }); },
    async commit() {
      if (hasExited()) return true;
      exitMode = 'graceful';
      if (!await write({ action: 'commit' })) {
        exitMode = undefined;
        return hasExited();
      }
      return true;
    },
    async force() {
      if (hasExited()) return true;
      exitMode = 'forced';
      if (!child.kill('SIGKILL')) {
        exitMode = undefined;
        return hasExited();
      }
      await exited;
      return true;
    },
  };
}

function createExitRequest({
  backend, chooseDirectExit, showSaveFailure, showExitError, progress, quit, disconnect,
  pause = delay, shutdownTimeoutMs,
}) {
  let pending;
  let waiting = false;
  let retryShutdownChoice;

  async function waitForCommittedExit(channel) {
    if (shutdownTimeoutMs === undefined) return channel.exited;

    const dialog = new AbortController();
    const timeoutStatus = { state: 'shutdown_timeout' };
    let activeChoice;

    async function offerShutdownChoice() {
      try {
        const direct = await chooseDirectExit(undefined, { timedOut: true, signal: dialog.signal });
        if (direct && !dialog.signal.aborted) {
          progress({ state: 'closing' });
          if (!await channel.force()) throw new Error('Backend termination failed');
        }
      } catch {
        if (!dialog.signal.aborted) {
          progress(timeoutStatus);
          showExitError();
        }
      }
    }

    function openShutdownChoice() {
      if (dialog.signal.aborted) return;
      activeChoice ??= offerShutdownChoice().finally(() => { activeChoice = undefined; });
    }

    const timeout = setTimeout(() => {
      progress(timeoutStatus);
      retryShutdownChoice = openShutdownChoice;
      openShutdownChoice();
    }, shutdownTimeoutMs);
    try {
      // Once committed, keep listening to the same child even while the operator decides.
      await channel.exited;
    } finally {
      clearTimeout(timeout);
      retryShutdownChoice = undefined;
      dialog.abort();
      // Let the native message box finish closing before Electron exits.
      await activeChoice;
    }
  }

  async function run() {
    const channel = backend();
    if (!channel) { quit(); return; }

    let completed = false;
    try {
      while (true) {
        let result = await channel.prepare();
        if (result.state === 'unavailable') {
          progress(result);
          await pause(300);
          result = await channel.prepare();
        }
        switch (result.state) {
          case 'exited':
            completed = true;
            quit();
            return;
          case 'ready':
            progress({ state: 'closing' });
            // Release idle window connections before the server waits for them to drain.
            await disconnect();
            completed = await channel.commit();
            if (!completed) throw new Error('Backend shutdown command failed');
            await waitForCommittedExit(channel);
            quit();
            return;
          case 'busy':
          case 'unavailable':
            if ((!waiting || result.state === 'unavailable') && await chooseDirectExit(result.tasks)) {
              progress({ state: 'closing' });
              completed = await channel.force();
              if (!completed) throw new Error('Backend termination failed');
              quit();
              return;
            }
            waiting = true;
            progress(result);
            await pause(300);
            break;
          case 'save_failed':
            await showSaveFailure();
            return;
        }
      }
    } finally {
      if (!completed) channel.cancel();
    }
  }

  return {
    get pending() { return Boolean(pending); },
    request() {
      // Another tray click can reopen the choice during either phase of shutdown.
      waiting = false;
      void retryShutdownChoice?.();
      pending ??= run().finally(() => { pending = undefined; progress(); });
      return pending;
    },
  };
}

function keepWindowsAwake({ app, platform, powerMonitor, powerSaveBlocker }) {
  if (platform !== 'win32') return;

  const blockerType = 'prevent-display-sleep';
  let blockerId = powerSaveBlocker.start(blockerType);
  // Windows can clear power requests when the user puts the computer to sleep.
  const restorePowerRequest = () => {
    powerSaveBlocker.stop(blockerId);
    blockerId = powerSaveBlocker.start(blockerType);
  };
  powerMonitor.on('resume', restorePowerRequest);
  app.once('quit', () => {
    powerMonitor.off('resume', restorePowerRequest);
    powerSaveBlocker.stop(blockerId);
  });
}

module.exports = { handleBeforeQuit, createBackendExitChannel, createExitRequest, keepWindowsAwake };
