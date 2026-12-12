import { test } from 'node:test'
import assert from 'node:assert/strict'
import { releaseTarget, builderConfig, verifyPythonArchitecture } from './electron-release-config.mjs'

test('Windows keeps NSIS settings and isolates build artifacts', () => {
  const target = releaseTarget('win32', 'x64', ['--platform=win32'])
  assert.equal(target.gmssl, 'windows-x86_64')
  assert.equal(target.uv, 'uv.exe')
  const config = builderConfig('/repo', '1.2.3', target)
  assert.equal(config.directories.output.replaceAll('\\', '/'), '/repo/dist/electron/win-x64')
  assert.equal(config.nsis.perMachine, true)
  assert.equal(config.nsis.include, 'installer.nsh')
  assert.equal(config.win.icon, 'icon.ico')
  assert.equal(config.nsis.installerIcon, config.win.icon)
  assert.equal(config.nsis.uninstallerIcon, config.win.icon)
  assert.ok(config.files.includes(config.win.icon))
  assert.equal(config.extraMetadata.version, '1.2.3')
  assert.equal(config.extraMetadata.name, 'aible-eeg')
  assert.equal(config.productName, '数字化脑电图机控制软件')
  assert.equal(config.artifactName, '全量-1.2.3.${ext}')
  for (const module of ['diagnostics.cjs', 'diagnostics-save.cjs', 'record-save.cjs']) assert.ok(config.files.includes(module))
  assert.equal(config.extraResources[1].from.replaceAll('\\', '/'), '/repo/.runtime-tools/release-backend/win-x64/backend')
})

test('product packages vary artifact names while retaining a single installation identity', () => {
  const target = releaseTarget('win32', 'x64')
  const first = builderConfig('/repo', '1.2.3', target, { productSpec: 'NS-M0801' })
  const second = builderConfig('/repo', '1.2.3', target, { productSpec: 'NS-M3202', artifactName: '院区安装包' })
  assert.equal(first.artifactName, 'NS-M0801-1.2.3.${ext}')
  assert.equal(second.artifactName, '院区安装包.${ext}')
  assert.equal(first.appId, second.appId)
  assert.equal(first.productName, second.productName)
  assert.deepEqual(first.nsis, second.nsis)
  assert.equal(builderConfig('/repo', '1.2.3-rc.exe', target, { productSpec: 'NS-M0801' }).artifactName,
    'NS-M0801-1.2.3-rc.exe.${ext}')
  for (const artifactName of ['../setup', 'dir\\setup', 'NUL', 'setup.', '${version}', '']) {
    assert.throws(() => builderConfig('/repo', '1.2.3', target, { artifactName }), /安装包文件名/)
  }
})
for (const [arch, gmssl] of [['arm64', 'macos-arm64'], ['x64', 'macos-x86_64']]) {
  test(`macOS ${arch} uses native backend and DMG output`, () => {
    const target = releaseTarget('darwin', arch, ['--platform=darwin'])
    assert.equal(target.gmssl, gmssl)
    assert.equal(target.uv, 'uv')
    const config = builderConfig('/repo', '1.2.3', target)
    assert.equal(config.directories.output.replaceAll('\\', '/'), `/repo/dist/electron/mac-${arch}`)
    assert.deepEqual(config.mac.target, ['dmg'])
    assert.equal(config.nsis, undefined)
    assert.equal(config.extraMetadata.name, undefined)
    assert.equal(config.win, undefined)
    assert.equal(config.mac.icon, 'icon.icns')
    assert.ok(config.files.includes('trayTemplate.png'))
    assert.ok(config.files.includes('trayTemplate@2x.png'))
  })
}
test('rejects cross-platform, unsupported architecture and unknown flags before building', () => {
  assert.throws(() => releaseTarget('darwin', 'arm64', ['--platform=win32']), /Windows/)
  assert.throws(() => releaseTarget('win32', 'x64', ['--platform=darwin']), /macOS/)
  assert.throws(() => releaseTarget('linux', 'x64', []), /不支持/)
  assert.throws(() => releaseTarget('win32', 'arm64', []), /不支持/)
  assert.throws(() => releaseTarget('darwin', 'arm64', ['--arch=x64']), /未知参数/)
})
test('selects a product specification for this build only', () => {
  const target = releaseTarget('win32', 'x64', ['--platform=win32', '--product-spec=NS-M0801'])
  assert.equal(target.productSpec, 'NS-M0801')
  assert.throws(() => releaseTarget('win32', 'x64', ['--product-spec=full', '--product-spec=NS-M0801']), /产品规格/)
  assert.throws(() => releaseTarget('win32', 'x64', ['--product-spec=']), /产品规格/)
})
test('rejects Python from another platform or architecture', () => {
  verifyPythonArchitecture('Darwin arm64', releaseTarget('darwin', 'arm64', []))
  verifyPythonArchitecture('Darwin x86_64', releaseTarget('darwin', 'x64', []))
  verifyPythonArchitecture('Windows AMD64', releaseTarget('win32', 'x64', []))
  assert.throws(() => verifyPythonArchitecture('Darwin x86_64', releaseTarget('darwin', 'arm64', [])), /Python/)
  assert.throws(() => verifyPythonArchitecture('Linux arm64', releaseTarget('darwin', 'arm64', [])), /Python/)
})

test('packaging reuses the installed Electron distribution instead of downloading it again', () => {
  const config = builderConfig('/repo', '1.2.3', releaseTarget('darwin', 'arm64'))
  assert.equal(config.electronDist.replaceAll('\\', '/'), '/repo/client/node_modules/electron/dist')
})

test('rejects incomplete or mismatched installed Electron before packaging', async () => {
  const { verifyElectronRuntime } = await import('./electron-release-config.mjs')
  const target = releaseTarget('darwin', 'arm64')
  verifyElectronRuntime('{"platform":"darwin","arch":"arm64","version":"39.8.1"}', target, '39.8.1')
  for (const output of [
    '',
    '{"platform":"darwin","arch":"x64","version":"39.8.1"}',
    '{"platform":"win32","arch":"arm64","version":"39.8.1"}',
    '{"platform":"darwin","arch":"arm64","version":"38.0.0"}',
  ]) assert.throws(() => verifyElectronRuntime(output, target, '39.8.1'), /Electron/)
})
