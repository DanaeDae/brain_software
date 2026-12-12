import { expect, test, type Locator, type Page } from '@playwright/test'

const tabs = ['采集盒设置', '事件标记', '导联设置', '系统', '屏幕校准', '账号']

async function openSettings(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  return page.getByRole('dialog', { name: '系统设置', exact: true })
}

async function bodyFontIssues(panel: Locator) {
  return panel.evaluate(root => {
    const issues: { text: string; size: string; expected: string }[] = []
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
    while (walker.nextNode()) {
      const node = walker.currentNode
      const text = node.textContent?.trim()
      const el = node.parentElement
      if (!text || !el || el.closest('h1,h2,h3,h4,h5,h6,svg') || !el.getClientRects().length) continue
      const style = getComputedStyle(el)
      let expected = '14px'
      if (el.closest('.settings-disk-summary > div, .montage-card-count, .montage-card-badge')) expected = '12px'
      else if (el.closest('.montage-card-name')) expected = '16px'
      else if (el.closest('.settings-account-name')) expected = '18px'
      if (style.visibility !== 'hidden' && style.fontSize !== expected) issues.push({ text, size: style.fontSize, expected })
    }
    for (const input of root.querySelectorAll('input:not([type="checkbox"]):not([type="radio"]):not([type="range"]),textarea')) {
      const size = getComputedStyle(input).fontSize
      if (input.getClientRects().length && size !== '14px') issues.push({ text: input.getAttribute('aria-label') || input.id, size, expected: '14px' })
    }
    return issues
  })
}

for (const width of [1280, 390]) {
  test(`${width}px 系统设置全部分类保持正文、标题和辅助说明的字号层级`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 })
    const dialog = await openSettings(page)
    await expect(dialog.getByLabel('医院或机构名称', { exact: true })).toBeEnabled()
    if (width === 1280) await expect(dialog.getByRole('tablist').first()).toHaveCSS('width', '180px')
    const issues: Record<string, unknown> = {}
    for (const [index, name] of tabs.entries()) {
      // Select each category even when narrow tab navigation scrolls its label out of view.
      const tab = dialog.getByRole('tab', { name, exact: true })
      await expect(tab).toBeEnabled()
      await expect(tab).toHaveCSS('height', '56px')
      await tab.dispatchEvent('click')
      const panel = dialog.getByRole('tabpanel', { name, exact: true })
      await expect(panel).toBeVisible()
      if (name === '导联设置') await expect(panel.getByRole('button', { name: '新增方案', exact: true })).toBeEnabled()
      if (name === '屏幕校准') {
        await expect(panel.getByRole('spinbutton', { name: '标尺比例', exact: true })).toBeEnabled()
        await expect(panel.getByRole('heading', { name, exact: true })).toHaveCSS('justify-items', 'start')
      }
      if (name === '系统') {
        await expect(panel.locator('.system-information')).toHaveAttribute('aria-busy', 'false')
        await expect(panel.getByText('软件版本', { exact: true })).toBeVisible()
        const titleLeftEdges = await panel.locator('.app-section-title').evaluateAll(titles => titles.map(title => {
          const text = document.createRange()
          text.selectNodeContents(title)
          return text.getBoundingClientRect().left
        }))
        expect(titleLeftEdges).toHaveLength(4)
        expect(titleLeftEdges).toEqual(Array(4).fill(titleLeftEdges[0]))
      }
      const bodyIssues = await bodyFontIssues(panel)
      if (bodyIssues.length) issues[name] = bodyIssues
      for (const heading of await panel.locator('h3').all()) await expect(heading).toHaveCSS('font-size', '16px')
      await page.screenshot({ path: info.outputPath(`settings-font-${width}-${index + 1}.png`), animations: 'disabled' })
      if (name === '系统') {
        const versionInfo = panel.getByRole('region', { name: '版本信息', exact: true })
        const history = versionInfo.getByRole('heading', { name: '更新记录', exact: true })
        await history.scrollIntoViewIfNeeded()
        await expect(history).toBeInViewport()
        expect(await panel.locator('.settings-content').evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
        await page.screenshot({ path: info.outputPath(`settings-version-${width}.png`), animations: 'disabled' })
      }
    }
    expect(issues).toEqual({})
  })
}

test('顶部读取失败提示也使用14px正文', async ({ page }) => {
  await page.route('**/api/settings/institution', route => route.fulfill({ status: 503, json: { detail: 'unavailable' } }))
  await page.route('**/api/system/info', route => route.fulfill({ status: 503, json: { detail: 'unavailable' } }))
  const dialog = await openSettings(page)
  await expect(dialog.getByRole('button', { name: /重试/ })).toHaveCount(0)
  await expect(page.locator('.el-message--error .el-message__content').filter({ hasText: '版本信息暂不可用' })).toHaveCSS('font-size', '14px')
  expect(await bodyFontIssues(dialog.getByRole('tabpanel', { name: '系统', exact: true }))).toEqual([])
})
