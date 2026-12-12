import { expect, test } from '@playwright/test'

test('Element Plus 全局默认尺寸和各 size 档位统一使用 14px 正文', async ({ page }, info) => {
  await page.goto('/#/login')
  await page.evaluate(async () => {
    // @ts-expect-error Vite 测试夹具仅用于开发测试
    const { mount } = await import('/tests/fixtures/element-plus-typography-harness.ts')
    mount()
  })

  for (const [size, height] of [['inherited', '32px'], ['small', '24px'], ['default', '32px'], ['large', '40px']]) {
    const form = page.getByRole('form', { name: size })
    await expect(form.getByRole('button', { name: '操作按钮' })).toHaveCSS('height', height)
    await expect(form.getByRole('textbox', { name: '输入框' })).toHaveCSS('font-size', '14px')
    for (const label of ['字段标签', '已选择', '操作按钮', '普通单选', '带边框单选', '按钮式单选', '普通复选', '带边框复选', '按钮式复选', '状态标签']) {
      await expect(form.getByText(label, { exact: true })).toHaveCSS('font-size', '14px')
    }
  }

  const select = page.getByRole('form', { name: 'small' }).getByRole('combobox', { name: '下拉框' })
  await select.press('ArrowDown')
  const option = page.getByRole('option', { name: '已选择', exact: true })
  await expect(option).toBeVisible()
  await expect(option).toHaveCSS('font-size', '14px')
  await page.screenshot({ path: info.outputPath('element-plus-sizes.png'), animations: 'disabled' })
})
