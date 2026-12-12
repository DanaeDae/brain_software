import { expect, test, type Page } from '@playwright/test'
import { inflateRawSync } from 'node:zlib'
import type { RecordPage } from '../src/types/patients'
import { installRecordSavePicker } from './fixtures/record-save-picker'

const record = { id: 701, patient_id: 'export-fixture', patient_name: '导出患者', source_type: 'ab32_test',
  device_name: 'AB_EEG_9F817360', eeg_number: 'AB32-TEST-d805004a-c274-468e-9352-00621e7b0968', recorded_at: 1792710000,
  duration_seconds: 2, channel_count: 16, sample_rate: 500, filename: 'internal.zip', size_bytes: 4096, available: true }
const second = { ...record, id: 702, eeg_number: 'AB32-TEST-SECOND' }

test.beforeEach(async ({ page }) => {
  await installRecordSavePicker(page)
  await page.addInitScript(() => {
    Object.assign(window, { directoryPickerCalls: 0 })
    Object.defineProperty(window, 'showDirectoryPicker', { configurable: true, value: async () => {
      (window as any).directoryPickerCalls++
      throw new Error('Directory selection must not be used')
    } })
  })
})
async function login(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation/)
}
async function fixture(page: Page, records = [record, second]) {
  await page.route('**/api/patients/records?*', route => route.fulfill({ json: { items: records, total: records.length, page: 1, page_size: 20 } }))
  await login(page)
  await page.goto('/#/workstation/data-management')
}
async function choose(page: Page, all = false) {
  if (all) await page.getByRole('checkbox', { name: '选择本页全部检查', exact: true }).locator('..').click()
  else await page.getByRole('checkbox', { name: `选择检查 ${record.eeg_number}`, exact: true }).locator('..').click()
  await page.getByRole('button', { name: '导出', exact: true }).click()
  return page.getByRole('dialog', { name: '数据导出', exact: true })
}
async function jobs(page: Page, options: { pending?: boolean; failed?: boolean } = {}) {
  const state = { created: [] as { ids: number[]; format: string; key: string }[], discarded: [] as string[], pending: !!options.pending }
  const view = (batch: boolean) => ({ job_id: batch ? 'batch-job' : 'job-701', record_id: 701,
    record_count: batch ? 2 : 1, completed_count: state.pending ? 0 : options.failed ? 1 : batch ? 2 : 1, current_record_id: 701,
    format: state.created.at(-1)?.format || 'edf',
    state: options.failed ? 'failed' : state.pending ? 'writing' : 'ready', stage: state.pending ? 'writing' : null,
    progress: state.pending ? .5 : options.failed ? .6 : 1, filename: batch ? 'server-batch.zip' : 'server-file.edf', warnings: [],
    ...(options.failed ? { error: { code: 'export_failed', message: '生成文件失败，请重试' } } : {}) })
  await page.route('**/api/patients/export-fixture/records/*/exports', route => {
    const body = route.request().postDataJSON()
    state.created.push({ ids: [Number(new URL(route.request().url()).pathname.split('/').at(-2))], format: body.format, key: body.request_key })
    return route.fulfill({ status: 202, json: view(false) })
  })
  await page.route('**/api/exports/batch', route => {
    const body = route.request().postDataJSON()
    expect(body.records).toEqual([{ patient_id: 'export-fixture', record_id: 701 }, { patient_id: 'export-fixture', record_id: 702 }])
    state.created.push({ ids: body.records.map((item: any) => item.record_id), format: body.format, key: body.request_key })
    return route.fulfill({ status: 202, json: view(true) })
  })
  await page.route(/\/api\/exports\/(?:batch-job|job-701)$/, route => {
    const name = new URL(route.request().url()).pathname.split('/').pop()!
    if (route.request().method() === 'DELETE') { state.discarded.push(name); return route.fulfill({ json: { ...view(name === 'batch-job'), state: 'cancelled' } }) }
    return route.fulfill({ json: view(name === 'batch-job') })
  })
  await page.route('**/api/exports/*/download', route => route.fulfill({
    body: route.request().url().includes('batch-job') ? Buffer.from([80, 75, 3, 4, 0, 0]) : Buffer.from('0       EEG'),
    contentType: 'application/octet-stream',
  }))
  return state
}

test('筛选区操作、复选框多选与高亮，查询后清空选择', async ({ page }, info) => {
  await fixture(page)
  const region = page.getByRole('region', { name: '历史检查', exact: true })
  const filters = page.getByRole('search', { name: '历史检查筛选' })
  const remove = filters.getByRole('button', { name: '删除记录', exact: true })
  const exportButton = filters.getByRole('button', { name: '导出', exact: true })
  await expect(remove).toBeDisabled()
  await expect(exportButton).toBeDisabled()
  const first = region.getByRole('row').filter({ hasText: record.eeg_number })
  await expect(first.getByRole('button')).toHaveText(['回放', '报告'])
  await first.getByRole('checkbox').locator('..').click()
  await expect(first).toHaveClass(/selected/)
  await expect(remove).toHaveText('删除记录（1）')
  await region.getByRole('checkbox', { name: `选择检查 ${second.eeg_number}`, exact: true }).locator('..').click()
  await expect(remove).toHaveText('删除记录（2）')
  await expect(exportButton).toHaveText('导出（2）')
  await expect(exportButton).toBeEnabled()
  expect((await remove.boundingBox())!.x).toBeGreaterThan((await filters.getByRole('group', { name: '日期范围' }).boundingBox())!.x)
  await page.screenshot({ path: info.outputPath('history-selected.png'), animations: 'disabled' })
  await filters.getByRole('searchbox').fill(record.eeg_number)
  await expect(first.getByRole('checkbox')).not.toBeChecked()
})

test('格式卡片可键盘选择，窄屏按钮可达，取消另存为不创建任务', async ({ page }, info) => {
  const state = await jobs(page); await fixture(page)
  const dialog = await choose(page)
  await expect(dialog.getByText('16 位 · 兼容常用脑电分析软件', { exact: true })).toBeVisible()
  await expect(dialog.getByText('24 位 · 保留更高的采样幅值精度', { exact: true })).toBeVisible()
  await expect(dialog.locator('.client-dialog')).toHaveCSS('width', '640px')
  await expect(dialog.locator('.record-format-cover')).toHaveCount(2)
  await expect(dialog.getByRole('button', { name: '导出', exact: true })).toHaveCSS('height', '32px')
  await expect(dialog.getByRole('radio', { name: /EDF/ })).toBeChecked()
  await dialog.getByRole('radio', { name: /EDF/ }).focus()
  await page.keyboard.press('ArrowRight')
  await expect(dialog.getByRole('radio', { name: /BDF/ })).toBeChecked()
  await page.screenshot({ path: info.outputPath('save-as-format-cards.png'), animations: 'disabled' })
  await page.setViewportSize({ width: 375, height: 667 })
  await expect(dialog.getByRole('button', { name: '导出', exact: true })).toBeInViewport()
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  await page.screenshot({ path: info.outputPath('save-as-format-narrow.png'), animations: 'disabled' })
  await page.evaluate(() => { (window as any).recordSaveTest.cancel = true })
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  await expect(dialog.getByRole('button', { name: '导出', exact: true })).toBeEnabled()
  expect(state.created).toEqual([])
  expect(await page.evaluate(() => (window as any).recordSaveTest.calls)).toEqual([{ suggestedName: `${record.eeg_number}.bdf`, active: true }])
  expect(await page.evaluate(() => (window as any).directoryPickerCalls)).toBe(0)
  expect(await page.evaluate(() => (window as any).recordSaveTest.startIns)).toEqual(['downloads'])
})

test('另存为等待期间可以关闭，迟到的保存位置会释放', async ({ page }, info) => {
  const state = await jobs(page)
  await page.addInitScript(() => {
    const pending = { finish: () => {}, calls: 0, saves: 0, released: [] as string[] }
    const bridge = {
      chooseRecordingFile: () => new Promise(resolve => {
        pending.calls++
        pending.finish = () => resolve({ status: 'selected', saveId: 'late-selection' })
      }),
      saveRecordingToFile: async () => { pending.saves++; return { status: 'saved' } },
      releaseRecordingFile: async (id: string) => { pending.released.push(id) },
    }
    Object.assign(window, { eegSystem: bridge, pendingSavePicker: pending })
  })
  await fixture(page)
  const dialog = await choose(page)
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  await expect.poll(() => page.evaluate(() => (window as any).pendingSavePicker.calls)).toBe(1)
  const close = dialog.locator('.client-dialog-header').getByRole('button', { name: '关闭', exact: true })
  await expect(close).toBeEnabled()
  await dialog.screenshot({ path: info.outputPath('export-close-while-selecting.png'), animations: 'disabled' })
  await close.click()
  await expect(dialog).toBeHidden()
  await page.evaluate(() => (window as any).pendingSavePicker.finish())
  await expect.poll(() => page.evaluate(() => (window as any).pendingSavePicker.released)).toEqual(['late-selection'])
  expect(await page.evaluate(() => (window as any).pendingSavePicker.saves)).toBe(0)
  expect(state.created).toEqual([])
})

test('批量只有一次 ZIP 另存为和一个任务，独立进度后自动关闭并 Message', async ({ page }, info) => {
  const state = await jobs(page, { pending: true }); await fixture(page)
  const dialog = await choose(page, true)
  await dialog.getByRole('radio', { name: /BDF/ }).locator('..').click()
  await page.screenshot({ path: info.outputPath('zip-format-cards.png'), animations: 'disabled' })
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  await expect(dialog).toBeHidden()
  const progress = page.getByRole('dialog', { name: '正在导出检查数据', exact: true })
  const bar = progress.getByRole('progressbar', { name: '导出进度' })
  await expect(bar).toHaveAttribute('aria-valuenow', '50')
  await expect(progress.locator('.el-dialog')).toHaveCSS('width', '400px')
  await expect(bar).toHaveText('50%')
  const arrow = progress.locator('.task-progress-overlay')
  await expect(arrow).toHaveCSS('animation-duration', '2s, 2s')
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(arrow).toHaveCSS('animation-name', 'none')
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await expect(progress).not.toContainText(/生成标准文件|已生成|当前检查/)
  await expect(progress).not.toContainText(record.eeg_number)
  await page.setViewportSize({ width: 1367, height: 914 })
  await expect(progress.locator('..')).not.toHaveClass(/dialog-fade-enter-active/)
  await arrow.evaluate(element => {
    for (const animation of element.getAnimations()) {
      animation.pause()
      animation.currentTime = 500
    }
  })
  await progress.locator('.el-dialog').screenshot({ path: info.outputPath('zip-export-progress.png') })
  await page.setViewportSize({ width: 375, height: 667 })
  await expect(progress.getByRole('button', { name: '取消导出' })).toBeInViewport()
  await expect(bar).toBeInViewport({ ratio: 1 })
  await progress.locator('.el-dialog').screenshot({ path: info.outputPath('zip-export-progress-narrow.png'), animations: 'disabled' })
  await page.setViewportSize({ width: 1280, height: 720 })
  state.pending = false
  await expect(page.locator('.el-message--success')).toContainText('文件导出成功')
  await expect(progress).toBeHidden()
  const saved = await page.evaluate(() => (window as any).recordSaveTest)
  expect(saved.calls).toHaveLength(1)
  expect(saved.calls[0].suggestedName).toMatch(/^EEG-export-\d{8}-\d{6}\.zip$/)
  expect(saved.calls[0].active).toBe(true)
  expect(saved.files).toHaveLength(1)
  expect(Buffer.from(saved.files[0].bytes).subarray(0, 4)).toEqual(Buffer.from([80, 75, 3, 4]))
  expect(state.created.map(item => item.ids)).toEqual([[701, 702]])
  expect(state.created[0].format).toBe('bdf')
  await expect.poll(() => state.discarded).toEqual(['batch-job'])
  expect(await page.evaluate(() => (window as any).directoryPickerCalls)).toBe(0)
  await page.screenshot({ path: info.outputPath('zip-export-success.png'), animations: 'disabled' })
})

for (const format of ['edf', 'bdf']) test(`单条 ${format.toUpperCase()} 另存为单个文件，保留用户指定名称`, async ({ page }) => {
  const state = await jobs(page); await fixture(page)
  await page.evaluate(() => { (window as any).recordSaveTest.selectedName = '用户选择的文件.edf' })
  const dialog = await choose(page)
  await dialog.getByRole('radio', { name: new RegExp(format.toUpperCase()) }).locator('..').click()
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  await expect(page.locator('.el-message--success')).toContainText('文件导出成功')
  const saved = await page.evaluate(() => (window as any).recordSaveTest)
  expect(saved.calls).toEqual([{ suggestedName: `${record.eeg_number}.${format}`, active: true }])
  expect(saved.files.map((file: any) => file.name)).toEqual(['用户选择的文件.edf'])
  expect(state.created[0].ids).toEqual([701])
  expect(state.created[0].format).toBe(format)
  expect(await page.evaluate(() => (window as any).directoryPickerCalls)).toBe(0)
})

test('不支持文件另存为时明确提示，不回退到目录或自动下载', async ({ page }) => {
  const state = await jobs(page); await fixture(page)
  await page.evaluate(() => { Object.defineProperty(window, 'showSaveFilePicker', { value: undefined, configurable: true }) })
  const dialog = await choose(page)
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  await expect(page.locator('.el-message--error')).toContainText('当前环境无法选择保存位置')
  expect(state.created).toEqual([])
  expect(await page.evaluate(() => (window as any).directoryPickerCalls)).toBe(0)
})

test('取消批量进度清理任务，不保存部分 ZIP', async ({ page }) => {
  const state = await jobs(page, { pending: true }); await fixture(page)
  const dialog = await choose(page, true)
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  const progress = page.getByRole('dialog', { name: '正在导出检查数据', exact: true })
  await expect(progress.getByRole('progressbar')).toBeVisible()
  await progress.getByRole('button', { name: '取消导出', exact: true }).click()
  await expect(progress).toBeHidden()
  await expect.poll(() => state.discarded).toEqual(['batch-job'])
  expect(await page.evaluate(() => (window as any).recordSaveTest.files)).toEqual([])
  await expect(page.locator('.el-message--success')).toHaveCount(0)
})

test('批量生成中失败不写入部分归档，也不提示成功', async ({ page }, info) => {
  const state = await jobs(page, { failed: true }); await fixture(page)
  const dialog = await choose(page, true)
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  const progress = page.getByRole('dialog', { name: '正在导出检查数据', exact: true })
  await expect(progress).toBeVisible()
  await expect(page.locator('.el-message--error')).toContainText('生成文件失败')
  expect(await page.evaluate(() => (window as any).recordSaveTest.files)).toEqual([])
  await expect(page.locator('.el-message--success')).toHaveCount(0)
  await expect.poll(() => state.discarded).toEqual(['batch-job'])
  await page.screenshot({ path: info.outputPath('zip-export-failure.png'), animations: 'disabled' })
})

test('另存为写入失败不报告成功，清理结果并 abort 写入', async ({ page }) => {
  const state = await jobs(page); await fixture(page)
  await page.evaluate(() => { (window as any).recordSaveTest.failWrite = true })
  const dialog = await choose(page, true)
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  await expect(page.locator('.el-message--error')).toContainText('保存失败')
  expect(await page.evaluate(() => (window as any).recordSaveTest.files)).toEqual([])
  expect(await page.evaluate(() => (window as any).recordSaveTest.aborted)).toBe(1)
  await expect.poll(() => state.discarded).toEqual(['batch-job'])
  await expect(page.locator('.el-message--success')).toHaveCount(0)
})

test('原生单条和批量均先选择文件，保存后释放一次性能力', async ({ page }) => {
  await page.addInitScript(() => {
    const state = { chosen: [] as string[], saved: [] as unknown[], released: [] as string[] }
    Object.assign(window, { nativeFileTest: state, eegSystem: {
      chooseRecordingFile: async (filename: string) => { state.chosen.push(filename); return { status: 'selected', saveId: 'opaque-file' } },
      saveRecordingToFile: async (options: { filename: string }) => { state.saved.push(options); return { status: 'saved', filename: '用户所选.zip' } },
      releaseRecordingFile: async (id: string) => { state.released.push(id) },
    } })
  })
  await jobs(page); await fixture(page)
  const dialog = await choose(page, true)
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  await expect(page.locator('.el-message--success')).toContainText('文件导出成功')
  const state = await page.evaluate(() => (window as any).nativeFileTest)
  expect(state.chosen).toHaveLength(1)
  expect(state.chosen[0]).toMatch(/\.zip$/)
  expect(state.saved).toEqual([{ saveId: 'opaque-file', url: '/api/exports/batch-job/download', filename: state.chosen[0] }])
  expect(state.released).toEqual(['opaque-file'])
  expect(await page.evaluate(() => (window as any).recordSaveTest.calls)).toEqual([])
})

function archiveFiles(bytes: number[]): { name: string; data: Buffer }[] {
  const zip = Buffer.from(bytes)
  const end = zip.lastIndexOf(Buffer.from([80, 75, 5, 6]))
  expect(end).toBeGreaterThan(0)
  const count = zip.readUInt16LE(end + 10)
  let cursor = zip.readUInt32LE(end + 16)
  return Array.from({ length: count }, () => {
    expect(zip.readUInt32LE(cursor)).toBe(0x02014b50)
    const method = zip.readUInt16LE(cursor + 10), size = zip.readUInt32LE(cursor + 20)
    const nameLength = zip.readUInt16LE(cursor + 28), extra = zip.readUInt16LE(cursor + 30), comment = zip.readUInt16LE(cursor + 32)
    const name = zip.subarray(cursor + 46, cursor + 46 + nameLength).toString('utf8')
    const local = zip.readUInt32LE(cursor + 42)
    const offset = local + 30 + zip.readUInt16LE(local + 26) + zip.readUInt16LE(local + 28)
    const encoded = zip.subarray(offset, offset + size)
    cursor += 46 + nameLength + extra + comment
    expect([0, 8]).toContain(method)
    return { name, data: method === 8 ? inflateRawSync(encoded) : encoded }
  })
}

test('历史模拟记录可导出单条 EDF/BDF 与批量 ZIP，文件头保留来源', async ({ page }) => {
  test.setTimeout(120_000)
  await login(page)
  const { id: ownerId } = await (await page.request.get('/api/auth/me')).json()
  const prefix = `SIMPLAY-${ownerId}-`
  const response = await page.request.get('/api/patients/records', { params: { eeg_number: prefix } })
  await expect(response).toBeOK()
  const records: RecordPage = await response.json()
  expect(records.items).toHaveLength(3)
  const [first, second] = ['01', '02'].map(suffix => records.items.find(item => item.eeg_number === prefix + suffix)!)
  expect([first, second].map(item => item.source_type)).toEqual(['synthetic', 'synthetic'])
  await page.goto('/#/workstation/data-management')
  await page.getByRole('searchbox', { name: '检查号或患者姓名', exact: true }).fill(prefix)
  await expect(page.getByRole('checkbox', { name: /^选择检查 / })).toHaveCount(3)
  await expect(page.getByRole('region', { name: '历史检查', exact: true }).getByText('模拟采集', { exact: true })).toHaveCount(0)
  for (const format of ['edf', 'bdf']) {
    for (const batch of [false, true]) {
      for (const item of [first, second]) {
        const box = page.getByRole('checkbox', { name: `选择检查 ${item.eeg_number}`, exact: true })
        if (await box.isChecked() !== (batch || item === first)) await box.locator('..').click()
      }
      await page.getByRole('button', { name: '导出', exact: true }).click()
      const dialog = page.getByRole('dialog', { name: '数据导出', exact: true })
      await dialog.getByRole('radio', { name: new RegExp(format.toUpperCase()) }).locator('..').click()
      const before = await page.evaluate(() => (window as any).recordSaveTest.files.length)
      const exported = page.waitForResponse(response => response.request().method() === 'POST' && (batch ? response.url().endsWith('/exports/batch') : response.url().endsWith('/exports')))
      await dialog.getByRole('button', { name: '导出', exact: true }).click()
      const job = await (await exported).json()
      await expect.poll(() => page.evaluate(() => (window as any).recordSaveTest.files.length), { timeout: 30000 }).toBe(before + 1)
      await expect(page.getByRole('dialog', { name: '正在导出检查数据' })).toBeHidden()
      const file = await page.evaluate(() => (window as any).recordSaveTest.files.at(-1))
      const files = batch ? archiveFiles(file.bytes) : [{ name: file.name, data: Buffer.from(file.bytes) }]
      expect(files).toHaveLength(batch ? 2 : 1)
      expect(file.name).toMatch(new RegExp(`\\.${batch ? 'zip' : format}$`))
      const selected = batch ? [first, second] : [first]
      const expectedFiles = new Map(selected.map(item => [`${item.eeg_number}.${format}`, item.id]))
      expect(files.map(item => item.name).sort()).toEqual([...expectedFiles.keys()].sort())
      for (const item of files) {
        expect(item.data.subarray(88, 168).toString('ascii')).toContain(`EXAM${expectedFiles.get(item.name)}`)
        expect(item.data.subarray(88, 168).toString('ascii')).toContain('SYNTHETIC')
        expect(item.data.subarray(0, 8)).toEqual(format === 'edf' ? Buffer.from('0       ') : Buffer.from([255, 66, 73, 79, 83, 69, 77, 73]))
      }
      await expect.poll(async () => (await page.request.get(`/api/exports/${job.job_id}`)).status()).toBe(404)
    }
  }
  const saved = await page.evaluate(() => (window as any).recordSaveTest)
  expect(saved.calls).toHaveLength(4)
  expect(saved.calls.every((call: any) => call.active)).toBe(true)
  expect(await page.evaluate(() => (window as any).directoryPickerCalls)).toBe(0)
})

test('生成期间短暂忙碌重试复用请求键', async ({ page }) => {
  const state = await jobs(page)
  const performance: Record<string, unknown>[] = []
  await page.route('**/api/diagnostics/performance', async route => {
    performance.push(route.request().postDataJSON())
    await route.fulfill({ status: 204 })
  })
  const keys: string[] = []
  await page.route('**/api/exports/batch', route => {
    keys.push(route.request().postDataJSON().request_key)
    if (keys.length === 1) return route.fulfill({ status: 409, json: { detail: '已有文件正在导出，请稍后重试' } })
    return route.fallback()
  })
  await fixture(page)
  const dialog = await choose(page, true)
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  await expect(page.locator('.el-message--success')).toContainText('文件导出成功')
  expect(keys).toHaveLength(2)
  expect(keys[0]).toBe(keys[1])
  expect(state.created).toHaveLength(1)
  await expect.poll(() => performance).toEqual([{
    operation: 'export_admission', elapsed_ms: expect.any(Number), retry_count: 1, outcome: 'accepted',
  }])
})

test('保存结束时身份改变则丢弃当前文件，不写入 ZIP', async ({ page }) => {
  const state = await jobs(page); await fixture(page)
  const dialog = await choose(page, true)
  await page.route('**/api/auth/me', route => route.fulfill({ json: { id: 987654 } }))
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  const progress = page.getByRole('dialog', { name: '正在导出检查数据', exact: true })
  await expect(progress).toBeVisible()
  await expect(page.locator('.el-message--error')).toContainText('登录状态已变化')
  expect(state.created).toHaveLength(1)
  expect(await page.evaluate(() => (window as any).recordSaveTest.files)).toEqual([])
  await expect(page.locator('.el-message--success')).toHaveCount(0)
})

test('创建响应晚于进度取消时仍清理，不保存文件', async ({ page }) => {
  let resolve!: () => void
  const pending = new Promise<void>(done => { resolve = done })
  const state = await jobs(page)
  await page.route('**/api/exports/batch', async route => { await pending; return route.fallback() })
  await fixture(page)
  const dialog = await choose(page, true)
  const created = page.waitForRequest(request => request.url().endsWith('/exports/batch') && request.method() === 'POST')
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  await created
  await page.getByRole('dialog', { name: '正在导出检查数据' }).getByRole('button', { name: '取消导出' }).click()
  resolve()
  await expect.poll(() => state.discarded).toEqual(['batch-job'])
  expect(await page.evaluate(() => (window as any).recordSaveTest.files)).toEqual([])
})
