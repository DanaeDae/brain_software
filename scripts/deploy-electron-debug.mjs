import { access, cp, mkdir, readFile, rename, rm, lstat, writeFile } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const exists = async p => { try { await access(p); return true; } catch (e) { if (e.code === 'ENOENT') return false; throw e; } };
async function assertNotLink(p) { try { if ((await lstat(p)).isSymbolicLink()) throw new Error(`拒绝操作符号链接：${p}`); } catch (e) { if (e.code !== 'ENOENT') throw e; } }
function safeChild(base, target) { if (path.dirname(path.resolve(target)) !== path.resolve(base)) throw new Error(`部署路径无效：${target}`); }
async function removeChild(base, target) { safeChild(base, target); await assertNotLink(target); await rm(target,{recursive:true,force:true}); }
async function rejectRunning(debug) {
  let state; try { state=JSON.parse(await readFile(path.join(debug,'data','runtime','desktop.json'),'utf8')); }
  catch(e) { if(e.code === 'ENOENT') return; throw new Error('调试运行状态文件不可读，请检查后重试'); }
  if (!Number.isSafeInteger(state.pid) || state.pid <= 0) throw new Error('调试运行状态文件无效，请检查后重试');
  try { process.kill(state.pid,0); } catch(e) { if(e.code === 'ESRCH') return; throw new Error('无法确认调试客户端是否已退出'); }
  throw new Error('调试客户端可能仍在运行，请先从托盘退出后再部署。');
}
export async function deploySnapshot(root) {
  root=path.resolve(root); const debug=path.join(root,'.debug');
  await assertNotLink(debug); await mkdir(debug,{recursive:true}); await rejectRunning(debug);
  const app=path.join(debug,'app'); await assertNotLink(app);
  const stage=path.join(debug,`.stage-${randomUUID()}`), backup=path.join(debug,`.previous-${randomUUID()}`);
  safeChild(debug,stage); safeChild(debug,backup);
  const required=['client/main.cjs','client/node_modules/electron/dist/electron.exe','frontend/src','frontend/dist/index.html','backend/src','backend/.venv/Scripts/python.exe'];
  for(const item of required) if(!await exists(path.join(root,item))) throw new Error(`缺少部署文件：${item}`);
  await mkdir(stage);
  let movedOld=false, promoted=false;
  try {
    await cp(path.join(root,'client'),path.join(stage,'client'),{recursive:true,filter: src => !src.endsWith('启动验证版.bat')});
    await mkdir(path.join(stage,'frontend'),{recursive:true});
    for(const item of ['src','dist','index.html','package.json','vite.config.ts','tsconfig.json','design-tokens.json']) if(await exists(path.join(root,'frontend',item))) await cp(path.join(root,'frontend',item),path.join(stage,'frontend',item),{recursive:true});
    await mkdir(path.join(stage,'backend'),{recursive:true});
    for(const item of ['src','.venv','pyproject.toml','uv.lock','hatch_build.py']) if(await exists(path.join(root,'backend',item))) await cp(path.join(root,'backend',item),path.join(stage,'backend',item),{recursive:true});
    await rejectRunning(debug);
    if(await exists(app)) { await rename(app,backup); movedOld=true; }
    await rename(stage,app); promoted=true;
    const launcher='@echo off\r\nset "EEG_ELECTRON_DATA_DIR=%~dp0data"\r\ncd /d "%~dp0app\\client"\r\nstart "" "node_modules\\electron\\dist\\electron.exe" "%~dp0app\\client\\."\r\n';
    await writeFile(path.join(debug,'启动客户端.bat'),launcher,'ascii');
    if(movedOld) await removeChild(debug,backup);
  } catch(e) {
    if(!promoted && movedOld) await rename(backup,app);
    throw e;
  } finally { if(await exists(stage)) await removeChild(debug,stage); }
  return debug;
}
if (process.argv[1] && path.resolve(process.argv[1])===fileURLToPath(import.meta.url)) {
 const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
 const npm=process.platform==='win32'?'npm.cmd':'npm';
 const build=spawnSync(npm,['run','build','--workspace','frontend'],{cwd:root,stdio:'inherit',shell:process.platform==='win32'});
 if(build.error || build.status!==0) { console.error('前端构建失败，未更新 .debug。'); process.exitCode=1; }
 else try { console.log(`调试客户端已部署：${await deploySnapshot(root)}`); } catch(e) { console.error(`部署失败：${e.message}`); process.exitCode=1; }
}
