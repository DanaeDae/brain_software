import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createWindowControls } from '../frontend/src/platform/windows.js'

test('关闭守卫未完成前不关闭原生窗口，失败时保留窗口', async () => {
  const f = fixture()
  await f.control.connect()
  let resolve
  f.control.setCloseGuard(() => new Promise(r => { resolve = r }))
  const pending = f.control.close()
  assert.equal(f.calls.some(c => c.method === 'close'), false)
  resolve(false)
  await pending
  assert.equal(f.calls.some(c => c.method === 'close'), false)
  f.control.setCloseGuard(async () => true)
  await f.control.close()
  assert.equal(f.calls.some(c => c.method === 'close'), true)
  f.control.dispose()
})

test('托盘退出通过 SDK 帧消息进入关闭守卫，取消时不关闭入口', async () => {
  const f = fixture()
  await f.control.connect()
  f.control.setCloseGuard(async () => false)
  const bound = f.calls.find(c => c.method === 'bind_frame')
  assert.ok(bound)
  const registration = f.calls.find(c => c.method === 'send_msg')
  assert.equal(JSON.parse(registration.args[2]).type, '@main/use-sdk-exit')
  // fixture records callback IDs; the persistent frame callback is the newest registration.
  const callback = [...f.callbacks.values()].at(-1)
  callback(2, JSON.stringify({ type: '@main/tray-exit', content: '' }))
  await new Promise(resolve => setTimeout(resolve, 10))
  assert.equal(f.calls.some(c => c.method === 'close'), false)
  assert.equal(f.calls.some(c => c.method === 'show'), false)
  assert.equal(f.calls.some(c => c.method === 'restore'), false)
  f.control.dispose()
})

test('主窗口通过 SDK 加载本地引导页并拒绝远程引导地址', async () => {
  const url = 'file:///D:/frontend/index.html?resume=%23%2Fdata-management#/login'
  const f = fixture()
  await f.control.connect()
  await f.control.loadBootstrap(url)
  assert.deepEqual(f.calls.find(call => call.method === 'load_url').args, ['测试工作站', url])
  await assert.rejects(f.control.loadBootstrap('https://example.com/index.html'), /引导页/)
  f.control.dispose()
})

test('隐藏仅调用业务窗口 hide，保留最大化状态且不关闭客户端', async () => {
  const { control, calls } = fixture()
  await control.connect()
  await control.hide()
  assert.equal(control.getState().maximized, true)
  assert.deepEqual(calls.filter(c => c.plugin === 'Browser' && c.method !== 'bind_window').map(c => [c.method, ...c.args]), [['hide', '测试工作站']])
  control.dispose()
})

test('工作站最大化，退出后恢复登录尺寸；工作区缩放不覆盖登录尺寸', async () => {
  let size = { width: 1120, height: 720 }
  const { control, calls, event } = fixture({ getWindowSize: () => size })
  await control.connect()
  event(8)
  await control.setWorkspaceMode(false)
  await control.setWorkspaceMode(true)
  await control.setWorkspaceMode(true)
  size = { width: 1400, height: 900 }
  event(8)
  await control.setWorkspaceMode(false)
  assert.deepEqual(calls.filter(c => c.plugin === 'Browser' && c.method !== 'bind_window').map(c => [c.method, ...c.args]), [
    ['maximize', '测试工作站'], ['restore', '测试工作站'], ['resize', '测试工作站', 1120, 720], ['grid_view', '测试工作站', 4],
  ])
  assert.equal(control.getState().maximized, false)
  control.dispose()
})

test('工作站页面刷新后仍恢复之前登录窗口尺寸', async () => {
  const data = new Map()
  const storage = () => ({ getItem: key => data.get(key), setItem: (key, value) => data.set(key, value) })
  const first = fixture({ storage, getWindowSize: () => ({ width: 1040, height: 680 }) })
  await first.control.connect(); first.event(8)
  await first.control.setWorkspaceMode(true)
  first.control.dispose()
  const second = fixture({ storage })
  await second.control.setWorkspaceMode(true)
  await second.control.setWorkspaceMode(false)
  assert.deepEqual(second.calls.find(c => c.method === 'resize').args, ['测试工作站', 1040, 680])
  second.control.dispose()
})

test('拖动最大化窗口先还原，普通窗口直接拖动且不等待移动完成回调', async () => {
  const { control, calls, callbacks } = fixture()
  await control.connect()
  await control.drag()
  await control.drag()
  assert.deepEqual(calls.filter(c => ['restore', 'drag'].includes(c.method)).map(c => [c.method, ...c.args]), [
    ['restore', '测试工作站'], ['drag', '测试工作站'], ['drag', '测试工作站'],
  ])
  assert.equal(control.getState().maximized, false)
  assert.equal(callbacks.size, 1)
  control.dispose()
})

test('还原期间松开鼠标或还原失败时不继续拖动', async () => {
  const { control, bridge, calls, callbacks } = fixture()
  await control.connect()
  let pressed = true
  const waiting = control.drag(() => pressed)
  pressed = false
  await waiting
  assert.equal(calls.some(c => c.method === 'drag'), false)
  await control.toggleMaximize()
  bridge.Call = id => queueMicrotask(() => callbacks.get(id)?.(-1, 'failed'))
  await assert.rejects(control.drag(), /失败/)
  assert.equal(control.getState().maximized, true)
  assert.equal(control.getState().busy, false)
  control.dispose()
})

function fixture(options = {}) {
  let next = 0
  const callbacks = new Map(), calls = []
  const config = { product: '测试工作站', topmost: '0', maximize: '1' }
  const bridge = {
    SetCallback(fn) { const id = String(++next); callbacks.set(id, fn); return id },
    RemoveCallback(id) { callbacks.delete(id) },
    Call(id, plugin, method, ...args) {
      calls.push({ id, plugin, method, args })
      if (method === 'bind_window') return
      queueMicrotask(() => callbacks.get(id)?.(0, method === 'key_read' ? config[args[3]] : ''))
    },
  }
  const control = createWindowControls({ getBridge: () => bridge, timeoutMs: 30, storage: () => undefined, ...options })
  const event = code => { const binding = calls.find(c => c.method === 'bind_window'); callbacks.get(binding.id)?.(code, '') }
  return { control, bridge, calls, callbacks, event }
}
test('普通浏览器不可用且不执行窗口动作', async () => {
  const { control } = fixture({ getBridge: () => undefined })
  await control.connect()
  assert.equal(control.getState().desktop, false)
  assert.equal(control.getState().available, false)
  await assert.rejects(control.minimize(), /桌面/)
})
test('读取实际窗口名与初始最大化状态，命令参数符合 SDK', async () => {
  const { control, calls, callbacks } = fixture()
  await control.connect()
  assert.equal(control.getState().maximized, true)
  await control.toggleTopmost()
  assert.equal(control.getState().topmost, true)
  await control.toggleTopmost()
  await control.toggleMaximize()
  assert.equal(control.getState().maximized, false)
  await control.toggleMaximize()
  await control.minimize()
  await control.close()
  assert.deepEqual(calls.filter(c => c.plugin === 'Browser' && c.method !== 'bind_window').map(c => [c.method, ...c.args]), [
    ['topmost', '测试工作站', true], ['topmost', '测试工作站', false],
    ['restore', '测试工作站'], ['maximize', '测试工作站'], ['minimize', '测试工作站'], ['close', '#internal#-entrance'],
  ])
  assert.equal(callbacks.size, 1)
  control.dispose()
  assert.equal(callbacks.size, 0)
})
test('原生事件同步最大化、最小化恢复，重复连接不重复绑定', async () => {
  const { control, calls, event } = fixture()
  await Promise.all([control.connect(), control.connect()])
  assert.equal(calls.filter(c => c.method === 'bind_window').length, 1)
  event(6); event(8)
  assert.equal(control.getState().maximized, true)
  event(8)
  assert.equal(control.getState().maximized, false)
  event(7)
  assert.equal(control.getState().maximized, true)
  control.dispose()
})
test('调用失败及超时不伪造成功状态，并清理回调', async () => {
  const { control, bridge, callbacks } = fixture()
  await control.connect()
  bridge.Call = id => queueMicrotask(() => callbacks.get(id)?.(-1, 'failed'))
  await assert.rejects(control.toggleTopmost(), /失败/)
  assert.equal(control.getState().topmost, false)
  bridge.Call = () => {}
  await assert.rejects(control.toggleTopmost(), /超时/)
  assert.equal(control.getState().busy, false)
  assert.equal(callbacks.size, 1)
  control.dispose()
})
test('未知窗口名不能发送控制命令', async () => {
  const { control, bridge, callbacks, calls } = fixture()
  bridge.Call = id => queueMicrotask(() => callbacks.get(id)?.(0, 'null'))
  await assert.rejects(control.connect(), /配置/)
  assert.equal(control.getState().available, false)
  assert.equal(calls.filter(c => c.plugin === 'Browser').length, 0)
})

test('事件注册异常不能启用控件，恢复后可重新连接', async () => {
  const { control, bridge } = fixture()
  const original = bridge.Call
  bridge.Call = (...args) => { if (args[2] === 'bind_window') throw Error('bind failed'); return original(...args) }
  await assert.rejects(control.connect())
  assert.equal(control.getState().desktop, true)
  assert.equal(control.getState().available, false)
  bridge.Call = original
  await control.connect()
  assert.equal(control.getState().available, true)
  control.dispose()
})
test('等待中拒绝重复操作，释放时终止等待并清理回调', async () => {
  const { control, bridge, callbacks } = fixture()
  await control.connect()
  bridge.Call = () => {}
  const waiting = control.minimize()
  await assert.rejects(control.toggleTopmost(), /正在进行/)
  control.dispose()
  await assert.rejects(waiting, /已释放/)
  assert.equal(callbacks.size, 0)
})
test('刷新连接沿用已知窗口状态，不重复使用启动时最大化配置', async () => {
  const data = new Map()
  const storage = () => ({ getItem: key => data.get(key), setItem: (key, value) => data.set(key, value) })
  const first = fixture({ storage }).control
  await first.connect(); await first.toggleTopmost(); await first.toggleMaximize(); first.dispose()
  const second = fixture({ storage }).control
  await second.connect()
  assert.equal(second.getState().topmost, true)
  assert.equal(second.getState().maximized, false)
  second.dispose()
})
