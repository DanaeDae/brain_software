import {expect,test} from '@playwright/test'
test('实际宽度排布：短名称不误隐藏、单行轻微重叠及错位、极密计数及优先显示选中名称',async({page})=>{
  await page.goto('/#/login')
  const result=await page.evaluate(async()=>{
    // @ts-expect-error Vite模块
    const {layoutEventLabels}=await import('/src/waveform/eventLabels.ts')
    const measure=(text:string)=>[...text].length*14
    const sparse=Array.from({length:12},(_,i)=>({uid:String(i),name:'合作',x:180+i*35}))
    const dense=Array.from({length:3},(_,i)=>({uid:String(i),name:'合作',x:300}))
    const crowded=Array.from({length:20},(_,i)=>({uid:String(i),name:`合作${i}`,x:300}))
    return {sparse:layoutEventLabels(sparse,900,measure),dense:layoutEventLabels(dense,900,measure),slight:layoutEventLabels([{uid:'a',name:'合作',x:300},{uid:'b',name:'合作',x:324}],900,measure),crowded:layoutEventLabels(crowded,900,measure,'19'),edge:layoutEventLabels([{uid:'edge',name:'靠右名称',x:892}],900,measure)}
  })
  expect(result.sparse.labels).toHaveLength(12);expect(result.sparse.rows).toBe(1)
  expect(result.dense.labels).toHaveLength(3);expect(result.dense.rows).toBe(1)
  expect(new Set(result.dense.labels.map((x:any)=>x.offsetX)).size).toBe(3)
  expect(result.dense.labels.every((x:any)=>Math.abs(x.offsetX)<=32)).toBe(true)
  expect(result.slight.labels.every((x:any)=>x.offsetX===0)).toBe(true)
  expect(result.crowded.rows).toBe(1);expect(result.crowded.labels.length+result.crowded.overflow.length).toBe(20)
  expect(result.crowded.labels.some((x:any)=>x.uid==='19')).toBe(true)
  expect(result.edge.labels[0]).toMatchObject({ width: 56, offsetX: -20 })
})
