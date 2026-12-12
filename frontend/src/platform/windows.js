/** Dragon-Desk 109 bridge, based on plugins_jsdk/CBrowser.js and CUtils.js.
 * All native calls belong here. No Vue dependency and no native API on ordinary browsers.
 */

const hasWindowBridge = bridge => !!bridge && ['Call', 'SetCallback', 'RemoveCallback'].every(key => typeof bridge[key] === 'function')

export function createWindowControls({ getBridge = () => globalThis.CefClient, timeoutMs = 5000, storage = () => globalThis.sessionStorage, getWindowSize = () => ({ width: globalThis.outerWidth, height: globalThis.outerHeight }) } = {}) {
  let bridge, windowName = '', eventId, connecting, disposed = false
  let workspaceMode = null, loginSize, modeQueue = Promise.resolve()
  let closeGuard = async () => true, closing = false
  let frameEventId, guardRegistered = false
  function registerTrayGuard() {
    if (!guardRegistered || !state.available || frameEventId !== undefined) return
    frameEventId = bridge.SetCallback((code, data) => {
      if (Number(code) !== 2 || disposed) return
      let message
      try { message = JSON.parse(data) } catch { return }
      if (message.type !== '@main/tray-exit') return
      // SDK E_TRAY_USE_SDK_EXIT defers entrance exit until the business window closes it.
      void guardedClose()
        .catch(error => { state.error = error.message; publish() })
    })
    bridge.Call(frameEventId, 'Browser', 'bind_frame', windowName, 'main')
    bridge.Call('0', 'Browser', 'send_msg', '#internal#-entrance', 'main', JSON.stringify({ type: '@main/use-sdk-exit', content: '' }))
  }
  async function guardedClose() {
    if (closing) return
    closing = true
    try {
      if (await closeGuard()) await action('close', [], () => {}, '#internal#-entrance')
    } finally { closing = false }
  }
  const validSize = size => size && Number.isFinite(size.width) && Number.isFinite(size.height) && size.width > 0 && size.height > 0
  const listeners = new Set(), pending = new Set()
  const state = { available: false, busy: false, topmost: false, maximized: false, minimized: false, error: '' }
  const snapshot = () => ({ ...state, desktop: hasWindowBridge(getBridge()) })
  function publish() {
    if (windowName && state.available) {
      try { storage()?.setItem(`eeg.window-state.${windowName}`, JSON.stringify({ topmost: state.topmost, maximized: state.maximized, minimized: state.minimized })) } catch { /* Optional reload continuity. */ }
    }
    for (const listener of listeners) listener(snapshot())
  }
  function invoke(plugin, method, ...args) {
    return new Promise((resolve, reject) => {
      let id, timer, finished = false
      const finish = (error, value) => {
        if (finished) return
        finished = true
        clearTimeout(timer)
        pending.delete(cancel)
        if (id !== undefined) { try { bridge.RemoveCallback(id) } catch { /* Host may already be closing. */ } }
        if (error) reject(error); else resolve(value)
      }
      const cancel = () => finish(new Error('窗口接口已释放'))
      pending.add(cancel)
      try {
        id = bridge.SetCallback((code, data) => finish(Number(code) === 0 ? null : Object.assign(new Error(`窗口操作失败（${code}，${plugin}.${method}）`), { code: Number(code) }), data))
        timer = setTimeout(() => finish(new Error('窗口操作超时，请重试')), timeoutMs)
        bridge.Call(id, plugin, method, ...args)
      } catch { finish(new Error('窗口接口调用失败')) }
    })
  }
  function onWindowEvent(code) {
    if (disposed) return
    if (Number(code) < 0) { state.available = false; state.error = `窗口事件绑定失败（${code}）`; publish(); return }
    switch (Number(code)) {
      case 6: state.minimized = true; break
      case 7: state.maximized = true; state.minimized = false; break
      case 8:
        if (state.minimized) state.minimized = false
        else state.maximized = false
        break
      case 10:
        // SDK example exits via the entrance window, including native title-bar close.
        void guardedClose().catch(error => { state.error = error.message; publish() })
        break
      default: return
    }
    publish()
  }
  function connect() {
    if (disposed || state.available) return Promise.resolve(snapshot())
    if (connecting) return connecting
    bridge = getBridge()
    if (!hasWindowBridge(bridge)) return Promise.resolve(snapshot())
    state.busy = true
    state.error = ''
    publish()
    connecting = (async () => {
      try {
        const read = key => invoke('Utils', 'key_read', 'APP', 'iShell.ini', 'MAIN_WINDOW', key)
        const [name, topmost, maximize] = await Promise.all([read('product'), read('topmost'), read('maximize')])
        if (typeof name !== 'string' || !name.trim() || name === 'null' || name.startsWith('#internal#') || !['0', '1'].includes(String(topmost)) || !['0', '1', '2'].includes(String(maximize))) throw new Error('窗口配置无效，请检查 iShell.ini 的 MAIN_WINDOW')
        windowName = name
        state.topmost = String(topmost) === '1'
        state.maximized = String(maximize) !== '0'
        try {
          const saved = JSON.parse(storage()?.getItem(`eeg.window-state.${windowName}`) || 'null')
          if (saved && ['topmost', 'maximized', 'minimized'].every(key => typeof saved[key] === 'boolean')) ['topmost', 'maximized', 'minimized'].forEach(key => { state[key] = saved[key] })
        } catch { /* Shell configuration remains the initial fallback. */ }
        if (eventId !== undefined) bridge.RemoveCallback(eventId)
        eventId = bridge.SetCallback(onWindowEvent)
        state.available = true
        bridge.Call(eventId, 'Browser', 'bind_window', windowName)
        registerTrayGuard()
      } catch (error) {
        state.available = false
        if (eventId !== undefined) { bridge.RemoveCallback(eventId); eventId = undefined }
        state.error = error.message
        throw error
      } finally {
        state.busy = false
        connecting = undefined
        publish()
      }
      return snapshot()
    })()
    return connecting
  }
  async function action(method, args = [], commit = () => {}, target = windowName) {
    if (!state.available || disposed) throw new Error('当前环境不支持桌面窗口操作')
    if (state.busy) throw new Error('窗口操作正在进行')
    state.busy = true; state.error = ''; publish()
    try {
      await invoke('Browser', method, target, ...args)
      commit()
    } catch (error) { state.error = error.message; throw error }
    finally { state.busy = false; publish() }
  }
  return {
    connect,
    async loadBootstrap(url) {
      const target = new URL(url)
      if (target.protocol !== 'file:' || !target.pathname.endsWith('/index.html') || target.hash !== '#/login') throw new Error('本地引导页地址无效')
      await connect()
      await action('load_url', [target.href])
    },
    setWorkspaceMode(workspace) {
      const change = async () => {
        await connect()
        if (!state.available || disposed || workspaceMode === workspace) return
        if (state.busy) throw new Error('窗口操作正在进行，请重试窗口切换')
        const key = `eeg.login-window-size.${windowName}`
        let saved
        try { saved = JSON.parse(storage()?.getItem(key) || 'null') } catch { /* Optional persistence. */ }
        if (!workspace && workspaceMode === null && !validSize(saved)) { workspaceMode = false; return }
        state.busy = true; state.error = ''; publish()
        try {
          if (workspace) {
            if (!state.maximized && (workspaceMode === false || !validSize(saved))) saved = getWindowSize()
            if (!validSize(saved)) saved = { width: 1120, height: 720 }
            loginSize = saved
            try { storage()?.setItem(key, JSON.stringify(saved)) } catch { /* In-memory fallback remains available. */ }
            if (!state.maximized) await invoke('Browser', 'maximize', windowName)
            state.maximized = true; state.minimized = false
          } else {
            const size = validSize(loginSize) ? loginSize : validSize(saved) ? saved : { width: 1120, height: 720 }
            await invoke('Browser', 'restore', windowName)
            state.maximized = false; state.minimized = false
            await invoke('Browser', 'resize', windowName, Math.round(size.width), Math.round(size.height))
            await invoke('Browser', 'grid_view', windowName, 4)
          }
          workspaceMode = workspace
        } catch (error) { state.error = error.message; throw error }
        finally { state.busy = false; publish() }
      }
      const next = modeQueue.then(change)
      modeQueue = next.catch(() => {})
      return next
    },
    getState: snapshot,
    subscribe(listener) { listeners.add(listener); listener(snapshot()); return () => listeners.delete(listener) },
    toggleTopmost() { const next = !state.topmost; return action('topmost', [next], () => { state.topmost = next }) },
    minimize() { return action('minimize', [], () => { state.minimized = true }) },
    toggleMaximize() { const next = !state.maximized; return action(next ? 'maximize' : 'restore', [], () => { state.maximized = next; state.minimized = false }) },
    async drag(isActive = () => true) {
      if (!state.available || disposed) throw new Error('当前环境不支持桌面窗口操作')
      if (state.busy) throw new Error('窗口操作正在进行')
      if (!isActive()) return
      state.busy = true; state.error = ''; publish()
      try {
        if (state.maximized) {
          await invoke('Browser', 'restore', windowName)
          state.maximized = false; state.minimized = false
          publish()
        }
        // Restore is asynchronous: never start a native move after mouse release.
        // SDK supports callback id '0'; native movement may last arbitrarily long.
        if (!disposed && isActive()) bridge.Call('0', 'Browser', 'drag', windowName)
      } catch (error) { state.error = error.message; throw error }
      finally { state.busy = false; publish() }
    },
    hide() { return action('hide') },
    setCloseGuard(guard) { closeGuard = guard; guardRegistered = true; registerTrayGuard() },
    close: guardedClose,
    dispose() {
      disposed = true
      for (const cancel of [...pending]) cancel()
      if (eventId !== undefined) { try { bridge.RemoveCallback(eventId) } catch { /* Closing host. */ } eventId = undefined }
      if (frameEventId !== undefined) { try { bridge.RemoveCallback(frameEventId) } catch { /* Closing host. */ } frameEventId = undefined }
      state.available = false
      listeners.clear()
    },
  }
}
export const windows = createWindowControls()
