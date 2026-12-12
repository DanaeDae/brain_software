import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, copyFileSync, readFileSync, writeFileSync, rmSync } from 'node:fs'
import { resolve, join, sep } from 'node:path'
import { spawnSync } from 'node:child_process'

function fixture(run) {
  const parent=resolve('.superpowers')
  mkdirSync(parent,{recursive:true})
  const root=mkdtempSync(join(parent,'ui-check-test-'))
  for(const file of ['scripts/ui-tokens.mjs','frontend/design-tokens.json','frontend/src/assets/tokens.css','docs/UI/ui-tokens.md']){
    mkdirSync(resolve(root,file,'..'),{recursive:true});copyFileSync(resolve(file),resolve(root,file))
  }
  const command=(...args)=>spawnSync(process.execPath,[resolve(root,'scripts/ui-tokens.mjs'),...args],{encoding:'utf8'})
  const change=(name,value)=>{const p=resolve(root,'frontend/design-tokens.json');const json=JSON.parse(readFileSync(p,'utf8'));json.tokens[name].value=value;writeFileSync(p,JSON.stringify(json))}
  try { run({root,command,change}) } finally { assert.ok(root.startsWith(parent+sep));rmSync(root,{recursive:true,force:true}) }
}
test('同步后检查通过，修改生成 CSS 或文档会被检测',()=>fixture(({root,command})=>{
  assert.equal(command('--check').status,0)
  const css=resolve(root,'frontend/src/assets/tokens.css');writeFileSync(css,readFileSync(css,'utf8')+'/* drift */')
  assert.notEqual(command('--check').status,0)
  assert.equal(command().status,0)
  const doc=resolve(root,'docs/UI/ui-tokens.md');writeFileSync(doc,readFileSync(doc,'utf8').replace('| `14px` |','| `13px` |'))
  assert.notEqual(command('--check').status,0)
}))
for(const [name,value]of [['font-body-size','13px'],['space-panel','3px']])test(`拒绝非法语义值 ${name}`,()=>fixture(({command,change})=>{
  change(name,value);assert.notEqual(command().status,0)
}))
test('拒绝以字号 Token 代替间距',()=>fixture(({root,command})=>{
  writeFileSync(resolve(root,'frontend/src/assets/invalid.css'),'.x { padding: var(--eeg-font-size-14); }')
  assert.notEqual(command().status,0)
}))
test('拒绝循环别名和未定义引用',()=>fixture(({command,change})=>{
  change('space-panel','var(--eeg-space-panel)');assert.notEqual(command().status,0)
  change('space-panel','var(--eeg-not-defined)');assert.notEqual(command().status,0)
}))
