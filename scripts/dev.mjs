import { spawn } from 'node:child_process'
import { createServer } from 'node:net'
import { npmCommand, root } from './process.mjs'
import { productProfile } from './release.mjs'

const children = []
let stopping = false

function requireFreePort(port) {
  return new Promise((resolve, reject) => {
    const server = createServer()
    server.once('error', () => reject(new Error(`端口 ${port} 已被占用，请先关闭原服务。`)))
    server.listen(port, '127.0.0.1', () => server.close(resolve))
  })
}

function stop(exitCode = 0) {
  if (stopping) return
  stopping = true
  process.exitCode = exitCode
  for (const child of children) {
    if (!child.pid || child.exitCode !== null) continue
    if (process.platform === 'win32') {
      spawn('taskkill', ['/pid', String(child.pid), '/T', '/F'], { stdio: 'ignore' })
    } else {
      try { process.kill(-child.pid, 'SIGTERM') } catch { /* Process already stopped. */ }
    }
  }
}

function start(command, args, specification) {
  const child = spawn(command, args, {
    cwd: root,
    env: { ...process.env, EEG_PRODUCT_SPEC: specification },
    stdio: 'inherit',
    detached: process.platform !== 'win32',
  })
  children.push(child)
  child.on('error', (error) => {
    console.error(`启动失败：${error.message}`)
    stop(1)
  })
  child.on('exit', (code) => { if (!stopping) stop(code ?? 1) })
}

process.on('SIGINT', () => stop())
process.on('SIGTERM', () => stop())

try {
  const args = process.argv.slice(2)
  if (args.length && (args.length !== 2 || args[0] !== '--product-spec')) {
    throw new Error('用法：npm run dev -- --product-spec NS-M0801')
  }
  const { specification } = productProfile(root, args[1] ?? process.env.EEG_PRODUCT_SPEC ?? 'full')
  await Promise.all([requireFreePort(8000), requireFreePort(5173)])
  start('uv', ['run', '--project', 'backend', 'python', '-m', 'eeg_backend.cli', 'serve',
    '--port', '8000'], specification)
  start(...npmCommand('run', 'dev', '--workspace', 'frontend'), specification)
  console.log('\n脑电工作站 Demo：http://127.0.0.1:5173\n按 Ctrl+C 停止前后端服务。\n')
} catch (error) {
  console.error(error.message)
  stop(1)
}
