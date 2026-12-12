import { expect, test, type Page, type WebSocketRoute } from '@playwright/test'
import { PLAYBACK_LABEL_WIDTH, playbackScale } from '../src/waveform/playback'
import { observeFirstWaveformTrace } from './fixtures/waveformTrace'
import { mockAcquisitionBox, startAcquisitionWithoutImpedance, testAcquisitionBox } from './fixtures/acquisitionBox'

const id = '5777539b-fe56-447b-8790-c53aced00532'
const descriptor = {
  schema_version: 1, source_type: 'ab32_test', device_identity: { id: 19, model: 'AB-32' },
  sample_rate_hz: 1000, timestamp_source: 'host_receive', capabilities: { markers: false },
  channels: Array.from({ length: 8 }, (_, index) => ({
    id: `CH${index + 1}`, name: `CH${index + 1}`, signal_type: 'eeg', unit: 'µV',
  })),
}
const preparing = {
  id, patient_id: 'test-patient', examination_uid: null, examination_code: null, state: 'preparing',
  source_type: 'ab32_test', descriptor: null, sample_count: 0,
  snapshot: { duration_minutes: null, preview_filters: { notch: 'power50', low_hz: 0.5, high_hz: 70 } },
  started_at: null, ended_at: null, error: null,
}
const ready = { ...preparing, state: 'ready', descriptor }
const recording = { ...ready, state: 'recording', started_at: Math.floor(Date.now() / 1000) }
const sendState = (stream: WebSocketRoute, payload: object) => stream.send(JSON.stringify({
  schema_version: 1, session_id: id, type: 'state', payload,
}))

async function openWorkstation(page: Page, options?: Parameters<typeof mockAcquisitionBox>[1]) {
  await mockAcquisitionBox(page, options)
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await page.getByRole('button', { name: '查看患者 配置快照测试', exact: true }).click()
}

for (const paired of [false, true]) {
  test(`${paired ? '已配对但未连接' : '未配对'}时禁止从工作站开始采集`, async ({ page }, info) => {
    let prepares = 0
    await page.route('**/api/acquisition/sessions', route => {
      prepares++
      return route.fulfill({ status: 201, json: preparing })
    })
    await openWorkstation(page, { paired, online: false })
    const start = page.getByRole('button', { name: '开始采集', exact: true })
    await expect(start).toBeDisabled()
    await expect(page.getByText('请先连接采集盒', { exact: true })).toHaveCount(0)
    await start.dispatchEvent('click')
    await expect(page.getByRole('main', { name: '实时脑电采集' })).toHaveCount(0)
    expect(prepares).toBe(0)
    if (paired) {
      await page.mouse.move(4, 4)
      await expect(page.getByRole('tooltip', { name: '配置快照测试', exact: true })).toBeHidden()
      await start.locator('..').screenshot({ path: info.outputPath('acquisition-start-offline.png') })
      await page.screenshot({ path: info.outputPath('acquisition-workstation-offline.png'), animations: 'disabled' })
    }
  })
}

test('手动断开时禁止开始采集，重新连接后恢复入口', async ({ page }, info) => {
  await openWorkstation(page)
  const start = page.getByRole('button', { name: '开始采集', exact: true })
  const trigger = page.getByRole('button', { name: '采集盒', exact: true })
  const expectEnabledStyle = async () => {
    await expect(start).toBeEnabled()
    await expect(start).toHaveClass(/app-button--primary/)
    await expect(start).toHaveCSS('background-image', 'linear-gradient(rgb(98, 169, 255) 0%, rgb(51, 112, 255) 100%)')
    await expect(start).toHaveCSS('background-origin', 'border-box')
    await expect(start).toHaveCSS('color', 'rgb(255, 255, 255)')
    await expect(start).toHaveCSS('border-radius', '10px')
    await expect(start).toHaveCSS('height', '46px')
    await expect(start).toHaveCSS('font-weight', '700')
  }
  await expectEnabledStyle()
  await start.screenshot({ path: info.outputPath('acquisition-start-gradient.png'), animations: 'disabled' })
  await start.locator('..').screenshot({
    path: info.outputPath('acquisition-action-buttons-annotated.png'),
    animations: 'disabled',
    style: '.parameter-actions > .el-button { outline: 2px solid var(--eeg-color-brand-500); outline-offset: 2px; }',
  })
  await trigger.click()
  const device = page.getByRole('menuitem', { name: new RegExp(testAcquisitionBox.serial_number) })
  await device.click()
  await expect(trigger).toHaveAttribute('aria-description', '采集盒未连接')
  await expect(start).toBeDisabled()
  await expect(start).toHaveCSS('background-image', 'none')
  await expect(start).toHaveCSS('background-color', 'rgb(237, 240, 245)')
  await expect(start).toHaveCSS('height', '44px')
  await device.click()
  await expect(trigger).toHaveAttribute('aria-description', '采集盒已连接，数据通道未建立')
  await expectEnabledStyle()
})

test('准备期间失去连接时拦截自动开始，取消后可重新发起采集', async ({ page }, info) => {
  let online = true
  let starts = 0
  await page.clock.install()
  await page.route('**/api/acquisition/sessions', route => route.fulfill({ status: 201, json: preparing }))
  await page.route(`**/api/acquisition/sessions/${id}/start`, route => {
    starts++
    return route.fulfill({ json: recording })
  })
  await page.route(`**/api/acquisition/sessions/${id}/stop`, route => route.fulfill({ json: { ...ready, state: 'cancelled' } }))
  let stream: WebSocketRoute | undefined
  await page.routeWebSocket(`**/api/acquisition/sessions/${id}/stream`, socket => { stream = socket })
  await openWorkstation(page, { online: () => online })
  await startAcquisitionWithoutImpedance(page)
  await expect.poll(() => Boolean(stream)).toBe(true)

  async function pollConnection() {
    const response = page.waitForResponse(r => new URL(r.url()).pathname.endsWith('/acquisition-box/status'))
    await page.clock.fastForward(5_100)
    await response
    await page.evaluate(() => new Promise(requestAnimationFrame))
  }

  online = false
  await pollConnection()
  sendState(stream!, ready)
  const dialog = page.getByRole('main', { name: '实时脑电采集' })
  await expect(page.locator('.el-message--error').filter({ hasText: '请先连接采集盒' })).toBeVisible()
  await expect(dialog.getByRole('status')).toHaveText('采集盒未连接')
  await expect(dialog.getByRole('button', { name: '重试开始', exact: true })).toHaveCount(0)
  expect(starts).toBe(0)
  await page.screenshot({ path: info.outputPath('acquisition-offline-message.png'), animations: 'disabled' })

  online = true
  await pollConnection()
  expect(starts).toBe(0)
  await dialog.getByRole('button', { name: '停止采集', exact: true }).click()
  await expect(dialog.getByRole('status')).toHaveText('采集已取消')
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await page.getByRole('button', { name: '查看患者 配置快照测试', exact: true }).click()
  const previousStream = stream
  await startAcquisitionWithoutImpedance(page)
  await expect.poll(() => stream !== previousStream).toBe(true)
  sendState(stream!, ready)
  await expect(dialog.getByText('正在采集', { exact: true })).toBeVisible()
  expect(starts).toBe(1)
})

async function selectParameter(page: Page, name: string, value: string) {
  await page.getByRole('combobox', { name, exact: true }).press('ArrowDown')
  await page.getByRole('option', { name: value, exact: true }).click()
}

test('AB‑32 无滤波的实时波形在首批样本离开窗口后保留显示基线', async ({ page }, info) => {
  await page.clock.install()
  const observations: Record<string, unknown>[] = []
  await page.route('**/api/diagnostics/performance', async route => {
    observations.push(route.request().postDataJSON())
    await route.fulfill({ status: 204 })
  })
  const snapshot = { duration_minutes: null, preview_filters: { notch: 'off' } }
  await page.route('**/api/acquisition/sessions', route => route.fulfill({ status: 201, json: { ...ready, snapshot } }))
  await page.route(`**/api/acquisition/sessions/${id}/start`, route => route.fulfill({ json: { ...recording, snapshot } }))
  let stream: WebSocketRoute | undefined
  await page.routeWebSocket(`**/api/acquisition/sessions/${id}/stream`, socket => { stream = socket })
  await openWorkstation(page)
  await startAcquisitionWithoutImpedance(page)
  const dialog = page.getByRole('main', { name: '实时脑电采集' })
  await expect(dialog.getByRole('status')).toHaveText('正在采集')
  await expect.poll(() => Boolean(stream)).toBe(true)
  const sendWindow = (first: number, level: number) => stream!.send(JSON.stringify({
    schema_version: 1, session_id: id, type: 'preview', payload: {
      session_id: id, batch_sequence: first, first_sample_index: first, sample_count: 500,
      eeg: descriptor.channels.map((_, channel) => Array.from({ length: 500 }, (_, index) =>
        level + channel * 15 + (index % 10 < 5 ? -25 : 25))),
    },
  }))
  sendWindow(0, -120)
  const waveform = dialog.locator('canvas[aria-label="实时脑电波形"]')
  const traceOffset = await observeFirstWaveformTrace(waveform)
  sendWindow(500, -120)
  await expect.poll(traceOffset).toBeLessThan(1)
  sendWindow(22_000, -60)
  await expect.poll(async () => {
    const offset = await traceOffset()
    return offset > 4 && offset < 5
  }).toBe(true)
  const timeWindow = dialog.getByRole('combobox', { name: '显示时间窗' })
  await timeWindow.press('ArrowDown')
  const options = page.getByRole('option')
  await expect(options).toHaveText(['0.1 秒', '0.5 秒', '1 秒', '2 秒', '5 秒', '10 秒', '15 秒', '20 秒'])
  await options.first().hover()
  await page.screenshot({ path: info.outputPath('live-time-window-options.png'), animations: 'disabled' })
  await page.getByRole('option', { name: '0.5 秒', exact: true }).click()
  await expect(dialog.getByText('0.5 秒', { exact: true })).toBeVisible()
  await expect.poll(traceOffset).toBeCloseTo(4.54, 0)
  await timeWindow.press('ArrowDown')
  await page.getByRole('option', { name: '0.1 秒', exact: true }).click()
  await expect(dialog.getByText('0.1 秒', { exact: true })).toBeVisible()
  await expect.poll(traceOffset).toBeCloseTo(4.54, 0)
  const box = (await waveform.boundingBox())!
  const x = box.x + PLAYBACK_LABEL_WIDTH + playbackScale(box.width, 0.1).plotWidth * 0.2 + 2
  const y = box.y + 40 + (box.height - 104) / 16 - 35 / 50 * 96 / 25.4
  await page.mouse.move(x, y)
  await expect(dialog.locator('.waveform-point-label span')).toHaveText(['纵坐标：35.0uV', '横坐标：-0.080s'])
  await page.screenshot({ path: info.outputPath('live-point-coordinates.png'), animations: 'disabled' })
  await page.mouse.dblclick(x, y)
  const point = dialog.getByRole('img', { name: '临时测量点' })
  await expect(point).toBeVisible()
  await expect(dialog.locator('.waveform-point-label')).toHaveCount(0)
  await expect(dialog.locator('.waveform-point-guide')).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('live-point-measurement.png'), animations: 'disabled' })
  await page.mouse.move(x, y + (box.height - 104) / 8)
  await expect(dialog.locator('.waveform-point-label')).toBeVisible()
  sendWindow(22_500, -60)
  await expect(point).toHaveCount(0)
  await page.clock.runFor(60_500)
  await expect.poll(() => observations).toHaveLength(1)
  sendWindow(100_000, -20)
  await expect.poll(traceOffset).toBeGreaterThan(6)
  sendState(stream!, { ...recording, state: 'paused', pause_revision: 1 })
  await expect.poll(() => observations).toHaveLength(2)
  expect(observations[0]).toEqual({
    operation: 'live_preview', window_ms: expect.any(Number), frames: expect.any(Number),
    max_frame_gap_ms: expect.any(Number), buffer_wait_ms: expect.any(Number),
  })
  expect(Number(observations[0]?.frames)).toBeGreaterThan(0)
  expect(Number(observations[1]?.max_frame_gap_ms)).toBeGreaterThan(58_000)
})

test('已配对的工作站使用 AB‑32 参数并在收到就绪消息后只开始一次', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.clock.install()
  await page.route('**/api/acquisition/sessions', route => route.fulfill({ status: 201, json: preparing }))
  let startCount = 0
  await page.route(`**/api/acquisition/sessions/${id}/start`, route => {
    startCount++
    return route.fulfill({ json: recording })
  })
  let stream: WebSocketRoute | undefined
  await page.routeWebSocket(`**/api/acquisition/sessions/${id}/stream`, socket => { stream = socket })
  await openWorkstation(page)
  await page.evaluate(() => {
    const RoutedWebSocket = window.WebSocket
    window.WebSocket = class extends RoutedWebSocket {
      constructor(url: string | URL, protocols?: string | string[]) {
        super(url, protocols)
        if (!String(url).endsWith('/stream')) return
        this.addEventListener('message', ({ data }) => {
          if (data instanceof ArrayBuffer) {
            document.documentElement.dataset.previewSampleCount = String(new DataView(data).getUint32(8, true))
          }
        })
      }
    }
  })
  const parameters = page.getByRole('region', { name: '采集参数设置' })
  await expect(parameters.getByRole('combobox', { name: '信号来源', exact: true })).toHaveCount(0)
  await selectParameter(page, '采样频率', '1000 Hz')
  await selectParameter(page, '通道数', '8 通道')
  await selectParameter(page, '硬件增益', '×24')
  await expect(parameters.getByRole('combobox', { name: '滤波阶数', exact: true })).toHaveCount(0)
  await selectParameter(page, '参考电极', '自定义')
  const start = page.getByRole('button', { name: '开始采集', exact: true })
  await expect(start).toBeDisabled()
  await expect(parameters.getByText('请输入自定义参考电极', { exact: true })).toBeVisible()
  await page.getByLabel('自定义参考电极', { exact: true }).fill(' Cz ')

  const prepare = page.waitForRequest(request => request.method() === 'POST' && request.url().endsWith('/acquisition/sessions'))
  await startAcquisitionWithoutImpedance(page)
  expect((await prepare).postDataJSON()).toMatchObject({
    source_type: 'ab32_test', device_id: testAcquisitionBox.id, sample_rate_hz: 1000, channel_count: 8, gain: 24,
    reference: 'custom', custom_reference: 'Cz', duration_minutes: null,
    preview_filters: { notch: 'power50', low_hz: 0.5, high_hz: 70, bandpass_order: 4 },
  })
  const dialog = page.getByRole('main', { name: '实时脑电采集' })
  await expect(dialog.getByRole('button', { name: '停止采集', exact: true })).toBeEnabled()
  await expect.poll(() => Boolean(stream)).toBe(true)
  expect(startCount).toBe(0)

  sendState(stream!, ready)
  sendState(stream!, ready)
  await expect(dialog.getByRole('status')).toHaveText('正在采集')
  sendState(stream!, ready)
  const sampleCount = 5_000
  const channelCount = descriptor.channels.length
  const sendWindow = async (count: number, polarity: number) => {
    const frame = Buffer.alloc(16 + count * channelCount * 4)
    frame.writeBigUInt64LE(0n)
    frame.writeUInt32LE(count, 8)
    frame.writeUInt32LE(channelCount, 12)
    for (let channel = 0; channel < channelCount; channel++) {
      for (let index = 0; index < count; index++) {
        const value = polarity * (100 + channel * 8) * (index % 1_000 < 500 ? 1 : -1)
        frame.writeFloatLE(value, 16 + (channel * count + index) * 4)
      }
    }
    stream!.send(frame)
    await expect(page.locator('html')).toHaveAttribute('data-preview-sample-count', String(count))
  }
  await page.clock.pauseAt(Date.now() + 1_000)
  await sendWindow(sampleCount, 1)
  await page.clock.runFor(50)
  const waveform = dialog.locator('canvas[aria-label="实时脑电波形"]')
  await expect(waveform).toHaveAttribute('data-channel-count', '8')
  await waveform.evaluate((canvas: HTMLCanvasElement) => {
    const context = canvas.getContext('2d')!
    const move = context.moveTo.bind(context)
    const fill = context.fillRect.bind(context)
    const traceColor = getComputedStyle(canvas).getPropertyValue('--eeg-color-channel-01').trim().toLowerCase()
    let draws = 0
    let segments = 0
    context.fillRect = (...args) => {
      if (args[0] === 0 && args[1] === 0) {
        canvas.dataset.draws = String(++draws)
        segments = 0
        canvas.dataset.traceSegments = '0'
      }
      fill(...args)
    }
    context.moveTo = (x, y) => {
      if (x > 160 && context.strokeStyle === traceColor) {
        if (!segments) canvas.dataset.traceStart = String(y)
        canvas.dataset.traceSegments = String(++segments)
      }
      move(x, y)
    }
  })
  stream!.send(JSON.stringify({
    schema_version: 1, session_id: id, type: 'preview_gaps', payload: [2500],
  }))
  await sendWindow(sampleCount + 250, 1)
  await page.clock.runFor(550)
  await expect(waveform).toHaveAttribute('data-trace-start', /\d/)
  expect(Number(await waveform.getAttribute('data-draws'))).toBeGreaterThan(6)
  await expect(waveform).toHaveAttribute('data-trace-segments', '2')
  const drawsAtEnd = await waveform.getAttribute('data-draws')
  await page.clock.runFor(250)
  await expect(waveform).toHaveAttribute('data-draws', drawsAtEnd!)
  const traceAtStall = await waveform.getAttribute('data-trace-start')
  const elapsed = dialog.getByLabel('已采集时长', { exact: true })
  const timeAtStall = await elapsed.innerText()
  await page.clock.runFor(3_750)
  await expect(elapsed).not.toHaveText(timeAtStall)
  await expect(dialog.getByRole('status')).toHaveText('正在采集')
  await expect(dialog.getByText('波形预览暂未更新，采集状态以上次确认结果为准。', { exact: true })).toHaveCount(0)
  await expect(waveform).toHaveAttribute('data-trace-start', traceAtStall!)
  const positiveStart = Number(await waveform.getAttribute('data-trace-start'))
  await sendWindow(sampleCount + 550, -1)
  await page.clock.runFor(100)
  await expect.poll(async () => Number(await waveform.getAttribute('data-trace-start'))).toBeGreaterThan(positiveStart)
  await expect(dialog.getByRole('status')).toHaveText('正在采集')
  expect(startCount).toBe(1)
  await page.clock.resume()
  await page.screenshot({ path: info.outputPath('ab32-realtime-acquisition.png'), animations: 'disabled' })
})

test('后台预览恢复时，已确认的事件标记及时出现在对应样本', async ({ page }, info) => {
  const markerDescriptor = { ...descriptor, capabilities: { markers: true } }
  await page.route('**/api/acquisition/sessions', route =>
    route.fulfill({ status: 201, json: { ...ready, descriptor: markerDescriptor } }))
  await page.route(`**/api/acquisition/sessions/${id}/start`, route =>
    route.fulfill({ json: { ...recording, descriptor: markerDescriptor } }))
  let stream: WebSocketRoute | undefined
  await page.routeWebSocket(`**/api/acquisition/sessions/${id}/stream`, socket => { stream = socket })
  const markerSample = 4_200
  const sendWindow = (count: number) => {
    const channels = descriptor.channels.length
    const frame = Buffer.alloc(16 + count * channels * 4)
    frame.writeUInt32LE(count, 8)
    frame.writeUInt32LE(channels, 12)
    for (let index = 0; index < count * channels; index++) {
      frame.writeFloatLE(70 * Math.sin(index / 30), 16 + index * 4)
    }
    stream!.send(frame)
  }
  await page.route(`**/api/acquisition/sessions/${id}/markers`, async route => {
    await route.fulfill({ status: 201, json: { sample_index: markerSample, event: {
      ...route.request().postDataJSON(), name: '头部运动', code: 'HEAD', color: '#28715B',
    } } })
    sendWindow(4_300)
  })
  await openWorkstation(page)
  await startAcquisitionWithoutImpedance(page)
  await expect.poll(() => Boolean(stream)).toBe(true)
  const dialog = page.getByRole('main', { name: '实时脑电采集' })
  await expect(dialog.getByRole('status')).toHaveText('正在采集')
  sendWindow(800)
  await expect(dialog.locator('canvas.eeg-waveform')).toHaveAttribute('data-channel-count', '8')

  await dialog.getByRole('button', { name: '头部运动', exact: true }).click()
  const marker = dialog.locator('.playback-event-name').getByText('头部运动', { exact: true })
  await expect(marker).toBeVisible({ timeout: 1000 })
  await expect(marker).toHaveAttribute('title', '头部运动 · 4.200 秒')
  await page.screenshot({ path: info.outputPath('row7.png'), animations: 'disabled' })
})

test('采集缓冲中断时显示中文原因，保留设备清理提示', async ({ page }, info) => {
  await page.route('**/api/acquisition/sessions', route => route.fulfill({ status: 201, json: ready }))
  await page.route(`**/api/acquisition/sessions/${id}/start`, route => route.fulfill({ json: recording }))
  let stream: WebSocketRoute | undefined
  await page.routeWebSocket(`**/api/acquisition/sessions/${id}/stream`, socket => { stream = socket })
  await openWorkstation(page)
  await startAcquisitionWithoutImpedance(page)
  const dialog = page.getByRole('main', { name: '实时脑电采集' })
  await expect(dialog.getByRole('status')).toHaveText('正在采集')
  await expect.poll(() => Boolean(stream)).toBe(true)
  sendState(stream!, {
    ...recording, state: 'failed', ended_at: recording.started_at + 5,
    error: { code: 'acquisition_failed', message: '采集数据读取不及时，采集已中断。 未能确认采集盒已退出测试状态，请检查设备连接。' },
  })
  await expect(page.locator('.el-message--error')).toContainText('采集数据读取不及时，采集已中断。 未能确认采集盒已退出测试状态，请检查设备连接。')
  await expect(dialog.getByRole('status')).toHaveText('采集中断，未生成完整检查')
  await page.screenshot({ path: info.outputPath('row8.png'), animations: 'disabled' })
})

for (const state of ['completed', 'failed'] as const) {
  test(`采集读超时只更新停止状态（${state}）`, async ({ page }) => {
    await page.route('**/api/acquisition/sessions', route => route.fulfill({ status: 201, json: ready }))
    await page.route(`**/api/acquisition/sessions/${id}/start`, route => route.fulfill({ json: recording }))
    let stream: WebSocketRoute | undefined
    await page.routeWebSocket(`**/api/acquisition/sessions/${id}/stream`, socket => { stream = socket })
    await openWorkstation(page)
    await startAcquisitionWithoutImpedance(page)
    const dialog = page.getByRole('main', { name: '实时脑电采集' })
    await expect(dialog.getByRole('status')).toHaveText('正在采集')
    await expect.poll(() => Boolean(stream)).toBe(true)

    const stopped = { ...recording, ended_at: recording.started_at + 5 }
    sendState(stream!, { ...stopped, state, error: { code: 'read_timeout', message: '未收到采集样本' } })
    await expect(dialog.getByRole('status')).toHaveText('采集已停止')
    await expect(dialog.getByLabel('已采集时长', { exact: true })).toHaveText('00:00:05')
    await expect(dialog.getByText('未收到采集样本', { exact: true })).toHaveCount(0)
    await expect(page.getByText('已保存到历史检查', { exact: true })).toHaveCount(0)
    await expect(dialog.getByRole('button', { name: '查看历史检查' })).toHaveCount(state === 'completed' ? 1 : 0)
  })
}

test('AB‑32 准备过程中可取消，准备就绪消息不会触发开始', async ({ page }) => {
  await page.route('**/api/acquisition/sessions', route => route.fulfill({ status: 201, json: preparing }))
  let stream: WebSocketRoute | undefined
  await page.routeWebSocket(`**/api/acquisition/sessions/${id}/stream`, socket => { stream = socket })
  let startCount = 0
  await page.route(`**/api/acquisition/sessions/${id}/start`, route => {
    startCount++
    return route.fulfill({ json: recording })
  })
  const stopping = { ...preparing, state: 'stopping' }
  await page.route(`**/api/acquisition/sessions/${id}/stop`, async route => {
    sendState(stream!, ready)
    await route.fulfill({ json: stopping })
    sendState(stream!, { ...stopping, state: 'cancelled', ended_at: Math.floor(Date.now() / 1000) })
  })
  await openWorkstation(page)
  await startAcquisitionWithoutImpedance(page)
  await expect.poll(() => Boolean(stream)).toBe(true)
  const dialog = page.getByRole('main', { name: '实时脑电采集' })
  await dialog.getByRole('button', { name: '停止采集', exact: true }).click()
  await expect(dialog.getByRole('status')).toHaveText('采集已取消')
  expect(startCount).toBe(0)
})

test('AB‑32 准备就绪可通过重连时的 GET 恢复', async ({ page }) => {
  await page.route('**/api/acquisition/sessions', route => route.fulfill({ status: 201, json: preparing }))
  await page.route(`**/api/acquisition/sessions/${id}`, route => route.fulfill({ json: ready }))
  let connectionCount = 0
  await page.routeWebSocket(`**/api/acquisition/sessions/${id}/stream`, async socket => {
    if (++connectionCount === 1) await socket.close({ code: 1012 })
  })
  let startCount = 0
  await page.route(`**/api/acquisition/sessions/${id}/start`, route => {
    startCount++
    return route.fulfill({ json: recording })
  })
  await openWorkstation(page)
  await startAcquisitionWithoutImpedance(page)
  await expect(page.getByRole('main', { name: '实时脑电采集' }).getByRole('status')).toHaveText('正在采集')
  expect(startCount).toBe(1)
})

test('自动选择 AB‑32 时，准备失败会展示真实失败原因', async ({ page }) => {
  const message = '无法连接 AB‑32 采集盒，请检查设备连接。'
  const failed = { ...preparing, state: 'failed', error: { code: 'device_offline', message } }
  const sourceTypes: string[] = []
  await page.route('**/api/acquisition/sessions', route => {
    sourceTypes.push(route.request().postDataJSON().source_type)
    return route.fulfill({ status: 201, json: failed })
  })
  await openWorkstation(page)
  await startAcquisitionWithoutImpedance(page)
  const dialog = page.getByRole('main', { name: '实时脑电采集' })
  await expect(page.locator('.el-message--error')).toContainText(message)
  await expect(dialog.getByRole('button', { name: '停止采集', exact: true })).toHaveCount(0)
  expect(sourceTypes).toEqual(['ab32_test'])
})
