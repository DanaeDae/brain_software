import { test, expect, type Locator } from '@playwright/test'
import { mockAcquisitionBox } from './fixtures/acquisitionBox'

async function expectAccountIdentity(account: Locator, username: string) {
  await expect(account).toBeInViewport()
  await expect(account).toHaveAccessibleDescription(username)
  const avatar = account.locator('.el-avatar')
  await expect(avatar).toHaveCSS('width', '32px')
  await expect(avatar).toHaveCSS('background-color', 'rgb(42, 110, 233)')
  await expect(avatar.locator('.app-icon--workstation-avatar')).toBeVisible()
  await expect(avatar.locator('.app-icon--workstation-avatar')).toHaveCSS('width', '16px')
  const name = account.locator('.nav-account-name')
  await expect(name).toHaveText(username)
  await expect(name).toHaveCSS('font-size', '14px')
  await expect(name).toHaveCSS('line-height', '14px')
  await expect(name).toHaveCSS('color', 'rgb(255, 255, 255)')
  await expect(account.locator('.nav-account-caret')).toBeVisible()
  const avatarBox = (await avatar.boundingBox())!
  const nameBox = (await name.boundingBox())!
  expect(nameBox.x - avatarBox.x - avatarBox.width).toBeCloseTo(9)
  expect(nameBox.y + nameBox.height / 2).toBeCloseTo(avatarBox.y + avatarBox.height / 2)
}

for (const role of ['doctor', 'admin']) for (const width of [1440, 360]) {
  test(`${role} ${width}px 两个工作站页面的 Logo 与标题保持一致，头像位于顶部`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 1000 })
    let loggedIn = false
    const adminUsername = width === 360 ? 'administrator_202611' : 'admin'
    const user = { id: 1, username: role === 'admin' ? adminUsername : 'demo', role, must_change_password: false, advanced_access: role === 'admin' }
    await mockAcquisitionBox(page, { paired: false })
    await page.route('**/api/auth/me', route => loggedIn ? route.fulfill({ json: user }) : route.fulfill({ status: 401 }))
    await page.route('**/api/auth/login', route => { loggedIn = true; return route.fulfill({ json: user }) })
    await page.route('**/api/auth/logout', route => { loggedIn = false; return route.fulfill({ status: 204 }) })
    await page.route('**/api/patients?*', route => route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } }))
    await page.route('**/api/patients/records?*', route => route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } }))
    await page.route('**/api/acquisition/sessions/active', route => route.fulfill({ json: null }))
    await page.route('**/api/acquisition/sessions/exit-status', route => route.fulfill({ json: { active: false } }))
    await page.route('**/api/settings/bandpass-presets', route => route.fulfill({ json: [] }))
    await page.route('**/api/system/controls/disk', route => route.fulfill({ json: { available_bytes: 800, used_bytes: 200, total_bytes: 1000 } }))
    await page.route('**/api/admin/users', route => route.fulfill({ json: [] }))
    await page.route('**/api/admin/messages?*', route => route.fulfill({ json: { items: [], total: 0, unread: 0 } }))
    await page.goto('/#/login')
    await page.getByLabel('账号', { exact: true }).fill(user.username)
    await page.getByLabel('密码', { exact: true }).fill('Demo123456')
    await page.getByRole('button', { name: '登录工作站' }).click()
    await expect(page).toHaveURL(/#\/workstation\/patients$/)
    for (const section of ['数据采集', '数据管理']) {
      if (section === '数据管理') {
        await page.getByRole('menuitem', { name: section, exact: true }).click()
        await expect(page).toHaveURL(/#\/workstation\/data-management$/)
        await expect(page.getByRole('search', { name: '历史检查筛选' })).toBeVisible()
      }
      const nav = page.getByRole('navigation', { name: '工作站导航' })
      const logo = nav.getByRole('img', { name: 'AiBLETECH 爱博智能' })
      const caption = nav.getByText('脑电采集工作站', { exact: true })
      await expect(logo).toBeVisible()
      await expect(logo).toHaveAttribute('src', /(?:\.svg$|^data:image\/svg\+xml)/)
      await expect.poll(() => logo.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 0)).toBe(true)
      await expect(caption).toBeVisible()
      const [l, c, n, menu] = await Promise.all([logo.boundingBox(), caption.boundingBox(), nav.boundingBox(), nav.getByRole('menuitem').first().boundingBox()])
      expect(l!.width).toBe(36)
      expect(l!.height).toBe(18)
      await expect(caption).toHaveCSS('font-size', '18px')
      await expect(caption).toHaveCSS('line-height', '23px')
      await expect(caption).toHaveCSS('font-weight', '400')
      for (const label of ['数据采集', '数据管理']) {
        await expect(nav.getByRole('menuitem', { name: label, exact: true }).getByText(label, { exact: true })).toHaveCSS('font-weight', '700')
      }
      if (width < 640) {
        expect(n!.width).toBe(128)
        expect(l!.x + l!.width / 2).toBeCloseTo(n!.x + n!.width / 2)
        expect(c!.x + c!.width / 2).toBeCloseTo(n!.x + n!.width / 2)
        expect(c!.y - l!.y - l!.height).toBe(8)
      } else {
        expect(n!.width).toBe(192)
        expect(l!.x - n!.x).toBe(14)
        expect(l!.y - n!.y).toBe(23)
        expect(c!.x - n!.x).toBe(56)
        expect(l!.y + l!.height / 2).toBeCloseTo(c!.y + c!.height / 2)
      }
      expect(c!.y + c!.height).toBeLessThanOrEqual(menu!.y)
      await expect(nav.getByRole('button', { name: '账号菜单' })).toHaveCount(0)
      const header = page.getByRole('banner', { name: '顶部操作栏' })
      await expect(header.locator('.flow-breadcrumb [aria-current="page"]')).toHaveCSS('font-weight', '700')
      const account = header.getByRole('button', { name: '账号菜单' })
      await expectAccountIdentity(account, user.username)
      await expect(page.getByRole('button', { name: '账号菜单' })).toHaveCount(1)
      const divider = header.locator('.titlebar-divider')
      if (role === 'admin') {
        const manage = header.getByRole('button', { name: '管理后台', exact: true })
        await expect(manage.locator('.app-icon')).toHaveCSS('background-color', 'rgb(255, 181, 116)')
        await expect(manage.locator('.app-icon')).toHaveCSS('mask-image', /data:image\/svg\+xml|workstation-admin-home/)
        if (width === 1440) {
          const nextControl = header.getByRole('button', { name: '设置', exact: true })
          const [homeBox, ruleBox, nextBox] = await Promise.all([manage.boundingBox(), divider.first().boundingBox(), nextControl.boundingBox()])
          expect(ruleBox!.x - homeBox!.x - homeBox!.width).toBe(16)
          expect(nextBox!.x - ruleBox!.x - ruleBox!.width).toBe(16)
        }
      } else await expect(header.getByRole('button', { name: '管理后台', exact: true })).toHaveCount(0)
      await expect(divider).toHaveCount(role === 'admin' ? 1 : 0)
      for (const line of await divider.all()) {
        await expect(line).toHaveCSS('height', '24px')
        await expect(line).toHaveCSS('background-color', 'rgb(231, 231, 231)')
      }
      await expect(header.locator('time')).toHaveCSS('width', '162px')
      await account.focus()
      await page.keyboard.press('Enter')
      await expect(page.getByRole('menuitem', { name: '切换账号', exact: true })).toHaveCount(0)
      await expect(page.getByRole('menuitem', { name: '退出登录', exact: true })).toBeVisible()
      await page.keyboard.press('Escape')
      await expect(account).toBeFocused()
      await expect(page.getByRole('menuitem', { name: '退出登录', exact: true })).toBeHidden()
      await account.blur()
      await page.mouse.move(0, 0)
      await page.screenshot({ path: info.outputPath(`brand-${section}.png`), animations: 'disabled' })
    }
    if (role === 'admin') {
      if (user.username !== 'admin') {
        await page.getByRole('button', { name: '脑电采集工作站', exact: true }).click({ clickCount: 10 })
        await expect(page.getByRole('dialog', { name: '开启暗门调试模式' })).toHaveCount(0)
      }
      const metrics = (item: Locator) => item.evaluate(el => {
        const { height, fontSize, fontWeight, borderRadius } = getComputedStyle(el)
        return { height, fontSize, fontWeight, borderRadius }
      })
      const workstationMenu = page.getByRole('navigation', { name: '工作站导航' })
      const menuStyle = await metrics(workstationMenu.getByRole('menuitem', { name: '数据管理', exact: true }))
      await workstationMenu.getByRole('menubar').screenshot({ path: info.outputPath('workstation-sidebar.png'), animations: 'disabled' })
      await page.getByRole('button', { name: '管理后台', exact: true }).click()
      await expect(page).toHaveURL(/#\/admin$/)
      const adminMenu = page.getByRole('navigation', { name: '管理后台导航' })
      const adminItems = adminMenu.getByRole('menuitem')
      if (user.username === 'admin') await expect(adminItems).toHaveCount(6)
      else await expect(adminItems).toHaveText(['账号管理'])
      for (const item of await adminItems.all()) expect(await metrics(item)).toEqual(menuStyle)
      await expect(adminMenu.locator('[aria-current="page"]')).toHaveCSS('background-color', 'rgba(0, 0, 0, 0.5)')
      await expect(adminMenu.getByRole('menubar')).toHaveCSS('row-gap', '16px')
      await adminMenu.getByRole('menubar').screenshot({ path: info.outputPath('admin-sidebar.png'), animations: 'disabled' })
      const header = page.getByRole('banner', { name: '顶部操作栏' })
      const account = header.getByRole('button', { name: '账号菜单' })
      await expectAccountIdentity(account, user.username)
      if (width === 360) {
        const name = account.locator('.nav-account-name')
        expect(await name.evaluate(el => el.scrollWidth > el.clientWidth)).toBe(true)
        await account.hover()
        await expect(page.locator('.button-tooltip').filter({ has: page.getByText(user.username, { exact: true }) })).toHaveCount(0)
        await page.mouse.move(0, 0)
      }
      const trail = header.getByRole('navigation', { name: '面包屑' })
      await expect(trail.getByRole('link')).toHaveCount(0)
      await expect(trail.getByText('工作站', { exact: true })).toHaveCSS('color', 'rgba(255, 255, 255, 0.5)')
      const current = trail.locator('[aria-current="page"]')
      await expect(current).toHaveText('管理员后台')
      await expect(current).toHaveCSS('color', 'rgb(255, 255, 255)')
      await expect(current).toHaveCSS('font-weight', '700')
      await trail.getByText('工作站', { exact: true }).click()
      await expect(page).toHaveURL(/#\/admin$/)
      await header.locator('.titlebar-leading').screenshot({ path: info.outputPath('admin-breadcrumb.png'), animations: 'disabled' })
      await page.screenshot({ path: info.outputPath('brand-admin.png'), animations: 'disabled' })
      await account.press('ArrowDown')
      await expect(page.getByRole('menuitem', { name: '退出登录', exact: true })).toBeFocused()
      await page.keyboard.press('Escape')
      await expect(account).toBeFocused()
      await header.getByRole('button', { name: '返回工作站' }).click()
      await expect(page).toHaveURL(/#\/workstation\/patients$/)
    }
    await page.getByRole('button', { name: '账号菜单' }).click()
    await page.getByRole('menuitem', { name: '退出登录', exact: true }).click()
    await expect(page).toHaveURL(/#\/login$/)
  })
}
