import { expect } from '@playwright/test'
import { captureTest as test, desktopHeaders as headers, startFixtureCapture } from './fixtures/acquisitionBox'

test('托盘退出不受活动采集限制', async ({ page, pairAB32 }) => {
  await page.addInitScript(() => {
    const callbacks = new Map<string, (code: number, data: string) => void>()
    let next = 0, frame = ''
    const host = window as unknown as { CefClient: object; trayExit: () => void; closedWindows: string[] }
    host.closedWindows = []
    host.trayExit = () => callbacks.get(frame)?.(2, JSON.stringify({ type: '@main/tray-exit', content: '' }))
    host.CefClient = {
      SetCallback(fn: (code: number, data: string) => void) { const id = String(++next); callbacks.set(id, fn); return id },
      RemoveCallback(id: string) { callbacks.delete(id) },
      Call(id: string, _plugin: string, method: string, ...args: string[]) {
        if (method === 'bind_frame') { frame = id; return }
        if (method === 'bind_window') return
        if (method === 'close') host.closedWindows.push(args[0]!)
        const config: Record<string, string> = { product: 'main-window', maximize: '0', topmost: '0' }
        queueMicrotask(() => callbacks.get(id)?.(0, method === 'key_read' ? config[args[3]!]! : ''))
      },
    }
  })
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation/)
  const patient = await (await page.request.post('/api/patients', { headers, data: { name: `退出测试${Date.now()}`, birth_date: '2000-01-01', sex: 'male', disease_type: '待评估', onset_date: '2020-01-01' } })).json()
  const device = await pairAB32()
  await startFixtureCapture(page, device.id, patient.id)
  await page.evaluate(() => (window as unknown as { trayExit: () => void }).trayExit())
  await expect.poll(() => page.evaluate(() => (window as unknown as { closedWindows: string[] }).closedWindows)).toEqual(['#internal#-entrance'])
  await expect(page.getByRole('dialog')).toHaveCount(0)
})
