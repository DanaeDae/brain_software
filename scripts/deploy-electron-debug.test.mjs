import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, writeFile, readFile, access, rm } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { deploySnapshot } from './deploy-electron-debug.mjs';
async function write(root, name, text) { const f=path.join(root,name); await mkdir(path.dirname(f),{recursive:true}); await writeFile(f,text); }
test('deploys snapshot of all layers while preserving debug data and removing old source files', async t => {
 const root=await mkdtemp(path.join(os.tmpdir(),'eeg-deploy-')); t.after(()=>rm(root,{recursive:true,force:true}));
 for (const [p,v] of Object.entries({'client/main.cjs':'client-v1','client/node_modules/electron/dist/electron.exe':'exe','frontend/src/App.vue':'vue-v1','frontend/dist/index.html':'built','backend/src/eeg_backend/main.py':'python-v1','backend/.venv/Scripts/python.exe':'python'})) await write(root,p,v);
 await write(root,'.debug/data/keep.txt','patient data');
 await deploySnapshot(root);
 assert.equal(await readFile(path.join(root,'.debug/app/backend/src/eeg_backend/main.py'),'utf8'),'python-v1');
 assert.equal(await readFile(path.join(root,'.debug/app/frontend/src/App.vue'),'utf8'),'vue-v1');
 await write(root,'backend/src/eeg_backend/main.py','python-v2');
 await rm(path.join(root,'frontend/src/App.vue'));
 await deploySnapshot(root);
 assert.equal(await readFile(path.join(root,'.debug/app/backend/src/eeg_backend/main.py'),'utf8'),'python-v2');
 await assert.rejects(access(path.join(root,'.debug/app/frontend/src/App.vue')));
 assert.equal(await readFile(path.join(root,'.debug/data/keep.txt'),'utf8'),'patient data');
});
test('refuses incomplete sources without changing the existing deployment', async t => {
 const root=await mkdtemp(path.join(os.tmpdir(),'eeg-deploy-')); t.after(()=>rm(root,{recursive:true,force:true}));
 await write(root,'.debug/app/client/main.cjs','existing');
 await assert.rejects(deploySnapshot(root));
 assert.equal(await readFile(path.join(root,'.debug/app/client/main.cjs'),'utf8'),'existing');
});
test('refuses deployment while the debug backend process is alive', async t => {
 const root=await mkdtemp(path.join(os.tmpdir(),'eeg-deploy-')); t.after(()=>rm(root,{recursive:true,force:true}));
 await write(root,'.debug/data/runtime/desktop.json',JSON.stringify({pid:process.pid}));
 await write(root,'.debug/app/client/main.cjs','running-version');
 await assert.rejects(deploySnapshot(root), /仍在运行/);
 assert.equal(await readFile(path.join(root,'.debug/app/client/main.cjs'),'utf8'),'running-version');
});
