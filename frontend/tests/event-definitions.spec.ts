import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'
test('事件草稿保存后重新打开仍存在', async ({ page }) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '系统设置', exact: true })
  await dialog.getByRole('tab', { name: '事件标记', exact: true }).click()
  await dialog.getByRole('button', { name: '新增事件', exact: true }).click()
  const name = `持久事件${Date.now()}`
  await dialog.getByRole('textbox', { name: '事件名称', exact: true }).fill(name)
  await dialog.getByRole('textbox', { name: '事件名称', exact: true }).press('Enter')
  await expect(page.locator('.el-message--success').filter({ hasText: '事件配置已保存' })).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '保存', exact: true })).toHaveCount(0)
  await dialog.getByRole('button', { name: '关闭', exact: true }).last().click()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await dialog.getByRole('tab', { name: '事件标记', exact: true }).click()
  await expect(dialog.getByRole('button', { name: `编辑事件名称：${name}`, exact: true })).toBeVisible()
  await page.screenshot({ path: fileURLToPath(new URL('../../.superpowers/sdd/2026-11-05-playback-event-markers/qa/settings.png', import.meta.url)) })
  const definitions = await (await page.request.get('/api/settings/events')).json()
  const saved = definitions.find((row: any) => row.name === name)
  await page.evaluate(async row => { await fetch('/api/settings/events/batch', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-EEG-Client': 'desktop' }, body: JSON.stringify({ deleted: [{event_uid:row.event_uid,version:row.version}] }) }) }, saved)
})

for (const choice of ['保留我的更改', '使用最新内容']) {
test(`版本冲突刷新保留草稿，明确选择后使用新版本保存：${choice}`, async ({page}, info)=>{
  const original={event_uid:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',name:'原事件',code:'EYE-01',color:'#0071E3',type:'custom',version:1,created_by:1,created_at:1,updated_by:null,updated_at:null,deleted_by:null,deleted_at:null}
  let remote={...original};let attempt=0;const bodies:any[]=[]
  await page.route('**/api/settings/events',route=>route.fulfill({json:[remote]}))
  await page.route('**/api/settings/events/batch',route=>{
    const body=route.request().postDataJSON();bodies.push(body)
    if(++attempt===1){remote={...remote,name:'远端改名',version:2};return route.fulfill({status:409,json:{detail:'事件已被其他账号修改'}})}
    return route.fulfill({json:[{...remote,...body.updated[0],version:3},...body.created.map((row:any)=>({...original,...row}))]})
  })
  await page.goto('/#/login');await page.getByLabel('账号',{exact:true}).fill('demo');await page.getByLabel('密码',{exact:true}).fill('Demo123456');await page.getByRole('button',{name:'登录工作站'}).click();await page.getByRole('button',{name:'设置',exact:true}).click()
  const dialog=page.getByRole('dialog',{name:'系统设置',exact:true});await dialog.getByRole('tab',{name:'事件标记',exact:true}).click()
  await dialog.getByRole('button',{name:'编辑事件名称：原事件',exact:true}).dblclick();await dialog.getByRole('textbox',{name:'事件名称',exact:true}).fill('我的改名');await page.keyboard.press('Enter')
  await dialog.getByRole('button',{name:'新增事件',exact:true}).click();await dialog.getByRole('textbox',{name:'事件名称',exact:true}).fill('尚未保存的新事件');await page.keyboard.press('Enter')
  await dialog.getByRole('button',{name:'刷新并保留草稿',exact:true}).click()
  await expect(dialog.getByRole('button',{name:'编辑事件名称：尚未保存的新事件',exact:true})).toBeVisible()
  await page.screenshot({path:info.outputPath('events-conflict.png'),animations:'disabled'})
  await dialog.getByRole('button',{name:choice,exact:true}).click()
  await expect.poll(() => bodies.length).toBe(2)
  if (choice === '保留我的更改') expect(bodies[1].updated[0]).toMatchObject({version:2,name:'我的改名'})
  else { expect(bodies[1].updated).toEqual([]);await expect(dialog.getByRole('button',{name:'编辑事件名称：远端改名',exact:true})).toBeVisible() }
  expect(bodies[1].created[0].name).toBe('尚未保存的新事件')
})

}
