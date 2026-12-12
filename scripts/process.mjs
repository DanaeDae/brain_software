import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'

export const root = fileURLToPath(new URL('..', import.meta.url))

export function npmCommand(...args) {
  const cli = process.env.npm_execpath
  if (!cli) throw new Error('请从 npm run 命令启动此脚本。')
  return [process.execPath, [cli, ...args]]
}

export function run(command, args, options = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { cwd: root, stdio: 'inherit', ...options })
    child.on('error', reject)
    child.on('exit', (code) => {
      if (code === 0) resolve()
      else reject(new Error(`${command} 退出，状态码 ${code}`))
    })
  })
}
