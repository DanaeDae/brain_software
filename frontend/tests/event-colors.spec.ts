import {expect,test} from '@playwright/test'

test('默认配色：40种不重复、白底对比、大小写避重、稳定选择',async({page})=>{
  await page.goto('/#/login')
  const result=await page.evaluate(async()=>{
    // @ts-expect-error Vite模块
    const {nextEventColor,colorContrast}=await import('/src/events/colors.ts')
    const original=['#0071E3','#256B45','#875500'];const used=[...original];const generated=[]
    for(let i=0;i<40;i++){const color=nextEventColor(used);generated.push(color);used.push(color)}
    return {generated,contrasts:generated.map((c:string)=>colorContrast(c)),stable:nextEventColor(original)===nextEventColor([...original].reverse()),caseSafe:nextEventColor(original.map(c=>c.toLowerCase()))===generated[0],white:colorContrast('#FFFFFF'),black:colorContrast('#000000')}
  })
  expect(new Set([...result.generated,'#0071E3','#256B45','#875500']).size).toBe(43)
  expect(result.generated.every((c:string)=>/^#[0-9A-F]{6}$/.test(c))).toBe(true)
  expect(result.contrasts.every((c:number)=>c>=4.5)).toBe(true)
  expect(result.stable).toBe(true);expect(result.caseSafe).toBe(true)
  expect(result.white).toBe(1);expect(result.black).toBe(21)
})

test('新增事件草稿逐个避重，保存重开保持颜色',async({page},info)=>{
  await page.goto('/#/login');await page.getByLabel('账号',{exact:true}).fill('demo');await page.getByLabel('密码',{exact:true}).fill('Demo123456');await page.getByRole('button',{name:'登录工作站'}).click();await page.getByRole('button',{name:'设置',exact:true}).click()
  const dialog=page.getByRole('dialog',{name:'系统设置',exact:true});await dialog.getByRole('tab',{name:'事件标记',exact:true}).click()
  const baseline=await(await page.request.get('/api/settings/events')).json();const names:string[]=[];const colors:string[]=[]
  for(let i=0;i<5;i++){
    const name=`自动配色${Date.now()}-${i}`;names.push(name)
    await dialog.getByRole('button',{name:'新增事件',exact:true}).click();await dialog.getByRole('textbox',{name:'事件名称',exact:true}).fill(name);await page.keyboard.press('Enter')
    const description=await dialog.getByRole('button',{name:`更改颜色：${name}`,exact:true}).getAttribute('aria-description');colors.push(description!.match(/#[0-9a-f]{6}/i)![0].toUpperCase())
  }
  expect(new Set([...baseline.map((e:any)=>e.color),...colors]).size).toBe(new Set(baseline.map((e:any)=>e.color)).size+5)
  await expect.poll(async () => (await (await page.request.get('/api/settings/events')).json()).filter((row: { name: string }) => names.includes(row.name)).length).toBe(5)
  await page.screenshot({path:info.outputPath('event-default-colors.png'),animations:'disabled'})
  await dialog.getByRole('button',{name:'关闭',exact:true}).last().click();await page.getByRole('button',{name:'设置',exact:true}).click();await dialog.getByRole('tab',{name:'事件标记',exact:true}).click()
  for(let i=0;i<names.length;i++)await expect(dialog.getByRole('button',{name:`更改颜色：${names[i]}`,exact:true})).toHaveAttribute('aria-description',new RegExp(colors[i]!,'i'))
  const all=await(await page.request.get('/api/settings/events')).json();const deleted=all.filter((e:any)=>names.includes(e.name)).map((e:any)=>({event_uid:e.event_uid,version:e.version}))
  await page.evaluate(async deleted=>{await fetch('/api/settings/events/batch',{method:'POST',headers:{'Content-Type':'application/json','X-EEG-Client':'desktop'},body:JSON.stringify({deleted})})},deleted)
})
