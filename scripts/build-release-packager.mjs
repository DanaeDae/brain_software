import { spawnSync } from 'node:child_process'
import { cpSync, mkdirSync, readdirSync } from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { npmCommand, root } from './process.mjs'

const requireClient = createRequire(path.join(root, 'client', 'package.json'))
const windowsArchive = process.argv.includes('--windows-archive')
const windows = process.platform === 'win32' || windowsArchive
const mac = process.platform === 'darwin'
const arch = windowsArchive ? 'x64' : process.arch
if ((!windows && !mac) || (!windowsArchive && windows && arch !== 'x64')) {
  throw new Error('打包工具支持 Windows x64 和 macOS arm64/x64 本机构建。')
}

const source = path.join(root, 'tools', 'release-packager')
const stage = path.join(root, '.runtime-tools', 'release-packager')
const electronDist = path.join(root, 'client', 'node_modules', 'electron', 'dist')
const [command, args] = npmCommand('exec', '--', 'vite', 'build', '--config', path.join(source, 'vite.config.mjs'))
const frontend = spawnSync(command, args, { cwd: root, stdio: 'inherit', windowsHide: true })
if (frontend.error) throw frontend.error
if (frontend.status !== 0) throw new Error('打包工具界面构建失败。')

mkdirSync(stage, { recursive: true })
for (const file of ['package.json', 'main.cjs', 'preload.cjs', 'build-job.cjs', 'git-source.cjs']) {
  cpSync(path.join(source, file), path.join(stage, file))
}
cpSync(path.join(root, 'scripts', 'install-artifact.mjs'), path.join(stage, 'install-artifact.mjs'))
if (process.argv.includes('--open')) {
  const env = { ...process.env }
  delete env.ELECTRON_RUN_AS_NODE
  const result = spawnSync(requireClient('electron'), [stage], { cwd: root, env, stdio: 'inherit', windowsHide: true })
  if (result.error) throw result.error
  process.exit(result.status ?? 1)
}

const { build, Platform, Arch } = requireClient('electron-builder')
const output = path.join(source, 'dist', `${windows ? 'win' : 'mac'}-${arch}`)
await build({
  projectDir: stage,
  targets: (windows ? Platform.WINDOWS : Platform.MAC).createTarget(windowsArchive ? 'zip' : windows ? 'portable' : 'dir', Arch[arch]),
  config: {
    appId: 'cn.aible.digital-eeg.packager',
    productName: '脑电工作站打包工具',
    artifactName: '脑电工作站打包工具.${ext}',
    electronVersion: requireClient('electron/package.json').version,
    electronDist: windowsArchive ? process.env.EEG_PACKAGER_ELECTRON_DIST : electronDist,
    npmRebuild: false,
    directories: { output },
    files: ['package.json', 'main.cjs', 'preload.cjs', 'build-job.cjs', 'git-source.cjs', 'install-artifact.mjs', 'ui/**'],
    mac: { identity: null, hardenedRuntime: false, notarize: false },
    ...(windowsArchive ? { win: { signAndEditExecutable: false } } : {}),
  },
  publish: 'never',
})

if (!windows) {
  const platformOutput = path.join(output, arch === 'arm64' ? 'mac-arm64' : 'mac')
  const bundle = readdirSync(platformOutput).find(file => file.endsWith('.app'))
  if (!bundle) throw new Error('未找到打包工具的 macOS 应用。')
  const signed = spawnSync('codesign', ['--force', '--deep', '--sign', '-', path.join(platformOutput, bundle)], { stdio: 'inherit' })
  if (signed.error) throw signed.error
  if (signed.status !== 0) throw new Error('macOS 打包工具本地签名失败。')
}
