import { expect, test } from '@playwright/test'

for (const width of [1440, 520]) {
  test(`${width}px 登录页显示关闭按钮，隐藏 test 入口和服务图标`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/#/login')
    await expect(page.getByRole('heading', { name: '登录工作站' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'test', exact: true })).toHaveCount(0)
    await expect(page.getByRole('img', { name: /本地服务/ })).toHaveCount(0)
    await expect(page.getByRole('button', { name: '关闭窗口', exact: true })).toBeVisible()
    await page.screenshot({ path: info.outputPath(`login-without-test-${width}.png`), animations: 'disabled' })
  })
}
for (const path of ['/window-test', '/acquisition', '/child-windows']) {
  test(`已登录访问移除的 ${path} 路径回到登录页`, async ({ page }) => {
    await page.goto('/#/login')
    await page.getByLabel('账号', { exact: true }).fill('demo')
    await page.getByLabel('密码', { exact: true }).fill('Demo123456')
    await page.getByRole('button', { name: '登录工作站' }).click()
    await expect(page).toHaveURL(/workstation/)
    await page.goto(`/#${path}`)
    await expect(page).toHaveURL(/#\/login$/)
    await expect(page.getByRole('heading', { name: '登录工作站' })).toBeVisible()
  })
}
