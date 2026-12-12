import { expect, test, type Page } from '@playwright/test'
import { eegElectrodes, eegReferencePoints } from '../src/data/eegElectrodes'

async function openPreview(page: Page) {
  await page.goto('/component-lab.html')
  await page.getByLabel('搜索组件').fill('EegElectrodeMap3D')
  await page.getByRole('button', { name: /EegElectrodeMap3D/ }).click({ timeout: 3000 })
  return page.getByRole('region', { name: '三维电极帽' })
}

test('工作台可查看和旋转三维电极帽，切换通道与阻抗示例', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 980 })
  const map = await openPreview(page)
  const canvas = map.locator('canvas')
  await expect(canvas).toBeVisible()
  const central = map.getByRole('button', { name: 'Cz', exact: true })
  await expect(central).toHaveCSS('font-size', '14px')
  await expect(map.getByRole('button', { name: '恢复视角', exact: true })).toHaveCSS('font-size', '14px')
  await map.screenshot({ path: info.outputPath('electrode-3d-default.png') })

  await map.getByRole('button', { name: '正俯视', exact: true }).click()
  await expect(map.getByRole('button', { name: 'Oz', exact: true })).toBeVisible()
  await expect(map.getByRole('button', { name: 'A1，参考电极', exact: true })).toBeVisible()
  await expect.poll(async () => {
    const centers = await map.locator('.electrode-3d-label:visible').evaluateAll(labels => Object.fromEntries(labels.map(label => {
      const rect = label.getBoundingClientRect()
      const name = label.getAttribute('aria-label')!.split('，')[0]!
      return [name, { x: rect.x + rect.width / 2, y: rect.y }]
    })))
    const points = [...eegElectrodes, ...eegReferencePoints]
    if (Object.keys(centers).length !== points.length) return Infinity
    const center = centers.Cz!
    const scale = (centers.T8!.x - centers.T7!.x) / (635 - 185)
    return Math.max(...points.map(point => Math.hypot(
      centers[point.name]!.x - center.x - (point.x - 410) * scale,
      centers[point.name]!.y - center.y - (point.y - 380) * scale,
    )))
  }).toBeLessThan(0.15)
  await map.screenshot({ path: info.outputPath('electrode-3d-top.png') })

  const viewport = await canvas.boundingBox()
  const x = viewport!.x + viewport!.width / 2
  const y = viewport!.y + viewport!.height / 2
  const ear = map.getByRole('button', { name: 'A1，参考电极', exact: true })
  const original = (await ear.boundingBox())!.x
  await page.mouse.move(x - viewport!.width * 0.32, y)
  await page.mouse.wheel(0, -160)
  await expect.poll(async () => (await ear.boundingBox())?.x ?? original).toBeLessThan(original - 1)
  await map.getByRole('button', { name: '恢复视角', exact: true }).click()
  await map.getByRole('button', { name: '正俯视', exact: true }).click()
  await expect.poll(async () => (await ear.boundingBox())?.x).toBeCloseTo(original, 1)

  await page.mouse.move(x - viewport!.width * 0.32, y + viewport!.height * 0.20)
  await page.mouse.down()
  await page.mouse.move(x - viewport!.width * 0.27, y + viewport!.height * 0.01, { steps: 16 })
  await page.mouse.up()
  await expect(map.getByRole('button', { name: 'Fpz', exact: true })).toBeHidden()
  await expect(map.getByRole('button', { name: 'Oz', exact: true })).toBeVisible()
  await map.screenshot({ path: info.outputPath('electrode-3d-rear.png') })

  await map.getByRole('button', { name: '恢复视角', exact: true }).click()
  await page.mouse.move(x - viewport!.width * 0.28, y + viewport!.height * 0.16)
  await page.mouse.down()
  await page.mouse.move(x - viewport!.width * 0.26, y + viewport!.height * 0.045, { steps: 12 })
  await page.mouse.up()
  await page.mouse.wheel(0, -510)
  await expect(map.getByRole('button', { name: 'Fpz', exact: true })).toBeVisible()
  await map.screenshot({ path: info.outputPath('electrode-3d-close.png') })

  await page.getByRole('button', { name: '8 通道', exact: true }).click()
  await map.getByRole('button', { name: '正俯视', exact: true }).click()
  await expect(map.locator('[data-electrode]')).toHaveCount(8)
  await page.getByRole('button', { name: '16 通道', exact: true }).click()
  await expect(map.locator('[data-electrode]')).toHaveCount(16)
  await page.getByRole('button', { name: '阻抗着色', exact: true }).click()
  await expect(map.locator('[data-electrode]')).toHaveCount(32)
  const reading = map.getByRole('button', { name: /Cz，.*Ω/ })
  await expect(reading).toBeVisible()
  await reading.click()
  await expect(reading).toHaveAttribute('aria-pressed', 'true')
  await map.screenshot({ path: info.outputPath('electrode-3d-impedance.png') })
  await page.setViewportSize({ width: 420, height: 900 })
  await expect(canvas).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(420)
  await map.screenshot({ path: info.outputPath('electrode-3d-narrow.png') })
})

test('WebGL 不可用时显示同一套点位的 2D 视图', async ({ page }) => {
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, type: string, ...args: unknown[]) {
      if (type.startsWith('webgl')) return null
      return Reflect.apply(original, this, [type, ...args])
    } as typeof original
  })
  const map = await openPreview(page)
  await expect(map.getByText('当前无法显示 3D，已切换到平面视图。')).toBeVisible()
  await expect(map.getByRole('region', { name: '32 通道电极点位图' })).toBeVisible()
  await expect(map.locator('[data-electrode]')).toHaveCount(32)
})
