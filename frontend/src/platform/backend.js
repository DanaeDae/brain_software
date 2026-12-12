/** Desktop startup protocol v1. Native calls never escape this adapter. */
const PRODUCT = 'aible-digital-eeg'
const SERVICE_NOT_READY = '本地服务未就绪'
const RECONNECT_FAILED = '本地服务重新连接失败'
const absolutePath = value => typeof value === 'string' && /^(?:[A-Za-z]:[\\/]|\\\\)/.test(value) && !/["\r\n]/.test(value)
export function createBackendConnection(options = {}) {
  const protocol = options.protocol ?? globalThis.location?.protocol
  const local = protocol === 'file:'
  const canStart = options.canStart ?? local
  const resumeHash = () => {
    let hash = typeof options.resumeHash === 'function' ? options.resumeHash() : options.resumeHash
    if (typeof hash === 'string' && hash.startsWith('#/login?')) {
      const query = new URLSearchParams(hash.slice(hash.indexOf('?') + 1))
      if (query.get('reason') === 'service') hash = `#${query.get('returnTo') ?? '/login'}`
    }
    return /^#\/(workstation(?:\/(?:patients|data-management))?|data-management)(?:\?[^#]*)?$/.test(hash ?? '') ? hash : '#/login'
  }
  const fetcher = options.fetch ?? globalThis.fetch.bind(globalThis)
  const navigate = options.navigate ?? (url => globalThis.location.replace(url))
  const getBridge = options.getBridge ?? (() => globalThis.CefClient)
  const pollMs = options.pollMs ?? 400
  const timeoutMs = options.timeoutMs ?? 30000
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))
  const state = { status: local ? 'waitingBridge' : 'connecting', message: '正在连接本地服务…',
    baseUrl: options.baseUrl ?? (local ? '' : globalThis.location?.origin ?? ''),
    frontendUrl: options.frontendUrl ?? (local ? globalThis.location?.href?.split(/[?#]/)[0] ?? '' : globalThis.location?.origin ?? ''),
    backendUrl: null,
    databasePath: null, checkedAt: null, lastSuccessAt: null, connectedAt: null, latencyMs: null, error: '' }
  const listeners = new Set(), pending = new Set()
  let disposed = false, connecting, bridge, generation = 0
  const snapshot = () => ({ ...state })
  function publish(status, message, baseUrl = state.baseUrl) {
    if (disposed) return
    Object.assign(state, { status, message, baseUrl })
    for (const listener of listeners) listener(snapshot())
  }
  function invoke(method, ...args) {
    return new Promise((resolve, reject) => {
      let id, timer, done = false
      const finish = (error, data) => {
        if (done) return
        done = true
        clearTimeout(timer)
        pending.delete(cancel)
        if (id !== undefined) { try { bridge.RemoveCallback(id) } catch { /* Host closed. */ } }
        if (error) reject(error); else resolve(data)
      }
      const cancel = () => finish(new Error('连接已取消'))
      pending.add(cancel)
      try {
        id = bridge.SetCallback((code, data) => {
          const message = method === 'shell_execute'
            ? Number(code) === -2 ? '未找到本地服务程序，请重新安装客户端。' : '无法启动本地服务，请检查安装文件和运行权限。'
            : '无法读取客户端启动信息，请重新打开客户端。'
          finish(Number(code) === 0 ? null : new Error(message), data)
        })
        timer = setTimeout(() => finish(new Error('客户端启动响应超时，请重试连接。')), Math.min(timeoutMs, 3000))
        bridge.Call(id, 'Utils', method, ...args)
      } catch { finish(new Error('无法调用客户端启动功能，请重新打开客户端。')) }
    })
  }
  function valid(data) {
    return data && data.product === PRODUCT && data.protocol === 1 && typeof data.instance_id === 'string'
      && data.instance_id.length > 0 && ((data.status !== 'ready' && data.port === null) || (Number.isInteger(data.port) && data.port > 0 && data.port <= 65535))
      && ['starting', 'ready', 'failed'].includes(data.status)
  }
  async function readState(path) {
    try {
      const encoded = await invoke('file_read', path)
      const bytes = Uint8Array.from(atob(encoded), character => character.charCodeAt(0))
      const data = JSON.parse(new TextDecoder().decode(bytes))
      return valid(data) ? data : null
    } catch { return null }
  }
  async function probe(data) {
    const url = data ? `http://127.0.0.1:${data.port}` : ''
    const startedAt = performance.now(), current = generation
    let health, error = ''
    try {
      const response = await fetcher(`${url}/api/health`, {
        cache: 'no-store', credentials: local ? 'omit' : 'same-origin',
        signal: AbortSignal.timeout(Math.min(timeoutMs, 1500)),
      })
      if (!response.ok) error = `服务健康检查未通过（HTTP ${response.status ?? '未知'}）`
      else {
        health = await response.json()
        if (health?.status !== 'ok') error = '服务报告暂不可用'
        else if (data && (health.product !== PRODUCT || health.protocol !== 1 || health.instance_id !== data.instance_id)) error = '服务身份校验失败'
      }
    } catch (cause) {
      const timedOut = ['TimeoutError', 'AbortError'].includes(cause?.name)
      error = timedOut ? '健康检查请求超时' : '健康检查请求失败'
    }
    if (disposed || current !== generation) return false
    state.checkedAt = Date.now()
    state.latencyMs = Math.max(0, Math.round(performance.now() - startedAt))
    state.error = error
    if (!error) {
      if (state.status !== 'ready') state.connectedAt = state.checkedAt
      state.lastSuccessAt = state.checkedAt
      state.databasePath = typeof health.database_path === 'string' && health.database_path.trim() ? health.database_path : null
      state.backendUrl = typeof health.backend_url === 'string' && health.backend_url.trim() ? health.backend_url : url || null
      if (url) state.baseUrl = url
    }
    return !error
  }
  async function configuration() {
    const deadline = Date.now() + timeoutMs
    publish('waitingBridge', '正在连接桌面接口…')
    while (!disposed && Date.now() < deadline) {
      bridge = getBridge()
      if (bridge && ['Call', 'SetCallback', 'RemoveCallback'].every(key => typeof bridge[key] === 'function')) break
      await sleep(pollMs)
    }
    if (disposed) return
    if (!bridge || !['Call', 'SetCallback', 'RemoveCallback'].every(key => typeof bridge[key] === 'function')) throw new Error('桌面接口连接超时，请重新打开客户端。')
    const read = async key => {
      const value = await invoke('key_read', 'APP', 'iShell.ini', 'EEG_BACKEND', key)
      try {
        if (value?.startsWith('json:')) return JSON.parse(value.slice(5))
        return value?.startsWith('"') ? JSON.parse(value) : value
      } catch { return null }
    }
    const [executable, runtimeFile, frontendDir] = await Promise.all(['executable', 'runtime_file', 'frontend_dir'].map(read))
    if (![executable, runtimeFile, frontendDir].every(absolutePath)) throw new Error(SERVICE_NOT_READY)
    return { executable, runtimeFile, frontendDir }
  }
  async function desktop() {
    if (!canStart) throw new Error('请在主窗口连接本地服务。')
    const deadline = Date.now() + timeoutMs
    const { executable, runtimeFile, frontendDir } = await configuration()
    let data = await readState(runtimeFile)
    const previousInstance = data?.instance_id
    const finish = async candidate => {
      if (candidate?.status !== 'ready' || !await probe(candidate) || disposed) return false
      const url = `http://127.0.0.1:${candidate.port}`
      publish('ready', '服务已连接，正在打开页面…', url)
      navigate(`${url}/${resumeHash()}`)
      return true
    }
    if (await finish(data)) return
    publish('starting', '正在启动本地服务，请稍候…')
    const params = `desktop-serve --port 8000 --runtime-file "${runtimeFile}" --frontend-dir "${frontendDir}"`
    await invoke('shell_execute', executable, params, 0)
    publish('connecting', '正在连接本地服务，连接成功后请输入密码…')
    while (!disposed && Date.now() < deadline) {
      data = await readState(runtimeFile)
      if (await finish(data)) return
      if (data?.status === 'failed' && data.instance_id !== previousInstance) throw new Error(data.error || '本地服务启动失败，请重试。')
      await sleep(pollMs)
    }
    if (!disposed) throw new Error('连接本地服务超时，请检查安装文件、数据目录权限后重试。')
  }
  async function http(recover) {
    const current = generation
    publish('connecting', '正在连接本地服务…')
    if (recover && options.reconnectNative) {
      const result = await options.reconnectNative().catch(() => 'failed')
      if (disposed || current !== generation || result === 'restarted') return
      if (result !== 'running') throw new Error(RECONNECT_FAILED)
    }
    const healthy = await probe()
    if (disposed || current !== generation) return
    if (!healthy) {
      // Re-enter the installed file bootstrap so a changed backend port can be
      // checked from file origin, without cross-origin cookies or relaxed CORS.
      if (recover && !options.reconnectNative && canStart && getBridge()) {
        const { frontendDir } = await configuration()
        const path = frontendDir.replaceAll('\\', '/').replace(/\/$/, '') + '/index.html'
        const encoded = path.replaceAll('%', '%25').replaceAll('#', '%23').replaceAll('?', '%3F')
        const url = new URL(path.startsWith('//') ? `file:${encoded}` : `file:///${encoded}`)
        url.searchParams.set('resume', resumeHash())
        url.hash = '/login'
        if (!disposed && current === generation) await (options.navigateBootstrap ?? navigate)(url.href)
        return
      }
      throw new Error(recover ? RECONNECT_FAILED : SERVICE_NOT_READY)
    }
    publish('ready', '本地服务已连接')
  }
  function connect(recover = false) {
    if (disposed) return Promise.resolve()
    if (connecting) return connecting
    const current = ++generation
    connecting = (local ? desktop() : http(recover)).catch(error => {
      if (disposed || current !== generation) return
      publish('failed', error.message || '本地服务连接失败。')
    }).finally(() => { if (current === generation) connecting = undefined })
    return connecting
  }
  const unsubscribeBackendExit = local ? undefined : options.onBackendExited?.(() => {
    if (disposed) return
    generation++
    connecting = undefined
    state.error = ''
    publish('failed', '本地服务异常，请重新打开工作站')
  })
  return {
    connect: () => connect(), retry: () => connect(true), getState: snapshot,
    subscribe(listener) { listeners.add(listener); listener(snapshot()); return () => listeners.delete(listener) },
    dispose() {
      disposed = true
      generation++
      unsubscribeBackendExit?.()
      for (const cancel of pending) cancel()
      listeners.clear()
    },
  }
}
