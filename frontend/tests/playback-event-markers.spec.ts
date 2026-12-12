import { expect, test, type Page } from '@playwright/test'
import type { EventDefinition, PlaybackEventMarker } from '../src/types/events'
import type { RecordPage } from '../src/types/patients'
async function openPlayback(page: Page, channels = 8, longName = false) {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation/)
  const record = { id: 999, patient_id: 'measure', patient_name: '测量测试', eeg_number: 'MEASURE-TEST', sample_rate: 250, channel_count: channels, source_type: 'synthetic', available: true, recorded_at: 1793750400, duration_seconds: 20, filename: 'test.eegrecord.zip' }
  await page.route('**/api/patients/records?*', route => route.fulfill({ json: { items: [record], total: 1, page: 1, page_size: 20 } }))
  await page.route('**/api/patients/measure/records/999/markers**', route => route.request().method() === 'GET' ? route.fulfill({ json: { items: [], next_cursor: null } }) : route.fallback())
  await page.route('**/api/patients/measure/records/999/playback', route => route.fulfill({ json: { patient_name: '测量测试', eeg_number: record.eeg_number, gain: 8, sample_count: 5000, duration_seconds: 20, descriptor: { sample_rate_hz: 250, channels: Array.from({ length: channels }, (_, i) => ({ id: `CH${i + 1}`, name: longName ? `长通道名称${i + 1}重复文字用于边界测试` : ['Fp1', 'Fp2', 'F3'][i] || `CH${i + 1}`, unit: 'µV' })), capabilities: {} } } }))
  await page.route('**/api/patients/measure/records/999/playback/samples?*', route => {
    const query = new URL(route.request().url()).searchParams
    const start = Number(query.get('start_sample')); const count = Math.min(Number(query.get('count')), 5000 - start)
    return route.fulfill({ json: { first_sample_index: start, sample_count: count, eeg: Array.from({ length: channels }, (_, c) => Array.from({ length: count }, (_, i) => c === 1 ? 9 + 43 * Math.cos((start + i + c) * Math.PI / 10) : 5 + 30 * Math.cos((start + i + c) * Math.PI / 10))) } })
  })
  await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  await page.getByRole('checkbox', { name: `选择检查 ${record.eeg_number}`, exact: true }).locator('..').click()
  await page.getByRole('row').filter({ hasText: 'MEASURE-TEST' }).getByRole('button', { name: '回放', exact: true }).click()
  const dialog = page.getByRole('main', { name: '数据回放', exact: true })
  await expect(dialog.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
  await expect(dialog.locator('.el-loading-mask')).toHaveCount(0)
  return dialog
}

async function seekEnd(page: Page) {
  const dialog = page.getByRole('main', { name: '数据回放', exact: true })
  const slider = dialog.getByRole('slider', { name: '回放位置' })
  await slider.focus(); await slider.press('End')
  await expect(dialog.getByTestId('playback-time')).toHaveText('00:20 / 00:20')
  await expect(dialog.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
  await expect(dialog.locator('.el-loading-mask')).toHaveCount(0)
}


test('按当前位置连续打标、拖动和单击删除', async ({ page }, info) => {
  const dialog = await openPlayback(page)
  let items: any[] = []
  await page.route('**/api/patients/measure/records/999/markers**', async route => {
    const req=route.request(); const uid=new URL(req.url()).pathname.split('/').pop()
    if(req.method()==='GET') return route.fulfill({json:{items,next_cursor:null}})
    if(req.method()==='POST') {
      const data=req.postDataJSON(); const defs=await (await page.request.get('/api/settings/events')).json(); const e=defs.find((x:any)=>x.event_uid===data.event_uid)
      const row={...data,examination_uid:'test',event_name_snapshot:e.name,event_code_snapshot:e.code,event_color_snapshot:e.color,version:1,created_by:1,created_at:1,updated_by:null,updated_at:null,deleted_by:null,deleted_at:null}
      items.push(row);return route.fulfill({status:201,json:row})
    }
    if(req.method()==='PATCH') { const row=items.find(x=>x.marker_uid===uid);Object.assign(row,req.postDataJSON(),{version:row.version+1});return route.fulfill({json:row}) }
    items=items.filter(x=>x.marker_uid!==uid);return route.fulfill({status:204})
  })
  const canvas=(await dialog.locator('canvas').boundingBox())!
  const track = dialog.locator('.playback-transport .el-slider__runway')
  const runway = (await track.boundingBox())!
  await track.click({ position: { x: runway.width * 0.85, y: 1 } })
  const button = dialog.getByRole('group', { name: '事件标记' }).getByRole('button', { name: '眨眼', exact: true })
  await button.click()
  await expect(dialog.locator('.playback-event-line')).toHaveCount(1)
  await seekEnd(page)
  await button.click()
  await expect(dialog.locator('.playback-event-line')).toHaveCount(2)
  expect(items[0].sample_index).toBeLessThan(items[1].sample_index)
  expect(items[1].sample_index).toBe(4999)
  await page.screenshot({ path: info.outputPath('markers.png'), animations: 'disabled' })
  const line=dialog.locator('.playback-event-line').first();const before=(await line.boundingBox())!
  await page.mouse.move(before.x,canvas.y+100);await page.mouse.down();await page.mouse.move(before.x+60,canvas.y+100,{steps:5});await page.mouse.up()
  await expect.poll(()=>items[0].version).toBe(2)
  await expect.poll(async () => (await line.boundingBox())?.x ?? before.x).toBeGreaterThan(before.x + 4)
  await page.mouse.dblclick(canvas.x+700,canvas.y+100)
  await expect(dialog.locator('.playback-event-line')).toHaveCount(2)
  const moved=(await line.boundingBox())!
  await page.mouse.click(moved.x,canvas.y+100)
  await page.getByRole('menuitem',{name:'删除标记',exact:true}).click()
  await expect(dialog.locator('.playback-event-line')).toHaveCount(1)
})

test('重叠候选、取消拖动、失败回退和空事件库仍可编辑', async ({ page }, info) => {
  await page.route('**/api/settings/events', route=>route.fulfill({json:[]}))
  const dialog = await openPlayback(page,32,true)
  const rows = [
    { marker_uid:'11111111-1111-4111-8111-111111111111',examination_uid:'test',event_uid:'a',sample_index:3500,event_name_snapshot:'历史眨眼事件名称很长需要完整提示',event_code_snapshot:'BLINK',event_color_snapshot:'#0071E3',version:1,created_by:1,created_at:1,updated_by:null,updated_at:null,deleted_by:null,deleted_at:null },
    { marker_uid:'22222222-2222-4222-8222-222222222222',examination_uid:'test',event_uid:'b',sample_index:3500,event_name_snapshot:'历史注视',event_code_snapshot:'FIXATION',event_color_snapshot:'#256B45',version:1,created_by:1,created_at:1,updated_by:null,updated_at:null,deleted_by:null,deleted_at:null },
  ]
  let visible = [...rows]; let patches=0
  await page.route('**/api/patients/measure/records/999/markers**', route=> {
    if(route.request().method()==='GET') return route.fulfill({json:{items:visible,next_cursor:null}})
    if(route.request().method()==='PATCH') { patches++;return route.fulfill({status:503,json:{detail:'保存失败'}}) }
    const uid=new URL(route.request().url()).pathname.split('/').pop();visible=visible.filter(row=>row.marker_uid!==uid)
    return route.fulfill({status:204})
  })
  await seekEnd(page)
  await expect(dialog.locator('.playback-event-line')).toHaveCount(2)
  await expect(dialog.getByRole('group', { name: '事件标记' }).getByText('暂无可用事件')).toBeVisible()
  const canvas=(await dialog.locator('canvas').boundingBox())!
  const line=dialog.locator('.playback-event-line').first();const box=(await line.boundingBox())!
  await page.mouse.click(box.x,canvas.y+100)
  await expect(page.getByRole('menuitem',{name:/历史注视/})).toBeVisible()
  await page.screenshot({path:info.outputPath('overlapping-candidates.png'),animations:'disabled'})
  await page.getByRole('menuitem',{name:/历史注视/}).click()
  await page.getByRole('menuitem',{name:'删除标记',exact:true}).click()
  await expect(dialog.locator('.playback-event-line')).toHaveCount(1)
  await page.mouse.move(box.x,canvas.y+100);await page.mouse.down();await page.mouse.move(box.x+80,canvas.y+100)
  await page.keyboard.press('Escape');await page.mouse.up()
  expect(patches).toBe(0)
  await expect.poll(async()=>Math.round((await line.boundingBox())!.x)).toBe(Math.round(box.x))
  await page.mouse.move(box.x,canvas.y+100);await page.mouse.down();await page.mouse.move(box.x+80,canvas.y+100);await page.mouse.up()
  await expect.poll(()=>patches).toBe(1)
  await expect(page.locator('.el-message--error').filter({ hasText: '本地服务暂不可用' })).toBeVisible()
  await expect.poll(async()=>Math.round((await line.boundingBox())!.x)).toBe(Math.round(box.x))
  await page.screenshot({path:info.outputPath('marker-save-failed.png'),animations:'disabled'})
  await page.setViewportSize({width:720,height:900})
  await dialog.locator('.playback-wave-scroll').evaluate(el=>{el.scrollTop=el.scrollHeight})
  await page.screenshot({path:info.outputPath('markers-32-narrow.png'),fullPage:true})
})

test('真实数据库：双账号共享、轮询看到移动、快照不随定义改变', async ({ browser, baseURL }, info) => {
  const extraHTTPHeaders = { 'X-EEG-Client': 'desktop', Origin: baseURL! }
  const first = await browser.newContext({ baseURL, extraHTTPHeaders })
  const second = await browser.newContext({ baseURL, extraHTTPHeaders })
  const a = await first.newPage()
  const b = await second.newPage()
  const eventId = crypto.randomUUID()
  const event = { event_uid: eventId, name: '双账号回放测试标记', code: `E2E_${eventId.slice(0, 8).toUpperCase()}`, color: '#137C8B' }
  const markerId = crypto.randomUUID()
  let markerPath = ''
  let eventVersion = 0
  let markerVersion = 0

  async function login(page: Page, username: string, password: string) {
    await page.goto('/#/login')
    await page.getByLabel('账号', { exact: true }).fill(username)
    await page.getByLabel('密码', { exact: true }).fill(password)
    await page.getByRole('button', { name: '登录工作站' }).click()
    await expect(page).toHaveURL(/#\/workstation\/patients$/)
  }

  try {
    await login(a, 'demo', 'Demo123456')
    await login(b, 'second', 'Other123456')
    const owner = await (await a.request.get('/api/auth/me')).json()
    const eegNumber = `SIMPLAY-${owner.id}-01`
    const response = await a.request.get('/api/patients/records', { params: { eeg_number: eegNumber } })
    await expect(response).toBeOK()
    const records: RecordPage = await response.json()
    expect(records.items).toHaveLength(1)
    const record = records.items[0]!
    expect(record.sample_rate).toBe(250)
    const markers = `/api/patients/${record.patient_id}/records/${record.id}/markers`
    markerPath = `${markers}/${markerId}`

    const created = await a.request.post('/api/settings/events/batch', { data: { created: [event] } })
    await expect(created).toBeOK()
    const events: EventDefinition[] = await created.json()
    eventVersion = events.find(item => item.event_uid === eventId)!.version
    const saved = await a.request.post(markers, {
      data: { marker_uid: markerId, event_uid: eventId, event_version: eventVersion, sample_index: 20000 },
    })
    expect(saved.status()).toBe(201)
    const original: PlaybackEventMarker = await saved.json()
    markerVersion = original.version

    await a.getByRole('menuitem', { name: '数据管理', exact: true }).click()
    await a.getByRole('searchbox', { name: '检查号或患者姓名' }).fill(eegNumber)
    await a.getByRole('row').filter({ hasText: eegNumber }).getByRole('button', { name: '回放', exact: true }).click()
    const dialog = a.getByRole('main', { name: '数据回放', exact: true })
    await expect(dialog.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
    await dialog.getByRole('slider', { name: '回放位置' }).press('End')
    const line = dialog.locator(`[data-marker="${markerId}"]`)
    await expect(line).toBeVisible()
    const originalPosition = await line.evaluate(el => el.getBoundingClientRect().x)

    const moved = await b.request.patch(markerPath, { data: { version: markerVersion, sample_index: 21000 } })
    await expect(moved).toBeOK()
    const updated: PlaybackEventMarker = await moved.json()
    markerVersion = updated.version
    expect(updated.updated_by).not.toBe(original.created_by)
    await expect.poll(() => line.evaluate(el => el.getBoundingClientRect().x), { timeout: 6000 }).toBeGreaterThan(originalPosition)

    const changed = await b.request.post('/api/settings/events/batch', {
      data: { updated: [{ ...event, version: eventVersion, name: '改名后的测试标记', color: '#A54837' }] },
    })
    await expect(changed).toBeOK()
    const currentEvents: EventDefinition[] = await changed.json()
    eventVersion = currentEvents.find(item => item.event_uid === eventId)!.version
    const persisted = await b.request.get(markers, { params: { start_sample: 21000, end_sample: 21001 } })
    await expect(persisted).toBeOK()
    expect((await persisted.json()).items).toContainEqual(expect.objectContaining({
      marker_uid: markerId, event_name_snapshot: event.name, event_color_snapshot: event.color,
    }))
    await expect(line).toContainText(event.name)
    await expect(line).toHaveCSS('color', 'rgb(19, 124, 139)')
    await a.screenshot({ path: info.outputPath('shared-real.png') })
  } finally {
    try {
      if (markerVersion) await a.request.delete(markerPath, { data: { version: markerVersion } })
      if (eventVersion) await a.request.post('/api/settings/events/batch', { data: { deleted: [{ event_uid: eventId, version: eventVersion }] } })
    } finally {
      await Promise.all([first.close(), second.close()])
    }
  }
})

test('直接打标退出尺子，播放中打标暂停回放', async ({ page }) => {
  const dialog = await openPlayback(page)
  const writes: number[] = []
  await page.route('**/api/patients/measure/records/999/markers**', route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: { items: [], next_cursor: null } })
    const data = route.request().postDataJSON()
    writes.push(data.sample_index)
    return route.fulfill({ status: 201, json: { ...data, version: 1, deleted_at: null,
      event_name_snapshot: '眨眼', event_color_snapshot: '#0071E3', event_code_snapshot: 'BLINK' } })
  })
  await seekEnd(page)
  const marker = dialog.getByRole('group', { name: '事件标记' }).getByRole('button', { name: '眨眼', exact: true })
  const ruler = dialog.getByRole('button', { name: '框选测量', exact: true })
  await ruler.click()
  await marker.click()
  await expect(ruler).toHaveAttribute('aria-pressed', 'false')
  await expect.poll(() => writes.length).toBe(1)
  await dialog.getByRole('button', { name: '播放', exact: true }).click()
  await expect(dialog.getByRole('button', { name: '暂停', exact: true })).toBeVisible()
  await expect(marker).toBeEnabled()
  await marker.click()
  await expect(dialog.getByRole('button', { name: '播放', exact: true })).toBeVisible()
  await expect.poll(() => writes.length).toBe(2)
  expect(writes[0]).toBe(4999)
  expect(writes[1]).toBeLessThan(4999)
})

test('单击标记名称按名称所属标记删除，不误中相邻竖线', async ({page})=>{
  const dialog=await openPlayback(page)
  const base={examination_uid:'e',event_uid:'a',event_code_snapshot:'CODE',event_color_snapshot:'#0071E3',version:1,created_by:1,created_at:1,updated_by:null,updated_at:null,deleted_by:null,deleted_at:null}
  let rows=[{...base,marker_uid:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',sample_index:3000,event_name_snapshot:'甲事件名称'},{...base,marker_uid:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',sample_index:3050,event_name_snapshot:'乙事件'}]
  let deleted=''
  await page.route('**/api/patients/measure/records/999/markers**',route=>{
    if(route.request().method()==='GET')return route.fulfill({json:{items:rows,next_cursor:null}})
    deleted=new URL(route.request().url()).pathname.split('/').pop()!;rows=rows.filter(row=>row.marker_uid!==deleted);return route.fulfill({status:204})
  })
  await seekEnd(page);await expect(dialog.locator('.playback-event-line')).toHaveCount(2)
  const name=dialog.locator('.playback-event-name').filter({hasText:'甲事件名称'});const nameBox=(await name.boundingBox())!
  const other=(await dialog.locator('[data-marker="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"]').boundingBox())!
  expect(other.x).toBeGreaterThan(nameBox.x);expect(other.x).toBeLessThan(nameBox.x+nameBox.width)
  await page.mouse.click(other.x,nameBox.y+nameBox.height/2)
  await page.getByRole('menuitem',{name:'删除标记',exact:true}).click()
  expect(deleted).toBe('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa')
})

test('事件工具栏平铺、两端箭头滚动并在当前位置直接打标', async ({page}, info)=>{
  const definitions = Array.from({ length: 20 }, (_, index) => ({
    event_uid: String(index), name: `测试事件${index + 1}`, code: `EVENT_${index + 1}`, color: '#2A6EE9', version: 1,
  }))
  await page.route('**/api/settings/events', route => route.fulfill({ json: definitions }))
  const dialog = await openPlayback(page)
  const samples: number[] = []
  await page.route('**/api/patients/measure/records/999/markers**', route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: { items: [], next_cursor: null } })
    const data = route.request().postDataJSON()
    samples.push(data.sample_index)
    const event = definitions.find(row => row.event_uid === data.event_uid)!
    return route.fulfill({ status: 201, json: { ...data, version: 1, deleted_at: null,
      event_name_snapshot: event.name, event_color_snapshot: event.color, event_code_snapshot: event.code } })
  })
  const toolbar = dialog.getByRole('group', { name: '事件标记', exact: true })
  const help = toolbar.getByRole('button', { name: '事件标记说明', exact: true })
  const helpIcon = help.locator('img')
  await expect(helpIcon).toHaveCSS('width', '16px')
  await expect.poll(() => helpIcon.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBe(16)
  await help.hover()
  await expect(page.getByRole('tooltip', { name: '点击事件在当前时间点添加事件标记' })).toBeVisible()
  await page.screenshot({ path: info.outputPath('event-help-tooltip.png'), animations: 'disabled' })
  const firstEvent = toolbar.getByRole('button', { name: '测试事件1', exact: true })
  const lastEvent = toolbar.getByRole('button', { name: '测试事件20', exact: true })
  await expect(firstEvent).toBeVisible()
  await expect(firstEvent).toBeDisabled()
  await seekEnd(page)
  await expect(firstEvent).toBeEnabled()
  await expect(firstEvent).toHaveCSS('height', '36px')
  await expect(firstEvent.locator('svg, .playback-event-color')).toHaveCount(0)
  const previous = toolbar.getByRole('button', { name: '向左滑动事件标记' })
  const next = toolbar.getByRole('button', { name: '向右滑动事件标记' })
  await expect(previous).toBeDisabled()
  await expect(next).toBeEnabled()
  await firstEvent.click()
  await expect.poll(() => samples).toEqual([4999])
  await expect(dialog.locator('.playback-event-name')).toHaveText('测试事件1')
  await page.screenshot({ path: info.outputPath('event-toolbar-playback.png'), animations: 'disabled' })
  await page.setViewportSize({ width: 720, height: 900 })
  await expect(next).toBeEnabled()
  await next.click()
  await expect(previous).toBeEnabled()
  await previous.click()
  await expect(previous).toBeDisabled()
  const viewport = toolbar.locator('.waveform-event-scroll')
  for (let i = 0; i < definitions.length && await next.isEnabled(); i++) {
    const target = await viewport.evaluate(el => Math.min(el.scrollWidth - el.clientWidth, el.scrollLeft + el.clientWidth))
    await next.click()
    await expect.poll(() => viewport.evaluate(el => el.scrollLeft)).toBeGreaterThanOrEqual(target - 1)
  }
  await expect(next).toBeDisabled()
  await lastEvent.click()
  await expect.poll(() => samples).toEqual([4999, 4999])
  await page.screenshot({ path: info.outputPath('event-toolbar-narrow.png'), animations: 'disabled' })
})

test('平铺事件加载失败使用顶部提示，重新打开回放时恢复', async ({ page }) => {
  let fail = true
  await page.route('**/api/settings/events', route => fail
    ? route.fulfill({ status: 503, json: { detail: '加载失败' } })
    : route.fallback())
  const dialog = await openPlayback(page)
  const toolbar = dialog.getByRole('group', { name: '事件标记', exact: true })
  await expect(page.locator('.el-message--error').filter({ hasText: '本地服务暂不可用' })).toBeVisible()
  await expect(toolbar.getByRole('alert')).toHaveCount(0)
  await expect(toolbar.getByRole('button', { name: '重试加载事件' })).toHaveCount(0)
  fail = false
  await page.goBack()
  await page.getByRole('row').filter({ hasText: 'MEASURE-TEST' }).getByRole('button', { name: '回放', exact: true }).click()
  await expect(toolbar.getByRole('button', { name: '眨眼', exact: true })).toBeVisible()
})

test('直接操作：标签边缘不裁切、悬停加粗和左键删除', async ({page}, info)=>{
  await page.clock.install()
  const dialog=await openPlayback(page)
  const base={examination_uid:'e',event_uid:'a',event_code_snapshot:'CODE',event_color_snapshot:'#0071E3',version:1,created_by:1,created_at:1,updated_by:null,updated_at:null,deleted_by:null,deleted_at:null}
  let rows=[{...base,marker_uid:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',sample_index:3200,event_name_snapshot:'注视标记名称'},{...base,marker_uid:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',sample_index:4950,event_name_snapshot:'靠右标记长名称'}]
  let deleted=''
  await page.route('**/api/patients/measure/records/999/markers**',route=>{
    if(route.request().method()==='GET')return route.fulfill({json:{items:rows,next_cursor:null}})
    deleted=new URL(route.request().url()).pathname.split('/').pop()!;rows=rows.filter(row=>row.marker_uid!==deleted);return route.fulfill({status:204})
  })
  await seekEnd(page)
  const canvas=(await dialog.locator('canvas').boundingBox())!
  const line=dialog.locator('[data-marker="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"]')
  await expect(line).toBeVisible()
  const right = dialog.getByText('靠右标记长名称', { exact: true })
  const rightBox = (await right.boundingBox())!
  expect(rightBox.x + rightBox.width).toBeLessThanOrEqual(canvas.x + canvas.width + 1)
  await expect.poll(() => right.evaluate(el => el.clientWidth >= el.scrollWidth)).toBe(true)
  await expect(line).toHaveCSS('border-left-style', 'dashed')
  await expect(line.locator('.playback-event-name')).toHaveCSS('background-color', 'rgb(0, 113, 227)')
  const before=(await line.boundingBox())!
  await page.mouse.move(before.x,canvas.y+100)
  await expect(line).toHaveCSS('border-left-width','3px')
  const hoverLine=(await line.boundingBox())!;const hoverName=(await line.locator('.playback-event-name').boundingBox())!
  expect(Math.abs(hoverName.x+hoverName.width/2-hoverLine.x-hoverLine.width/2)).toBeLessThan(0.1)
  await page.mouse.move(before.x+30,canvas.y+100)
  await expect(line).toHaveCSS('border-left-width','1px')
  await page.mouse.click(before.x,canvas.y+100,{button:'right'})
  await expect(page.getByRole('menuitem',{name:'删除标记',exact:true})).toHaveCount(0)
  const slider=dialog.getByRole('slider',{name:'回放位置'})
  await slider.focus();await slider.press('End');await slider.press('ArrowLeft')
  await expect(dialog.getByTestId('playback-time')).toHaveText('00:19 / 00:20')
  await expect(dialog.locator('.el-loading-mask')).toHaveCount(0)
  // Freeze time between locating and clicking a moving 1px line.
  await page.clock.pauseAt(new Date(await page.evaluate(()=>Date.now())+1000))
  await dialog.getByRole('button',{name:'播放',exact:true}).click()
  await expect(dialog.getByRole('button',{name:'暂停',exact:true})).toBeVisible()
  const moving=(await line.boundingBox())!
  await page.mouse.click(moving.x,canvas.y+100)
  await page.clock.runFor(600)
  await expect(dialog.getByRole('button',{name:'播放',exact:true})).toBeVisible()
  const remove=page.getByRole('menuitem',{name:'删除标记',exact:true})
  await expect(remove).toBeVisible();await expect(remove).toHaveCSS('font-size','14px')
  await expect.poll(() => remove.evaluate(el=>{const p=el.closest('.el-popper')!;return getComputedStyle(p).opacity==='1'&&p.getBoundingClientRect().height>=p.clientHeight-1})).toBe(true)
  await page.screenshot({path:info.outputPath('marker-click-delete.png')})
  await remove.click();expect(deleted).toBe('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa')
})

test('直接删除失败可见，保留标记并可再次删除', async ({page})=>{
  const dialog=await openPlayback(page)
  let rows=[{marker_uid:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',examination_uid:'e',event_uid:'a',sample_index:3200,event_name_snapshot:'注视',event_code_snapshot:'CODE',event_color_snapshot:'#0071E3',version:1,created_by:1,created_at:1,updated_by:null,updated_at:null,deleted_by:null,deleted_at:null}]
  let fail=true
  await page.route('**/api/patients/measure/records/999/markers**',route=>{
    if(route.request().method()==='GET')return route.fulfill({json:{items:rows,next_cursor:null}})
    if(fail)return route.fulfill({status:503,json:{detail:'保存失败'}})
    rows=[];return route.fulfill({status:204})
  })
  await seekEnd(page)
  const line=dialog.locator('.playback-event-line')
  async function remove() {const rect=(await line.boundingBox())!;await page.mouse.click(rect.x+rect.width/2,rect.y+50);await page.getByRole('menuitem',{name:'删除标记',exact:true}).click()}
  await expect(line).toHaveCount(1);await remove()
  await expect(page.locator('.el-message--error').filter({ hasText: '本地服务暂不可用' })).toBeVisible()
  await expect(line).toHaveCount(1)
  fail=false;await remove();await expect(line).toHaveCount(0);await expect(dialog.getByRole('alert')).toHaveCount(0)
})

test('重叠标记拖动先选候选，不误删除，已选候选可移动', async ({page})=>{
  const dialog=await openPlayback(page)
  const base={examination_uid:'e',event_uid:'a',sample_index:3500,event_code_snapshot:'CODE',event_color_snapshot:'#0071E3',version:1,created_by:1,created_at:1,updated_by:null,updated_at:null,deleted_by:null,deleted_at:null}
  let rows=[{...base,marker_uid:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',event_name_snapshot:'候选甲'},{...base,marker_uid:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',event_name_snapshot:'候选乙'}]
  let deletes=0;let moved=''
  await page.route('**/api/patients/measure/records/999/markers**',route=>{
    const req=route.request();if(req.method()==='GET')return route.fulfill({json:{items:rows,next_cursor:null}})
    if(req.method()==='DELETE'){deletes++;return route.fulfill({status:204})}
    moved=new URL(req.url()).pathname.split('/').pop()!;rows=rows.map(row=>row.marker_uid===moved?{...row,...req.postDataJSON(),version:row.version+1}:row)
    return route.fulfill({json:rows.find(row=>row.marker_uid===moved)})
  })
  await seekEnd(page)
  const line=dialog.locator('[data-marker="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"]')
  async function drag() {const rect=(await line.boundingBox())!;await page.mouse.move(rect.x+rect.width/2,rect.y+70);await page.mouse.down();await page.mouse.move(rect.x+70,rect.y+70,{steps:5});await page.mouse.up()}
  await drag();await page.getByRole('menuitem').filter({hasText:'候选乙'}).click()
  expect(deletes).toBe(0);await expect(dialog.locator('.playback-event-line')).toHaveCount(2)
  await drag();await expect.poll(()=>moved).toBe('bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb')
  expect(deletes).toBe(0);expect(rows.find(row=>row.marker_uid===moved)!.sample_index).toBeGreaterThan(3500)
})

test('频繁打标保持单行，重叠名称小幅错开，极密可展开选中',async({page},info)=>{
  const dialog=await openPlayback(page)
  const base={examination_uid:'e',event_uid:'a',event_code_snapshot:'COOP',event_color_snapshot:'#0071E3',version:1,created_by:1,created_at:1,updated_by:null,updated_at:null,deleted_by:null,deleted_at:null}
  let rows=Array.from({length:12},(_,i)=>({...base,marker_uid:`sparse-${i}`,sample_index:2800+i*125,event_name_snapshot:'合作'}))
  await page.route('**/api/patients/measure/records/999/markers**',route=>route.fulfill({json:{items:rows,next_cursor:null}}))
  await seekEnd(page)
  await expect(dialog.locator('.playback-event-name')).toHaveCount(12)
  await page.screenshot({path:info.outputPath('all-cooperation-labels.png'),animations:'disabled'})
  const initialPlotTop=(await dialog.locator('.playback-event-line').first().boundingBox())!.y
  rows=Array.from({length:3},(_,i)=>({...base,marker_uid:`stacked-${i}`,sample_index:3500,event_name_snapshot:`合作${i}`}))
  await page.evaluate(()=>window.dispatchEvent(new Event('focus')))
  await expect(dialog.locator('.playback-event-name')).toHaveCount(3)
  await expect(dialog.getByRole('button',{name:/更多.*个标记/})).toHaveCount(0)
  const singleRow=await dialog.locator('.playback-event-name').evaluateAll(elements=>elements.map(el=>{const b=el.getBoundingClientRect();return {x:b.x,y:b.y}}))
  expect(new Set(singleRow.map(b=>b.y)).size).toBe(1)
  expect(new Set(singleRow.map(b=>b.x)).size).toBe(3)
  expect((await dialog.locator('.playback-event-line').first().boundingBox())!.y).toBe(initialPlotTop)

  await page.screenshot({path:info.outputPath('single-row-offset-labels.png'),animations:'disabled'})
  rows=Array.from({length:6},(_,i)=>({...base,marker_uid:`dense-${i}`,sample_index:3500,event_name_snapshot:`合作${i}`}))
  await page.evaluate(()=>window.dispatchEvent(new Event('focus')))
  const more=dialog.getByRole('button',{name:'更多3个标记',exact:true})
  await expect(more).toBeVisible();await expect(dialog.locator('.playback-event-name')).toHaveCount(3)
  await more.click();await page.getByRole('menuitem',{name:/合作5/}).click()
  await expect(dialog.locator('[data-marker="dense-5"] .playback-event-name')).toBeVisible()
  await expect(page.getByRole('menuitem',{name:/合作4/})).toBeHidden()
  await page.screenshot({path:info.outputPath('dense-labels-selected.png'),animations:'disabled'})
  const canvas=(await dialog.locator('canvas').boundingBox())!
  const labelBoxes=await dialog.locator('.playback-event-name').evaluateAll(elements=>elements.map(el=>{const b=el.getBoundingClientRect();return {top:b.top,bottom:b.bottom}}))
  for(const label of labelBoxes){expect(label.top).toBeGreaterThanOrEqual(canvas.y);expect(label.bottom).toBeLessThanOrEqual(canvas.y+40)}
  await dialog.getByRole('button',{name:'框选测量',exact:true}).click()
  const trace=(await dialog.locator('.playback-event-line').first().boundingBox())!
  const rowHeight=trace.height/8
  await page.mouse.move(canvas.x+220,trace.y+rowHeight+2);await page.mouse.down()
  await page.mouse.move(canvas.x+320,trace.y+2*rowHeight-2,{steps:4});await page.mouse.up()
  await expect(dialog.getByRole('status',{name:'测量结果',exact:true})).toContainText('最大幅值(CH2)：86 µV')
  await dialog.getByRole('button',{name:'框选测量',exact:true}).click()
  await page.setViewportSize({width:1024,height:768})
  await expect(more).toBeVisible()
  await page.screenshot({path:info.outputPath('dense-labels-narrow.png'),animations:'disabled'})
  const narrowCanvas=(await dialog.locator('canvas').boundingBox())!
  for(const label of await dialog.locator('.playback-event-name').all()){
    const box=(await label.boundingBox())!;expect(box.x).toBeGreaterThanOrEqual(narrowCanvas.x);expect(box.x+box.width).toBeLessThanOrEqual(narrowCanvas.x+narrowCanvas.width+1)
  }

})

test('极密30条长名称展开受视口约束，滚动可选最后一项',async({page},info)=>{
  const dialog=await openPlayback(page)
  await page.setViewportSize({width:800,height:768})
  const base={examination_uid:'e',event_uid:'a',event_code_snapshot:'COOP',event_color_snapshot:'#0071E3',version:1,created_by:1,created_at:1,updated_by:null,updated_at:null,deleted_by:null,deleted_at:null,sample_index:3500}
  const rows=Array.from({length:30},(_,i)=>({...base,marker_uid:`long-${String(i).padStart(2,'0')}`,event_name_snapshot:`合作${i}${'长'.repeat(60)}`}))
  await page.route('**/api/patients/measure/records/999/markers**',route=>route.fulfill({json:{items:rows,next_cursor:null}}))
  await seekEnd(page)
  await dialog.getByRole('button',{name:'更多29个标记',exact:true}).click()
  const last=page.getByRole('menuitem').filter({hasText:'合作29'})
  await expect(last).toBeAttached()
  await expect.poll(()=>last.evaluate(el=>getComputedStyle(el.closest('.el-dropdown__popper')!).opacity)).toBe('1')
  const box=await last.evaluate(el=>{const b=el.closest('.el-dropdown__popper')!.getBoundingClientRect();return {height:b.height,width:b.width,left:b.left,right:b.right,top:b.top,bottom:b.bottom}})
  expect(box.height).toBeLessThanOrEqual(736);expect(box.width).toBeLessThanOrEqual(768)
  expect(box.left).toBeGreaterThanOrEqual(0);expect(box.right).toBeLessThanOrEqual(800)
  expect(box.top).toBeGreaterThanOrEqual(0);expect(box.bottom).toBeLessThanOrEqual(768)
  await last.scrollIntoViewIfNeeded()
  await expect.poll(async()=>{const b=(await last.boundingBox())!;return b.y>=0&&b.y+b.height<=768}).toBe(true)
  await page.screenshot({path:info.outputPath('dense-long-label-menu.png'),animations:'disabled'})
  await last.click()
  await expect(dialog.locator('[data-marker="long-29"] .playback-event-name')).toBeVisible()
})
