import { expect, test, type Page } from '@playwright/test'
import { installRecordSavePicker } from './fixtures/record-save-picker'

const record = {
  id: 801, patient_id: 'report-fixture', patient_name: '报告患者', source_type: 'synthetic',
  device_name: '模拟采集', eeg_number: 'EX-20261119-0001', recorded_at: 1795053600,
  ended_at: 1795053630, duration_seconds: 30, channel_count: 3, sample_rate: 250,
  filename: 'report-source.zip', size_bytes: 4096, available: true,
}
const reportNumber = 'EEG-QAR-20261119-00127'
const png = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNgAAIAAAUAAXpeqz8AAAAASUVORK5CYII='
const downloadUrl = '/api/spectral-reports/report-801/pdf/artifact-801/download'
const options = {
  duration_seconds: 30, source_label: null, channels: ['Fp1', 'Cz', 'O2'],
  start_seconds: 0, duration_limit_seconds: 300, analysis_seconds: 30,
  window_seconds: 4, overlap_percent: 50,
  filters: { high_pass: '0.1 Hz', low_pass: '关闭', notch: '50 Hz' },
}
const preview = {
  number: reportNumber, institution: '装机医院', patient_name: record.patient_name,
  examination_number: record.eeg_number, generated_at: 1795053650, recorded_at: record.recorded_at,
  sex_age: '男 / 29 岁', source_label: options.source_label,
  parameters: [['采样率', '250 Hz'], ['FFT 点数', '1000'], ['窗函数', '周期汉明窗']],
  summary: [
    { label: 'δ', range: '0.5–4', absolute: 2, relative: 10 },
    { label: 'θ/β', range: '4–8 / 13–30', absolute: null, relative: null },
  ],
  regions: [{ label: '前额区', powers: [0.000044, 0.000051, 264.12345, 0.691, 12345.67895], theta_beta: .96695, alpha_beta: 249.7 }],
  charts: { psd: png, relative: png, topography: png },
}

async function openRecordList(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation/)
  await page.goto('/#/workstation/data-management')
  return page.getByRole('region', { name: '历史检查', exact: true })
}

async function installReportOptions(page: Page, defaults = options) {
  const fixtureRecords = [record, { ...record, id: 802, source_type: 'legacy', eeg_number: '历史记录' }]
  await page.route('**/api/patients/records?*', route => route.fulfill({
    json: { items: fixtureRecords, total: fixtureRecords.length, page: 1, page_size: 20 },
  }))
  await page.route('**/api/patients/report-fixture/records/801/spectral-report-options', route => route.fulfill({ json: defaults }))
}

test('报告行内入口显示进度并直接将编辑内容另存为 PDF', async ({ page }, info) => {
  await installRecordSavePicker(page)
  await installReportOptions(page)
  const sourceLabel = 'AB‑32 采集盒'
  const submissions: unknown[] = []
  const renders: unknown[] = []
  let discarded = false
  let intermediateSent = false
  let resultReturnedAt = 0
  let finishAnalysis = () => {}
  const analysisReady = new Promise<void>(resolve => { finishAnalysis = resolve })
  await page.route('**/api/patients/report-fixture/records/801/spectral-reports', route => {
    submissions.push(route.request().postDataJSON())
    return route.fulfill({ status: 202, json: { id: 'report-801', state: 'pending', progress: 0 } })
  })
  await page.route('**/api/spectral-reports/report-801', async route => {
    if (route.request().method() === 'DELETE') { discarded = true; return route.fulfill({ status: 204 }) }
    if (!intermediateSent) {
      intermediateSent = true
      return route.fulfill({ json: { id: 'report-801', state: 'pending', progress: 45 } })
    }
    await analysisReady
    resultReturnedAt = performance.now()
    return route.fulfill({
      json: { id: 'report-801', state: 'ready', progress: 100, report: { ...preview, source_label: sourceLabel } },
    })
  })
  await page.route('**/api/spectral-reports/report-801/pdf', route => {
    renders.push(route.request().postDataJSON())
    return route.fulfill({ json: { url: downloadUrl } })
  })
  const pdf = Buffer.from('%PDF-1.7\n% test PDF\n')
  await page.route(`**${downloadUrl}`, route => route.fulfill({ body: pdf, contentType: 'application/pdf' }))

  const records = await openRecordList(page)
  await expect(records.getByRole('row').filter({ hasText: '历史记录' }).getByRole('button', { name: '报告', exact: true })).toBeDisabled()
  await records.getByRole('row').filter({ hasText: record.eeg_number }).getByRole('button', { name: '报告', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '脑电定量频谱分析报告' })
  const mask = page.getByRole('dialog', { name: '报告生成' })
  try {
    await expect(mask).toBeVisible()
    await expect(mask.locator('.el-dialog')).toHaveCSS('width', '400px')
    const magnifier = mask.locator('.task-progress-overlay')
    await expect(magnifier).toHaveCSS('animation-duration', '2s')
    await expect(dialog).toHaveCount(0)
    await expect(records).toBeVisible()
    const center = await mask.evaluate(element => {
      const box = element.getBoundingClientRect()
      return { x: box.left + box.width / 2 - innerWidth / 2, y: box.top + box.height / 2 - innerHeight / 2 }
    })
    expect(Math.abs(center.x)).toBeLessThan(2)
    expect(Math.abs(center.y)).toBeLessThan(2)
    const progress = mask.getByRole('progressbar', { name: '报告生成进度' })
    await expect.poll(async () => Number(await progress.getAttribute('aria-valuenow'))).toBeGreaterThan(45)
    await mask.evaluate(element => {
      const observer = new MutationObserver(() => {
        if (element.querySelector('[role="progressbar"]')?.getAttribute('aria-valuenow') === '100') {
          document.body.dataset.completedProgress = 'true'
          observer.disconnect()
        }
      })
      observer.observe(element, { subtree: true, attributes: true })
    })
    await page.setViewportSize({ width: 1367, height: 914 })
    await magnifier.evaluate(element => {
      for (const animation of element.getAnimations()) {
        animation.pause()
        animation.currentTime = 500
      }
    })
    await mask.locator('.el-dialog').screenshot({ path: info.outputPath('spectral-report-progress.png') })
  } finally {
    finishAnalysis()
  }
  await expect(dialog.getByText(reportNumber, { exact: true })).toBeVisible()
  await expect(dialog.locator('.el-dialog')).toHaveCSS('width', '1040px')
  await expect(dialog.getByRole('heading', { name: '脑电定量频谱分析报告' })).toHaveCSS('font-size', '24px')
  expect(performance.now() - resultReturnedAt).toBeLessThan(500)
  await expect(dialog.getByText(sourceLabel, { exact: true })).toHaveCount(0)
  await dialog.locator('.client-dialog-header').screenshot({ path: info.outputPath('spectral-report-header.png'), animations: 'disabled' })
  await expect(mask).toHaveCount(0)
  await expect(page.locator('body')).toHaveAttribute('data-completed-progress', 'true')
  expect(submissions).toEqual([{
    request_id: expect.stringMatching(/^[\da-f-]{36}$/),
    start_seconds: 0, analysis_seconds: 30, channels: ['Fp1', 'Cz', 'O2'],
    window_seconds: 4, overlap_percent: 50,
  }])
  for (const name of ['多通道 PSD 功率谱曲线', '频段相对功率柱状图', '10-10 导联脑电地形图']) {
    await expect(dialog.getByRole('img', { name, exact: false })).toBeVisible()
  }

  await page.setViewportSize({ width: 650, height: 650 })
  const regionRow = dialog.getByRole('row').filter({ hasText: '前额区(Frontal)' })
  await expect(regionRow.getByRole('cell')).toHaveText([
    '前额区(Frontal)', '0.0000', '0.0001', '264.1235', '0.6910', '12,345.6790', '0.9670', '249.7000',
  ])
  const longMetric = regionRow.getByRole('cell', { name: '12,345.6790', exact: true }).locator('.cell')
  await expect(longMetric).toHaveCSS('text-overflow', 'clip')
  expect(await longMetric.evaluate(cell => cell.scrollWidth <= cell.clientWidth)).toBe(true)
  await expect(dialog.getByRole('button', { name: '导出 PDF', exact: true })).toBeInViewport()
  await expect(dialog.getByRole('button', { name: '确认签署', exact: true })).toHaveCount(0)
  const institution = dialog.getByRole('textbox', { name: '设备装机单位' })
  const institutionWrapper = institution.locator('..')
  await expect(institutionWrapper).toHaveCSS('border-radius', '6px')
  await expect(institution).toHaveAttribute('placeholder', '请输入医院')
  await dialog.getByLabel('基础信息', { exact: true }).screenshot({ path: info.outputPath('report-basic-information.png') })
  await institution.fill('科室测试装机单位')
  const comment = dialog.getByRole('textbox', { name: '批注', exact: true })
  const exportButton = dialog.getByRole('button', { name: '导出 PDF', exact: true })
  await expect(exportButton).toBeDisabled()
  await expect(dialog.getByRole('button', { name: '预览 PDF', exact: true })).toBeDisabled()
  await expect(dialog.getByText('请填写批注和报告医师签名', { exact: true })).toHaveCount(0)
  await dialog.screenshot({ path: info.outputPath('report-required-fields.png'), animations: 'disabled' })
  await expect(comment).toHaveAttribute('placeholder', '请输入批注内容')
  await expect(comment).toHaveCSS('height', '200px')
  await expect(dialog.locator('label[for="spectral-report-comment"]')).toHaveCount(0)
  await comment.fill('𠮷'.repeat(301))
  await expect(comment).toHaveValue('𠮷'.repeat(300))
  await comment.fill('批注示例')
  await expect(exportButton).toBeDisabled()
  await dialog.getByRole('textbox', { name: '报告医师' }).fill('赵医师')
  await comment.fill('   ')
  await expect(exportButton).toBeDisabled()
  await comment.fill('批注示例')
  await page.evaluate(() => { (window as any).recordSaveTest.cancel = true })
  await exportButton.click()
  await expect(exportButton).toBeEnabled()
  expect(renders).toHaveLength(0)
  await expect(dialog.getByRole('textbox', { name: '报告医师' })).toHaveValue('赵医师')

  await page.evaluate(() => { (window as any).recordSaveTest.cancel = false })
  await exportButton.click()
  await expect(page.getByText('报告已保存', { exact: true })).toBeVisible()
  expect(renders).toEqual([{ institution: '科室测试装机单位', comment: '批注示例', doctor: '赵医师' }])
  const saves = await page.evaluate(() => (window as any).recordSaveTest)
  expect(saves.calls).toEqual([
    { suggestedName: `${reportNumber}.pdf`, active: true },
    { suggestedName: `${reportNumber}.pdf`, active: true },
  ])
  expect(saves.files).toEqual([{ name: `${reportNumber}.pdf`, bytes: Array.from(pdf) }])
  await dialog.getByRole('button', { name: '关闭报告', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await expect.poll(() => discarded).toBe(true)
})

test('不足四秒的记录不提交分析任务', async ({ page }) => {
  await installReportOptions(page, { ...options, duration_seconds: 3, analysis_seconds: 3 })
  let submitted = false
  await page.route('**/api/patients/report-fixture/records/801/spectral-reports', route => {
    submitted = true
    return route.abort()
  })
  const records = await openRecordList(page)
  await records.getByRole('row').filter({ hasText: record.eeg_number })
    .getByRole('button', { name: '报告', exact: true }).click()
  await expect(page.getByText('采集时长不足 4 秒，无法生成报告。', { exact: true })).toBeVisible()
  expect(submitted).toBe(false)
})

test('完整短记录使用四秒窗口，瞬间生成时仍展示至少一秒进度', async ({ page }) => {
  await installReportOptions(page, { ...options, duration_seconds: 8, analysis_seconds: 8 })
  await page.route('**/api/patients/report-fixture/records/801/spectral-reports', route => {
    expect(route.request().postDataJSON()).toMatchObject({ analysis_seconds: 8, window_seconds: 4 })
    return route.fulfill({ status: 202, json: { id: 'report-801', state: 'ready', progress: 100, report: preview } })
  })
  const records = await openRecordList(page)
  const reportButton = records.getByRole('row').filter({ hasText: record.eeg_number }).getByRole('button', { name: '报告', exact: true })
  const clickedAt = await reportButton.evaluate(button => {
    button.addEventListener('click', () => performance.mark('report-click'), { once: true })
    return performance.now()
  })
  await reportButton.click()
  const dialog = page.getByRole('dialog', { name: '脑电定量频谱分析报告' })
  await expect(page.getByRole('progressbar', { name: '报告生成进度' })).toBeVisible()
  await expect(dialog).toHaveCount(0)
  await expect(dialog.getByText(reportNumber, { exact: true })).toBeVisible()
  const total = await page.evaluate(start => performance.now() - (performance.getEntriesByName('report-click')[0]?.startTime ?? start), clickedAt)
  expect(total).toBeGreaterThanOrEqual(1000)
})

test('报告状态请求超时后收起进度，只显示一条顶部提示', async ({ page }, info) => {
  await installReportOptions(page)
  await page.route('**/api/patients/report-fixture/records/801/spectral-reports', route => route.fulfill({
    status: 202, json: { id: 'report-timeout', state: 'pending', progress: 93 },
  }))
  await page.route('**/api/spectral-reports/report-timeout', route => {
    if (route.request().method() === 'DELETE') return route.fulfill({ status: 204 })
    // Leave the polling request pending so the client handles its own timeout.
  })
  const records = await openRecordList(page)
  await records.getByRole('row').filter({ hasText: record.eeg_number }).getByRole('button', { name: '报告', exact: true }).click()
  const message = page.locator('.el-message--error').filter({ hasText: '服务请求超时' })
  await expect(message).toBeVisible({ timeout: 14_000 })
  const report = page.getByRole('dialog', { name: '脑电定量频谱分析报告' })
  await expect(report).toHaveCount(0)
  await expect(page.getByRole('dialog', { name: '报告生成', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '重试', exact: true })).toHaveCount(0)
  await expect(records.getByRole('row').filter({ hasText: record.eeg_number }).getByRole('button', { name: '报告', exact: true })).toBeVisible()
  await expect(message).toHaveCount(1)
  await page.screenshot({ path: info.outputPath('report-timeout-message.png'), animations: 'disabled' })
})

test('创建报告尚未返回时关闭，服务端完成创建后再次清理', async ({ page }) => {
  await installReportOptions(page)
  let id = ''
  let created = false
  let earlyDeletes = 0
  let lateDeletes = 0
  let finishCreate = () => {}
  const createResponse = new Promise<void>(resolve => { finishCreate = resolve })
  await page.route('**/api/patients/report-fixture/records/801/spectral-reports', async route => {
    id = route.request().postDataJSON().request_id
    await createResponse
    created = true
    await route.fulfill({ status: 202, json: { id, state: 'pending' } }).catch(() => {})
  })
  await page.route('**/api/spectral-reports/*', route => {
    expect(route.request().method()).toBe('DELETE')
    expect(new URL(route.request().url()).pathname).toBe(`/api/spectral-reports/${id}`)
    if (created) lateDeletes++
    else earlyDeletes++
    return route.fulfill({ status: 204 })
  })
  const records = await openRecordList(page)
  await records.getByRole('row').filter({ hasText: record.eeg_number }).getByRole('button', { name: '报告', exact: true }).click()
  const mask = page.getByRole('dialog', { name: '报告生成' })
  try {
    await expect.poll(() => id).not.toBe('')
    await mask.getByRole('button', { name: '关闭', exact: true }).click()
    await expect(mask).not.toBeVisible()
    await expect.poll(() => earlyDeletes).toBe(1)
  } finally {
    finishCreate()
  }
  await expect.poll(() => lateDeletes).toBe(1)
})

test('从已保存的模拟检查生成图谱和真实 PDF', async ({ page }, info) => {
  await installRecordSavePicker(page)
  const artifactRequests: string[] = []
  page.on('request', request => {
    if (request.method() === 'POST' && /\/spectral-reports\/[^/]+\/pdf$/.test(new URL(request.url()).pathname)) {
      artifactRequests.push(request.url())
    }
  })
  const records = await openRecordList(page)
  const savedRecord = records.getByRole('row').filter({ hasText: /SIMPLAY-\d+-01/ })
  await savedRecord.getByRole('button', { name: '报告', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '脑电定量频谱分析报告' })
  await expect(dialog.getByText(/^EEG-QAR-\d{8}-\d{5,}$/)).toBeVisible({ timeout: 20_000 })
  await expect(dialog.getByRole('button', { name: '调整参数', exact: true })).toHaveCount(0)
  await expect(dialog.getByText('模拟采集', { exact: true })).toHaveCount(0)
  const chart = dialog.getByRole('img', { name: /多通道 PSD 功率谱曲线/ })
  await expect.poll(() => chart.evaluate(image => (image as HTMLImageElement).naturalWidth)).toBeGreaterThan(100)
  await page.setViewportSize({ width: 1920, height: 1080 })
  const panel = dialog.locator('.el-dialog')
  await panel.screenshot({ path: info.outputPath('spectral-report-preview.png'), animations: 'disabled' })
  const summary = dialog.getByRole('heading', { name: /三、频段功率与比值指标汇总/ })
  await summary.evaluate(element => element.scrollIntoView({ block: 'start' }))
  for (const name of ['前额区(Frontal)', '颞区(Temporal)', '中央区(Central)', '顶枕区(Parietal-Occipital)']) {
    await expect(dialog.getByRole('cell', { name, exact: true })).toBeVisible()
  }
  await panel.screenshot({ path: info.outputPath('spectral-report-tables.png'), animations: 'disabled' })
  await dialog.getByRole('textbox', { name: '报告医师' }).scrollIntoViewIfNeeded()
  const signatureRow = dialog.locator('.report-signature-meta')
  const centers = await signatureRow.evaluate(row => Array.from(
    row.querySelectorAll('label, input, :scope > span'),
    item => {
      const { top, height } = item.getBoundingClientRect()
      return top + height / 2
    },
  ))
  expect(centers).toHaveLength(3)
  expect(Math.max(...centers) - Math.min(...centers)).toBeLessThan(1)
  await signatureRow.screenshot({ path: info.outputPath('spectral-report-signature-row.png'), animations: 'disabled' })
  await panel.screenshot({ path: info.outputPath('spectral-report-signature.png'), animations: 'disabled' })
  await dialog.getByRole('heading', { name: /六、10-10 导联脑电地形图/ }).scrollIntoViewIfNeeded()
  await dialog.screenshot({ path: info.outputPath('spectral-report-topography.png'), animations: 'disabled' })
  await page.setViewportSize({ width: 580, height: 650 })
  await dialog.getByRole('textbox', { name: '批注', exact: true }).fill('测试批注')
  await dialog.getByRole('textbox', { name: '报告医师' }).fill('测试医师')
  await dialog.screenshot({ path: info.outputPath('spectral-report-signature-narrow.png'), animations: 'disabled' })
  const previewResponse = page.waitForResponse(response => /\/pdf\/[^/]+\/download$/.test(new URL(response.url()).pathname))
  await dialog.getByRole('button', { name: '预览 PDF', exact: true }).click()
  const previewBytes = await (await previewResponse).body()
  const pdfDialog = page.getByRole('dialog', { name: 'PDF 预览', exact: true })
  await expect(pdfDialog.getByRole('img', { name: 'PDF 第 3 页', exact: true })).toBeVisible()
  await pdfDialog.getByRole('img', { name: 'PDF 第 1 页', exact: true }).scrollIntoViewIfNeeded()
  await pdfDialog.screenshot({ path: info.outputPath('spectral-report-pdf-preview.png'), animations: 'disabled' })
  await pdfDialog.getByRole('button', { name: '导出 PDF', exact: true }).click()
  await expect(page.getByText('报告已保存', { exact: true })).toBeVisible({ timeout: 15_000 })
  const signature = await page.evaluate(() => {
    const file = (window as any).recordSaveTest.files[0]
    return { name: file.name, header: String.fromCharCode(...file.bytes.slice(0, 5)) }
  })
  expect(signature).toEqual({ name: expect.stringMatching(/^EEG-QAR-\d{8}-\d{5,}\.pdf$/), header: '%PDF-' })
  const exportedBytes = await page.evaluate(() => (window as any).recordSaveTest.files[0].bytes)
  expect(Buffer.from(exportedBytes)).toEqual(previewBytes)
  expect(artifactRequests).toHaveLength(1)
  await pdfDialog.getByRole('button', { name: '返回报告', exact: true }).click()
  await expect(dialog.getByRole('textbox', { name: '报告医师' })).toHaveValue('测试医师')
})
