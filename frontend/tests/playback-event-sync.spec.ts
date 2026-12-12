import { expect, test } from '@playwright/test'
test('迟到查询、分页去重与拖动期间保留本地行', async ({ page }) => {
  await page.goto('/#/login')
  const result = await page.evaluate(async () => {
    // @ts-expect-error Vite测试夹具
    const { harness, eventsApi, nextTick } = await import('/tests/fixtures/event-marker-harness.ts')
    const row = (version:number,index=100) => ({ marker_uid:'one',examination_uid:'e',event_uid:'a',sample_index:index,event_name_snapshot:'眨眼',event_code_snapshot:'BLINK',event_color_snapshot:'#0071E3',version,created_by:1,created_at:1,updated_by:null,updated_at:null,deleted_by:null,deleted_at:null })
    let resolveOld: (value:any)=>void = () => {}; let calls=0
    eventsApi.listMarkers = async () => { calls++; if(calls===1)return new Promise(resolve=>{resolveOld=resolve});return {items:[row(2,3000)],next_cursor:null} }
    const h=harness();h.display.value={...h.display.value,position:5000};await nextTick();await h.state.refresh()
    resolveOld({items:[row(1)],next_cursor:null});await nextTick();await nextTick()
    const late=h.state.markers.value.map((x:any)=>x.version)
    let page=0;eventsApi.listMarkers=async()=>++page===1?{items:[row(3,3000)],next_cursor:'next'}:{items:[row(2,3000)],next_cursor:null}
    await h.state.refresh();const dedup=h.state.markers.value.map((x:any)=>x.version)
    h.draggingUid.value='one';eventsApi.listMarkers=async()=>({items:[row(4,3200)],next_cursor:null})
    await h.state.refresh();const dragging=h.state.markers.value[0].sample_index
    h.draggingUid.value=null;await h.state.refresh();const remote=h.state.markers.value[0].sample_index
    h.close();return {late,dedup,dragging,remote}
  })
  expect(result).toEqual({late:[2],dedup:[3],dragging:3000,remote:3200})
})

test('隐藏与卸载停止轮询、记录切换隔离未完成的写请求', async ({ page }) => {
  await page.clock.install()
  await page.goto('/#/login')
  await page.evaluate(async()=>{
    // @ts-expect-error Vite测试夹具
    const {harness,eventsApi}=await import('/tests/fixtures/event-marker-harness.ts')
    const w=window as any;w.calls=0
    eventsApi.listMarkers=async()=>{w.calls++;return {items:[],next_cursor:null}}
    w.h=harness()
  })
  await page.clock.runFor(3100)
  expect(await page.evaluate(()=>(window as any).calls)).toBeGreaterThanOrEqual(2)
  await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'));(window as any).saved=(window as any).calls})
  await page.clock.runFor(6100)
  expect(await page.evaluate(()=>(window as any).calls===(window as any).saved)).toBe(true)
  await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,value:false});document.dispatchEvent(new Event('visibilitychange'))})
  const result=await page.evaluate(async()=>{
    // @ts-expect-error Vite测试夹具
    const {eventsApi,nextTick}=await import('/tests/fixtures/event-marker-harness.ts')
    const w=window as any;let finish:(x:any)=>void=()=>{}
    eventsApi.createMarker=async()=>new Promise(resolve=>{finish=resolve})
    const operation=w.h.state.createAt(100,{event_uid:'a',version:1})
    w.h.recordId.value=2;await nextTick()
    finish({marker_uid:'late',version:1,deleted_at:null});await operation
    const ids=w.h.state.markers.value.map((x:any)=>x.marker_uid)
    w.h.close();w.saved=w.calls
    return ids
  })
  expect(result).toEqual([])
  await page.clock.runFor(6100)
  expect(await page.evaluate(()=>(window as any).calls===(window as any).saved)).toBe(true)
})

test('成功轮询不能清除尚未重试的写入失败提示', async ({page})=>{
  await page.goto('/#/login')
  const error=await page.evaluate(async()=>{
    // @ts-expect-error Vite测试夹具
    const {harness,eventsApi}=await import('/tests/fixtures/event-marker-harness.ts')
    eventsApi.listMarkers=async()=>({items:[],next_cursor:null})
    eventsApi.createMarker=async()=>{throw new Error('标记未保存，请重试')}
    const h=harness();await h.state.createAt(100,{event_uid:'a',version:1});await h.state.refresh()
    const message=h.state.error.value;h.close();return message
  })
  expect(error).toBe('标记未保存，请重试')
})

test('连续播放每帧更新时间不能逐帧重发标记请求', async ({page})=>{
  await page.clock.install();await page.goto('/#/login')
  await page.evaluate(async()=>{
    // @ts-expect-error Vite测试夹具
    const {harness,eventsApi}=await import('/tests/fixtures/event-marker-harness.ts')
    const w=window as any;w.reads=0;w.aborted=0
    eventsApi.listMarkers=async(_p:any,_r:any,_q:any,signal:AbortSignal)=>{ w.reads++; signal.addEventListener('abort',()=>w.aborted++);return {items:[],next_cursor:null} }
    w.h=harness();w.h.playing.value=true
  })
  for(let frame=0;frame<60;frame++) {
    await page.evaluate(()=>{const h=(window as any).h;h.display.value={...h.display.value,position:h.display.value.position+4}})
    await page.clock.runFor(16)
  }
  const counts=await page.evaluate(()=>{const w=window as any;const result={reads:w.reads,aborted:w.aborted};w.h.close();return result})
  expect(counts.reads).toBeLessThanOrEqual(2)
  expect(counts.aborted).toBe(0)
})

test('首次从零播放预读历史标记，不等暂停，未播放的标记不绘出',async({page})=>{
  await page.goto('/#/login')
  const result=await page.evaluate(async()=>{
    // @ts-expect-error Vite测试夹具
    const {harness,eventsApi,nextTick}=await import('/tests/fixtures/event-marker-harness.ts')
    // @ts-expect-error Vite模块
    const {markerXAt}=await import('/src/waveform/eventMarkers.ts')
    const rows=[100,3000].map((sample_index,i)=>({marker_uid:String(i),examination_uid:'e',event_uid:'a',sample_index,event_name_snapshot:'合作',event_code_snapshot:'COOP',event_color_snapshot:'#0071E3',version:1,created_by:1,created_at:1,updated_by:null,updated_at:null,deleted_by:null,deleted_at:null}))
    const queries:any[]=[]
    eventsApi.listMarkers=async(_p:any,_r:any,q:any)=>{queries.push(q);return {items:rows.filter(r=>r.sample_index>=q.start_sample&&r.sample_index<q.end_sample),next_cursor:null}}
    const h=harness(0,20000);h.playing.value=true;await nextTick();await nextTick()
    h.display.value={...h.display.value,position:200};await nextTick();await nextTick()
    const found=h.state.markers.value.some((r:any)=>r.sample_index===100)
    const drawn=h.state.markers.value.filter((r:any)=>markerXAt(h.display.value,250,r.sample_index)!==null).map((r:any)=>r.sample_index)
    h.close();return {found,drawn,queries}
  })
  expect(result.found).toBe(true);expect(result.drawn).toEqual([100]);expect(result.queries[0].end_sample).toBeGreaterThanOrEqual(5000)
})

test('慢查询跨播放块不取消，完成后补读最新块',async({page})=>{
  await page.goto('/#/login')
  const result=await page.evaluate(async()=>{
    // @ts-expect-error Vite测试夹具
    const {harness,eventsApi,nextTick}=await import('/tests/fixtures/event-marker-harness.ts')
    const queries:any[]=[];let aborted=0;let finish:(x:any)=>void=()=>{}
    eventsApi.listMarkers=async(_p:any,_r:any,q:any,signal:AbortSignal)=>{
      queries.push(q);signal.addEventListener('abort',()=>aborted++)
      if(queries.length===1)return new Promise(resolve=>{finish=resolve})
      return {items:[],next_cursor:null}
    }
    const h=harness(0,20000);h.playing.value=true;await nextTick()
    h.display.value={...h.display.value,position:2600};await nextTick()
    h.display.value={...h.display.value,position:5100};await nextTick()
    const during={reads:queries.length,aborted}
    finish({items:[],next_cursor:null});await nextTick();await nextTick();await nextTick()
    const after={reads:queries.length,start:queries.at(-1).start_sample,end:queries.at(-1).end_sample}
    h.close();return {during,after}
  })
  expect(result.during).toEqual({reads:1,aborted:0})
  expect(result.after).toEqual({reads:2,start:2500,end:10000})
})
