import { spawnSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { constants } from 'node:fs'
import { copyFile, mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { fileURLToPath } from 'node:url'
import path from 'node:path'
import { releaseTarget, buildReleaseManifest, builderConfig, verifyPythonArchitecture, verifyElectronRuntime } from './electron-release-config.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const target = releaseTarget(process.platform, process.arch, process.argv.slice(2))
const release = buildReleaseManifest(root, target.productSpec)
const productSpec = release.product_spec ?? 'full'
const config = builderConfig(root, release.product_version, target, {
  productSpec,
  artifactName: process.env.EEG_RELEASE_ARTIFACT_NAME,
})
function reportStage(stage) {
  if (process.env.EEG_RELEASE_REPORT_STAGES === '1') console.log(`[eeg-release-stage] ${stage}`)
}
function run(command, args, capture = false, env = process.env) {
  const result = spawnSync(command, args, { cwd: root, stdio: capture ? 'pipe' : 'inherit', encoding: 'utf8', windowsHide: true, env })
  if (result.error) throw result.error
  if (result.status !== 0) throw new Error(`${command} 构建失败：${result.status}${capture ? `\n${result.stderr}` : ''}`)
  return result.stdout
}
if (!process.env.npm_execpath) throw new Error('请使用 npm run build:electron-release 运行')
const require = createRequire(path.join(root, 'client', 'package.json'))
let electronExecutable
try { electronExecutable = require('electron') } catch {
  throw new Error('本地 Electron 未完整安装，请使用 Node.js 22 LTS 运行 npm ci --prefix client')
}
const electronVersion = require('electron/package.json').version
const electronRuntime = run(electronExecutable, ['-p', 'JSON.stringify({platform:process.platform,arch:process.arch,version:process.versions.electron})'], true, { ...process.env, ELECTRON_RUN_AS_NODE: '1' })
verifyElectronRuntime(electronRuntime, target, electronVersion)
console.log(`复用本地 Electron ${electronVersion} (${target.id})，不重复下载 Electron。`)
const backendProject = ['--project', 'backend']
const syncArgs = ['sync', ...backendProject, '--locked', '--inexact']
try {
  // Preserve the separately installed PyInstaller and avoid refreshing cached sources.
  run(target.uv, [...syncArgs, '--offline'], true)
  console.log('后端锁定依赖已就绪，复用本机环境和 uv 缓存。')
} catch (error) {
  if (error.code === 'ENOENT') throw new Error('找不到 uv，请将 uv 加入 PATH 后重新打开打包工具。', { cause: error })
  console.log('本机环境和 uv 缓存未能完成同步，尝试按锁文件同步后端依赖。')
  try {
    run(target.uv, syncArgs)
  } catch (error) {
    throw new Error('后端锁定依赖同步失败，请根据上方 uv 日志检查依赖源的网络连接或锁文件。', { cause: error })
  }
}
const pythonArgs = ['run', ...backendProject, '--no-sync', 'python']
const pythonPlatform = run(target.uv, [...pythonArgs, '-c', 'import platform; print(platform.system(), platform.machine())'], true)
verifyPythonArchitecture(pythonPlatform, target)
const { build, Platform, Arch } = require('electron-builder')
const platform = target.platform === 'win32' ? Platform.WINDOWS : Platform.MAC
if (target.platform === 'darwin') console.log('macOS 本地安装包：未配置 Developer ID 签名和公证，不作为正式分发包。')
const output = process.env.EEG_RELEASE_OUTPUT_DIR
if (output && !path.isAbsolute(output)) throw new Error('安装包输出目录必须是绝对路径。')
const work = await mkdtemp(path.join(tmpdir(), 'eeg-release-'))
let staging
try {
  // Keep the installer name and both bundled components on the same release snapshot.
  const manifestPath = path.join(work, 'release.json')
  const frontend = path.join(work, 'frontend')
  const backend = path.join(work, 'backend')
  await writeFile(manifestPath, JSON.stringify(release))
  const env = { ...process.env, EEG_RELEASE_MANIFEST_PATH: manifestPath }
  reportStage('frontend')
  // Run the frontend build without its development-time UI token prebuild check.
  run(process.execPath, [process.env.npm_execpath, '--ignore-scripts', 'run', 'build', '--workspace', 'frontend', '--', '--outDir', frontend], false, env)
  reportStage('backend')
  run(target.uv, [...pythonArgs, 'scripts/prepare-gmssl.py', '--platform', target.gmssl])
  run(target.uv, [...pythonArgs, '-m', 'PyInstaller', '--noconfirm', '--clean',
    '--distpath', backend, '--workpath', path.join(work, 'pyinstaller'), 'backend/packaging/eeg-backend.spec'], false, env)
  config.extraResources[0].from = frontend
  config.extraResources[1].from = path.join(backend, 'backend')
  if (target.platform === 'win32') {
    const installerInclude = path.join(work, 'installer-release.nsh')
    await writeFile(installerInclude, [
      `!define EEG_PRODUCT_SPEC "${productSpec}"`,
      '!include "${PROJECT_DIR}\\installer.nsh"',
      '',
    ].join('\n'))
    config.nsis.include = installerInclude
  }
  staging = output ? await mkdtemp(path.join(output, '.eeg-build-')) : null
  if (staging) config.directories.output = staging
  reportStage('installer')
  const files = await build({
    targets: platform.createTarget(target.platform === 'win32' ? 'nsis' : 'dmg', Arch[target.arch]),
    projectDir: path.join(root, 'client'),
    config: { ...config, electronVersion },
    publish: 'never',
  })
  if (staging) {
    const extension = target.platform === 'win32' ? '.exe' : '.dmg'
    const installer = files.find(file => path.extname(file) === extension)
    if (!installer) throw new Error('打包结束，但没有找到安装包。')
    const destination = path.join(output, path.basename(installer))
    try {
      await copyFile(installer, destination, constants.COPYFILE_EXCL)
    } catch (error) {
      if (error.code !== 'EEXIST') throw error
      throw new Error(`输出目录已有同名安装包，请选择其他目录：${destination}`)
    }
    console.log(`安装包已保存：${destination}`)
  }
} finally {
  await Promise.all([work, staging].filter(Boolean).map(directory => rm(directory, { recursive: true, force: true })))
}
