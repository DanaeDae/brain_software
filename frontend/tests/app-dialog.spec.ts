import { expect, test, type Locator } from '@playwright/test'

async function expectCloseIconCentered(dialog: Locator) {
  const close = dialog.getByRole('button', { name: '关闭', exact: true })
  await expect(close.locator(':scope > span')).toHaveCount(0)
  const offset = await close.evaluate(button => {
    const bounds = button.getBoundingClientRect()
    const icon = button.querySelector('svg')!.getBoundingClientRect()
    return {
      x: icon.x + icon.width / 2 - bounds.x - bounds.width / 2,
      y: icon.y + icon.height / 2 - bounds.y - bounds.height / 2,
    }
  })
  expect(Math.abs(offset.x)).toBeLessThan(0.5)
  expect(Math.abs(offset.y)).toBeLessThan(0.5)
}

test('通用弹窗独立使用时内容、操作区和关闭状态符合规范', async ({ page }, info) => {
  await page.goto('/tests/fixtures/app-dialog.html')
  const dialog = page.getByRole('dialog', { name: '独立通用弹窗' })
  await expect(dialog).toBeVisible()
  await expect(dialog.locator('.client-dialog')).toHaveCSS('border-radius', '12px')
  await expect(dialog.locator('.client-dialog-header h2')).toHaveCSS('font-size', '18px')
  await expect(dialog.locator('.app-dialog-content')).toHaveCSS('padding', '12px 0px')
  await expect(dialog.locator('form')).toHaveCSS('margin-top', '0px')
  await expect(dialog.getByRole('button', { name: '说明' })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '保存' })).toBeVisible()
  await expectCloseIconCentered(dialog)
  await page.screenshot({ path: info.outputPath('standalone-dialog.png'), animations: 'disabled' })
  await page.getByRole('button', { name: '切换忙碌' }).dispatchEvent('click')
  await expect(dialog.getByRole('button', { name: '关闭' })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  await page.getByRole('button', { name: '切换忙碌' }).dispatchEvent('click')
  await dialog.getByRole('button', { name: '关闭' }).click()
  await expect(dialog).toBeHidden()
})

test('通用弹窗在窄屏和长内容下保留操作入口', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 500 })
  await page.goto('/tests/fixtures/app-dialog.html?long')
  const dialog = page.getByRole('dialog', { name: '独立通用弹窗' })
  await expect(dialog.getByRole('button', { name: '保存' })).toBeInViewport()
  await expect(dialog.locator('.app-dialog-content')).toHaveJSProperty('scrollTop', 0)
  await dialog.locator('.app-dialog-content').evaluate(el => { el.scrollTop = el.scrollHeight })
  await expect(dialog.getByText('测试长内容 30', { exact: true })).toBeInViewport()
  const box = (await dialog.boundingBox())!
  expect(box.x).toBeGreaterThanOrEqual(0)
  expect(box.x + box.width).toBeLessThanOrEqual(360)
})

test('通用弹窗接受宽高参数并限制到可视区', async ({ page }) => {
  await page.goto('/tests/fixtures/app-dialog.html?sized')
  const dialog = page.getByRole('dialog', { name: '独立通用弹窗' })
  const panel = dialog.locator('.client-dialog')
  await expect(panel).toHaveCSS('width', '400px')
  await expect(panel).toHaveCSS('height', '200px')

  await page.setViewportSize({ width: 360, height: 224 })
  await expect(panel).toHaveCSS('width', '328px')
  await expect(panel).toHaveCSS('height', '192px')
  await expect(dialog.getByRole('button', { name: '保存' })).toBeInViewport({ ratio: 1 })
  await expectCloseIconCentered(dialog)
})

test('全屏通用弹窗的关闭图标在按钮内居中', async ({ page }) => {
  await page.goto('/tests/fixtures/app-dialog.html?fullscreen')
  const dialog = page.getByRole('dialog', { name: '独立通用弹窗' })
  await expect(dialog.locator('.client-dialog')).toHaveClass(/is-fullscreen/)
  await expectCloseIconCentered(dialog)
})
