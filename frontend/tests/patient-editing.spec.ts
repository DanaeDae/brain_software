import { test, expect, type Page, type Locator } from '@playwright/test'

const headers = { 'X-EEG-Client': 'desktop', Origin: 'http://127.0.0.1:5174' }
async function open(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
}
async function fill(form: Locator, name: string) {
  await form.getByLabel('姓名', { exact: true }).fill(name)
  await form.getByLabel('出生日期', { exact: true }).fill('1990-01-01')
  await form.getByLabel('出生日期', { exact: true }).press('Tab')
  await form.locator('.el-select__wrapper').click()
  await form.page().getByRole('option', { name: '女', exact: true }).click()
  await expect(form.locator('.el-select__selected-item').filter({ hasText: '女' })).toBeVisible()
  await form.getByLabel('疾病类型', { exact: true }).fill('待评估')
  await form.getByLabel('首次发病日期', { exact: true }).fill('2020-06-01')
  await form.getByLabel('首次发病日期', { exact: true }).press('Tab')
}

test('建档显示必填及独立超限提示，修正后保存并自动生成 ID', async ({ page }, info) => {
  await open(page)
  await page.getByRole('button', { name: '新建患者' }).click()
  const form = page.getByRole('dialog', { name: '新建患者', exact: true })
  const idPreview = form.getByLabel('患者 ID 预览', { exact: true })
  await expect(idPreview).toHaveText(/^\d{12}$/)
  const previewedId = await idPreview.textContent()
  await expect(form.locator('.app-select').getByRole('combobox', { name: '性别', exact: true })).toBeVisible()
  await expect(form.getByText('0/20', { exact: true })).toBeVisible()
  await form.getByRole('button', { name: '保存建档' }).click()
  for (const text of ['请输入姓名', '请选择出生日期', '请选择性别', '请输入疾病类型', '请选择首次发病日期']) {
    await expect(form.locator('.el-form-item__error').getByText(text, { exact: true })).toBeVisible()
  }
  await fill(form, '表单边界测试')
  await form.getByLabel('疾病类型', { exact: true }).fill('病'.repeat(21))
  await form.getByLabel('临床诊断意见', { exact: true }).fill('诊'.repeat(151))
  await form.getByRole('button', { name: '保存建档' }).click()
  await expect(form.getByText('疾病类型不能超过20个字符', { exact: true })).toBeVisible()
  await expect(form.getByText('临床诊断意见不能超过150个字符', { exact: true })).toBeVisible()
  await form.getByLabel('姓名', { exact: true }).scrollIntoViewIfNeeded()
  const saveBox = await form.getByRole('button', { name: '保存建档' }).boundingBox()
  const dialogBox = await form.boundingBox()
  expect(saveBox!.y + saveBox!.height).toBeLessThanOrEqual(dialogBox!.y + dialogBox!.height)
  expect(saveBox!.y + saveBox!.height).toBeLessThanOrEqual(page.viewportSize()!.height)
  await page.screenshot({ path: info.outputPath('patient-create-errors.png'), animations: 'disabled' })
  await form.getByLabel('疾病类型', { exact: true }).fill('病'.repeat(20))
  await form.getByLabel('临床诊断意见', { exact: true }).fill('诊'.repeat(150))
  await form.getByRole('button', { name: '保存建档' }).click()
  await expect(form).toBeHidden()
  const result = await (await page.request.get('/api/patients?keyword=表单边界测试')).json()
  try {
    expect(result.items).toHaveLength(1)
    const patient = result.items[0]
    expect(patient.id).toBe(previewedId)
    expect(patient.patient_code).toBe(patient.id)
  } finally {
    if (result.items.length) {
      await page.request.post('/api/patients/delete', { headers, data: { ids: result.items.map((patient: { id: string }) => patient.id) } })
    }
  }
})

test('行编辑真实姓名、重名显示后缀，行删除确认取消及完成后恢复原名', async ({ page }, info) => {
  await page.setViewportSize({ width: 1920, height: 1080 })
  await open(page)
  const payload = { name: '行操作测试', birth_date: '1990-01-01', sex: 'male', disease_type: '原疾病', onset_date: '2020-01-01', clinical_notes: '原意见' }
  const first = await (await page.request.post('/api/patients', { headers, data: payload })).json()
  const second = await (await page.request.post('/api/patients?confirm_duplicate=true', { headers, data: payload })).json()
  try {
    await page.getByRole('searchbox', { name: '搜索姓名或患者 ID' }).fill('行操作测试')
    const row = page.locator('.el-table__body tr').filter({ hasText: second.id })
    await expect(row).toContainText('行操作测试2')
    await page.screenshot({ path: info.outputPath('patient-row-actions.png'), animations: 'disabled' })
    await row.getByRole('button', { name: '编辑', exact: true }).click()
    const form = page.getByRole('dialog', { name: '编辑患者', exact: true })
    await expect(form.getByLabel('姓名', { exact: true })).toHaveValue('行操作测试')
    await expect(form.getByLabel('ID', { exact: true })).toHaveValue(second.id)
    await form.getByLabel('疾病类型', { exact: true }).fill('更新疾病')
    await form.getByLabel('临床诊断意见', { exact: true }).fill('更新诊断')
    await form.locator('.el-select__wrapper').click()
    await page.getByRole('option', { name: '女', exact: true }).click()
    await expect(form.locator('.el-select__selected-item').filter({ hasText: '女' })).toBeVisible()
    await page.screenshot({ path: info.outputPath('patient-edit.png'), animations: 'disabled' })
    await page.route(`**/api/patients/${second.id}`, route => route.request().method() === 'PUT'
      ? route.fulfill({ status: 503, json: { detail: '暂时无法保存，请重试' } }) : route.continue())
    await form.getByRole('button', { name: '保存修改' }).click()
    await expect(page.locator('.el-message--error').filter({ hasText: '本地服务暂不可用' })).toBeVisible()
    await expect(form.getByRole('alert')).toHaveCount(0)
    await expect(form.getByLabel('临床诊断意见', { exact: true })).toHaveValue('更新诊断')
    await page.unroute(`**/api/patients/${second.id}`)
    await form.getByRole('button', { name: '保存修改' }).click()
    await expect(form).toBeHidden()
    await expect(row).toContainText('更新疾病')
    const detail = await (await page.request.get(`/api/patients/${second.id}`)).json()
    expect(detail.sex).toBe('female')
    expect(detail.clinical_notes).toBe('更新诊断')
    await row.getByRole('button', { name: '删除', exact: true }).click()
    const confirm = page.getByRole('dialog', { name: '删除患者', exact: true })
    await expect(confirm).toContainText('1 位患者')
    await page.screenshot({ path: info.outputPath('patient-delete-confirm.png'), animations: 'disabled' })
    await confirm.getByRole('button', { name: '取消', exact: true }).click()
    await expect(row).toBeVisible()
    await row.getByRole('button', { name: '删除', exact: true }).click()
    await confirm.getByRole('button', { name: '删除', exact: true }).click()
    await expect(confirm).toBeHidden()
    await expect(page.getByRole('button', { name: '查看患者 行操作测试', exact: true })).toBeVisible()
  } finally {
    await page.request.post('/api/patients/delete', { headers, data: { ids: [first.id, second.id] } })
  }
})

for (const width of [1280, 360]) {
  test(`${width}px新建与编辑弹窗字段和操作可达`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 })
    await open(page)
    await page.getByRole('button', { name: '新建患者' }).click()
    const create = page.getByRole('dialog', { name: '新建患者', exact: true })
    for (const [label, field, wrapper] of [
      ['name', page.getByLabel('姓名', { exact: true }), '.el-input__wrapper'],
      ['sex', page.getByRole('combobox', { name: '性别', exact: true }), '.el-select__wrapper'],
      ['birth', page.getByLabel('出生日期', { exact: true }), '.el-input__wrapper'],
      ['onset', page.getByLabel('首次发病日期', { exact: true }), '.el-input__wrapper'],
    ] as const) {
      await field.focus()
      const control = create.locator(wrapper).filter({ has: field })
      await expect(control).toHaveCSS('box-shadow', /0px 0px 0px 2px/)
      const roomForShadow = await control.evaluate(el => {
        const controlBox = el.getBoundingClientRect()
        const scrollport = el.closest('.app-dialog-content')!
        return Math.min(...[scrollport, scrollport.parentElement!].map(clip => {
          const left = clip.getBoundingClientRect().left + clip.clientLeft
          return Math.min(controlBox.left - left, left + clip.clientWidth - controlBox.right)
        }))
      })
      expect(roomForShadow).toBeGreaterThanOrEqual(2)
      if (width === 1280) {
        await page.screenshot({ path: info.outputPath(`patient-focus-${label}.png`), animations: 'disabled' })
      }
    }
    await fill(create, '窄屏患者')
    await create.getByLabel('临床诊断意见', { exact: true }).fill('诊'.repeat(150))
    await create.getByRole('button', { name: '保存建档', exact: true }).scrollIntoViewIfNeeded()
    await expect(create.getByRole('button', { name: '保存建档', exact: true })).toBeInViewport()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: info.outputPath(`patient-create-${width}.png`), animations: 'disabled' })
    await create.getByRole('button', { name: '取消', exact: true }).click()
    const edit = page.locator('.el-table__body tr').first().getByRole('button', { name: '编辑', exact: true })
    await edit.scrollIntoViewIfNeeded()
    await edit.click()
    const form = page.getByRole('dialog', { name: '编辑患者', exact: true })
    await expect(form.getByLabel('姓名', { exact: true })).not.toHaveValue('')
    await form.getByRole('button', { name: '保存修改', exact: true }).scrollIntoViewIfNeeded()
    await expect(form.getByRole('button', { name: '保存修改', exact: true })).toBeInViewport()
    await page.screenshot({ path: info.outputPath(`patient-edit-${width}.png`), animations: 'disabled' })
    await form.getByRole('button', { name: '取消', exact: true }).click()
  })
}

for (const width of [1280, 360]) {
test(`${width}px性别使用下拉框，日期提示不重叠，疾病即时超限，诊断意见即时校验且提示紧贴输入框`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 1080 })
  await open(page)
  await page.getByRole('button', { name: '新建患者' }).click()
  const form = page.getByRole('dialog', { name: '新建患者', exact: true })
  await expect(form.getByRole('combobox', { name: '性别', exact: true })).toBeVisible()
  await form.getByRole('button', { name: '保存建档' }).click()
  await expect(form.getByText('请选择出生日期', { exact: true })).toBeVisible()
  await expect(form.getByText('请选择首次发病日期', { exact: true })).toBeVisible()
  // Measure both elements in the same frame after the form-error transition.
  await expect.poll(() => form.evaluate(root => ['patient-birth', 'patient-onset'].map(id => {
    const input = root.querySelector(`#${id}`)!
    const error = input.closest('.el-form-item')!.querySelector('.el-form-item__error')!
    return error.getBoundingClientRect().top >= input.getBoundingClientRect().bottom
  }))).toEqual([true, true])
  await page.screenshot({ path: info.outputPath('patient-date-validation.png'), animations: 'disabled' })
  await form.getByRole('button', { name: '取消', exact: true }).click()
  await page.getByRole('button', { name: '新建患者' }).click()
  const disease = form.getByLabel('疾病类型', { exact: true })
  await disease.fill('病'.repeat(21))
  await expect(form.getByText('疾病类型不能超过20个字符', { exact: true })).toBeVisible()
  await disease.fill('病'.repeat(20))
  await expect(form.getByText('疾病类型不能超过20个字符', { exact: true })).toHaveCount(0)
  await disease.fill('病'.repeat(21))
  const notes = form.getByLabel('临床诊断意见', { exact: true })
  await expect(form.getByText('0/150', { exact: true })).toBeVisible()
  await notes.fill('诊'.repeat(151))
  await expect(form.getByText('151/150', { exact: true })).toBeVisible()
  await expect(notes).toBeFocused()
  await expect(form.getByText('临床诊断意见不能超过150个字符', { exact: true })).toBeVisible()
  await expect.poll(() => notes.evaluate(input => {
    const field = input.closest('.el-form-item')!
    const error = field.querySelector('.el-form-item__error')!.getBoundingClientRect()
    const counter = field.querySelector('.patient-notes-count')!.getBoundingClientRect()
    const box = input.getBoundingClientRect()
    return error.top >= box.bottom && error.top - box.bottom <= 4 && Math.abs(error.top - counter.top) <= 4 && error.right <= counter.left
  })).toBe(true)
  await page.screenshot({ path: info.outputPath('patient-length-validation.png'), animations: 'disabled' })
  await notes.fill('诊'.repeat(150))
  await notes.blur()
  await expect(form.getByText('150/150', { exact: true })).toBeVisible()
  await expect(form.getByText('临床诊断意见不能超过150个字符', { exact: true })).toHaveCount(0)
})
}

test('读取编辑资料失败可重复重试，行删除失败保留确认且不删除其他选中患者', async ({ page }, info) => {
  await open(page)
  const ids: string[] = []
  try {
    for (const name of ['操作恢复测试甲', '操作恢复测试乙']) {
      const response = await page.request.post('/api/patients', { headers, data: {
        name, birth_date: '1990-01-01', sex: 'male', disease_type: '待评估', onset_date: '2020-01-01', clinical_notes: '',
      } })
      expect(response.ok()).toBeTruthy()
      ids.push((await response.json()).id)
    }
    await page.getByRole('searchbox', { name: '搜索姓名或患者 ID' }).fill('操作恢复测试')
    const row = page.locator('.el-table__body tr').filter({ hasText: ids[1] })
    await expect(row).toBeVisible()
    await page.route(`**/api/patients/${ids[1]}`, route => route.fulfill({ status: 503 }))
    for (let attempt = 0; attempt < 2; attempt++) {
      await row.getByRole('button', { name: '编辑', exact: true }).click()
      const alert = page.locator('.el-message--error')
      await expect(alert).toContainText('患者资料读取失败')
    }
    await page.unroute(`**/api/patients/${ids[1]}`)
    await row.getByRole('button', { name: '编辑', exact: true }).click()
    const edit = page.getByRole('dialog', { name: '编辑患者', exact: true })
    await expect(edit.getByLabel('姓名', { exact: true })).toHaveValue('操作恢复测试乙')
    await edit.getByLabel('姓名', { exact: true }).fill('不应保存的名字')
    await edit.getByRole('button', { name: '取消', exact: true }).click()
    await expect(row).toContainText('操作恢复测试乙')
    const selected = page.getByRole('checkbox', { name: '选择患者 操作恢复测试甲', exact: true })
    await selected.locator('..').click()
    await expect(selected).toBeChecked()
    await row.getByRole('button', { name: '删除', exact: true }).click()
    const confirm = page.getByRole('dialog', { name: '删除患者', exact: true })
    await page.route('**/api/patients/delete', route => route.fulfill({ status: 503 }))
    await confirm.getByRole('button', { name: '删除', exact: true }).click()
    await expect(page.locator('.el-message--warning')).toContainText('删除结果未确认')
    await page.screenshot({ path: info.outputPath('patient-delete-retry.png'), animations: 'disabled' })
    await page.unroute('**/api/patients/delete')
    await confirm.getByRole('button', { name: '删除', exact: true }).click()
    await expect(confirm).toBeHidden()
    await expect(row).toHaveCount(0)
    await expect(page.getByRole('button', { name: '查看患者 操作恢复测试甲', exact: true })).toBeVisible()
  } finally {
    await page.unrouteAll({ behavior: 'wait' })
    if (ids.length) await page.request.post('/api/patients/delete', { headers, data: { ids } })
  }
})
