import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createBackendConnection } from '../frontend/src/platform/backend.js'

const identity = { product: 'aible-digital-eeg', protocol: 1, instance_id: 'test' }
const running = { ...identity, pid: 123, port: 18000, status: 'ready' }

test('启动只确认一次就绪，空闲时间推进不再发送探测', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  const paths = []
  const databasePath = 'D:/数据/app.sqlite3'
  const connection = createBackendConnection({ protocol: 'http:', fetch: async path => {
    paths.push(path)
    return { ok: true, json: async () => ({ status: 'ok', database_path: databasePath }) }
  } })
  try {
    await connection.connect()
    for (let i = 0; i < 5; i++) {
      mock.timers.tick(3000)
      await new Promise(setImmediate)
    }
    assert.deepEqual(paths, ['/api/health'])
    assert.equal(connection.getState().status, 'ready')
    assert.equal(connection.getState().databasePath, databasePath)
  } finally { connection.dispose() }
})

test('首次就绪检查失败后只在手动重连时重新检查', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  const paths = []
  let healthy = false
  const connection = createBackendConnection({ protocol: 'http:', fetch: async path => {
    paths.push(path)
    return healthy ? { ok: true, json: async () => ({ status: 'ok' }) } : { ok: false, status: 503 }
  } })
  try {
    await connection.connect()
    healthy = true
    mock.timers.tick(3000)
    await new Promise(setImmediate)
    assert.deepEqual(paths, ['/api/health'])
    assert.equal(connection.getState().status, 'failed')
    assert.equal(connection.getState().message, '本地服务未就绪')
    await connection.retry()
    assert.deepEqual(paths, ['/api/health', '/api/health'])
    assert.equal(connection.getState().status, 'ready')
  } finally { connection.dispose() }
})

test('后端退出立即更新状态，丢弃已过时的就绪响应', async () => {
  const pendingHealth = Promise.withResolvers()
  let notifyExit, unsubscribed = false
  const healthy = { ok: true, json: async () => ({ status: 'ok' }) }
  const connection = createBackendConnection({ protocol: 'http:',
    onBackendExited(notify) {
      notifyExit = notify
      return () => { unsubscribed = true }
    },
    fetch: async () => pendingHealth.promise,
  })
  try {
    const starting = connection.connect()
    notifyExit()
    assert.equal(connection.getState().status, 'failed')
    assert.equal(connection.getState().message, '本地服务异常，请重新打开工作站')
    pendingHealth.resolve(healthy)
    await starting
    assert.equal(connection.getState().status, 'failed')
  } finally { connection.dispose() }
  assert.equal(unsubscribed, true)
})

test('Electron 重连交给原生后端生命周期，并发重连合并', async () => {
  const restarting = Promise.withResolvers()
  let restarts = 0, healthReads = 0
  const f = fixture({ protocol: 'https:', canStart: true,
    reconnectNative() { restarts++; return restarting.promise },
    fetch: async () => { healthReads++; return { ok: false } },
  })
  try {
    await f.control.connect()
    const first = f.control.retry()
    assert.equal(first, f.control.retry())
    assert.equal(restarts, 1)
    restarting.resolve('restarted')
    await first
    assert.equal(healthReads, 1)
    assert.deepEqual(f.calls, [])
    assert.deepEqual(f.navigations, [])
  } finally { f.control.dispose() }
})

test('子窗口在 file 模式下也不得启动后端或切换页面', async () => {
  const f = fixture({ canStart: false })
  await f.control.connect()
  assert.equal(f.control.getState().status, 'failed')
  assert.deepEqual(f.calls, [])
  assert.deepEqual(f.navigations, [])
  f.control.dispose()
})

test('HTTP 主窗口重试失败后返回可信本地引导页并保留业务路由', async () => {
  const f = fixture({ protocol: 'http:', canStart: true, resumeHash: '#/workstation/data-management',
    fetch: async () => ({ ok: false }) })
  await f.control.connect()
  assert.deepEqual(f.calls, [])
  await f.control.retry()
  assert.equal(f.calls.filter(call => call[1] === 'shell_execute').length, 0)
  assert.equal(f.navigations.length, 1)
  const url = new URL(f.navigations[0])
  assert.equal(url.protocol, 'file:')
  assert.equal(decodeURIComponent(url.pathname), '/D:/客户端/frontend/index.html')
  assert.equal(url.searchParams.get('resume'), '#/workstation/data-management')
  f.control.dispose()
})

test('本地引导就绪后恢复指定业务路由', async () => {
  const f = fixture({ resumeHash: '#/workstation/data-management' })
  await f.control.connect()
  assert.deepEqual(f.navigations, ['http://127.0.0.1:18000/#/workstation/data-management'])
  f.control.dispose()
})

test('初始断连落到登录页后，桌面重试保留最初请求的业务路由', async () => {
  const f = fixture({ protocol: 'http:', canStart: true,
    resumeHash: '#/login?reason=service&returnTo=%2Fworkstation%2Fdata-management', fetch: async () => ({ ok: false }) })
  await f.control.retry()
  assert.equal(new URL(f.navigations[0]).searchParams.get('resume'), '#/workstation/data-management')
  f.control.dispose()
})

test('Electron 重连失败时保留重连入口，不读取旧宿主配置', async () => {
  const f = fixture({ protocol: 'https:', canStart: true,
    reconnectNative: async () => 'failed', fetch: async () => ({ ok: false }),
  })
  try {
    await f.control.connect()
    await f.control.retry()
    assert.equal(f.control.getState().status, 'failed')
    assert.equal(f.control.getState().message, '本地服务重新连接失败')
    assert.deepEqual(f.calls, [])
  } finally { f.control.dispose() }
})
test('旧宿主启动配置缺失时提示尚未就绪并保留重新连接', async () => {
  const f = fixture({ configuration: {} })
  try {
    await f.control.connect()
    assert.equal(f.control.getState().status, 'failed')
    assert.equal(f.control.getState().message, '本地服务未就绪')
    assert.deepEqual(f.navigations, [])
    assert.equal(f.calls.some(call => call[1] === 'shell_execute'), false)
  } finally { f.control.dispose() }
})
function fixture(options = {}) {
  const calls = [], navigations = []
  let file = Object.hasOwn(options, 'file') ? options.file : running
  const callbacks = new Map()
  const bridge = {
    SetCallback(fn) { callbacks.set(String(callbacks.size + 1), fn); return String(callbacks.size) },
    RemoveCallback(id) { callbacks.delete(id) },
    Call(id, plugin, method, ...args) {
      calls.push([plugin, method, ...args])
      if (options.noCallback === method) return
      let data = ''
      if (method === 'key_read') data = (options.configuration ?? { executable: 'D:\\客户端\\backend\\eeg-backend.exe', runtime_file: 'C:\\ProgramData\\Aible\\state.json', frontend_dir: 'D:\\客户端\\frontend', startup_timeout_ms: '30000' })[args.at(-1)]
      if (method === 'file_read') data = Buffer.from(JSON.stringify(file)).toString('base64')
      if (method === 'shell_execute') file = options.afterLaunch ?? running
      queueMicrotask(() => callbacks.get(id)?.(method === 'shell_execute' ? options.shellCode ?? 0 : 0, data))
    },
  }
  const control = createBackendConnection({ getBridge: () => bridge, protocol: 'file:',
    fetch: async () => ({ ok: true, json: async () => ({ status: 'ok', ...(options.health ?? identity) }) }),
    navigate: url => navigations.push(url), pollMs: 1, timeoutMs: 35, ...options })
  return { control, calls, navigations }
}

test('复用身份匹配的服务，不启动其他进程', async () => {
  const f = fixture()
  await f.control.connect()
  assert.equal(f.control.getState().status, 'ready')
  assert.equal(f.calls.filter(c => c[1] === 'shell_execute').length, 0)
  assert.deepEqual(f.navigations, ['http://127.0.0.1:18000/#/login'])
  f.control.dispose()
})
test('陈旧状态重新启动，路径和参数来自安装配置，隐藏窗口', async () => {
  const f = fixture({ file: null })
  const first = f.control.connect()
  assert.equal(first, f.control.connect())
  await first
  const call = f.calls.find(c => c[1] === 'shell_execute')
  assert.equal(call[2], 'D:\\客户端\\backend\\eeg-backend.exe')
  assert.match(call[3], /desktop-serve --port 8000/)
  assert.equal(call[4], 0)
  f.control.dispose()
})
test('身份不匹配或非法端口不会连接或导航', async () => {
  for (const options of [{ health: { ...identity, instance_id: 'other' } }, { file: { ...running, port: 99999 }, afterLaunch: { ...running, port: 99999 } }]) {
    const f = fixture(options)
    await f.control.connect()
    assert.equal(f.control.getState().status, 'failed')
    assert.deepEqual(f.navigations, [])
    f.control.dispose()
  }
})
test('缺失桥接可超时且可重试，dispose 阻止后续导航', async () => {
  const f = fixture({ getBridge: () => undefined })
  await f.control.connect()
  assert.equal(f.control.getState().status, 'failed')
  assert.match(f.control.getState().message, /桌面接口/)
  f.control.dispose()
  await f.control.retry()
  assert.deepEqual(f.navigations, [])
})
test('后端明确失败时显示错误，普通 HTTP 模式不调用桥接', async () => {
  const f = fixture({ file: null, afterLaunch: { ...running, status: 'failed', error: '数据库目录无法写入' } })
  await f.control.connect()
  assert.match(f.control.getState().message, /数据库目录/)
  f.control.dispose()
  const http = fixture({ protocol: 'http:' })
  await http.control.connect()
  assert.equal(http.control.getState().status, 'ready')
  assert.deepEqual(http.calls, [])
  assert.deepEqual(http.navigations, [])
  http.control.dispose()
})
test('原生启动返回文件缺失时给出可理解的错误且不导航', async () => {
  const f = fixture({ file: null, shellCode: -2 })
  await f.control.connect()
  assert.equal(f.control.getState().status, 'failed')
  assert.match(f.control.getState().message, /未找到本地服务程序/)
  assert.deepEqual(f.navigations, [])
  f.control.dispose()
})
test('损坏状态、桥接无响应、未绑定端口的失败状态均可结束等待', async () => {
  for (const options of [
    { file: 'not a state', afterLaunch: 'not a state' },
    { file: null, noCallback: 'shell_execute' },
    { file: null, afterLaunch: { ...running, port: null, status: 'failed', error: '数据库初始化失败' } },
  ]) {
    const f = fixture(options)
    await f.control.connect()
    assert.equal(f.control.getState().status, 'failed')
    assert.deepEqual(f.navigations, [])
    f.control.dispose()
  }
})
