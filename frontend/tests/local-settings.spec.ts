import { expect, test } from '@playwright/test'

test('采集盒静态 IP 仅用于本次连接，不自动保存配置', async ({ page }, info) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page.getByRole('button', { name: '设置', exact: true })).toBeVisible()
  await page.request.put('/api/settings/acquisition-box', { headers: { 'X-EEG-Client': 'desktop' }, data: { search_ip: '192.168.1.40', search_port: 8712 } })
  const open = async () => {
    await page.getByRole('button', { name: '设置', exact: true }).click()
    const panel = page.getByRole('dialog', { name: '系统设置', exact: true })
    await panel.getByRole('tab', { name: '采集盒设置' }).click()
    return panel
  }
  let panel = await open()
  const ip = () => panel.getByLabel('设备 IP', { exact: true })
  const port = () => panel.getByLabel(/端口/)
  await expect(ip()).toHaveValue('192.168.1.40')
  await expect(port()).toHaveCount(0)
  await expect(panel.getByRole('button', { name: '连接', exact: true })).toBeEnabled()
  await expect(panel.getByRole('button', { name: '保存', exact: true })).toHaveCount(0)
  await ip().fill('192.168.1.50')
  await page.waitForTimeout(500)
  await expect(page.locator('.el-message')).toHaveCount(0)
  await expect(ip()).toHaveValue('192.168.1.50')
  const stored = await page.request.get('/api/settings/acquisition-box')
  expect(await stored.json()).toMatchObject({ search_ip: '192.168.1.40', search_port: 8712, paired_device_id: null })
  await expect(panel.getByRole('button', { name: '连接', exact: true })).toBeEnabled()
  await panel.screenshot({ path: info.outputPath('acquisition-box-saved.png') })
  await page.reload()
  panel = await open()
  await expect(ip()).toHaveValue('192.168.1.40')
  await expect(port()).toHaveCount(0)
  await page.setViewportSize({ width: 390, height: 800 })
  await panel.screenshot({ path: info.outputPath('acquisition-box-narrow.png') })
})

test('采集盒设置读取失败时禁用编辑，重新打开分类后恢复', async ({ page }) => {
  await page.route('**/api/settings/acquisition-box', route => route.fulfill({ status: 503, json: {} }))
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page.getByRole('button', { name: '设置', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  const panel = page.getByRole('dialog', { name: '系统设置', exact: true })
  await panel.getByRole('tab', { name: '采集盒设置' }).click()
  await expect(panel.getByRole('button', { name: '保存', exact: true })).toHaveCount(0)
  await expect(panel.getByLabel('设备 IP', { exact: true })).toBeDisabled()
  await expect(page.locator('.el-message--error').filter({ hasText: '本地服务暂不可用' })).toBeVisible()
  await expect(panel.getByRole('button', { name: '重试采集盒设置' })).toHaveCount(0)
  await page.unroute('**/api/settings/acquisition-box')
  await panel.getByRole('tab', { name: '系统', exact: true }).click()
  await panel.getByRole('tab', { name: '采集盒设置', exact: true }).click()
  await expect(panel.getByLabel('设备 IP', { exact: true })).toBeEnabled()
})

test('我的设备能主动连接、显示电量并直接断开', async ({ page }, info) => {
  await page.clock.install()
  const device = { id: 5, name: 'AB-32 EEG', serial_number: 'AB_EEG_9F817360', ip_address: '192.168.1.50', connection_port: 80, device_type: 'AB-32' }
  await page.route('**/api/settings/acquisition-box', route =>
    route.fulfill({ json: { search_ip: null, search_port: null, paired_device_id: device.id } }))
  await page.route(/\/api\/devices(?:\?.*)?$/, route => route.fulfill({ json: [device] }))
  let reachable: boolean | null = false
  let batteryPct: number | null = 72
  let statusQueries = 0
  const connectionEvents: string[] = []
  const statusProbeIds: string[] = []
  const connectionProbeIds: string[] = []
  let batteryGate = Promise.resolve()
  await page.route('**/api/settings/acquisition-box/connection-event', route => {
    const event = route.request().postDataJSON()
    expect(event.device_id).toBe(device.id)
    connectionEvents.push(event.state)
    if (event.probe_id) connectionProbeIds.push(event.probe_id)
    return route.fulfill({ status: 204 })
  })
  await page.route('**/api/settings/acquisition-box/status', async route => {
    statusQueries++
    const input = route.request().postDataJSON()
    if (input.confirm_only) statusProbeIds.push(input.probe_id)
    if (input.include_battery) await batteryGate
    return route.fulfill({ json: {
      device_id: device.id, online: reachable, tcp_connected: input.confirm_only ? null : false,
      battery_pct: reachable && input.include_battery ? batteryPct : null,
    } })
  })

  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  const openSettings = async () => {
    await page.getByRole('button', { name: '设置', exact: true }).click()
    const settings = page.getByRole('dialog', { name: '系统设置', exact: true })
    await settings.getByRole('tab', { name: '采集盒设置' }).click()
    return settings
  }
  const panel = await openSettings()
  const myDevices = panel.getByRole('region', { name: '我的设备' })
  const deviceName = myDevices.getByText(device.serial_number, { exact: true })
  const detailsButton = myDevices.getByRole('button', { name: device.serial_number + '的详细信息' })
  const disconnect = myDevices.getByRole('button', { name: '断开连接' })
  const connect = myDevices.getByRole('button', { name: '连接', exact: true })
  const batteryFill = myDevices.locator('.acquisition-battery-fill')
  await expect(deviceName).toBeVisible()
  await expect(myDevices.locator('.settings-device-card')).toHaveAccessibleDescription('未连接')
  await expect(myDevices.getByText('未连接', { exact: true })).toHaveCount(0)
  await expect(detailsButton).toHaveCSS('opacity', '1')
  await expect(connect).toHaveCSS('opacity', '0')
  const deviceIcon = myDevices.locator('.settings-device-icon')
  await expect(deviceIcon).toHaveCSS('background-image', /rgb\(213, 218, 227\)/)
  await expect(batteryFill).toHaveCount(0)
  await expect(disconnect).toHaveCount(0)
  await expect(page.getByRole('button', { name: '采集盒', exact: true })
    .locator('.el-badge__content--danger')).toBeVisible()
  expect(statusQueries).toBe(1)
  await myDevices.screenshot({ path: info.outputPath('my-device-disconnected.png'), animations: 'disabled' })
  await deviceName.hover()
  await expect(connect).toHaveCSS('opacity', '1')
  await myDevices.screenshot({ path: info.outputPath('my-device-connect-action.png'), animations: 'disabled' })
  await detailsButton.focus()
  await page.keyboard.press('Enter')
  const detail = page.getByRole('dialog', { name: '设备详细信息' })
  await expect(detail.locator('.client-dialog')).toHaveCSS('width', '400px')
  await expect(detail.getByRole('button', { name: '完成', exact: true })).toHaveCount(0)
  await expect(detail.getByText(device.serial_number, { exact: true })).toBeVisible()
  await expect(detail.getByText(device.name, { exact: true })).toHaveCount(0)
  await expect(detail.getByText(device.ip_address, { exact: true })).toBeVisible()
  await expect(detail.getByText(/^(设备型号|序列号|端口)$/)).toHaveCount(0)
  await expect(detail.getByRole('button', { name: '忽略此设备' })).toBeVisible()
  await page.screenshot({ path: info.outputPath('my-device-details.png'), animations: 'disabled' })
  await detail.getByRole('button', { name: '连接', exact: true }).click()
  await expect(page.locator('.el-message--error')).toContainText('未能连接采集盒')
  await expect(myDevices.locator('.settings-device-card')).toHaveAccessibleDescription('未连接')
  reachable = true
  let releaseBattery!: () => void
  batteryGate = new Promise<void>(resolve => { releaseBattery = resolve })
  try {
    await detail.getByRole('button', { name: '连接', exact: true }).click()
    await expect(detail.getByRole('button', { name: '完成', exact: true })).toBeVisible()
    await expect(detail.getByText('暂无数据', { exact: true })).toBeVisible()
  } finally {
    releaseBattery()
  }
  await expect(detail.getByText('72%', { exact: true })).toBeVisible()
  await detail.locator('.client-dialog').screenshot({ path: info.outputPath('my-device-details-connected.png'), animations: 'disabled' })
  await detail.getByRole('button', { name: '完成' }).click()
  await expect(detail).toHaveCount(0)
  await expect(detailsButton).toBeFocused()
  await expect(myDevices.getByText('已连接', { exact: true })).toBeVisible()
  await expect(myDevices.locator('.settings-device-connected')).toHaveText('已连接')
  await expect(myDevices.getByText('72%', { exact: true })).toBeVisible()
  await expect(deviceIcon).toHaveCSS('filter', 'none')
  await expect(deviceIcon).toHaveCSS('background-image', /linear-gradient/)
  await expect(batteryFill).toHaveAttribute('style', 'width: 72%;')
  await myDevices.screenshot({ path: info.outputPath('my-device-battery-72.png'), animations: 'disabled' })
  await panel.getByRole('heading', { name: '设备连接' }).click()
  await expect(disconnect).toHaveCSS('opacity', '0')
  await myDevices.screenshot({ path: info.outputPath('my-device-connected.png'), animations: 'disabled' })
  await deviceName.hover()
  await expect(disconnect).toHaveCSS('opacity', '1')
  await myDevices.screenshot({ path: info.outputPath('my-device-disconnect-action.png'), animations: 'disabled' })

  await panel.getByRole('button', { name: '关闭', exact: true }).last().click()
  reachable = false
  await page.clock.fastForward(35_000)
  const reopenStatus = page.waitForResponse(res => res.url().endsWith('/api/settings/acquisition-box/status'))
  await openSettings()
  await reopenStatus
  await page.evaluate(() => new Promise(requestAnimationFrame))
  await expect(myDevices.getByText('已连接', { exact: true })).toBeVisible()
  await disconnect.focus()
  await expect(disconnect).toHaveCSS('opacity', '1')
  await page.keyboard.press('Enter')
  await expect(detailsButton).toBeFocused()
  await expect(myDevices.locator('.settings-device-card')).toHaveAccessibleDescription('未连接')
  await expect(deviceName).toBeVisible()
  await expect(myDevices.getByText('72%', { exact: true })).toHaveCount(0)
  await expect(batteryFill).toHaveCount(0)

  await page.setViewportSize({ width: 390, height: 800 })
  await detailsButton.click()
  await expect(detail.getByRole('button', { name: '忽略此设备' })).toBeInViewport()
  await expect(detail.getByRole('button', { name: '连接', exact: true })).toBeInViewport()
  await page.screenshot({ path: info.outputPath('my-device-details-narrow.png'), animations: 'disabled' })
  await detail.getByRole('button', { name: '关闭', exact: true }).click()
  reachable = true
  batteryPct = null
  await connect.click()
  await expect(myDevices.getByText('电量暂无数据', { exact: true })).toBeVisible()
  await expect(myDevices.locator('.acquisition-battery-icon')).toBeVisible()
  const refresh = async (delay: number, battery = false) => {
    const response = page.waitForResponse(res => res.url().endsWith('/api/settings/acquisition-box/status') &&
      (!battery || res.request().postDataJSON().include_battery === true))
    await page.clock.fastForward(delay)
    await response
    await page.evaluate(() => new Promise(requestAnimationFrame))
  }
  batteryPct = 72
  await refresh(30_100, true)
  await expect(myDevices.getByText('72%', { exact: true })).toBeVisible()
  reachable = false
  await refresh(10_100)
  await expect(myDevices.getByText('已连接', { exact: true })).toBeVisible()
  await expect(myDevices.getByText('72%', { exact: true })).toBeVisible()
  reachable = true
  batteryPct = 24
  await refresh(30_100, true)
  await expect(myDevices.getByText('已连接', { exact: true })).toBeVisible()
  await expect(myDevices.getByText('24%', { exact: true })).toBeVisible()
  await expect(batteryFill).toHaveAttribute('style', 'width: 24%;')
  await expect(deviceName).toHaveCSS('height', '22px')
  await myDevices.screenshot({ path: info.outputPath('my-device-battery-24.png'), animations: 'disabled' })
  batteryPct = 0
  await refresh(30_100, true)
  await expect(myDevices.getByText('0%', { exact: true })).toBeVisible()
  await expect(batteryFill).toHaveAttribute('style', 'width: 0%;')
  batteryPct = null
  await refresh(30_100, true)
  await expect(myDevices.getByText('0%', { exact: true })).toBeVisible()
  await expect(batteryFill).toHaveAttribute('style', 'width: 0%;')
  batteryPct = 68
  await refresh(30_100, true)
  await expect(myDevices.getByText('68%', { exact: true })).toBeVisible()
  reachable = null
  await refresh(10_100)
  await refresh(30_100)
  await expect(myDevices.getByText('正在确认连接', { exact: true })).toBeVisible()
  await expect(myDevices.getByText('已连接', { exact: true })).toHaveCount(0)
  await expect(myDevices.getByText('68%', { exact: true })).toBeVisible()
  await expect(disconnect).toHaveCount(1)
  await myDevices.screenshot({ path: info.outputPath('my-device-confirming-connection.png'), animations: 'disabled' })
  reachable = true
  await refresh(10_100)
  await expect(myDevices.getByText('已连接', { exact: true })).toBeVisible()
  reachable = false
  await refresh(10_100)
  await refresh(20_100)
  await expect(myDevices.locator('.settings-device-card')).toHaveAccessibleDescription('未连接')
  await expect(batteryFill).toHaveCount(0)
  await expect(disconnect).toHaveCount(0)
  reachable = true
  await connect.click()
  await expect(myDevices.getByText('已连接', { exact: true })).toBeVisible()
  reachable = null
  await refresh(10_100)
  await refresh(60_100)
  await expect(myDevices.locator('.settings-device-card')).toHaveAccessibleDescription('未连接')
  await expect.poll(() => connectionEvents).toEqual([
    'connect_failed', 'connect_failed', 'connected', 'probe_failed', 'manual_disconnect',
    'connected', 'probe_failed', 'probe_recovered', 'probe_failed', 'probe_recovered',
    'probe_failed', 'probe_lost', 'connected', 'probe_failed', 'probe_lost',
  ])
  expect(statusProbeIds).toHaveLength(4)
  expect(statusProbeIds).toEqual(statusProbeIds.map(() => expect.stringMatching(/^[0-9a-f]{32}$/)))
  expect(connectionProbeIds).toEqual(statusProbeIds)
})

test('采集盒每三十秒读取电量并持久提示低电量', async ({ page }) => {
  await page.clock.install()
  const device = { id: 6, name: 'AB-32 EEG', serial_number: 'AB_EEG_9F817360', ip_address: '192.168.1.60', connection_port: 80, device_type: 'AB-32' }
  let batteryPct = 25
  let statusQueries = 0
  await page.route('**/api/settings/acquisition-box', route =>
    route.fulfill({ json: { search_ip: null, search_port: null, paired_device_id: device.id } }))
  await page.route(/\/api\/devices(?:\?.*)?$/, route => route.fulfill({ json: [device] }))
  await page.route('**/api/settings/acquisition-box/status', route => {
    statusQueries++
    const includeBattery = route.request().postDataJSON().include_battery
    return route.fulfill({ json: { device_id: device.id, online: true, battery_pct: includeBattery ? batteryPct : null } })
  })
  await page.route('**/api/settings/acquisition-box/connection-event', route => route.fulfill({ status: 204 }))
  const initialStatus = page.waitForResponse(response => response.url().endsWith('/api/settings/acquisition-box/status'))
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page.getByRole('button', { name: '采集盒', exact: true })).toBeVisible()
  await initialStatus
  expect(statusQueries).toBe(1)
  batteryPct = 20
  await page.clock.fastForward(29_000)
  await expect(page.locator('.el-message--error', { hasText: '采集盒电量已低于20%' })).toHaveCount(0)
  await page.clock.fastForward(1)
  const warning = page.locator('.el-message--error', { hasText: '采集盒电量已低于20%' })
  await expect(warning).toBeVisible()
  await expect(warning.locator('.el-message__closeBtn')).toBeVisible()
  await warning.locator('.el-message__closeBtn').click()
  await expect(warning).toHaveCount(0)
  await page.clock.fastForward(30_000)
  await expect(page.locator('.el-message--error', { hasText: '采集盒电量已低于20%' })).toHaveCount(0)
})

test('静态连接按 IP 直连，动态连接自动搜索并可在设备行连接', async ({ page }, info) => {
  await page.setViewportSize({ width: 1920, height: 1080 })
  const myDevice = { id: 5, name: '脑电采集盒 A', ip_address: '192.168.1.50', connection_port: 80, device_type: 'AB-32', serial_number: 'AB_EEG_A1B2C3D4' }
  const match = { name: '脑电采集盒 B', ip_address: '192.168.1.51', connection_port: 80, device_type: 'AB-32', serial_number: 'AB_EEG_A1B2C3D5', udn: 'uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee' }
  const settings = { search_ip: null as string | null, search_port: null as number | null, paired_device_id: myDevice.id }
  let settingsPutCount = 0
  await page.route('**/api/settings/acquisition-box', route => {
    if (route.request().method() === 'PUT') { settingsPutCount++; Object.assign(settings, route.request().postDataJSON()) }
    return route.fulfill({ json: settings })
  })
  await page.route(/\/api\/devices(?:\?.*)?$/, route => route.fulfill({ json: [myDevice] }))
  let searchUnavailable = false
  let empty = false
  let searchGate = Promise.resolve()
  let discoveredDevices = [match]
  const queries: { ip_address: string | null; connection_port: number }[] = []
  await page.route('**/api/settings/acquisition-box/search', async route => {
    const input = route.request().postDataJSON()
    queries.push(input)
    await searchGate
    return searchUnavailable
      ? route.fulfill({ status: 424, json: { detail: '设备暂时无法访问。' } })
      : route.fulfill({ json: empty ? [] : discoveredDevices.filter(device => !input.ip_address || input.ip_address === device.ip_address) })
  })
  let pairingAttempts = 0
  let pairUnavailable = true
  let expectedPairedId = myDevice.id
  await page.route('**/api/settings/acquisition-box/pairing', route => {
    pairingAttempts++
    expect(route.request().postDataJSON()).toEqual({
      ip_address: match.ip_address, connection_port: 80,
      serial_number: match.serial_number, udn: match.udn, expected_paired_device_id: expectedPairedId,
    })
    if (pairUnavailable) return route.fulfill({ status: 424, json: { detail: '设备暂时无法访问。' } })
    expectedPairedId = 6
    settings.paired_device_id = 6
    return route.fulfill({ json: { settings: { ...settings, paired_device_id: 6 }, device: { ...match, id: 6, ab32_udn: match.udn }, battery_pct: 60 } })
  })
  await page.route('**/api/settings/acquisition-box/status', route => route.fulfill({
    json: { device_id: 6, online: true, battery_pct: null },
  }))

  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  const panel = page.getByRole('dialog', { name: '系统设置', exact: true })
  await panel.getByRole('tab', { name: '采集盒设置' }).click()

  await expect(panel.getByRole('switch', { name: 'Wi-Fi 设备搜索', exact: true })).toHaveCount(0)
  await expect(panel.getByRole('heading', { name: 'Wi-Fi', exact: true })).toHaveCount(0)
  const myDevices = panel.getByRole('region', { name: '我的设备' })
  await expect(myDevices.getByText(myDevice.serial_number, { exact: true })).toBeVisible()
  await expect(myDevices.locator('.settings-device-card')).toHaveAccessibleDescription('未连接')

  const ip = panel.getByLabel('设备 IP', { exact: true })
  await expect(panel.getByLabel(/端口/)).toHaveCount(0)
  const staticTab = panel.getByRole('tab', { name: '静态连接' })
  const dynamicTab = panel.getByRole('tab', { name: '动态连接' })
  await expect(staticTab).toHaveAttribute('aria-selected', 'true')
  const titleLeft = await panel.getByRole('heading', { name: '采集盒设置', exact: true }).evaluate(el => {
    const text = document.createRange()
    text.selectNodeContents(el)
    return text.getBoundingClientRect().left
  })
  for (const name of ['我的设备', '设备连接']) {
    const markerLeft = await panel.getByRole('heading', { name, exact: true })
      .evaluate(el => el.getBoundingClientRect().left)
    expect(titleLeft).toBeCloseTo(markerLeft, 0)
  }
  const nav = panel.locator('.settings-tabs > .el-tabs__header')
  await expect(nav).toHaveCSS('width', '180px')
  await expect(nav.locator('.el-tabs__nav')).toHaveCSS('width', '180px')
  await expect(panel.locator('.settings-dialog')).toHaveCSS('height', '914px')
  const categories = nav.getByRole('tab')
  const icons = categories.locator('.app-icon')
  await expect(icons).toHaveCount(6)
  for (const icon of await icons.all()) await expect(icon).toHaveCSS('width', '24px')
  const iconOffsets = await icons.evaluateAll(items => items.map(icon => icon.getBoundingClientRect().left))
  expect(new Set(iconOffsets).size).toBe(1)
  await expect(categories.first()).toHaveCSS('height', '56px')
  await expect(categories.first()).toHaveCSS('background-color', 'rgb(242, 245, 255)')
  expect(queries).toEqual([])
  const staticConnect = panel.getByRole('tabpanel', { name: '静态连接' }).getByRole('button', { name: '连接', exact: true })
  await ip.click()
  const inputFrame = panel.locator('.settings-acquisition-form .el-input__wrapper')
  await expect(inputFrame).toHaveCSS('outline-style', 'none')
  await expect(inputFrame).toHaveCSS('box-shadow', /rgb\(42, 110, 233\) 0px 0px 0px 1px inset, rgba\(42, 110, 233, 0\.2\)/)
  await panel.getByRole('region', { name: '设备连接', exact: true }).screenshot({ path: info.outputPath('static-ip-input-focus.png'), animations: 'disabled' })
  await ip.fill('not-an-ip')
  await staticConnect.click()
  await expect(page.locator('.el-message--warning')).toContainText('请输入有效的设备 IPv4 地址')
  expect(queries).toEqual([])
  await ip.fill(match.ip_address)
  await page.waitForTimeout(500)
  expect(settingsPutCount).toBe(0)
  await ip.press('Enter')
  await expect(page.locator('.el-message--error')).toContainText('设备暂时无法访问。')
  await expect(myDevices.getByText(myDevice.serial_number, { exact: true })).toBeVisible()
  expect(queries).toEqual([{ ip_address: match.ip_address, connection_port: 80 }])
  expect(pairingAttempts).toBe(1)
  await panel.screenshot({ path: info.outputPath('static-device-connection.png'), animations: 'disabled' })

  await dynamicTab.click()
  const results = panel.getByRole('region', { name: '附近设备' })
  const searching = results.getByRole('status', { name: '正在搜索附近设备' })
  const resultName = results.getByText(match.serial_number, { exact: true })
  await expect(resultName).toBeVisible()
  await expect(results.locator('.settings-nearby-icon').first()).toHaveCSS('filter', 'grayscale(1)')
  expect(queries[1]).toEqual({ ip_address: null, connection_port: 80 })
  await expect(results.getByText(match.name, { exact: true })).toHaveCount(0)
  await results.getByRole('button', { name: match.serial_number + '的详细信息' }).click()
  const details = page.getByRole('dialog', { name: '设备详细信息' })
  await expect(details.getByText(match.serial_number, { exact: true })).toBeVisible()
  await expect(details.getByText(/^(设备型号|序列号|端口)$/)).toHaveCount(0)
  await details.getByRole('button', { name: '关闭', exact: true }).click()
  const searchAgain = results.getByRole('button', { name: '搜索', exact: true })
  await expect(searchAgain).toBeEnabled()
  searchUnavailable = true
  await searchAgain.click()
  await expect(resultName).toHaveCount(0)
  await expect(page.locator('.el-message--error').filter({ hasText: '设备暂时无法访问。' })).toBeVisible()
  await expect(results.getByText('未搜索到设备', { exact: true })).toHaveCount(0)
  searchUnavailable = false
  empty = true
  let completeSearch!: () => void
  searchGate = new Promise<void>(resolve => { completeSearch = resolve })
  await searchAgain.click()
  try {
    await expect(searching).toBeVisible()
    await expect(searching).toHaveCSS('animation-name', 'rotating')
    await expect(searchAgain).toBeDisabled()
    await expect(results.getByText('未搜索到设备', { exact: true })).toHaveCount(0)
    await results.screenshot({ path: info.outputPath('nearby-devices-searching.png') })
  } finally {
    completeSearch()
  }
  await expect(searching).toHaveCount(0)
  await expect(searchAgain).toBeEnabled()
  await expect(results.getByText('未搜索到设备', { exact: true })).toBeVisible()
  await expect(page.locator('.el-message').filter({ hasText: '未找到采集盒' })).toHaveCount(0)
  await results.screenshot({ path: info.outputPath('nearby-devices-empty.png'), animations: 'disabled' })
  empty = false
  await staticTab.click()
  await expect(ip).toHaveValue(match.ip_address)
  await dynamicTab.click()
  await expect(resultName).toBeVisible()
  await expect(searching).toHaveCount(0)
  await expect(results.getByText('未搜索到设备', { exact: true })).toHaveCount(0)
  const connect = results.getByRole('button', { name: '连接', exact: true })
  await expect(connect).toHaveCSS('opacity', '0')
  await resultName.hover()
  await expect(connect).toHaveCSS('opacity', '1')
  await results.screenshot({ path: info.outputPath('dynamic-device-connection.png'), animations: 'disabled' })
  await page.setViewportSize({ width: 390, height: 880 })
  await expect(results.getByRole('listitem')).toBeInViewport({ ratio: 1 })
  await resultName.hover()
  await page.screenshot({ path: info.outputPath('dynamic-device-connection-narrow.png'), animations: 'disabled' })
  pairUnavailable = false
  await connect.click()
  await expect(page.locator('.el-message--success').filter({ hasText: '已连接采集盒' })).toBeVisible()
  await expect(resultName).toHaveCount(0)
  await expect(myDevices.getByText(match.serial_number, { exact: true })).toBeVisible()
  await expect(myDevices.getByText('已连接', { exact: true })).toBeVisible()
  await expect(myDevices.getByText('60%', { exact: true })).toBeVisible()
  await expect(panel.getByRole('button', { name: '保存', exact: true })).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('my-device-search-connected.png'), animations: 'disabled' })
  await staticTab.click()
  await staticConnect.click()
  await expect(page.locator('.el-message--info')).toContainText('该采集盒已连接，可在「我的设备」查看。')
  expect(queries.at(-1)).toEqual({ ip_address: match.ip_address, connection_port: 80 })
  expect(pairingAttempts).toBe(2)

  const other = { ...match, ip_address: '192.168.1.53', serial_number: 'AB_EEG_A1B2C3D6', udn: 'uuid:bbbbbbbb-cccc-dddd-eeee-ffffffffffff' }
  discoveredDevices = [{ ...match, ip_address: '192.168.1.52' }, other]
  await dynamicTab.click()
  await expect(results.getByText(other.serial_number, { exact: true })).toBeVisible()
  await expect(resultName).toHaveCount(0)
  await myDevices.getByText(match.serial_number, { exact: true }).hover()
  await myDevices.getByRole('button', { name: '断开连接', exact: true }).click()
  await expect(resultName).toBeVisible()
  await expect(panel.getByRole('alert')).toHaveCount(0)
})
