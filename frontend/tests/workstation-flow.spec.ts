import { expect, test } from '@playwright/test'

test('旧工作站步骤地址兼容跳转到数据采集，保留登录保护', async ({ page }) => {
  await page.goto('/#/workstation/devices')
  await expect(page).toHaveURL(/#\/login$/)
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  for (const step of ['patients', 'devices', 'impedance', 'monitor', 'replay']) {
    await page.goto(`/#/workstation/${step}`)
    await expect(page).toHaveURL(/workstation\/patients$/)
    await expect(page.getByRole('main', { name: '数据采集', exact: true })).toBeVisible()
    await expect(page.getByRole('region', { name: '采集参数设置' })).toBeVisible()
    await expect(page.getByRole('navigation', { name: '检查流程', exact: true })).toHaveCount(0)
  }
})
