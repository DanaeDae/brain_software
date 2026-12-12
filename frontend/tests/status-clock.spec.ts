import { expect, test } from '@playwright/test'

for (const width of [1280, 640]) {
  test(`${width}px 状态栏时间更新不改变自身宽度或相邻图标位置`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 })
    await page.goto('/#/login')
    await page.getByLabel('账号', { exact: true }).fill('demo')
    await page.getByLabel('密码', { exact: true }).fill('Demo123456')
    await page.getByRole('button', { name: '登录工作站' }).click()
    await expect(page).toHaveURL(/workstation\/patients$/)
    await page.clock.install()
    const samples: number[][] = []
    for (const [utc, displayed] of [
      ['2026-11-05T03:11:11Z', '2026/11/05 11:11:11'],
      ['2026-11-05T03:11:18Z', '2026/11/05 11:11:18'],
      ['2026-11-05T10:08:08Z', '2026/11/05 18:08:08'],
      ['2026-12-31T15:59:59Z', '2026/12/31 23:59:59'],
      ['2026-12-31T16:00:00Z', '2027/01/01 00:00:00'],
    ]) {
      await page.clock.setFixedTime(new Date(utc!))
      await page.clock.runFor(1000)
      await expect(page.locator('time')).toHaveText(displayed!)
      samples.push(await page.evaluate(() => {
        const selectors = ['time', '[aria-label="采集盒"]', '[aria-label="账号菜单"]']
        return selectors.flatMap(selector => {
          const rect = document.querySelector(selector)!.getBoundingClientRect()
          return [rect.x, rect.y, rect.width, rect.height]
        })
      }))
      if (displayed!.endsWith('11:11:11') || displayed!.endsWith('18:08:08')) {
        await page.screenshot({ animations: 'disabled', path: test.info().outputPath(`status-clock-${width}-${displayed!.endsWith('11:11:11') ? 'ones' : 'eights'}.png`) })
      }
    }
    for (let metric = 0; metric < samples[0]!.length; metric++) {
      const values = samples.map(sample => sample[metric]!)
      expect(Math.max(...values) - Math.min(...values), `布局指标 ${metric}: ${values.join(', ')}`).toBeLessThanOrEqual(0.1)
    }
  })
}
