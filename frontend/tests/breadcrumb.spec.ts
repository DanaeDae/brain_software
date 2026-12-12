import { expect, test } from '@playwright/test'

for (const width of [1280, 390]) {
  test(`${width}px 面包屑字体、对齐及导航切换保持一致`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 800 })
    await page.goto('/#/login')
    await page.getByLabel('账号', { exact: true }).fill('demo')
    await page.getByLabel('密码', { exact: true }).fill('Demo123456')
    await page.getByRole('button', { name: '登录工作站' }).click()
    await expect(page).toHaveURL(/workstation/)
    const header = page.getByRole('banner', { name: '顶部操作栏' })
    const breadcrumb = header.locator('.flow-breadcrumb')
    await expect(breadcrumb).toContainText('工作站')
    await expect(breadcrumb).toContainText('数据采集')
    const assertTypography = async () => {
      await expect(breadcrumb.getByRole('link')).toHaveCount(0)
      await expect(breadcrumb.getByRole('button')).toHaveCount(0)
      const separator = breadcrumb.locator('.breadcrumb-separator')
      await expect(separator).toHaveText(['/'])
      await expect(separator).toHaveCSS('color', 'rgb(255, 255, 255)')
      const metrics = await breadcrumb.evaluate(root => {
        const home = root.querySelector('.breadcrumb-label:not([aria-current="page"])')!
        const current = root.querySelector('.breadcrumb-label[aria-current="page"]')!
        const separator = root.querySelector('.breadcrumb-separator')!
        const measure = (el: Element) => {
          const style = getComputedStyle(el), rect = el.getBoundingClientRect()
          return { family: style.fontFamily, size: style.fontSize, weight: style.fontWeight, line: style.lineHeight, color: style.color, center: rect.y + rect.height / 2 }
        }
        return { home: measure(home), current: measure(current), separator: measure(separator) }
      })
      expect(metrics.home.size).toBe('18px')
      expect(metrics.home.line).toBe('28px')
      expect(metrics.home.weight).toBe('400')
      expect(metrics.home.color).toBe('rgba(255, 255, 255, 0.5)')
      expect(metrics.current).toEqual({ ...metrics.home, weight: '700', color: 'rgb(255, 255, 255)' })
      expect(metrics.separator.size).toBe(metrics.home.size)
      expect(Math.abs(metrics.separator.center - metrics.home.center)).toBeLessThanOrEqual(1)
    }
    await assertTypography()
    await breadcrumb.screenshot({ path: info.outputPath(`acquisition-breadcrumb-${width}.png`) })
    await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
    await expect(page).toHaveURL(/#\/workstation\/data-management$/)
    await expect(breadcrumb).toContainText('数据管理')
    await assertTypography()
    await breadcrumb.screenshot({ path: info.outputPath(`management-breadcrumb-${width}.png`) })
    await page.reload()
    await expect(breadcrumb).toContainText('数据管理')
    await page.goto('/#/data-management?source=bookmark')
    await expect(page).toHaveURL(/#\/workstation\/data-management\?source=bookmark$/)
    await expect(breadcrumb).toContainText('数据管理')
    await assertTypography()
    for (const name of ['工作站', '数据管理']) await breadcrumb.getByText(name, { exact: true }).click()
    await expect(page).toHaveURL(/#\/workstation\/data-management\?source=bookmark$/)
  })
}
