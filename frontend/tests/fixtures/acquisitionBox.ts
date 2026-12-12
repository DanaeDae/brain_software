import { expect, test, type Page } from '@playwright/test'
import type { DeviceInfo } from '../../src/types/examinationConfiguration'

export const testAcquisitionBox = { id: 19, name: 'AB-32', serial_number: 'AB_EEG_9F817360' }

export async function mockAcquisitionBox(page: Page, { paired = true, online = true }: {
  paired?: boolean; online?: boolean | (() => boolean)
} = {}) {
  const device = testAcquisitionBox
  await page.route('**/api/settings/acquisition-box', route => route.fulfill({ json: {
    paired_device_id: paired ? device.id : null, search_ip: null, search_port: null,
  } }))
  await page.route(/\/api\/devices(?:\?.*)?$/, route => route.fulfill({ json: paired ? [device] : [] }))
  await page.route('**/api/settings/acquisition-box/status', route => {
    const connected = typeof online === 'function' ? online() : online
    return route.fulfill({ json: {
      device_id: paired ? device.id : null, online: connected, board_connected: connected, tcp_connected: false, battery_pct: 62,
    } })
  })
}

export const desktopHeaders = { 'X-EEG-Client': 'desktop', Origin: 'http://127.0.0.1:5174' }
const sessions = '/api/acquisition/sessions'

export const captureTest = test.extend<{ pairAB32: () => Promise<DeviceInfo> }>({
  pairAB32: async ({ page }, use) => {
    let device: DeviceInfo | undefined
    await use(async () => {
      const paired = await page.request.post('/api/test-fixtures/paired-ab32', { headers: desktopHeaders })
      await expect(paired).toBeOK()
      const fixtureDevice: DeviceInfo = await paired.json()
      device = fixtureDevice
      // The test worker supplies sample batches at the AB-32 transport boundary.
      await page.route('**/api/settings/acquisition-box/status', route => route.fulfill({ json: {
        device_id: fixtureDevice.id, online: true, board_connected: true, tcp_connected: false, battery_pct: 62,
      } }))
      return fixtureDevice
    })
    if (!device) return
    let active = await page.request.get(`${sessions}/active`)
    if (active.status() === 401) {
      await expect(await page.request.post('/api/auth/login', { headers: desktopHeaders,
        data: { username: 'demo', password: 'Demo123456' } })).toBeOK()
      active = await page.request.get(`${sessions}/active`)
    }
    await expect(active).toBeOK()
    const session = await active.json()
    if (session) {
      await expect(await page.request.post(`${sessions}/${session.id}/stop`, { headers: desktopHeaders })).toBeOK()
      await expect.poll(async () => (await (await page.request.get(`${sessions}/exit-status`)).json()).active).toBe(false)
    }
    await expect(await page.request.delete('/api/settings/acquisition-box/pairing', {
      headers: desktopHeaders, params: { expected_paired_device_id: device.id },
    })).toBeOK()
  },
})

export async function startAcquisitionWithoutImpedance(page: Page) {
  await page.getByRole('button', { name: '开始采集', exact: true }).click()
  await page.getByRole('alertdialog', { name: '阻抗检测', exact: true })
    .getByRole('button', { name: '继续采集', exact: true }).click()
}

export async function startFixtureCapture(page: Page, deviceId: number, patientId: string) {
  const response = await page.request.post(sessions, {
    headers: desktopHeaders,
    data: { patient_id: patientId, device_id: deviceId, request_key: crypto.randomUUID(),
      channel_count: 16, sample_rate_hz: 250, gain: 12, reference: 'ears' },
  })
  expect(response.status()).toBe(201)
  const { id } = await response.json()
  const url = `${sessions}/${id}`
  await expect.poll(async () => {
    const result = await page.request.get(url)
    await expect(result).toBeOK()
    return (await result.json()).state
  }).toBe('ready')
  const started = await page.request.post(`${url}/start`, { headers: desktopHeaders })
  await expect(started).toBeOK()
  expect(await started.json()).toMatchObject({ id, state: 'recording' })
  return id as string
}
