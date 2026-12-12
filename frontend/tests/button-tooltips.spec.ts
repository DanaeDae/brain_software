import { expect, test } from '@playwright/test'
import { readdirSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { join } from 'node:path'
import { parse as parseSfc } from '@vue/compiler-sfc'
import { parse } from '@vue/compiler-dom'

test('所有按钮提示禁止使用原生 title', () => {
  const violations: string[] = []
  const visit = (directory: string) => {
    for (const entry of readdirSync(directory, { withFileTypes: true })) {
      const file = join(directory, entry.name)
      if (entry.isDirectory()) visit(file)
      else if (entry.name.endsWith('.vue')) {
        const template = parseSfc(readFileSync(file, 'utf8')).descriptor.template
        if (!template) continue
        const walk = (node: any) => {
          if (node.type === 1 && ['button', 'ElButton'].includes(node.tag) && node.props.some((p: any) => p.type === 6 ? p.name === 'title' : p.name === 'bind' && p.arg?.content === 'title')) violations.push(file)
          if (node.type === 1 && node.tag === 'ElTooltip' && !node.props.some((p: any) => p.name === 'bind' && p.arg?.content === 'trigger-keys' && p.exp?.content === '[]')) violations.push(`${file}: tooltip keyboard activation`)
          for (const child of node.children ?? []) walk(child)
        }
        walk(parse(template.content))
      }
    }
  }
  visit(fileURLToPath(new URL('../src', import.meta.url)))
  expect(violations).toEqual([])
})

test('登录页禁用按钮通过 Element Plus 显示提示', async ({ page }, info) => {
  await page.goto('/#/login')
  const close = page.getByRole('button', { name: '关闭窗口', exact: true })
  await expect(close).toBeDisabled()
  await expect(close).not.toHaveAttribute('title')
  const trigger = close.locator('..')
  await trigger.hover()
  const tip = page.getByRole('tooltip', { name: '桌面端接入后可用', exact: true })
  await expect(tip).toBeVisible()
  await expect(tip).toHaveCSS('font-size', '14px')
  await expect(tip).toHaveCSS('opacity', '1')
  await page.screenshot({ animations: 'disabled', path: info.outputPath('login-disabled-tooltip.png') })
  await page.mouse.move(0, 0)
  await expect(tip).toBeHidden()
  await trigger.focus()
  await expect(trigger).toBeFocused()
  await expect(tip).toBeVisible()
})

test('浏览器隐藏工作站窗口操作，账号悬停无提示，患者按钮显示提示', async ({ page }, info) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation/)
  const header = page.getByRole('banner', { name: '顶部操作栏' })
  await expect(header).toBeVisible()
  await expect(header.getByRole('group', { name: '窗口操作', exact: true })).toHaveCount(0)
  await header.screenshot({ animations: 'disabled', path: info.outputPath('window-controls-browser.png') })
  const account = page.getByRole('button', { name: '账号菜单', exact: true })
  await account.hover()
  await expect(page.locator('.button-tooltip').filter({ hasText: /^demo$/ })).toHaveCount(0)
  await page.screenshot({ animations: 'disabled', path: info.outputPath('account-hover.png') })
  await account.click()
  const logout = page.getByRole('menuitem', { name: '退出登录', exact: true })
  await expect(logout).toBeVisible()
  await expect(page.getByRole('menuitem', { name: '切换账号', exact: true })).toHaveCount(0)
  await account.press('Escape')
  await expect(logout).toBeHidden()
  await account.blur()
  await page.mouse.move(0, 0)
  const patient = page.getByRole('region', { name: '患者列表' }).getByRole('button', { name: /^查看患者/ }).first()
  await expect(patient).toBeVisible()
  await expect(patient).toHaveAttribute('aria-pressed', 'false')
  const label = (await patient.innerText()).trim()
  await patient.hover()
  const tip = page.getByRole('tooltip', { name: label, exact: true })
  await expect(tip).toBeVisible()
  await expect(tip).toHaveCSS('opacity', '1')
  await page.screenshot({ animations: 'disabled', path: info.outputPath('patient-cell-tooltip.png') })
  await patient.focus()
  await expect(patient).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(patient).toHaveAttribute('aria-pressed', 'true')
})

test('按钮提示不拦截 Enter 和空格的原生点击', async ({ page }) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation/)
  const button = page.locator('.patient-name-button').first()
  await expect(button).toBeVisible()
  await button.evaluate(element => element.addEventListener('click', () => {
    element.dataset.keyboardClicks = String(Number(element.dataset.keyboardClicks ?? 0) + 1)
  }))
  await button.focus()
  await button.press('Enter')
  await expect(button).toHaveAttribute('data-keyboard-clicks', '1')
  await button.press('Space')
  await expect(button).toHaveAttribute('data-keyboard-clicks', '2')
})
