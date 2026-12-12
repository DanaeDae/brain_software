import { npmCommand, run } from './process.mjs'

try {
  await run(...npmCommand('ci'))
  await run('uv', ['sync', '--project', 'backend', '--locked'])
  await run('uv', ['run', '--project', 'backend', 'python', 'scripts/prepare-gmssl.py'])
  await run('uv', ['run', '--project', 'backend', 'python', '-m', 'eeg_backend.cli', 'init-db'])
  console.log('\n开发环境和数据库已就绪。')
  console.log('使用数据库中已有的装机账号登录；初始化不会自动创建或重置账号。')
  console.log('全新安装请先运行交互式 create-user 命令配置装机账号。')
  console.log('运行 npm run dev，然后打开 http://127.0.0.1:5173')
} catch (error) {
  console.error(`初始化失败：${error.message}`)
  process.exitCode = 1
}
