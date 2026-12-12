import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, readdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { deployDesktop } from './deploy-desktop.mjs'

test('部署保留非 ASCII 配置字节，重复部署备份配置且不触碰数据库', () => {
  const root = mkdtempSync(join(tmpdir(), 'eeg-deploy-'))
  const target = join(root, '中文 client'), frontend = join(root, 'front'), backend = join(root, 'back')
  for (const path of [target, frontend, backend]) mkdirSync(path)
  writeFileSync(join(target, 'iShell.exe'), 'fake')
  writeFileSync(join(target, 'iShell.ini'), Buffer.concat([Buffer.from('[MAIN_WINDOW]\r\nurl_page=http://old\r\n[AppendSwitch]\r\ndisable-web-security=\r\n;'), Buffer.from([0xb0, 0xae]), Buffer.from('\r\n[OTHER]\r\ndownload=0\r\nproduct=keep\r\n')]))
  writeFileSync(join(target, 'app.sqlite3'), 'do not modify')
  writeFileSync(join(frontend, 'index.html'), 'LOGIN')
  writeFileSync(join(backend, 'eeg-backend.exe'), 'EXE')
  deployDesktop({ target, frontend, backend, programData: join(root, 'program data') })
  const first = readFileSync(join(target, 'iShell.ini'))
  assert.ok(first.includes(Buffer.from([0xb0, 0xae])))
  assert.match(first.toString('latin1'), /allow-file-access-from-files=/)
  assert.doesNotMatch(first.toString('latin1'), /^disable-web-security=/m)
  assert.match(first.toString('latin1'), /\[EEG_BACKEND\]/)
  assert.match(first.toString('latin1'), /url_page=file:\/\/\//)
  assert.match(first.toString('latin1'), /\[OTHER\]\r\ndownload=1\r\nproduct=keep/)
  writeFileSync(join(target, 'backend', 'bootstrap.ini'), '[account:custom]\npassword=Keep123\n')
  writeFileSync(join(backend, 'bootstrap.ini'), '[account:admin]\npassword=admin\n')
  deployDesktop({ target, frontend, backend, programData: join(root, 'program data') })
  assert.equal(readFileSync(join(target, 'backend', 'bootstrap.ini'), 'utf8'), '[account:custom]\npassword=Keep123\n')
  assert.equal(readFileSync(join(target, 'iShell.ini'), 'latin1').split('[EEG_BACKEND]').length, 2)
  assert.equal(readFileSync(join(target, 'iShell.ini'), 'latin1').match(/^download=1\r?$/gm)?.length, 1)
  assert.equal(readFileSync(join(target, 'app.sqlite3'), 'utf8'), 'do not modify')
  assert.ok(readdirSync(target).some(name => name.startsWith('iShell.ini.backup-')))
})
