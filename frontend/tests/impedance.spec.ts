import { expect, test, type Locator, type Page } from '@playwright/test'

async function openAcquisition(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation\/patients$/)
}

async function headWidth(view: Locator, sideInset = 0) {
  const png = await view.screenshot({ animations: 'disabled', scale: 'css' })
  return view.page().evaluate(async ({ source, sideInset }) => {
    const image = new Image()
    image.src = source
    await image.decode()
    const context = document.createElement('canvas').getContext('2d')!
    context.canvas.width = image.width
    context.canvas.height = 1
    context.drawImage(image, 0, Math.floor(image.height / 2), image.width, 1, 0, 0, image.width, 1)
    const { data } = context.getImageData(0, 0, image.width, 1)
    const inset = Math.ceil(image.width * sideInset)
    const darkPoints: number[] = []
    for (let x = inset; x < image.width - inset; x++) {
      const i = x * 4
      if (data[i]! < 110 && data[i + 1]! < 110 && data[i + 2]! < 110 && data[i + 3]! > 200) darkPoints.push(x)
    }
    if (darkPoints.length < 2) throw new Error('无法在截图中定位头图轮廓')
    return darkPoints.at(-1)! - darkPoints[0]!
  }, { source: `data:image/png;base64,${png.toString('base64')}`, sideInset })
}

test('阻抗检测在开始采集上方，使用浅蓝按钮并在关闭弹窗后恢复焦点', async ({ page }) => {
  await openAcquisition(page)
  const trigger = page.getByRole('button', { name: '阻抗检测', exact: true })
  const actions = trigger.locator('..')
  const start = actions.getByRole('button', { name: '开始采集', exact: true })
  await expect(actions.getByRole('button')).toHaveText(['阻抗检测', '开始采集'])
  const triggerBox = (await trigger.boundingBox())!
  const startBox = (await start.boundingBox())!
  expect(startBox.x).toBe(triggerBox.x)
  expect(startBox.width).toBe(triggerBox.width)
  expect(startBox.y - triggerBox.y - triggerBox.height).toBe(16)
  await expect(trigger).toHaveCSS('background-color', 'rgb(242, 245, 255)')
  await expect(trigger).toHaveCSS('border-color', 'rgb(242, 245, 255)')
  await expect(trigger).toHaveCSS('color', 'rgb(42, 110, 233)')
  await expect(trigger).toHaveCSS('border-radius', '10px')
  await expect(trigger).toHaveCSS('height', '46px')
  await expect(trigger).toHaveCSS('font-size', '16px')
  await expect(trigger).toHaveCSS('font-weight', '700')
  await expect(trigger).toHaveCSS('--el-button-disabled-bg-color', '#F5F6F8')
  await expect(trigger).toHaveCSS('--el-button-disabled-text-color', '#B8BEC8')
  await trigger.hover()
  await expect(trigger).toHaveCSS('background-color', 'rgb(230, 237, 255)')
  await page.mouse.down()
  try {
    await expect(trigger).toHaveCSS('background-color', 'rgb(214, 226, 255)')
  } finally {
    await page.mouse.up()
  }
  const dialog = page.getByRole('dialog', { name: '阻抗检测', exact: true })
  await expect(dialog.locator('.client-dialog-header')).toHaveCSS('border-bottom-width', '0px')
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect(trigger).toBeFocused()
})

test('采集盒正在检测阻抗时，顶部消息提示关闭弹窗后重试', async ({ page }, info) => {
  await openAcquisition(page)
  await page.route('**/api/settings/acquisition-box/status', route => route.fulfill({ json: {
    device_id: 101, board_connected: true, tcp_connected: true, battery_pct: 80,
  } }))
  await page.evaluate(async () => {
    // @ts-expect-error Vite serves the connection store directly in browser tests.
    const { connectAcquisitionBox } = await import('/src/stores/acquisitionBoxConnection.ts')
    connectAcquisitionBox({ id: 101, name: '联调夹具', serial_number: 'AB_EEG_1234ABCD' }, 80)
  })
  const message = '采集盒正在检测阻抗，请关闭弹窗后再试'
  await page.route('**/api/settings/acquisition-box/impedance', route => route.fulfill({ status: 409, json: {
    detail: '采集盒正在检测阻抗，请结束后再试。',
  } }))
  await page.getByRole('button', { name: '阻抗检测', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '阻抗检测', exact: true })
  const notice = page.locator('.el-message.app-message').filter({ hasText: message })
  await expect(notice).toHaveText(message)
  await expect(notice).toHaveRole('alert')
  await expect(dialog.getByRole('button', { name: '阻抗检测提示' })).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '重新检测' })).toHaveCount(0)
  await expect(dialog.getByRole('alert')).toHaveCount(0)
  await expect(notice).toHaveCSS('opacity', '1')
  await expect.poll(() => notice.evaluate(element => {
    const { x, y, width, height } = element.getBoundingClientRect()
    return element.contains(document.elementFromPoint(x + width / 2, y + height / 2))
  })).toBe(true)
  await page.screenshot({ path: info.outputPath('impedance-conflict-message.png'), animations: 'disabled' })
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect(notice).toBeHidden()
})

test('连接采集盒后持续刷新阻抗，关闭时等待停止确认', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 900 })
  await openAcquisition(page)
  await page.evaluate(async () => {
    // @ts-expect-error Vite serves the connection store directly in browser tests.
    const { connectAcquisitionBox } = await import('/src/stores/acquisitionBoxConnection.ts')
    connectAcquisitionBox({ id: 101, name: '联调夹具', serial_number: 'AB_EEG_1234ABCD' }, 80)
  })
  const starts: Array<{ device_id: number; session_id: string }> = []
  let sequence = 2
  let stops = 0
  let confirmStop!: () => void
  const stopConfirmed = new Promise<void>(resolve => { confirmStop = resolve })
  await page.route('**/api/settings/acquisition-box/impedance', route => {
    const start = route.request().postDataJSON()
    starts.push(start)
    return route.fulfill({ status: 202, json: { session_id: start.session_id } })
  })
  await page.route('**/api/settings/acquisition-box/impedance/*', async route => {
    if (route.request().method() === 'DELETE') {
      stops++
      if (stops === 1) {
        return route.fulfill({ status: 424, json: { detail: '未能确认阻抗激励已关闭，请检查采集盒后再试。' } })
      }
      await stopConfirmed
      return route.fulfill({ status: 204 })
    }
    return route.fulfill({ json: { reading: {
      window_seq: sequence, kohm: [sequence === 2 ? 50 : 72, 50.1, 100, 100.1, ...Array(28).fill(null)],
      state: ['BAD', 'BAD', 'BAD', 'BAD', 'OPEN', 'OFF', 'SAT', 'RAIL', 'REF!', 'SHORT', 'TEST', 'MUX', ...Array(20).fill('NONE')],
    } } })
  })
  await page.getByRole('button', { name: '阻抗检测', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '阻抗检测', exact: true })
  await expect(dialog.locator('.client-dialog')).toHaveCSS('width', '1280px')
  await expect(dialog.locator('.client-dialog')).toHaveCSS('height', '900px')
  const measuringStatus = dialog.getByRole('status').filter({ hasText: '正在检测阻抗' })
  await expect(measuringStatus).toHaveCSS('font-weight', '700')
  const dots = measuringStatus.locator('[aria-hidden="true"] > span')
  await expect(dots).toHaveText(['.', '.', '.'])
  for (const [index, delay] of ['0s', '0.4s', '0.8s'].entries()) {
    await expect(dots.nth(index)).toHaveCSS('animation-name', /impedance-dot-blink/)
    await expect(dots.nth(index)).toHaveCSS('animation-delay', delay)
  }
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(dots.first()).toHaveCSS('animation-name', 'none')
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await expect(dialog.locator('.impedance-content')).toHaveCSS('background-image', /montage-editor-pattern/)
  const viewMode = dialog.getByRole('radiogroup', { name: '视图模式' })
  const flatMap = dialog.getByRole('group', { name: '电极帽俯视图' })
  await expect(viewMode.getByRole('radio', { name: '2D' })).toBeChecked()
  const reference = dialog.getByText('A1、A2 参考电极 · M2 接地电极', { exact: true })
  const referenceTypography = await reference.evaluate(element => {
    const style = getComputedStyle(element)
    return ['font-family', 'font-size', 'font-weight', 'line-height', 'color'].map(property => [property, style.getPropertyValue(property)] as const)
  })
  const flatNodes = flatMap.locator('[data-electrode]')
  await expect(flatNodes.nth(0).locator('text')).toHaveText('50.0')
  const statusPoints = [
    ['开路', '异常', 'red'],
    ['停用', '—', 'neutral'],
    ['饱和', '异常', 'red'],
    ['顶轨', '异常', 'red'],
    ['参考异常', '异常', 'red'],
    ['短接模式', '—', 'neutral'],
    ['测试模式', '—', 'neutral'],
    ['通道屏蔽', '—', 'neutral'],
    ['暂无读数', '—', 'neutral'],
  ] as const
  for (const [index, [label, text, tone]] of statusPoints.entries()) {
    const point = flatNodes.nth(index + 4)
    await expect(point.locator('text')).toHaveText(text)
    await expect(point).toHaveAccessibleName(new RegExp(label))
    await expect(point).toHaveClass(new RegExp(`is-${tone}`))
  }
  expect(await flatMap.getByRole('img', { name: /参考异常/ }).evaluate(point => {
    const label = point.querySelector('text')!.getBBox()
    const circle = point.querySelector('circle')!.getBBox()
    return label.x >= circle.x && label.x + label.width <= circle.x + circle.width
  })).toBe(true)
  for (const [index, fill] of [[0, 'rgb(89, 158, 255)'], [1, 'rgb(255, 169, 89)'], [4, 'rgb(255, 89, 97)']] as const) {
    await expect(flatNodes.nth(index).locator('circle')).toHaveCSS('fill', fill)
    await expect(flatNodes.nth(index).locator('text')).toHaveCSS('fill', 'rgb(255, 255, 255)')
  }

  await viewMode.getByText('3D', { exact: true }).click()
  const map = dialog.getByRole('region', { name: '三维电极帽' })
  await expect(map.locator('.electrode-3d-viewport')).toHaveCSS('background-image', 'none')
  for (const [property, value] of referenceTypography) await expect(reference).toHaveCSS(property, value)
  const referenceBox = (await reference.boundingBox())!
  const mapBox = (await map.boundingBox())!
  expect(referenceBox.x + referenceBox.width / 2).toBeCloseTo(mapBox.x + mapBox.width / 2, 0)
  const nodes = map.locator('[data-electrode]')
  await expect(nodes.nth(0)).toHaveText('50.0')
  expect(starts).toEqual([{ device_id: 101, session_id: expect.any(String) }])
  for (const [index, tone] of ['blue', 'yellow', 'yellow', 'red'].entries()) {
    await expect(nodes.nth(index)).toHaveAttribute('data-tone', tone)
  }
  for (const [index, [label, text, tone]] of statusPoints.entries()) {
    const point = nodes.nth(index + 4)
    await expect(point).toHaveText(text)
    await expect(point).toHaveAccessibleName(new RegExp(label))
    await expect(point).toHaveAttribute('data-tone', tone)
  }
  await dialog.screenshot({ path: info.outputPath('impedance-fullscreen-3d.png'), animations: 'disabled' })

  const displayMode = dialog.getByRole('radiogroup', { name: '点位显示' })
  const viewBox = (await viewMode.boundingBox())!
  const displayBox = (await displayMode.boundingBox())!
  await expect(dialog.getByRole('button', { name: '重新检测' })).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '阻抗检测提示' })).toHaveCount(0)
  expect(displayBox.x + displayBox.width).toBeLessThan(viewBox.x)
  expect(displayBox.y).toBeCloseTo(viewBox.y)
  await expect(viewMode).toHaveCSS('min-height', '36px')
  await viewMode.getByRole('radio', { name: '3D' }).press('ArrowLeft')
  await expect(viewMode.getByRole('radio', { name: '2D' })).toBeChecked()
  const outline = flatMap.locator('image')
  await expect(flatMap.locator('[data-electrode]').first()).toHaveClass(/is-blue/)
  await expect.poll(async () => (await outline.boundingBox())!.height).toBeGreaterThan(540)
  const { width, height } = (await outline.boundingBox())!
  expect(width / height).toBeCloseTo(498 / 464)
  await expect(dialog.getByText('干电极', { exact: true })).toHaveCount(0)
  const legend = dialog.getByRole('list', { name: '阻抗颜色图例' })
  await expect(legend).toBeInViewport({ ratio: 1 })
  await page.setViewportSize({ width: 1920, height: 1080 })
  await expect.poll(async () => (await outline.boundingBox())!.height).toBeGreaterThan(height + 100)
  await expect(legend).toBeInViewport({ ratio: 1 })
  await viewMode.getByText('2D', { exact: true }).click()
  const flatWidth = await headWidth(outline, 0.045)
  const viewport = (await dialog.locator('.eeg-electrode-scroll').boundingBox())!
  // Sample the textured background above the head in both views.
  const clip = { x: Math.round(viewport.x + viewport.width * 0.42), y: Math.round(viewport.y + 10), width: 32, height: 16 }
  const flatBackground = await page.screenshot({ clip, scale: 'css' })
  await dialog.screenshot({ path: info.outputPath('impedance-fullscreen-2d.png'), animations: 'disabled' })
  await dialog.screenshot({
    path: info.outputPath('impedance-fullscreen-2d-annotated.png'),
    animations: 'disabled',
    style: '.impedance-limit, .impedance-ranges { outline: 2px solid #2A6EE9; outline-offset: 4px; } .client-dialog-header { outline: 1px solid #ADB3BD; }',
  })
  await viewMode.getByText('3D', { exact: true }).click()
  await expect(map.locator('[data-electrode="Cz"]')).toBeVisible()
  const spatialWidth = await headWidth(map.locator('canvas'))
  expect(spatialWidth).toBeGreaterThanOrEqual(flatWidth * 0.97)
  expect(spatialWidth).toBeLessThanOrEqual(flatWidth * 1.03)
  const spatialBackground = await page.screenshot({ clip, scale: 'css' })
  expect(spatialBackground.equals(flatBackground)).toBe(true)
  await dialog.screenshot({ path: info.outputPath('impedance-fullscreen-3d-matched.png'), animations: 'disabled' })
  await viewMode.getByText('2D', { exact: true }).click()
  sequence++
  await expect(flatMap.locator('[data-electrode] text').first()).toHaveText('72.0')
  await expect(flatMap.locator('[data-electrode]').first()).toHaveClass(/is-yellow/)
  expect(stops).toBe(0)
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(page.locator('.el-message--error')).toContainText('未能确认阻抗激励已关闭，请检查采集盒后再试。')
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect.poll(() => stops).toBe(2)
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('status')).toHaveText('正在停止阻抗检测…')
  await expect(dots).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '关闭', exact: true })).toBeDisabled()
  confirmStop()
  await expect(dialog).toBeHidden()
})

test('阻抗弹窗默认使用 2D，点位随采集通道切换，无测量时不显示数值', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 900 })
  await openAcquisition(page)
  const trigger = page.getByRole('button', { name: '阻抗检测', exact: true })
  const dialog = page.getByRole('dialog', { name: '阻抗检测', exact: true })
  const pointDisplay = dialog.getByRole('radiogroup', { name: '点位显示', exact: true })
  const viewMode = dialog.getByRole('radiogroup', { name: '视图模式', exact: true })
  const flatView = viewMode.getByRole('radio', { name: '2D' })
  const spatialView = viewMode.getByRole('radio', { name: '3D' })
  const topView = dialog.getByRole('button', { name: '正俯视', exact: true })
  const resetView = dialog.getByRole('button', { name: '恢复视角', exact: true })
  const legend = dialog.getByRole('list', { name: '阻抗颜色图例' })
  const channels = [
    'CPz', 'Cz', 'Fz', 'AFz', 'C3', 'C4', 'CP3', 'CP4', 'FC3', 'FC4', 'Fpz', 'FCz',
    'T7', 'T8', 'Pz', 'Oz', 'Fp1', 'Fp2', 'F3', 'F4', 'F7', 'F8', 'FT7', 'FT8',
    'TP7', 'TP8', 'P3', 'P4', 'O1', 'O2', 'P7', 'P8',
  ]
  for (const count of [16, 8, 32]) {
    if (count !== 16) {
      await page.getByRole('combobox', { name: '通道数', exact: true }).press('ArrowDown')
      await page.getByRole('option', { name: `${count} 通道`, exact: true }).click()
    }
    await trigger.click()
    await expect(flatView).toBeChecked()
    const electrodes = dialog.getByRole('region', { name: `${count} 通道电极点位图` }).locator('[data-electrode]')
    await expect(electrodes).toHaveCount(count)
    await expect(electrodes.first().locator('text')).toHaveCSS('font-size', '14px')
    await expect(electrodes.first().locator('tspan')).toHaveCSS('font-size', '12px')
    await flatView.press('ArrowRight')
    await expect(spatialView).toBeChecked()
    await expect(dialog.locator('.client-dialog')).toHaveCSS('width', '1280px')
    await expect(dialog.locator('.client-dialog')).toHaveCSS('height', '900px')
    const map = dialog.getByRole('region', { name: '三维电极帽' })
    const canvas = map.locator('canvas')
    await expect(canvas).toBeInViewport({ ratio: 1 })
    const midline = map.locator('[data-electrode="Cz"], [data-electrode="Fz"]')
    await expect(midline.first()).toBeVisible()
    await expect(midline.last()).toBeVisible()
    const [firstX, secondX] = await midline.evaluateAll(points => points.map(point => parseFloat((point as HTMLElement).style.left)))
    expect(firstX).toBeCloseTo(secondX, 1)
    await expect(topView).toHaveCount(0)
    await expect(resetView).toHaveCount(0)
    await expect(map.locator('.electrode-3d-stage')).toHaveCSS('box-shadow', 'none')
    await expect(map.locator('.electrode-3d-viewport')).toHaveCSS('box-shadow', 'none')
    const boxes = await dialog.evaluate(element => {
      const box = (selector: string) => element.querySelector(selector)!.getBoundingClientRect().toJSON()
      return {
        display: box('.impedance-display-settings'),
        canvas: box('canvas'),
        viewport: box('.electrode-3d-viewport'), legend: box('.impedance-ranges'),
      }
    })
    expect(boxes.canvas.width).toBeCloseTo(boxes.viewport.width, 0)
    expect(boxes.canvas.height).toBeCloseTo(boxes.viewport.height, 0)
    expect(boxes.display.bottom).toBeLessThan(boxes.canvas.top)
    expect(boxes.canvas.bottom).toBeLessThan(boxes.legend.top)
    const nodes = map.locator('[data-electrode]')
    await expect(nodes).toHaveText(channels.slice(0, count))
    await expect(nodes.filter({ hasText: /^CP3$/ }).locator('sub')).toHaveText('3')
    await expect(nodes.filter({ hasText: /^CPz$/ }).locator('sub')).toHaveText('z')
    if (count === 32) await expect(nodes.filter({ hasText: /^Fp1$/ }).locator('sub')).toHaveText('p1')
    for (const label of ['名称', '阻抗值', '2D', '3D']) {
      await expect(dialog.getByText(label, { exact: true })).toHaveCSS('font-size', '14px')
    }
    await expect(dialog.getByText('暂无设备阻抗读数', { exact: true })).toHaveCount(0)
    await expect(pointDisplay.getByRole('radio', { name: '名称', exact: true })).toBeChecked()
    await expect(legend.getByRole('listitem')).toHaveText(['合格', '较差', '不合格'])
    await expect(dialog.getByText('A1、A2 参考电极 · M2 接地电极', { exact: true })).toBeInViewport()
    await page.screenshot({ path: info.outputPath(`impedance-${count}.png`), animations: 'disabled' })
    await dialog.getByText('阻抗值', { exact: true }).click()
    await expect(dialog.getByRole('radio', { name: '阻抗值' })).toBeChecked()
    await expect(nodes).toHaveText(Array<string>(count).fill('—'))
    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
    await expect(trigger).toBeFocused()
  }

  await page.setViewportSize({ width: 360, height: 740 })
  await trigger.click()
  await expect(flatView).toBeChecked()
  await expect(topView).toHaveCount(0)
  await expect(resetView).toHaveCount(0)
  const flatMap = dialog.getByRole('region', { name: '32 通道电极点位图' })
  const limit = dialog.getByRole('combobox', { name: '有效阻抗上限' })
  const selectedLimit = dialog.locator('.app-select-value')
  await expect(limit).toBeInViewport({ ratio: 1 })
  await expect(flatMap.locator('svg image')).toBeInViewport({ ratio: 1 })
  await expect(legend).toBeInViewport({ ratio: 1 })
  await dialog.screenshot({ path: info.outputPath('impedance-narrow-2d.png'), animations: 'disabled' })
  await limit.press('ArrowDown')
  await dialog.getByRole('option', { name: '5 kΩ', exact: true }).click()
  await expect(selectedLimit).toHaveText('5 kΩ')

  await viewMode.getByText('3D', { exact: true }).click()
  await expect(dialog.getByRole('region', { name: '三维电极帽' }).locator('canvas')).toBeVisible()
  await expect(dialog.getByText('2D', { exact: true })).toBeInViewport()
  await expect(dialog.getByRole('button', { name: '关闭', exact: true })).toBeInViewport()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
  await page.screenshot({ path: info.outputPath('impedance-narrow.png'), animations: 'disabled' })
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(trigger).toBeFocused()
  await trigger.click()
  await expect(flatView).toBeChecked()
  await expect(selectedLimit).toHaveText('50 kΩ')
  await expect(flatMap).toBeVisible()
})

test('试测读数按 kΩ 显示，切换视图时保留颜色分档', async ({ page }, info) => {
  await page.goto('/#/login')
  await page.evaluate(async () => {
    // @ts-expect-error Vite 测试夹具仅用于开发测试
    const { mount } = await import('/tests/fixtures/impedance-harness.ts')
    mount()
  })
  const dialog = page.getByRole('dialog', { name: '阻抗检测', exact: true })
  const limit = dialog.getByRole('combobox', { name: '有效阻抗上限' })
  const options = dialog.getByRole('option')
  const selectedLimit = dialog.locator('.app-select-value')
  await expect(limit).toBeVisible()
  await expect(selectedLimit).toHaveText('50 kΩ')
  await limit.press('ArrowDown')
  await expect(options).toHaveText([5, 10, 15, 20, 30, 40, 50].map(value => `${value} kΩ`))
  await dialog.screenshot({ path: info.outputPath('impedance-limit-options.png'), animations: 'disabled' })
  await limit.press('Escape')
  await expect(limit).toHaveAttribute('aria-expanded', 'false')
  await expect(dialog).toBeVisible()
  const viewMode = dialog.getByRole('radiogroup', { name: '视图模式', exact: true })
  const flatView = viewMode.getByRole('radio', { name: '2D' })
  const spatialView = viewMode.getByRole('radio', { name: '3D' })
  await viewMode.getByText('3D', { exact: true }).click()
  const map = dialog.getByRole('region', { name: '三维电极帽' })
  await expect(map.locator('canvas')).toBeVisible()
  const point = (name: string) => map.locator(`[data-electrode="${name}"]`)
  await expect(point('CPz')).toHaveAttribute('data-tone', 'blue')
  await expect(point('Cz')).toHaveAttribute('data-tone', 'yellow')
  await expect(point('Fz')).toHaveAttribute('data-tone', 'yellow')
  await expect(point('AFz')).toHaveAttribute('data-tone', 'red')
  await expect(point('C3')).toHaveAttribute('data-tone', 'neutral')
  await expect(point('C4')).toHaveAttribute('data-tone', 'neutral')
  await expect(point('CP3')).toHaveAttribute('data-tone', 'neutral')
  await expect(point('CP4')).toHaveAttribute('data-tone', 'blue')
  await dialog.getByText('阻抗值', { exact: true }).click()
  await expect(point('CPz')).toHaveText('50.0')
  await expect(point('Fz')).toHaveText('100.0')
  await expect(point('C3')).toHaveText('—')
  await expect(point('CP4')).toHaveText('0.0')
  await expect(dialog.getByRole('list', { name: '阻抗颜色图例' }).getByRole('listitem'))
    .toHaveText(['合格', '较差', '不合格'])
  await selectedLimit.click()
  await dialog.getByRole('option', { name: '30 kΩ', exact: true }).click()
  await expect(point('CPz')).toHaveAttribute('data-tone', 'yellow')
  await expect(point('CPz')).toHaveAccessibleName('CPz，50.0 kΩ，较差')
  await expect(point('Fz')).toHaveAttribute('data-tone', 'red')
  await dialog.getByText('2D', { exact: true }).click()
  await expect(flatView).toBeChecked()
  await expect(map).toHaveCount(0)
  const flatMap = dialog.getByRole('region', { name: '8 通道电极点位图' })
  const flatPoint = flatMap.locator('[data-electrode="CPz"]')
  await expect(flatPoint.locator('text')).toHaveText('50.0')
  await expect(flatPoint).toHaveClass(/is-yellow/)
  await limit.press('ArrowDown')
  await dialog.getByRole('option', { name: '20 kΩ', exact: true }).click()
  await expect(flatPoint).toHaveClass(/is-red/)
  await page.evaluate(() => window.dispatchEvent(new Event('update-impedance-fixture')))
  await expect(flatPoint.locator('text')).toHaveText('20.0')
  await expect(flatPoint).toHaveClass(/is-blue/)
  await expect(flatMap.locator('[data-electrode="Fz"]')).toHaveClass(/is-yellow/)
  await expect(flatMap.locator('[data-electrode="AFz"]')).toHaveClass(/is-red/)
  const legend = dialog.getByRole('list', { name: '阻抗颜色图例' })
  await legend.scrollIntoViewIfNeeded()
  await expect(legend).toBeInViewport({ ratio: 1 })
  await expect(dialog.getByRole('button', { name: '关闭', exact: true })).toBeInViewport()
  await dialog.screenshot({ path: info.outputPath('impedance-readings-2d.png'), animations: 'disabled' })
  await dialog.getByText('3D', { exact: true }).click()
  await expect(spatialView).toBeChecked()
  await expect(map.locator('canvas')).toBeVisible()
  await expect(point('CPz')).toHaveText('20.0')
  await expect(point('CPz')).toHaveAttribute('data-tone', 'blue')
  await expect(point('Cz')).toHaveText('—')
  await expect(point('Cz')).toHaveAttribute('data-tone', 'neutral')
  await dialog.screenshot({ path: info.outputPath('impedance-readings-fixture.png'), animations: 'disabled' })
  await map.locator('canvas').evaluate(canvas => canvas.dispatchEvent(new Event('webglcontextlost', { cancelable: true })))
  await expect(dialog.getByRole('status')).toHaveText('当前无法显示 3D，已切换到平面视图。')
  await expect(flatView).toBeChecked()
  await expect(map).toHaveCount(0)
  await expect(flatPoint.locator('text')).toHaveText('20.0')
  await expect(flatPoint).toHaveClass(/is-blue/)
  await flatView.press('ArrowRight')
  await expect(spatialView).toBeChecked()
  await expect(map.locator('canvas')).toBeVisible()
  await expect(dialog.getByRole('status')).toHaveCount(0)
})

test('电极图可脱离阻抗弹窗使用，支持独立设置点位文案和颜色', async ({ page }, info) => {
  await page.goto('/#/login')
  await page.evaluate(async () => {
    // @ts-expect-error Vite 测试夹具仅用于开发测试
    const { mountElectrodeMap } = await import('/tests/fixtures/impedance-harness.ts')
    mountElectrodeMap()
  })
  const map = page.getByRole('region', { name: /通道电极点位图/ })
  await expect(page.getByRole('dialog')).toHaveCount(0)
  for (const count of [8, 16, 32]) {
    await expect(map).toHaveAccessibleName(`${count} 通道电极点位图`)
    await expect(map.locator('[data-electrode]')).toHaveCount(count)
    const cp3 = map.getByRole('img', { name: 'CP3', exact: true })
    await expect(cp3.locator('circle')).toHaveAttribute('cx', '191.6')
    await expect(cp3.locator('circle')).toHaveAttribute('cy', '304.37')
    await expect(cp3.locator('text')).toHaveCSS('font-weight', '700')
    await expect(cp3.locator('text')).toHaveCSS('font-size', '16px')
    await expect(cp3.locator('tspan')).toHaveText('3')
    await expect(cp3.locator('tspan')).toHaveCSS('font-size', '14px')
    await expect(map.getByRole('img', { name: 'CPz', exact: true }).locator('tspan')).toHaveText('z')
    for (const [label, suffix] of [['A1，参考电极', '1'], ['A2，参考电极', '2'], ['M2，接地电极', '2']]) {
      const reference = map.getByRole('img', { name: label, exact: true })
      await expect(reference).toBeVisible()
      await expect(reference.locator('tspan')).toHaveText(suffix!)
    }
    if (count < 32) await page.evaluate(() => window.dispatchEvent(new Event('expand-electrode-map-fixture')))
  }
  await expect(map.getByRole('img', { name: 'Fpz', exact: true }).locator('tspan')).toHaveText('pz')
  await expect(map.getByRole('img', { name: 'Fp2', exact: true }).locator('tspan')).toHaveText('p2')
  const y = async (name: string) => (await map.locator(`[data-electrode="${name}"] circle`).boundingBox())!.y
  expect(await y('Fpz')).toBeLessThan(await y('Fp1'))
  expect(await y('Fz')).toBeGreaterThan(await y('F3'))
  expect(await y('Pz')).toBeLessThan(await y('P7'))
  expect(await y('Oz')).toBeGreaterThan(await y('O2'))
  const ground = await map.getByRole('img', { name: 'M2，接地电极' }).locator('circle').boundingBox()
  expect(ground!.y).toBeLessThan(await y('CP4'))
  const disconnected = map.getByRole('img', { name: 'Fp1，电极脱落' })
  await expect(disconnected.locator('text')).toHaveText('脱落')
  await expect(disconnected).toHaveClass(/is-red/)
  await map.screenshot({ path: info.outputPath('eeg-electrode-map.png'), animations: 'disabled' })
})
