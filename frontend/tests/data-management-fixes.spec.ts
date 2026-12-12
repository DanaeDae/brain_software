import { expect, test, type Page } from '@playwright/test'
import { fileURLToPath } from 'node:url'

const row = { id: 701, patient_id: 'fixture', patient_name: '虚构患者', source_type: 'legacy', device_name: '模拟设备', eeg_number: 'TEST-001', recorded_at: 1793131200, ended_at: 1793134800, duration_seconds: 60, channel_count: 16, sample_rate: 250, filename: 'record.edf', size_bytes: 100, available: true }
async function login(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation/)
  await page.goto('/#/workstation/data-management')
}
function records(page: Page) { return page.route('**/api/patients/records?*', route => route.fulfill({ json: { items: [row], page: 1, page_size: 20, total: 1 } })) }

test('历史检查显示北京时间', async ({ page }) => {
  await records(page); await login(page)
  const table = page.getByRole('region', { name: '历史检查' })
  await expect(table.getByRole('row').filter({ hasText: '虚构患者' })).toContainText('2026-10-28')
  await expect(table).not.toContainText('1793131200')
  await page.screenshot({ path: fileURLToPath(new URL('../../.runtime/data-management-fixed.png', import.meta.url)), animations: 'disabled' })
})

test('旧记录可选择和删除，回放、报告与导出处于禁用状态', async ({ page }) => {
  await records(page)
  await login(page)
  const record = page.getByRole('row').filter({ hasText: 'TEST-001' })
  const selected = record.getByRole('checkbox', { name: '选择检查 TEST-001', exact: true })
  const toolbar = page.getByRole('search', { name: '历史检查筛选' })
  await expect(toolbar.getByRole('button', { name: '删除记录', exact: true })).toBeDisabled()
  await selected.locator('..').click()
  await expect(selected).toBeChecked()
  await expect(record).toHaveClass(/selected/)
  await expect(record.getByRole('button')).toHaveText(['回放', '报告'])
  for (const name of ['回放', '报告']) await expect(record.getByRole('button', { name, exact: true })).toBeDisabled()
  await expect(toolbar.getByRole('button', { name: '删除记录', exact: true })).toHaveText('删除记录（1）')
  await expect(toolbar.getByRole('button', { name: '导出', exact: true })).toBeDisabled()
})

test('记录加载期间展示加载状态，完成后恢复', async ({ page }) => {
  let release!: () => void
  const wait = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/patients/records?*', async route => { await wait; await route.fulfill({ json: { items: [row], page: 1, page_size: 20, total: 1 } }) })
  await login(page)
  const region = page.getByRole('region', { name: '历史检查' })
  await expect(region.locator('.el-loading-mask')).toBeVisible()
  await page.screenshot({ path: fileURLToPath(new URL('../../.runtime/data-management-loading.png', import.meta.url)), animations: 'disabled' })
  release()
  await expect(region.getByText('虚构患者')).toBeVisible()
  await expect(region.locator('.el-loading-mask')).toBeHidden()
})

test('确认删除末页最后一条检查后保留搜索条件并返回上一页', async ({ page }) => {
  let deleted = false
  await page.route('**/api/patients/records?*', route => {
    const params = new URL(route.request().url()).searchParams
    const currentPage = Number(params.get('page'))
    const matches = params.get('keyword') === 'TEST'
    const firstPage = { ...row, id: 702, eeg_number: matches ? 'TEST-002' : 'OTHER-002' }
    const items = currentPage === 1 ? [firstPage] : deleted ? [] : [{ ...row, available: false }]
    return route.fulfill({ json: { items, page: currentPage, page_size: 20, total: deleted ? 20 : 21 } })
  })
  await page.route('**/api/patients/fixture/records/701', route => {
    expect(route.request().method()).toBe('DELETE')
    deleted = true
    return route.fulfill({ status: 204 })
  })
  await login(page)
  const region = page.getByRole('region', { name: '历史检查' })
  const keyword = page.getByRole('searchbox', { name: '检查号或患者姓名' })
  await keyword.fill('TEST')
  await expect(region.getByText('TEST-002')).toBeVisible()
  await region.getByRole('button', { name: '下一页' }).click()
  const record = region.getByRole('row').filter({ hasText: 'TEST-001' })
  await expect(record).toBeVisible()
  await record.getByRole('checkbox').locator('..').click()
  const remove = page.getByRole('button', { name: '删除记录', exact: true })
  await expect(remove).toBeVisible()
  await remove.click()
  const dialog = page.getByRole('dialog', { name: '删除检查' })
  await expect(dialog).toContainText('TEST-001')
  await expect(dialog.locator('.client-dialog')).toHaveCSS('width', '400px')
  await expect(dialog.locator('.client-dialog')).toHaveCSS('height', '200px')
  await expect(dialog).not.toContainText('原始数据文件仍保存在本机')
  await page.screenshot({ path: fileURLToPath(new URL('../../.runtime/data-management-delete-confirmation.png', import.meta.url)), animations: 'disabled' })
  await dialog.getByRole('button', { name: '取消' }).click()
  await expect(dialog).toBeHidden()
  await expect(record).toBeVisible()
  expect(deleted).toBe(false)

  await remove.click()
  await dialog.getByRole('button', { name: '删除', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect(region).toBeVisible()
  await expect(region.locator('.el-pagination__total')).toHaveText('共 20 条')
  await expect(region.getByText('TEST-002')).toBeVisible()
  await expect(record).toHaveCount(0)
  await expect(region.getByRole('button', { name: '上一页' })).toBeDisabled()
  await page.screenshot({ path: fileURLToPath(new URL('../../.runtime/data-management-delete-success.png', import.meta.url)), animations: 'disabled' })
})

test('删除检查失败时保留记录和确认弹窗', async ({ page }) => {
  await records(page)
  await page.route('**/api/patients/fixture/records/701', route => route.fulfill({
    status: 409, json: { detail: '采集记录不存在' },
  }))
  await login(page)
  await page.setViewportSize({ width: 720, height: 900 })
  const record = page.getByRole('row').filter({ hasText: 'TEST-001' })
  await record.getByRole('checkbox').locator('..').click()
  const remove = page.getByRole('button', { name: '删除记录', exact: true })
  await expect(remove).toBeInViewport()
  await remove.click()
  const dialog = page.getByRole('dialog', { name: '删除检查' })
  const confirm = dialog.getByRole('button', { name: '删除', exact: true })
  await confirm.click()
  await expect(page.getByText('采集记录不存在', { exact: true })).toBeVisible()
  await expect(record).toBeVisible()
  await expect(confirm).toBeEnabled()
  await page.screenshot({ path: fileURLToPath(new URL('../../.runtime/data-management-delete-error.png', import.meta.url)), animations: 'disabled' })
})

test('批量删除失败后保留剩余记录，重试时跳过已删除记录', async ({ page }) => {
  const second = { ...row, id: 702, eeg_number: 'TEST-002' }
  const remaining = new Set([701, 702])
  const calls: number[] = []
  let rejectSecond = true
  await page.route('**/api/patients/records?*', route => {
    const items = [row, second].filter(item => remaining.has(item.id))
    return route.fulfill({ json: { items, page: 1, page_size: 20, total: items.length } })
  })
  await page.route('**/api/patients/fixture/records/*', route => {
    const id = Number(new URL(route.request().url()).pathname.split('/').at(-1))
    calls.push(id)
    if (id === 702 && rejectSecond) {
      rejectSecond = false
      return route.fulfill({ status: 409, json: { detail: '暂时无法删除' } })
    }
    remaining.delete(id)
    return route.fulfill({ status: 204 })
  })
  await login(page)
  await page.getByRole('checkbox', { name: '选择本页全部检查' }).locator('..').click()
  const remove = page.getByRole('button', { name: '删除记录', exact: true })
  await expect(remove).toHaveText('删除记录（2）')
  await remove.click()
  const dialog = page.getByRole('dialog', { name: '删除检查' })
  await expect(dialog).toContainText('2 条检查记录')
  const confirm = dialog.getByRole('button', { name: '删除', exact: true })
  await confirm.click()
  await expect(dialog).toContainText('TEST-002')
  await expect(page.getByText('已删除 1 条检查记录。剩余记录：暂时无法删除')).toBeVisible()
  await expect(page.getByRole('row').filter({ hasText: 'TEST-001' })).toHaveCount(0)
  await expect(page.getByRole('row').filter({ hasText: 'TEST-002' })).toBeVisible()
  await confirm.click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText('暂无数据', { exact: true })).toBeVisible()
  expect(calls).toEqual([701, 702, 702])
})
