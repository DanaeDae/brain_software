import { expect, test } from '@playwright/test'
import { PLAYBACK_LABEL_WIDTH, PLAYBACK_RIGHT_PADDING } from '../src/waveform/playback'

test('回放扫描速度失焦生效，按校准距离同步推进波形和进度', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation/)
  await page.evaluate(async () => {
    // @ts-expect-error Vite serves TypeScript modules to the browser tests.
    const { saveScreenCalibration, screenCalibrationContext } = await import('/src/waveform/screenCalibration.ts')
    await saveScreenCalibration(screenCalibrationContext(), { horizontal: 5, vertical: 6 })
  })
  await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  await page.getByRole('row').filter({ hasText: /SIMPLAY-\d+-01/ }).getByRole('button', { name: '回放', exact: true }).click()
  const playback = page.getByRole('main', { name: '数据回放' })
  const play = playback.getByRole('button', { name: '播放', exact: true })
  const pause = playback.getByRole('button', { name: '暂停', exact: true })
  const speed = playback.getByLabel('扫描速度', { exact: true })
  const position = playback.getByRole('slider', { name: '回放位置' })
  const canvas = playback.getByLabel('脑电回放波形', { exact: true })
  await expect(play).toBeEnabled()
  await expect(speed).toBeEditable({ timeout: 3000 })
  await expect(speed).toHaveAttribute('aria-valuemin', '5')
  await expect(speed).toHaveAttribute('aria-valuemax', '150')
  await speed.fill('1')
  await speed.blur()
  await expect(speed).toHaveValue('5')
  await speed.press('ArrowDown')
  await expect(speed).toHaveValue('5')
  await speed.press('ArrowUp')
  await expect(speed).toHaveValue('10')
  await playback.getByRole('button', { name: '增加数值', exact: true }).click()
  await expect(speed).toHaveValue('15')
  await speed.fill('999')
  await speed.blur()
  await expect(speed).toHaveValue('150')
  await speed.press('ArrowUp')
  await expect(speed).toHaveValue('150')
  await speed.clear()
  await speed.blur()

  const now = Date.now()
  await page.clock.install({ time: now })
  await page.clock.pauseAt(now + 1000)
  const readPosition = async () => Number(await position.getAttribute('aria-valuenow'))
  const playFromStart = async () => {
    await position.press('Home')
    await expect(play).toBeEnabled()
    await play.click()
  }
  const elapsedRecordTime = async () => {
    await playFromStart()
    await page.clock.runFor(1000)
    await pause.click()
    return readPosition()
  }
  expect(await elapsedRecordTime()).toBeCloseTo(1, 1)
  await playFromStart()
  await speed.fill('74')
  await speed.press('Tab')
  await expect(speed).toHaveValue('75')
  await expect(pause).toBeVisible()
  await page.clock.runFor(1000)
  const played = await readPosition()
  const { plotWidth, drawnWidth } = await canvas.evaluate((el: HTMLCanvasElement, [left, rightPadding]) => {
    const ratio = el.width / el.clientWidth
    const plotWidth = el.clientWidth - left - rightPadding
    const width = Math.round(plotWidth * ratio)
    const pixels = el.getContext('2d')!.getImageData(left * ratio, 0, width, el.height).data
    for (let x = 0; x < width; x++) {
      for (let y = 0; y < el.height; y++) {
        const offset = (y * width + x) * 4
        if (pixels[offset]! < 60 && pixels[offset + 1]! > 80 && pixels[offset + 2]! > 180) {
          return { plotWidth, drawnWidth: (width - x) / ratio }
        }
      }
    }
    return { plotWidth, drawnWidth: 0 }
  }, [PLAYBACK_LABEL_WIDTH, PLAYBACK_RIGHT_PADDING] as const)
  // A 10-second window fills the plot. At 75 mm/s and 5 px/mm, one wall second moves the trace 375 px.
  expect(Math.abs(drawnWidth - 375)).toBeLessThan(30)
  expect(Math.abs(drawnWidth - played * plotWidth / 10)).toBeLessThan(4)
  await expect(playback.getByRole('combobox', { name: '显示时间窗' })).toBeVisible()
  await page.screenshot({ path: info.outputPath('playback-scan-speed.png'), animations: 'disabled' })

  await speed.clear()
  const beforeBlur = await readPosition()
  await page.clock.runFor(1000)
  expect(Math.abs(await readPosition() - beforeBlur - played)).toBeLessThan(0.15)
  await speed.press('Tab')
  const afterBlur = await readPosition()
  await page.clock.runFor(1000)
  expect(await readPosition() - afterBlur).toBeCloseTo(1, 1)
  await pause.click()

  await speed.fill('75')
  await speed.blur()
  await playback.getByRole('button', { name: '恢复默认', exact: true }).click()
  await expect(speed).toHaveValue('')
  expect(await elapsedRecordTime()).toBeCloseTo(1, 1)
})
