import { expect, test } from '@playwright/test'

for (const mode of ['wifi', 'usb'] as const) {
  test(`the administrator can select a file and follow an upgrade over ${mode}`, async ({ page }, info) => {
    const prefix = '**/api/admin/acquisition-box-firmware'
    const initial = { version: 'v1.0.0', build_time: 'Nov 11 2026 10:27:42' }
    const updated = { version: 'v1.0.0', build_time: 'Nov 17 2026 11:23:58' }
    const currentWifiTarget = 'AB_EEG_12345678'
    const target = mode === 'wifi' ? 'AB_EEG_9F817360' : '14C19F817360'
    const bytes = Buffer.from([0xe9, 0x12, 0x34, 0x56])
    let started = false
    let verifying = false
    let verified = false
    const job = {
      id: 'upgrade-for-browser-test', mode, target, operation: 'upgrade',
      phase: 'writing', progress: 45, version: null, message: '',
    }
    await page.route('**/api/auth/me', route => route.fulfill({
      json: { id: 8, username: 'admin', role: 'admin', must_change_password: false, advanced_access: true },
    }))
    await page.route('**/api/admin/users', route => route.fulfill({ json: [] }))
    await page.route('**/api/system/controls/disk', route => route.fulfill({
      json: { available_bytes: 800, used_bytes: 200, total_bytes: 1000 },
    }))
    await page.route('**/api/admin/messages?*', route => route.fulfill({
      json: { items: [], total: 0, unread: 0 },
    }))
    await page.route('**/api/settings/acquisition-box', route => route.fulfill({
      json: { paired_device_id: null, search_ip: null, search_port: null },
    }))
    await page.route(`${prefix}/targets/wifi`, route => route.fulfill({
      json: [{ id: currentWifiTarget }, { id: 'AB_EEG_9F817360' }],
    }))
    await page.route(`${prefix}/target/*`, route => {
      const url = new URL(route.request().url())
      const selected = url.searchParams.get('target')
      return route.fulfill({ json: {
        id: selected ?? target,
        version: selected === currentWifiTarget ? { ...initial, version: 'v2.0.0' } : selected ? initial : null,
        message: '',
      } })
    })
    await page.route(`${prefix}/job`, route => route.fulfill({
      json: !started ? null : verified ? { ...job, phase: 'success', progress: 100, version: updated }
        : verifying ? { ...job, phase: 'rebooting', progress: 85 } : job,
    }))
    await page.route(`${prefix}/jobs/${mode}?*`, async route => {
      expect(route.request().method()).toBe('POST')
      expect(new URL(route.request().url()).searchParams.get('target')).toBe(target)
      expect(route.request().postDataBuffer()).toEqual(bytes)
      started = true
      await route.fulfill({ status: 202, json: job })
    })

    await page.goto('/#/admin')
    await page.getByRole('menuitem', { name: '采集盒管理' }).click()
    await expect(page.getByRole('heading', { name: '采集盒管理' })).toBeVisible()
    const firmwareTab = page.getByRole('tab', { name: '固件升级', exact: true })
    const diagnosticsTab = page.getByRole('tab', { name: '调试', exact: true })
    await expect(firmwareTab).toHaveAttribute('aria-selected', 'true')
    if (mode === 'wifi') {
      await expect(page.getByText('v2.0.0', { exact: true })).toBeVisible()
      await page.getByRole('main').getByText(currentWifiTarget, { exact: true }).click()
      await expect(page.getByRole('option', { name: currentWifiTarget })).toBeVisible()
      await expect(page.getByRole('option', { name: target })).toBeVisible()
      await page.mouse.move(0, 0)
      await page.screenshot({ path: info.outputPath('firmware-paired-devices.png'), animations: 'disabled' })
      await page.getByRole('option', { name: target }).click()
      await expect(page.getByText(initial.version, { exact: true })).toBeVisible()
      await expect(page.getByText('v2.0.0', { exact: true })).toBeHidden()
      await page.screenshot({ path: info.outputPath('acquisition-box-management-firmware.png'), animations: 'disabled' })
    }
    if (mode === 'usb') {
      await page.getByText('Type-C 有线', { exact: true }).click()
      await expect(page.getByText('设备会短暂重启', { exact: false })).toBeVisible()
    }
    const start = page.getByRole('button', { name: '开始升级' })
    await expect(start).toBeDisabled()
    for (const name of ['刷新版本', '上传固件', '开始升级']) {
      const button = page.getByRole('button', { name, exact: true }).and(page.locator('button'))
      await expect(button).toHaveCSS('height', '40px')
      await expect(button).toHaveCSS('border-radius', '8px')
    }
    await page.locator('input[type=file]').setInputFiles({
      name: 'AB-32_c5v2_ota.bin', mimeType: 'application/octet-stream', buffer: bytes,
    })
    await diagnosticsTab.click()
    await expect(page.getByRole('button', { name: '读取电量', exact: true })).toBeDisabled()
    await firmwareTab.click()
    await expect(page.getByText('AB-32_c5v2_ota.bin', { exact: true })).toBeVisible()
    await start.click()
    const confirm = page.getByRole('dialog', { name: '确认升级采集盒' })
    await expect(confirm).toContainText(target)
    await expect(confirm).toContainText('AB-32_c5v2_ota.bin')
    const cancel = confirm.getByRole('button', { name: '取消', exact: true })
    await expect(cancel).toHaveCSS('height', '32px')
    await expect(cancel).toHaveCSS('border-radius', '8px')
    if (mode === 'wifi') await page.screenshot({ path: info.outputPath('firmware-confirmation.png'), animations: 'disabled' })
    await confirm.getByRole('button', { name: '确认升级' }).click()
    await expect(page.getByText('正在传输固件')).toBeVisible()
    await expect(start).toBeDisabled()
    verifying = true
    await expect(page.getByText('正在等待设备重启并确认新固件')).toBeVisible()
    if (mode === 'usb') await page.screenshot({ path: info.outputPath('firmware-type-c-progress.png'), animations: 'disabled' })
    verified = true
    await expect(page.getByText('升级完成', { exact: true })).toBeVisible()
    await expect(page.getByText('2026年11月17日 11:23:58', { exact: true })).toBeVisible()
    await expect(page.getByText(updated.version)).toBeVisible()
    if (mode === 'wifi') await page.screenshot({ path: info.outputPath('firmware-wifi-complete.png'), animations: 'disabled' })
  })
}
