import { expect, type Page } from '@playwright/test'

export async function enableDebugMode(page: Page) {
  await page.getByRole('button', { name: '脑电采集工作站', exact: true }).click({ clickCount: 10 })
  const dialog = page.getByRole('dialog', { name: '开启暗门调试模式' })
  const mode = dialog.getByRole('switch', { name: '调试暗门', exact: true })
  await mode.locator('..').click()
  await expect(mode).toHaveAttribute('aria-checked', 'true')
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(dialog).toBeHidden()
}
