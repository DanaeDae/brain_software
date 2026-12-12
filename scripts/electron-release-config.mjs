import path from 'node:path'
import { defaultArtifactStem, validateArtifactStem } from './install-artifact.mjs'
import { checkRelease, productProfile } from './release.mjs'

export function releaseTarget(platform, arch, args = []) {
  let productSpec
  for (const arg of args) {
    if (arg.startsWith('--product-spec=')) {
      const specification = arg.slice('--product-spec='.length)
      if (!specification || productSpec !== undefined) throw new Error('请为本次打包指定一个有效的产品规格。')
      productSpec = specification
      continue
    }
    if (!['--platform=win32', '--platform=darwin'].includes(arg)) throw new Error(`未知参数: ${arg}`)
    const wanted = arg.slice('--platform='.length)
    if (wanted !== platform) throw new Error(`请在 ${wanted === 'win32' ? 'Windows' : 'macOS'} 构建机运行对应打包命令`)
  }
  if (!((platform === 'win32' && arch === 'x64') || (platform === 'darwin' && ['arm64', 'x64'].includes(arch)))) {
    throw new Error(`不支持的构建平台: ${platform}/${arch}；仅支持 Windows x64 和 macOS arm64/x64 本机构建`)
  }
  const windows = platform === 'win32'
  return {
    platform, arch, productSpec,
    id: `${windows ? 'win' : 'mac'}-${arch}`,
    gmssl: `${windows ? 'windows' : 'macos'}-${arch === 'x64' ? 'x86_64' : arch}`,
    uv: windows ? 'uv.exe' : 'uv',
  }
}

export function buildReleaseManifest(root, productSpec) {
  const release = checkRelease(root)
  if (productSpec !== undefined) {
    release.product_spec = productProfile(root, productSpec).specification
  }
  return release
}

export function verifyPythonArchitecture(output, target) {
  const [system, machine] = output.trim().split(/\s+/)
  const expectedSystem = target.platform === 'win32' ? 'Windows' : 'Darwin'
  const architecture = { AMD64: 'x64', x86_64: 'x64', arm64: 'arm64', aarch64: 'arm64' }[machine]
  if (system !== expectedSystem || architecture !== target.arch) {
    throw new Error(`Python 平台/架构 ${output.trim()} 与构建目标 ${target.id} 不一致，请重建匹配的 backend/.venv`)
  }
}

export function verifyElectronRuntime(output, target, version) {
  let runtime
  try { runtime = JSON.parse(output) } catch { /* Report the installation failure below. */ }
  if (!runtime || runtime.platform !== target.platform || runtime.arch !== target.arch || runtime.version !== version) {
    throw new Error(`本地 Electron 不完整或平台/版本与 ${target.id} 不一致，请使用 Node.js 22 LTS 重新运行 npm ci --prefix client`)
  }
}

export function builderConfig(root, version, target, { productSpec = 'full', artifactName } = {}) {
  const stem = validateArtifactStem(artifactName ?? defaultArtifactStem(productSpec, version))
  const config = {
    electronDist: path.join(root, 'client', 'node_modules', 'electron', 'dist'),
    appId: 'cn.aible.digital-eeg',
    productName: '数字化脑电图机控制软件',
    artifactName: `${stem}.\${ext}`,
    extraMetadata: { version },
    directories: { output: path.join(root, 'dist', 'electron', target.id) },
    files: ['main.cjs', 'preload.cjs', 'runtime.cjs', 'lifecycle.cjs', 'system-information.cjs', 'diagnostics.cjs', 'diagnostics-save.cjs', 'record-save.cjs', 'package.json'],
    extraResources: [
      { from: path.join(root, 'frontend', 'dist'), to: 'frontend' },
      { from: path.join(root, '.runtime-tools', 'release-backend', target.id, 'backend'), to: 'backend' },
    ],
  }
  if (target.platform === 'win32') {
    config.extraMetadata.name = 'aible-eeg'
    const icon = 'icon.ico'
    config.files.push(icon)
    config.win = { icon, target: ['nsis'] }
    config.nsis = {
      oneClick: false, perMachine: true,
      createDesktopShortcut: true, createStartMenuShortcut: true, deleteAppDataOnUninstall: false,
      include: 'installer.nsh', installerIcon: icon, uninstallerIcon: icon,
    }
  } else {
    config.files.push('trayTemplate.png', 'trayTemplate@2x.png')
    // Local installation only. Preserve PyInstaller's Mach-O signatures and the
    // recorded GmSSL hash; Developer ID signing/notarization needs its own pipeline.
    config.mac = { target: ['dmg'], icon: 'icon.icns', identity: null, hardenedRuntime: false, notarize: false }
  }
  return config
}
