import { expect, test, type Page } from '@playwright/test'
import { captureTest, desktopHeaders, startAcquisitionWithoutImpedance } from './fixtures/acquisitionBox'
import { enableDebugMode } from './fixtures/debugMode'

async function login(page: Page, mode: 'doctor' | 'admin' | 'debug' = 'doctor') {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill(mode === 'doctor' ? 'demo' : 'admin')
  await page.getByLabel('密码', { exact: true }).fill(mode === 'doctor' ? 'Demo123456' : 'Admin123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  if (mode === 'debug') await enableDebugMode(page)
  await expect(page).toHaveURL(/workstation\/patients$/)
}

test.describe('150% 缩放下滚动采集参数', () => {
  test.use({ deviceScaleFactor: 1.5, viewport: { width: 1260, height: 635 } })

  for (const { direction, labels, screenshot } of [
    { direction: 'bottom', labels: ['采样频率', '通道数', '硬件增益', '参考电极'], screenshot: 'row2.png' },
    { direction: 'top', labels: ['滤波阶数', '采集模式'], screenshot: 'row3.png' },
  ]) {
    test(`下拉选项随右侧滚动到 ${direction} 时保持可见，患者表格保持位置`, async ({ page }, info) => {
      await login(page, 'debug')
      const fields = page.locator('.acquisition-parameter-fields')
      const patientList = page.getByRole('region', { name: '患者列表' })
      await expect(patientList.getByRole('button', { name: /^查看患者/ }).first()).toBeVisible()
      const initial = await patientList.boundingBox()
      expect(await fields.evaluate(element => element.scrollHeight)).toBeGreaterThan((await fields.boundingBox())!.height)
      for (const label of labels) {
        const trigger = page.getByRole('combobox', { name: label, exact: true })
        await trigger.press('ArrowDown')
        const menu = page.getByRole('listbox', { name: label })
        const popper = page.locator('.el-select__popper.app-select-popper:visible')
        await expect(menu).toBeVisible()
        await fields.evaluate((element, down) => {
          element.scrollTop = down ? element.scrollHeight : 0
        }, direction === 'bottom')
        const pane = (await fields.boundingBox())!
        await expect.poll(async () => {
          const position = await popper.boundingBox()
          return position !== null && position.y >= pane.y - 1 && position.y + position.height <= pane.y + pane.height + 1
        }).toBe(true)
        await expect(trigger).toHaveAttribute('aria-expanded', 'true')
        await expect(menu.getByRole('option').first()).toBeInViewport({ ratio: 1 })
        await expect(menu.getByRole('option').last()).toBeInViewport({ ratio: 1 })
        expect(await patientList.boundingBox()).toEqual(initial)
        if (label === '硬件增益' || label === '滤波阶数') {
          await page.screenshot({ path: info.outputPath(screenshot), animations: 'disabled' })
        }
        await trigger.press('Escape')
        await expect(menu).toBeHidden()
      }
    })
  }
})

test('数据采集保留患者表格，导航仅两个入口，不再读取步骤和历史数据', async ({ page }) => {
  const obsolete: string[] = []
  page.on('request', request => {
    const path = new URL(request.url()).pathname
    // Idle-session protection queries only a non-identifying status, not acquisition data.
    if ((/^\/api\/(devices|acquisition)\b/.test(path) && !['/api/acquisition/sessions/exit-status', '/api/acquisition/sessions/active'].includes(path))
      || /^\/api\/patients\/[^/]+(?:\/records)?$/.test(path)) obsolete.push(request.url())
  })
  await login(page)
  const nav = page.getByRole('navigation', { name: '工作站导航' })
  await expect(nav.getByRole('menuitem')).toHaveText(['数据采集', '数据管理'])
  await expect(page.getByRole('main', { name: '数据采集', exact: true })).toBeVisible()
  await expect(page.getByRole('navigation', { name: '检查流程', exact: true })).toHaveCount(0)
  await expect(page.getByRole('region', { name: '历史检查', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '开始检查', exact: true })).toHaveCount(0)
  const list = page.getByRole('region', { name: '患者列表' })
  const parameters = page.getByRole('region', { name: '采集参数设置' })
  await expect(list).toBeVisible()
  await expect(parameters).toBeVisible()
  await list.getByRole('button', { name: /^查看患者/ }).first().click()
  await expect(list.getByRole('button', { name: /^查看患者/ }).first()).toHaveAttribute('aria-pressed', 'true')
  expect(obsolete).toEqual([])
  await nav.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  await expect(page.getByRole('region', { name: '历史检查', exact: true })).toBeVisible()
  await nav.getByRole('menuitem', { name: '数据采集', exact: true }).click()
  await expect(parameters).toBeVisible()
})

captureTest('暂停采集时可框选测量，继续后退出测量并在回放显示暂停接缝', async ({ page, pairAB32 }, info) => {
  await page.setViewportSize({ width: 1440, height: 960 })
  await login(page, 'debug')
  const created = await page.request.post('/api/patients', { headers: desktopHeaders, data: {
    name: '暂停采集演示', birth_date: '2000-01-01', sex: 'male',
    disease_type: '待评估', onset_date: '2020-01-01',
  } })
  await expect(created).toBeOK()
  const { name } = await created.json()
  await pairAB32()
  await page.reload()
  await page.getByRole('button', { name: `查看患者 ${name}`, exact: true }).click()
  await startAcquisitionWithoutImpedance(page)
  const view = page.getByRole('main', { name: '实时脑电采集' })
  await expect(view.getByText('正在采集', { exact: true })).toBeVisible()
  await view.getByRole('combobox', { name: '显示时间窗' }).press('ArrowDown')
  await page.getByRole('option', { name: '5 秒', exact: true }).click()
  const code = await view.getByLabel('检查号').innerText()
  const controls = view.locator('.realtime-controls')
  const pause = controls.getByRole('button', { name: '暂停采集', exact: true })
  const ruler = view.getByRole('button', { name: '框选测量', exact: true })
  const timer = view.getByLabel('已采集时长')
  const waveform = view.locator('canvas.eeg-waveform')
  await waveform.evaluate((canvas: HTMLCanvasElement) => {
    const context = canvas.getContext('2d')!
    const traceColor = getComputedStyle(canvas).getPropertyValue('--eeg-color-channel-01').trim().toLowerCase()
    const fillRect = context.fillRect.bind(context)
    const beginPath = context.beginPath.bind(context)
    const moveTo = context.moveTo.bind(context)
    const stroke = context.stroke.bind(context)
    let firstX = Infinity
    context.fillRect = (x, y, width, height) => {
      if (x === 0 && y === 0) canvas.dataset.traceStart = '1'
      fillRect(x, y, width, height)
    }
    context.beginPath = () => { firstX = Infinity; beginPath() }
    context.moveTo = (x, y) => { firstX = Math.min(firstX, x); moveTo(x, y) }
    context.stroke = () => {
      if (context.strokeStyle === traceColor && Number.isFinite(firstX)) {
        canvas.dataset.traceStart = String(firstX / canvas.clientWidth)
      }
      stroke()
    }
  })
  const traceStart = async () => Number(await waveform.getAttribute('data-trace-start') ?? 1)
  await expect.poll(traceStart).toBeLessThan(0.65)
  await expect(controls.getByRole('button')).toHaveText(['停止采集', '暂停采集', '硬件设置'])
  await expect(ruler).toBeDisabled()
  await page.screenshot({ path: info.outputPath('capture-pause-entry.png'), animations: 'disabled' })
  await pause.click()
  await expect(view.getByText('采集已暂停', { exact: true })).toBeVisible()
  const time = await timer.innerText()
  const frozen = await waveform.evaluate((canvas: HTMLCanvasElement) => canvas.toDataURL())
  const resume = controls.getByRole('button', { name: '继续采集', exact: true })
  await expect(controls.getByRole('button')).toHaveText(['停止采集', '继续采集', '硬件设置'])
  await expect(resume).toBeEnabled()
  await page.screenshot({ path: info.outputPath('capture-paused.png'), animations: 'disabled' })
  await expect(ruler).toBeEnabled()
  await ruler.click()
  await expect(ruler).toHaveAttribute('aria-pressed', 'true')
  const plot = (await waveform.boundingBox())!
  await page.mouse.move(plot.x + plot.width - 135, plot.y + 51)
  await page.mouse.down()
  await page.mouse.move(plot.x + plot.width - 45, plot.y + 77, { steps: 4 })
  await page.mouse.up()
  const measurement = view.getByRole('status', { name: '测量结果', exact: true })
  await expect(measurement).toContainText(/最大幅值\(CH\d+\)：[\d.]+ µV/)
  await expect(measurement).toContainText(/时长：[1-9]\d* ms/)
  await page.screenshot({ path: info.outputPath('capture-paused-measurement.png'), animations: 'disabled' })
  await page.waitForTimeout(1100)
  await expect(timer).toHaveText(time)
  await expect(measurement).toBeVisible()
  expect(await waveform.evaluate((canvas: HTMLCanvasElement) => canvas.toDataURL())).toBe(frozen)
  const measurementMode = view.getByRole('button', { name: '采集参数', exact: true })
  await expect(measurementMode).toHaveCSS('font-weight', '700')
  await measurementMode.click()
  await expect(measurementMode).toHaveAttribute('aria-pressed', 'true')
  await expect(measurementMode).toHaveCSS('font-weight', '400')
  await expect(measurement).toHaveCount(0)
  await page.mouse.move(plot.x + plot.width - 135, plot.y + 51)
  await page.mouse.down()
  await page.mouse.move(plot.x + plot.width - 45, plot.y + 77, { steps: 4 })
  await page.mouse.up()
  await expect(measurement).toContainText('峰峰值均值')
  const frequency = (await measurement.innerText()).match(/实测频率：([\d.]+) Hz/)
  expect(Number(frequency?.[1])).toBeCloseTo(9, 1)
  await page.screenshot({ path: info.outputPath('capture-periodic-measurement.png'), animations: 'disabled' })
  await resume.press('Enter')
  await expect(view.getByText('正在采集', { exact: true })).toBeVisible()
  await expect(ruler).toBeDisabled()
  await expect(ruler).toHaveAttribute('aria-pressed', 'false')
  await expect(measurement).toHaveCount(0)
  await expect(view.getByLabel('检查号')).toHaveText(code)
  await expect.poll(() => waveform.evaluate((canvas: HTMLCanvasElement) => canvas.toDataURL())).not.toBe(frozen)
  expect(await traceStart()).toBeLessThan(0.72)
  await expect.poll(() => timer.innerText()).not.toBe(time)
  await view.getByRole('button', { name: '停止采集' }).click()
  await view.getByRole('button', { name: '查看历史检查' }).click()
  await page.getByRole('row').filter({ hasText: code }).getByRole('button', { name: '回放', exact: true }).click()
  const playback = page.getByRole('main', { name: '数据回放' })
  await playback.getByRole('combobox', { name: '显示时间窗' }).press('ArrowDown')
  await page.getByRole('option', { name: '5 秒', exact: true }).click()
  await playback.getByRole('slider', { name: '回放位置' }).press('End')
  await expect(playback.getByText(/^暂停采集 \d/)).toBeVisible()
  await expect(playback.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
  await expect(page.getByText('已保存到历史检查', { exact: true })).toBeHidden()
  await page.screenshot({ path: info.outputPath('playback-pause.png'), animations: 'disabled' })
})

captureTest('采集中从菜单或设置断开采集盒会提示，停止并保存后可以断开', async ({ page, pairAB32 }, info) => {
  await login(page)
  const device = await pairAB32()
  await page.reload()
  await page.getByRole('button', { name: /^查看患者/ }).first().click()
  await startAcquisitionWithoutImpedance(page)
  const view = page.getByRole('main', { name: '实时脑电采集' })
  await expect(view.getByText('正在采集', { exact: true })).toBeVisible()
  await expect(view.locator('canvas.eeg-waveform')).toBeVisible()
  const code = await view.getByLabel('检查号').innerText()

  const trigger = page.getByRole('button', { name: '采集盒', exact: true })
  const box = page.getByRole('menu', { name: '采集盒', exact: true })
  const deviceItem = box.getByRole('menuitem').filter({ hasText: device.serial_number || device.name })
  const warning = page.locator('.app-message.el-message--warning').filter({ hasText: '数据采集中，无法断开连接' })
  await expect(trigger).toHaveAttribute('aria-description', /^采集盒已连接/)
  await trigger.click()
  await deviceItem.click()
  await expect(warning).toBeVisible()
  await expect(trigger).toHaveAttribute('aria-description', /^采集盒已连接/)
  await expect(view.getByRole('status')).toHaveText('正在采集')
  await page.screenshot({ path: info.outputPath('capture-disconnect-blocked.png'), animations: 'disabled' })
  await warning.locator('.el-message__closeBtn').click()

  await trigger.click()
  await box.getByRole('menuitem', { name: '采集盒设置' }).click()
  const settings = page.getByRole('dialog', { name: '系统设置', exact: true })
  const myDevices = settings.getByRole('region', { name: '我的设备', exact: true })
  await myDevices.getByText(device.serial_number || device.name, { exact: true }).hover()
  await myDevices.getByRole('button', { name: '断开连接', exact: true }).click()
  await expect(warning).toBeVisible()
  await expect(myDevices.getByText('已连接', { exact: true })).toBeVisible()
  await page.screenshot({ path: info.outputPath('capture-settings-disconnect-blocked.png'), animations: 'disabled' })
  await settings.getByRole('button', { name: '关闭', exact: true }).last().click()
  await expect(settings).toBeHidden()
  await expect(view.getByRole('status')).toHaveText('正在采集')

  const markerResponse = page.waitForResponse(response =>
    /\/api\/acquisition\/sessions\/[^/]+\/markers$/.test(response.url()) && response.request().method() === 'POST')
  await view.getByRole('group', { name: '事件标记' }).getByRole('button', { name: '眨眼', exact: true }).click()
  expect((await markerResponse).ok()).toBe(true)

  await view.getByRole('button', { name: '停止采集', exact: true }).click()
  const history = view.getByRole('button', { name: '查看历史检查' })
  await expect(history).toBeVisible()
  await trigger.click()
  await deviceItem.click()
  await expect(trigger).toHaveAttribute('aria-description', '采集盒未连接')
  await history.click()
  await expect(page.getByRole('row').filter({ hasText: code })).toBeVisible()
})

captureTest('硬件设置仅在暗门暂停后可用，发送并保留逐通道的输入类型', async ({ page, pairAB32 }, info) => {
  await page.setViewportSize({ width: 1440, height: 960 })
  await login(page, 'admin')
  const created = await page.request.post('/api/patients', { headers: desktopHeaders, data: {
    name: '硬件设置演示', birth_date: '2000-01-01', sex: 'male',
    disease_type: '待评估', onset_date: '2020-01-01',
  } })
  await expect(created).toBeOK()
  const { name } = await created.json()
  await pairAB32()
  await page.reload()
  await page.getByRole('button', { name: `查看患者 ${name}`, exact: true }).click()
  await page.getByRole('combobox', { name: '通道数', exact: true }).press('ArrowDown')
  await page.getByRole('option', { name: '32 通道', exact: true }).click()
  await startAcquisitionWithoutImpedance(page)
  const view = page.getByRole('main', { name: '实时脑电采集' })
  await expect(view.getByText('正在采集', { exact: true })).toBeVisible()
  const hardware = view.getByRole('button', { name: '硬件设置', exact: true })
  await expect(hardware).toHaveCount(0)
  await expect(await page.request.put('/api/auth/debug-mode', {
    headers: desktopHeaders, data: { enabled: true },
  })).toBeOK()
  await page.reload()
  await expect(hardware).toBeDisabled()
  await page.screenshot({ path: info.outputPath('hardware-settings-recording.png'), animations: 'disabled' })

  await view.getByRole('button', { name: '暂停采集', exact: true }).click()
  await expect(hardware).toBeEnabled()
  await page.screenshot({ path: info.outputPath('hardware-settings-paused.png'), animations: 'disabled' })
  await hardware.click()
  const dialog = page.getByRole('dialog', { name: '硬件设置' })
  const pick = (channel: number) => dialog.getByRole('combobox', { name: `通道 ${channel} Input Type` })
  const send = dialog.getByRole('button', { name: '发送', exact: true })
  await expect(dialog.getByRole('combobox')).toHaveCount(32)
  await expect(dialog.getByText('Normal', { exact: true })).toHaveCount(32)
  await expect(send).toBeDisabled()
  for (const channel of [1, 4]) {
    await pick(channel).press('ArrowDown')
    await page.getByRole('listbox', { name: `通道 ${channel} Input Type` })
      .getByRole('option', { name: 'Test', exact: true }).click()
  }
  await page.screenshot({ path: info.outputPath('hardware-settings-dialog.png'), animations: 'disabled' })
  await page.route('**/channel-inputs', route => route.fulfill({ status: 503, json: {} }), { times: 1 })
  await send.click()
  const failure = page.locator('.el-message--error').filter({ hasText: '本地服务暂不可用' })
  await expect(failure).toHaveCount(1)
  await expect(dialog.getByRole('alert')).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: /重试|重新连接/ })).toHaveCount(0)
  await expect(dialog.getByText('Test', { exact: true })).toHaveCount(2)
  await page.screenshot({ path: info.outputPath('hardware-settings-error-message.png'), animations: 'disabled' })
  await failure.locator('.el-message__closeBtn').click()
  const saved = page.waitForResponse(response => response.url().endsWith('/channel-inputs')
    && response.request().method() === 'PUT')
  await send.click()
  const response = await saved
  expect(response.ok()).toBe(true)
  const normal = Array(32).fill('normal')
  const edited = [...normal]
  edited[0] = edited[3] = 'test'
  expect(response.request().postDataJSON()).toEqual({ input_types: edited })
  await expect(dialog).toBeHidden()
  const success = page.getByText('硬件设置已发送', { exact: true })
  await expect(success).toBeVisible()
  await expect(success).toBeHidden()

  await hardware.click()
  await expect(dialog.getByText('Test', { exact: true })).toHaveCount(2)
  await page.setViewportSize({ width: 520, height: 640 })
  await pick(32).scrollIntoViewIfNeeded()
  await expect(pick(32)).toBeInViewport()
  await expect(send).toBeInViewport()
  await page.screenshot({ path: info.outputPath('hardware-settings-scroll.png'), animations: 'disabled' })
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  await view.getByRole('button', { name: '继续采集', exact: true }).click()
  await expect(view.getByText('正在采集', { exact: true })).toBeVisible()
  await expect(hardware).toBeDisabled()
})

test('采集参数提供指定选项和联动，只修改页面草稿，不触发采集或保存', async ({ page }, info) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await login(page)
  const panel = page.getByRole('region', { name: '采集参数设置' })
  await expect(panel.getByRole('heading', { name: '采集参数', exact: true })).toHaveCSS('font-weight', '700')
  for (const label of await panel.locator('.el-form-item__label').all()) {
    await expect(label).toHaveCSS('font-weight', '700')
  }
  const bandpassGroup = panel.getByRole('group', { name: '带通滤波', exact: true })
  const modeGroup = panel.getByRole('group', { name: '采集模式', exact: true })
  for (const group of [bandpassGroup, modeGroup]) {
    await expect(group).toHaveCSS('border-top-width', '1px')
    await expect(group.locator('legend')).toHaveCSS('font-weight', '700')
  }
  const bandpassBox = (await bandpassGroup.boundingBox())!
  const modeBox = (await modeGroup.boundingBox())!
  expect(modeBox.y).toBeCloseTo(bandpassBox.y + bandpassBox.height, 0)
  for (const selected of await panel.locator('.el-select__selected-item span').all()) {
    await expect(selected).toHaveCSS('font-size', '14px')
  }
  for (const field of await panel.locator('.el-input__inner, .el-input__suffix-inner').all()) {
    await expect(field).toHaveCSS('font-size', '14px')
  }
  await expect(panel.getByText('500 Hz', { exact: true })).toBeVisible()
  await expect(panel.getByText('16 通道', { exact: true })).toBeVisible()
  await expect(panel.getByText('×12', { exact: true })).toBeVisible()
  await expect(panel.getByText('A1、A2', { exact: true })).toBeVisible()
  await expect(panel.getByText('工频 50 Hz', { exact: true })).toBeVisible()
  const channels = panel.getByRole('combobox', { name: '通道数', exact: true })
  await channels.press('ArrowDown')
  const channelsField = panel.locator('.el-select__wrapper').filter({ has: page.getByRole('combobox', { name: '通道数', exact: true }) })
  await expect(channelsField).toHaveCSS('height', '40px')
  await expect(channelsField).toHaveCSS('outline-style', 'none')
  await expect(channelsField).toHaveCSS('box-shadow', /rgba\(42, 110, 233, 0\.2\)/)
  const fieldFocus = await channelsField.evaluate(element => getComputedStyle(element).boxShadow)
  await expect(channelsField.getByText('16 通道', { exact: true })).toHaveCSS('color', 'rgb(51, 51, 51)')
  const channelsPopup = page.getByRole('listbox', { name: '通道数' })
  const selectedChannels = channelsPopup.getByRole('option', { name: '16 通道', exact: true })
  await expect(selectedChannels).toHaveCSS('height', '36px')
  await expect(selectedChannels).toHaveCSS('font-weight', '400')
  await expect(selectedChannels).toHaveCSS('color', 'rgb(42, 110, 233)')
  await expect(selectedChannels).toHaveCSS('background-color', 'rgb(242, 245, 255)')
  const selectPopup = page.locator('.el-popper.app-select-popper').filter({ has: channelsPopup, visible: true })
  await expect(selectPopup).toHaveCSS('border-radius', '10px')
  await expect(selectPopup).toHaveCSS('border-top-color', 'rgb(226, 232, 255)')
  const [field, popup] = await Promise.all([channelsField.boundingBox(), selectPopup.boundingBox()])
  expect(popup!.width).toBeCloseTo(field!.width, 0)
  await channels.press('Escape')
  await expect(channelsPopup).toBeHidden()
  await expect(panel.locator('.app-select')).toHaveCount(7)
  const search = page.getByRole('searchbox', { name: '搜索姓名或患者 ID', exact: true })
  await search.click()
  const searchFrame = search.locator('..')
  await expect(searchFrame.locator('..')).toHaveClass(/\bapp-input\b/)
  await expect(searchFrame).toHaveCSS('outline-style', 'none')
  await expect(searchFrame).toHaveCSS('box-shadow', fieldFocus)
  await expect(page.getByRole('region', { name: '患者列表' })).toHaveCSS('overflow', 'visible')
  const mutations: string[] = []
  page.on('request', request => { if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(request.method()) && request.url().includes('/api/')) mutations.push(request.url()) })
  const mode = modeGroup.getByRole('combobox', { name: '采集模式', exact: true })
  const minutes = modeGroup.getByRole('spinbutton', { name: '采集时长（分钟）', exact: true })
  const unlimited = modeGroup.getByRole('textbox', { name: '采集时长', exact: true })
  await expect(unlimited).toHaveValue('不限制')
  await expect(unlimited).toBeDisabled()
  await expect(minutes).toHaveCount(0)
  await mode.press('ArrowDown')
  await page.getByRole('option', { name: '自动采集', exact: true }).click()
  await expect(minutes).toBeEnabled()
  await expect(minutes).toHaveAttribute('aria-valuemin', '1')
  await expect(minutes).toHaveAttribute('aria-valuemax', '99')
  await minutes.clear()
  await minutes.pressSequentially('123')
  await expect(minutes).toHaveValue('12')
  await minutes.clear()
  await page.keyboard.insertText('ab987')
  await expect(minutes).toHaveValue('98')
  for (const [input, expected] of [['0', '1'], ['99', '99'], ['15', '15']] as const) {
    await minutes.fill(input)
    await minutes.press('Tab')
    await expect(minutes).toHaveValue(expected)
  }
  await minutes.clear()
  await minutes.press('Tab')
  await expect(panel.getByText('请输入 1–99 分钟的采集时长')).toBeVisible()
  await mode.press('ArrowDown')
  await page.getByRole('option', { name: '手动采集', exact: true }).click()
  await expect(unlimited).toHaveValue('不限制')
  await expect(panel.getByText('请输入 1–99 分钟的采集时长')).toHaveCount(0)
  await mode.press('ArrowDown')
  await page.getByRole('option', { name: '自动采集', exact: true }).click()
  await minutes.fill('99')
  await minutes.press('Tab')
  for (const [label, options] of [
    ['采样频率', ['250 Hz', '500 Hz', '1000 Hz']],
    ['通道数', ['8 通道', '16 通道', '32 通道']],
    ['硬件增益', ['×1', '×2', '×4', '×6', '×8', '×12', '×24']],
    ['陷波滤波', ['关闭陷波', '工频 50 Hz', '窄带工频陷波 48–52 Hz']],
    ['参考电极', ['A1、A2', 'CPz', '平均参考', '自定义']],
  ] as const) {
    await panel.getByRole('combobox', { name: label, exact: true }).press('ArrowDown')
    await expect(page.getByRole('option')).toHaveText([...options])
    for (const option of await page.getByRole('option').all()) await expect(option).toHaveCSS('font-size', '14px')
    if (label === '陷波滤波') {
      await page.getByRole('listbox').screenshot({ path: info.outputPath('notch-options.png'), animations: 'disabled' })
    }
    const selected = options[options.length - 1]
    await page.getByRole('option', { name: selected, exact: true }).click()
    await expect(panel.getByText(selected, { exact: true })).toHaveCSS('font-size', '14px')
  }
  await expect(panel.getByLabel('自定义参考电极', { exact: true })).toBeVisible()
  await panel.getByLabel('自定义参考电极', { exact: true }).fill('Fp1、Fp2')
  const referenceFrame = panel.locator('.el-input__wrapper').filter({ has: page.getByLabel('自定义参考电极', { exact: true }) })
  await expect(referenceFrame).toHaveCSS('box-shadow', fieldFocus)
  for (const label of ['低截止频率', '高截止频率']) {
    const field = panel.getByRole('spinbutton', { name: label, exact: true })
    await expect(field).toHaveAttribute('aria-valuemin', '0.01')
    await expect(field).toHaveAttribute('aria-valuemax', '100')
    await field.focus()
    const frame = panel.locator('.el-input-number').filter({ has: page.getByRole('spinbutton', { name: label, exact: true }) })
    await expect(frame).toHaveClass(/\bapp-input\b/)
    await expect.poll(() => frame.evaluate(element => getComputedStyle(element, '::after').boxShadow)).toBe(fieldFocus)
  }
  await expect(panel.getByRole('button', { name: '阻抗检测', exact: true })).toBeEnabled()
  await expect(panel.getByRole('button', { name: '开始采集', exact: true })).toBeDisabled()
  await page.setViewportSize({ width: 1280, height: 1120 })
  await panel.locator('.acquisition-parameter-fields').evaluate(el => { el.scrollTop = 0 })
  await page.screenshot({ path: info.outputPath('parameters-custom-reference.png'), animations: 'disabled' })
  await panel.getByRole('spinbutton', { name: '低截止频率', exact: true }).fill('100')
  await panel.getByRole('spinbutton', { name: '低截止频率', exact: true }).press('Tab')
  await expect(panel.getByRole('alert')).toHaveText('低截止频率应小于高截止频率')
  await page.screenshot({ path: info.outputPath('parameters-invalid-bandpass.png'), animations: 'disabled' })
  expect(mutations).toEqual([])
})

captureTest('暗门标准带通可分别关闭截止频率并调整阶数', async ({ page, pairAB32 }, info) => {
  await page.setViewportSize({ width: 1440, height: 1050 })
  await login(page, 'admin')
  await pairAB32()
  await page.reload()
  const panel = page.getByRole('region', { name: '采集参数设置' })
  const bandpass = panel.getByRole('group', { name: '带通滤波', exact: true })
  const low = bandpass.getByRole('combobox', { name: '低截止频率' })
  const high = bandpass.getByRole('combobox', { name: '高截止频率' })
  const order = bandpass.getByRole('combobox', { name: '滤波阶数' })
  const start = panel.getByRole('button', { name: '开始采集', exact: true })
  const select = async (name: string, option: string) => {
    await bandpass.getByRole('combobox', { name, exact: true }).press('ArrowDown')
    await page.getByRole('option', { name: option, exact: true }).click()
  }
  await page.getByRole('button', { name: '查看患者 配置快照测试', exact: true }).click()
  await select('带通方案', '标准方案')
  await expect(order).toHaveCount(0)
  for (const field of [low, high]) {
    await field.press('ArrowDown')
    await expect(page.getByRole('option', { name: '关闭', exact: true })).toHaveCount(0)
    await field.press('Escape')
  }
  await panel.screenshot({ path: info.outputPath('standard-bandpass-normal.png'), animations: 'disabled' })
  await enableDebugMode(page)
  await expect(bandpass.getByText('4 阶', { exact: true })).toBeVisible()
  await select('低截止频率', '关闭')
  await expect(order).toBeEnabled()
  await expect(start).toBeEnabled()
  await expect(bandpass.getByText('15 Hz', { exact: true })).toBeVisible()
  await panel.screenshot({ path: info.outputPath('standard-bandpass-debug.png'), animations: 'disabled' })
  await select('滤波阶数', '2 阶')
  await select('高截止频率', '关闭')
  await expect(order).toBeDisabled()
  await expect(start).toBeEnabled()

  await page.getByRole('button', { name: '脑电采集工作站', exact: true }).click({ clickCount: 10 })
  const dialog = page.getByRole('dialog', { name: '开启暗门调试模式' })
  const mode = dialog.getByRole('switch', { name: '调试暗门' })
  await mode.locator('..').click()
  await expect(mode).toHaveAttribute('aria-checked', 'false')
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(order).toHaveCount(0)
  await expect(bandpass.getByText('关闭', { exact: true })).toHaveCount(0)
  await expect(bandpass.getByText('0.053 Hz', { exact: true })).toBeVisible()
  await expect(bandpass.getByText('15 Hz', { exact: true })).toBeVisible()

  await enableDebugMode(page)
  await expect(bandpass.getByText('4 阶', { exact: true })).toBeVisible()
  await select('高截止频率', '关闭')
  await select('滤波阶数', '2 阶')
  const prepared = page.waitForResponse(response => response.request().method() === 'POST' &&
    new URL(response.url()).pathname === '/api/acquisition/sessions')
  await startAcquisitionWithoutImpedance(page)
  const response = await prepared
  expect(response.status()).toBe(201)
  expect((await response.json()).snapshot.preview_filters).toEqual({
    notch: 'power50', low_hz: 0.053, bandpass_order: 2,
  })
  const live = page.getByRole('main', { name: '实时脑电采集' })
  await expect(live.locator('canvas.eeg-waveform')).toBeVisible()
  await page.screenshot({ path: info.outputPath('standard-bandpass-highpass-preview.png'), animations: 'disabled' })
  await live.getByRole('button', { name: '停止采集', exact: true }).click()
})

captureTest('关闭带通后可以采集并单独保留陷波', async ({ page, pairAB32 }, info) => {
  await page.setViewportSize({ width: 1440, height: 1050 })
  await login(page, 'debug')
  const created = await page.request.post('/api/patients', { headers: desktopHeaders, data: {
    name: `带通采集测试${Date.now()}`, birth_date: '2000-01-01', sex: 'male',
    disease_type: '待评估', onset_date: '2020-01-01',
  } })
  await expect(created).toBeOK()
  const { name } = await created.json()
  await pairAB32()
  await page.reload()
  const panel = page.getByRole('region', { name: '采集参数设置' })
  const low = panel.getByRole('spinbutton', { name: '低截止频率' })
  const high = panel.getByRole('spinbutton', { name: '高截止频率' })
  const order = panel.getByRole('combobox', { name: '滤波阶数', exact: true })
  const scheme = panel.getByRole('combobox', { name: '带通方案' })
  const start = panel.getByRole('button', { name: '开始采集', exact: true })
  const patients = page.getByRole('region', { name: '患者列表' })
  await patients.getByRole('button', { name: `查看患者 ${name}`, exact: true }).click()
  await low.fill('80')
  await low.press('Tab')
  await expect(start).toBeDisabled()
  await expect(start).toHaveCSS('background-image', 'none')
  await scheme.press('ArrowDown')
  await page.getByRole('option', { name: '关闭带通', exact: true }).click()
  await expect(low).toBeDisabled()
  await expect(high).toBeDisabled()
  await expect(order).toBeDisabled()
  await expect(start).toBeEnabled()
  await expect(start).toHaveCSS('background-image', 'linear-gradient(rgb(98, 169, 255) 0%, rgb(51, 112, 255) 100%)')
  await expect(start).toHaveCSS('color', 'rgb(255, 255, 255)')
  await scheme.press('ArrowDown')
  await page.getByRole('option', { name: '自定义方案', exact: true }).click()
  await expect(order).toBeEnabled()
  await expect(low).toHaveValue('80.000')
  await expect(start).toBeDisabled()
  await low.fill('0.5')
  await low.press('Tab')
  await scheme.press('ArrowDown')
  await page.screenshot({ path: info.outputPath('bandpass-options.png'), animations: 'disabled' })
  await page.getByRole('option', { name: '关闭带通', exact: true }).click()
  await panel.screenshot({ path: info.outputPath('bandpass-off.png'), animations: 'disabled' })
  const prepared = page.waitForResponse(response => response.request().method() === 'POST' &&
    new URL(response.url()).pathname === '/api/acquisition/sessions')
  await startAcquisitionWithoutImpedance(page)
  const response = await prepared
  expect(response.status()).toBe(201)
  expect(response.request().postDataJSON().preview_filters).toEqual({ notch: 'power50' })
  expect(await response.json()).toMatchObject({ source_type: 'ab32_test', snapshot: { preview_filters: { notch: 'power50' } } })
  const capture = page.getByRole('main', { name: '实时脑电采集' })
  await expect(capture.locator('canvas')).toBeVisible()
  await page.screenshot({ path: info.outputPath('bandpass-off-preview.png'), animations: 'disabled' })
  const settings = capture.getByRole('complementary', { name: '采集参数' })
  await settings.getByRole('combobox', { name: '扩展图表' }).press('ArrowDown')
  await page.getByRole('option', { name: 'FFT Plot', exact: true }).click()
  const plot = capture.getByRole('complementary', { name: 'FFT Plot' })
  await expect(plot.getByText('滤波', { exact: true })).toBeVisible()
  await expect(plot.getByText('等待连续样本')).toBeHidden()
  const [waveBounds, fftBounds, settingsBounds] = await Promise.all([
    capture.getByRole('region', { name: '实时脑电波形' }).boundingBox(),
    plot.boundingBox(), settings.boundingBox(),
  ])
  expect(waveBounds!.x + waveBounds!.width).toBeLessThan(fftBounds!.x)
  expect(fftBounds!.x + fftBounds!.width).toBeLessThan(settingsBounds!.x)
  await plot.getByRole('combobox', { name: '信号来源' }).press('ArrowDown')
  await page.getByRole('option', { name: '原始', exact: true }).click()
  await expect(plot.getByText('原始', { exact: true })).toBeVisible()
  const active = await page.request.get('/api/acquisition/sessions/active')
  await expect(active).toBeOK()
  expect(await active.json()).toMatchObject({ snapshot: { preview_filters: { notch: 'power50' } } })
  for (const name of ['Band Power', 'Head Plot', 'Spectrogram']) {
    await settings.getByRole('combobox', { name: '扩展图表' }).press('ArrowDown')
    await page.getByRole('option', { name, exact: true }).click()
    const analysis = capture.getByRole('complementary', { name, exact: true })
    await expect(analysis.getByRole('img', { name: /频带功率图|头皮活动图|双通道组时频图/ })).toBeVisible()
    await expect(analysis.getByText('等待连续样本')).toBeHidden()
  }
  await capture.getByRole('button', { name: '停止采集' }).click()
  await expect(capture.getByRole('button', { name: '查看历史检查' })).toBeVisible()
})

for (const width of [1663, 1280, 800, 360]) {
  test(`${width}px 数据采集左右/上下布局可操作且参数区可滚动`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: width === 1663 ? 1180 : 800 })
    await login(page)
    const list = page.getByRole('region', { name: '患者列表' })
    const panel = page.getByRole('region', { name: '采集参数设置' })
    await expect(panel).toBeVisible()
    const left = (await list.boundingBox())!, right = (await panel.boundingBox())!
    if (width >= 1024) expect(right.x).toBeGreaterThanOrEqual(left.x + left.width)
    else {
      expect(right.y).toBeGreaterThanOrEqual(left.y + left.height)
      expect(await panel.evaluate(el => el.scrollHeight <= el.clientHeight + 1)).toBe(true)
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: info.outputPath(`acquisition-${width}.png`), animations: 'disabled' })
    if (width === 1663) await panel.screenshot({ path: info.outputPath('parameters-font14.png'), animations: 'disabled' })
    const sampleRate = panel.getByRole('combobox', { name: '采样频率', exact: true })
    await sampleRate.scrollIntoViewIfNeeded()
    await expect(sampleRate).toBeInViewport()
    const start = panel.getByRole('button', { name: '开始采集', exact: true })
    await start.scrollIntoViewIfNeeded()
    await expect(start).toBeInViewport()
    const startBox = (await start.boundingBox())!
    const panelBox = (await panel.boundingBox())!
    expect(panelBox.y + panelBox.height - startBox.y - startBox.height).toBeCloseTo(24, 1)
    await page.screenshot({ path: info.outputPath(`parameters-${width}.png`), animations: 'disabled' })
  })
}
