import { test, expect } from '@playwright/test'
import { fileURLToPath } from 'node:url'
import { PLAYBACK_LABEL_WIDTH } from '../src/waveform/playback'

test('组件工作台按通用和业务分组，私有组件不在目录和源码接口中', async ({ page, request }) => {
  await page.goto('/component-lab.html')
  const catalog = page.getByRole('navigation', { name: '组件目录' })
  await expect(catalog.getByRole('region', { name: '通用组件' }).getByRole('button', { name: /AppDialog/ })).toBeVisible()
  await expect(catalog.getByRole('region', { name: '业务组件' }).getByRole('button', { name: /ImpedanceDialog/ })).toBeVisible()
  await expect(catalog.getByRole('button', { name: /PatientTable|SystemAboutPanel|DeviceDialog/ })).toHaveCount(0)
  const internal = await request.get('/__component-lab/source?path=busi%2Fsettings%2Fparts%2FSystemAboutPanel.vue')
  expect(internal.status()).toBe(403)
})

test('组件工作台列出公共组件并支持搜索和预览', async ({ page }, info) => {
  await page.goto('/component-lab.html')
  await expect(page.getByRole('heading', { name: '组件工作台' })).toBeVisible()
  await page.getByPlaceholder('搜索组件').fill('AppDateInput')
  await expect(page.getByRole('region', { name: '业务组件' })).toHaveCount(0)
  const entry = page.getByRole('button', { name: /AppDateInput/ })
  await entry.focus()
  await expect(page.getByRole('tooltip', { name: 'common/AppDateInput.vue', exact: true })).toHaveCSS('opacity', '1')
  await page.screenshot({ path: info.outputPath('component-catalog-tooltip.png'), animations: 'disabled' })
  await entry.press('Enter')
  await expect(page.getByLabel('示例日期')).toHaveValue('2026-01-01')
  await expect(page.getByLabel('组件源码')).toHaveValue(/<template>/)
})


test('预览参数可以驱动组件，保存冲突不会覆盖源码', async ({ page, request }) => {
  await page.goto('/component-lab.html')
  await page.getByPlaceholder('搜索组件').fill('AppIcon')
  await page.getByRole('button', { name: /AppIcon/ }).click()
  await page.locator('#lab-props').fill('{"name":"search"}')
  await expect(page.locator('.stage svg path')).toHaveAttribute('d', /10\.5/)
  const dateSource = '/__component-lab/source?path=common%2FAppDateInput.vue'
  const current = await request.get(dateSource)
  const body = await current.json() as { source: string }
  const response = await request.put(dateSource, { headers: { Origin: new URL(page.url()).origin }, data: { source: 'unexpected', version: 'stale' } })
  expect(response.status()).toBe(409)
  expect((await (await request.get(dateSource)).json()).source).toBe(body.source)
})

test('保存源码后预览通过热更新显示修改', async ({ page }) => {
  const { writeFile, unlink } = await import('node:fs/promises')
  const name = `__ComponentLabTest_${Date.now()}`
  const path = fileURLToPath(new URL(`../src/components/common/${name}.vue`, import.meta.url))
  await writeFile(path, '<template><p>修改前</p></template>', { flag: 'wx' })
  try {
    await page.goto('/component-lab.html')
    // Vite invalidates a cached glob asynchronously after a new file appears.
    await expect.poll(async () => {
      await page.reload()
      await page.getByPlaceholder('搜索组件').fill(name)
      return page.getByRole('button', { name: new RegExp(name) }).count()
    }).toBe(1)
    await page.getByRole('button', { name: new RegExp(name) }).click()
    await expect(page.locator('.stage')).toContainText('修改前')
    await page.getByLabel('组件源码').fill('<template><p>修改后</p></template>')
    await page.getByRole('button', { name: '保存源码' }).click()
    await expect(page.locator('.stage')).toContainText('修改后')
  } finally { await unlink(path) }
})


test('弹窗预览可以关闭并重新打开', async ({ page }) => {
  await page.goto('/component-lab.html')
  await page.getByPlaceholder('搜索组件').fill('AppDialog')
  await page.getByRole('button', { name: /AppDialog/ }).click()
  await expect(page.getByRole('dialog', { name: '示例弹窗' })).toBeVisible()
  await page.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(page.getByRole('dialog', { name: '示例弹窗' })).not.toBeVisible()
  await page.getByRole('button', { name: '重新打开预览' }).click()
  await expect(page.getByRole('dialog', { name: '示例弹窗' })).toBeVisible()
})

test('业务组件提供可用的示例参数', async ({ page }, info) => {
  await page.goto('/component-lab.html')
  await page.getByPlaceholder('搜索组件').fill('EegElectrodeMap.vue')
  await page.getByRole('button', { name: /EegElectrodeMap/ }).click()
  await expect(page.getByRole('region', { name: '32 通道电极点位图' })).toBeVisible()
  await page.getByPlaceholder('搜索组件').fill('EegWaveform')
  await page.getByRole('button', { name: /EegWaveform/ }).click()
  await expect(page.getByLabel('实时脑电波形', { exact: true })).toBeVisible()
  await page.getByPlaceholder('搜索组件').fill('AcquisitionBatteryLevel')
  await page.getByRole('button', { name: /AcquisitionBatteryLevel/ }).click()
  await expect(page.locator('.stage').getByText('75%', { exact: true })).toBeVisible()
  await page.screenshot({ path: info.outputPath('acquisition-battery-preview.png'), animations: 'disabled' })
  await page.getByPlaceholder('搜索组件').fill('WaveformDisplaySettings')
  await page.getByRole('button', { name: /WaveformDisplaySettings/ }).click()
  await expect(page.getByRole('spinbutton', { name: '灵敏度' })).toHaveValue('50.0')
  await page.screenshot({ path: info.outputPath('waveform-settings-preview.png'), animations: 'disabled' })
  await page.getByPlaceholder('搜索组件').fill('WaveformMeasurementOverlay')
  await page.getByRole('button', { name: /WaveformMeasurementOverlay/ }).click()
  const waveform = page.getByLabel('脑电回放波形', { exact: true })
  await expect(waveform).toHaveCSS('width', '480px')
  const waveformBox = (await waveform.boundingBox())!
  await page.mouse.move(waveformBox.x + PLAYBACK_LABEL_WIDTH + 20, waveformBox.y + 30)
  await page.mouse.down()
  await page.mouse.move(waveformBox.x + 400, waveformBox.y + 40)
  await page.mouse.up()
  await expect(page.getByRole('status', { name: '测量结果' })).toContainText('最大幅值(Fp1)')
  await page.screenshot({ path: info.outputPath('waveform-measurement-preview.png'), animations: 'disabled' })
  await page.getByPlaceholder('搜索组件').fill('SpectralReportPreview')
  await page.getByRole('button', { name: /SpectralReportPreview/ }).click()
  const report = page.getByRole('article', { name: '频谱分析报告预览' })
  await expect(report.getByRole('textbox', { name: '设备装机单位' })).toHaveValue('示例机构')
  await expect(report.getByRole('img', { name: /多通道 PSD 功率谱曲线/ })).toBeVisible()
  await page.screenshot({ path: info.outputPath('spectral-report-preview.png'), animations: 'disabled' })
  await page.getByPlaceholder('搜索组件').fill('RealtimeAcquisitionView')
  await page.getByRole('button', { name: /RealtimeAcquisitionView/ }).click()
  const preview = page.getByRole('main', { name: '实时脑电采集' })
  await expect(preview.getByRole('button', { name: '查看历史检查' })).toBeVisible()
  await page.screenshot({ path: info.outputPath('realtime-acquisition-preview.png'), animations: 'disabled' })
})

test('公共弹窗的关闭事件回到组件工作台', async ({ page }, info) => {
  for (const name of ['ErrorDialog', 'ImpedanceDialog', 'PatientFormDialog', 'RecordExportDialog', 'SettingsDialog']) {
    await page.goto('/component-lab.html')
    await page.getByPlaceholder('搜索组件').fill(name)
    await page.getByRole('button', { name: new RegExp(name) }).click()
    const close = name === 'ErrorDialog' ? page.getByRole('button', { name: '知道了' }) : page.getByRole('button', { name: '关闭', exact: true })
    await expect(close.first()).toBeVisible()
    await page.screenshot({ path: info.outputPath(`${name}.png`), animations: 'disabled' })
    await close.first().click()
    await expect(page.getByRole('button', { name: '重新打开预览' })).toBeVisible()
  }
})


test('表格和服务连接指示器均可在工作台预览', async ({ page }) => {
  await page.goto('/component-lab.html')
  await page.getByPlaceholder('搜索组件').fill('AppTable')
  await page.getByRole('button', { name: /AppTable/ }).click()
  await expect(page.locator('.stage')).toContainText('示例患者')
  const params = page.getByLabel('预览参数 JSON 对象')
  await params.fill(JSON.stringify({ data: [] }))
  await expect(page.locator('.stage').getByText('暂无数据', { exact: true })).toBeVisible()
  await params.fill(JSON.stringify({ data: [], filtered: true }))
  await expect(page.locator('.stage').getByText('暂无搜索结果', { exact: true })).toBeVisible()
  await page.getByPlaceholder('搜索组件').fill('ServiceConnectionIndicator')
  await page.getByRole('button', { name: /ServiceConnectionIndicator/ }).click()
  const indicator = page.locator('.stage').getByRole('img', { name: '本地服务检测中' })
  await expect(indicator).toBeVisible()
  await indicator.hover()
  await expect(page.getByRole('dialog', { name: '本地服务连接详情' })).toHaveCount(0)
})

test('每个公共组件都配置了预览参数', async () => {
  const { readdir } = await import('node:fs/promises')
  const { join, relative } = await import('node:path')
  const { isCatalogComponent } = await import('../src/component-lab/catalog')
  const { examples } = await import('../src/component-lab/examples')
  const root = fileURLToPath(new URL('../src/components', import.meta.url))
  async function list(dir: string): Promise<string[]> {
    const entries = await readdir(dir, { withFileTypes: true })
    return (await Promise.all(entries.map(entry => entry.isDirectory() ? list(join(dir, entry.name)) : entry.name.endsWith('.vue') ? [relative(root, join(dir, entry.name)).replaceAll('\\', '/')] : []))).flat()
  }
  expect(Object.keys(examples).sort()).toEqual((await list(root)).filter(isCatalogComponent).sort())
})

test('PDF 示例可以渲染并在重置预览后重新渲染', async ({ page }, info) => {
  await page.goto('/component-lab.html')
  await page.getByPlaceholder('搜索组件').fill('SpectralPdfPreview')
  await page.getByRole('button', { name: /SpectralPdfPreview/ }).click()
  const pdfPage = page.getByRole('img', { name: 'PDF 第 1 页', exact: true })
  for (let attempt = 0; attempt < 2; attempt++) {
    await expect(pdfPage).toBeVisible()
    await expect.poll(() => pdfPage.evaluate((canvas: HTMLCanvasElement) => canvas.width)).toBeGreaterThan(300)
    if (attempt === 0) await page.getByRole('button', { name: '重置预览', exact: true }).click()
  }
  await pdfPage.screenshot({ path: info.outputPath('spectral-pdf-preview.png'), animations: 'disabled' })
})

test('波形组件工作台打开时不生成采样数据', async ({ page }) => {
  await page.goto('/component-lab.html')
  await page.getByPlaceholder('搜索组件').fill('EegWaveform')
  await page.getByRole('button', { name: /EegWaveform/ }).click()
  const canvas = page.getByLabel('实时脑电波形', { exact: true })
  await expect(canvas).toBeVisible()
  expect(await canvas.evaluate((node: HTMLCanvasElement) => {
    const pixels = node.getContext('2d')!.getImageData(0, 0, node.width, node.height).data
    return pixels.every(value => value === 0)
  })).toBe(true)
})
