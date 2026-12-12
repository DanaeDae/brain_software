import { expect, test, type Page } from '@playwright/test'

const specification = process.env.EEG_PRODUCT_SPEC ?? 'full'

async function openParameters(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation\/patients$/)
  return page.getByRole('region', { name: '采集参数设置' })
}

for (const width of [1280, 360]) {
  test(`${width}px 全量版切换标准和自定义带通，保留草稿且不调用方案保存`, async ({ page }, info) => {
    test.skip(specification !== 'full', '适用于全量版')
    const presetRequests: string[] = []
    page.on('request', request => {
      if (request.url().endsWith('/api/settings/bandpass-presets')) presetRequests.push(request.method())
    })
    await page.setViewportSize({ width, height: 900 })
    const panel = await openParameters(page)
    const mode = panel.getByRole('combobox', { name: '带通方案' })
    const low = panel.getByRole('spinbutton', { name: '低截止频率' })
    await expect(low).toHaveValue('0.500')
    await low.fill('0.053')
    await low.press('Tab')
    await mode.press('ArrowDown')
    await page.getByRole('option', { name: '标准方案', exact: true }).click()
    const standardLow = panel.getByRole('combobox', { name: '低截止频率' })
    await standardLow.press('ArrowDown')
    await expect(page.getByRole('option')).toHaveText(['0.053 Hz', '0.16 Hz', '0.53 Hz', '1.6 Hz'])
    await page.getByRole('option', { name: '0.053 Hz', exact: true }).click()
    await mode.press('ArrowDown')
    await page.getByRole('option', { name: '自定义方案', exact: true }).click()
    await expect(low).toHaveValue('0.053')
    await panel.screenshot({ path: info.outputPath(`bandpass-custom-${width}.png`), animations: 'disabled' })
    await expect(panel.getByRole('button', { name: '存为方案' })).toHaveCount(0)
    expect(presetRequests).toEqual([])
  })
}

test('固定规格限制采集通道和带通档位，直接展示对应导联方案', async ({ page }, info) => {
  test.skip(specification === 'full', '使用 EEG_PRODUCT_SPEC 选择固定规格')
  const count = Number(specification.slice(4, 6))
  const extended = specification.endsWith('02')
  const panel = await openParameters(page)
  const channels = panel.getByRole('combobox', { name: '通道数' })
  await channels.press('ArrowDown')
  await expect(page.getByRole('option')).toHaveText([`${count} 通道`])
  await channels.press('Escape')
  await expect(panel.getByText(extended ? '0.053 Hz' : '0.53 Hz', { exact: true })).toBeVisible()
  await expect(panel.getByText('15 Hz', { exact: true })).toBeVisible()
  const high = panel.getByRole('combobox', { name: '高截止频率' })
  await high.press('ArrowDown')
  await expect(page.getByRole('option')).toHaveText([
    '15 Hz', '30 Hz', '35 Hz', '45 Hz', '60 Hz', '70 Hz', ...(extended ? ['100 Hz'] : []),
  ])
  await page.getByRole('option', { name: '70 Hz', exact: true }).click()
  await panel.screenshot({ path: info.outputPath('fixed-spec-standard-bandpass.png'), animations: 'disabled' })
  await panel.getByRole('combobox', { name: '带通方案' }).press('ArrowDown')
  await page.getByRole('option', { name: '自定义方案', exact: true }).click()
  const customLow = panel.getByRole('spinbutton', { name: '低截止频率' })
  await expect(customLow).toHaveAttribute('aria-valuemin', extended ? '0.05' : '0.5')
  await expect(customLow).toHaveAttribute('aria-valuemax', extended ? '100' : '70')
  await customLow.fill('0.01')
  await customLow.press('Tab')
  await expect(customLow).toHaveValue(extended ? '0.050' : '0.50')
  await page.getByRole('button', { name: '设置', exact: true }).click()
  const settings = page.getByRole('dialog', { name: '系统设置' })
  await settings.getByRole('tab', { name: '导联设置' }).click()
  const schemes = settings.getByRole('radiogroup', { name: '导联方案' })
  await expect(schemes.getByRole('radio', { name: `${count} 通道默认方案` })).toBeChecked()
  await expect(schemes.getByRole('button', { name: '新增方案' })).toBeEnabled()
  await expect(settings.getByRole('tab', { name: /^\d+ 通道$/ })).toHaveCount(0)
  await settings.locator('.settings-montage-content').screenshot({
    path: info.outputPath(`fixed-spec-montage-${count}.png`), animations: 'disabled',
  })
})
