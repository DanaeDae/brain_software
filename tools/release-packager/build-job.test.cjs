const test = require('node:test')
const assert = require('node:assert/strict')
const { npmEnvironment, planBuild, prepareBuildJob, readProject, readBranchProject, runBuildJob } = require('./build-job.cjs')
const { listBranches } = require('./git-source.cjs')
const artifactNames = require('../../scripts/install-artifact.mjs')
const { execFileSync } = require('node:child_process')
const path = require('node:path')
const { existsSync, mkdtempSync, mkdirSync, readFileSync, writeFileSync, rmSync } = require('node:fs')
const { tmpdir } = require('node:os')

test('Mac 或 Windows 选择另一目标时只返回该系统的提示', () => {
  assert.deepEqual(planBuild('darwin', 'arm64', 'win32'), {
    message: '请在 Windows x64 上打包 Windows 安装包。',
  })
  assert.deepEqual(planBuild('win32', 'x64', 'darwin'), {
    message: '请在 macOS 上打包 macOS 安装包。',
  })
  assert.throws(() => planBuild('darwin', 'arm64', '--unsafe'), /目标平台/)
})

test('同平台依照当前架构调用既有入口', () => {
  assert.deepEqual(planBuild('win32', 'x64', 'win32'), { script: 'build:electron-release:win' })
  assert.deepEqual(planBuild('darwin', 'arm64', 'darwin'), { script: 'build:electron-release:mac' })
  assert.deepEqual(planBuild('darwin', 'x64', 'darwin'), { script: 'build:electron-release:mac' })
  assert.match(planBuild('win32', 'arm64', 'win32').message, /Windows x64/)
})

test('Windows 打包子进程使用 UTF-8 输出 Python 日志', t => {
  const dir = mkdtempSync(path.join(tmpdir(), 'eeg-packager-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  const npmBin = path.join(dir, 'node_modules', 'npm', 'bin')
  mkdirSync(npmBin, { recursive: true })
  writeFileSync(path.join(dir, 'node.exe'), '')
  writeFileSync(path.join(dir, 'npm.cmd'), '')
  writeFileSync(path.join(npmBin, 'npm-cli.js'), '')

  const env = { PATH: dir, PYTHONIOENCODING: 'gbk' }
  const runtime = npmEnvironment(env, dir, 'win32')
  assert.equal(runtime.env.PYTHONIOENCODING, 'utf-8')
  assert.equal(env.PYTHONIOENCODING, 'gbk')
})

test('版本读取自所选项目目录的 release.json', t => {
  const dir = mkdtempSync(path.join(tmpdir(), 'eeg-packager-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  assert.throws(() => readProject(dir), /项目目录/)
  mkdirSync(path.join(dir, 'scripts'))
  writeFileSync(path.join(dir, 'scripts', 'build-electron-release.mjs'), '')
  writeFileSync(path.join(dir, 'release.json'), JSON.stringify({ product_version: '1.2.3' }))
  assert.equal(readProject(dir).version, '1.2.3')
  writeFileSync(path.join(dir, 'release.json'), JSON.stringify({ product_version: 'other' }))
  assert.throws(() => readProject(dir), /软件版本/)
})

test('构建使用所选 Git 提交的发布配置，临时工作树失败后清理', async t => {
  const dir = mkdtempSync(path.join(tmpdir(), 'eeg-packager-git-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  const repo = path.join(dir, 'repo')
  mkdirSync(path.join(repo, 'scripts'), { recursive: true })
  mkdirSync(path.join(repo, 'backend/src/eeg_backend/resources'), { recursive: true })
  const git = (...args) => execFileSync('git', args, { cwd: repo, encoding: 'utf8' }).trim()
  git('-c', 'init.templateDir=', 'init', '--quiet', '--initial-branch=current')
  git('config', 'user.name', 'Packager Test')
  git('config', 'user.email', 'packager@example.test')
  git('config', 'commit.gpgSign', 'false')
  const release = path.join(repo, 'release.json')
  writeFileSync(release, JSON.stringify({
    product_version: '1.2.3', product_spec: 'NS-M0801',
    update_history: [{ version: '1.2.3', changes: ['分支说明'] }],
  }))
  writeFileSync(path.join(repo, 'backend/src/eeg_backend/resources/product-specs.json'), JSON.stringify({
    specifications: { 'NS-M0801': {} },
  }))
  writeFileSync(path.join(repo, 'scripts/build-electron-release.mjs'), '')
  git('add', '.')
  git('commit', '--quiet', '-m', 'Branch source')
  git('branch', 'release/test')
  git('update-ref', 'refs/remotes/origin/release/test', 'HEAD')
  git('symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/release/test')
  const { head, branches } = await listBranches(repo)
  assert.equal(head, 'current')
  assert.deepEqual(branches, [
    { ref: 'refs/heads/current', label: 'current · 本地' },
    { ref: 'refs/heads/release/test', label: 'release/test · 本地' },
    { ref: 'refs/remotes/origin/release/test', label: 'origin/release/test · 远端' },
  ])
  assert.deepEqual((await listBranches(path.join(repo, 'scripts'))).branches, [])
  const project = await readBranchProject(repo, branches[2])
  assert.equal(project.version, '1.2.3')
  assert.deepEqual(project.history[0].changes, ['分支说明'])
  assert.deepEqual(project.productSpecs, ['NS-M0801'])
  assert.equal(project.commit, git('rev-parse', 'HEAD'))

  const localRelease = JSON.stringify({ product_version: '2.0.0' })
  writeFileSync(release, localRelease)
  git('commit', '--quiet', '-am', 'Advance current')
  writeFileSync(release, JSON.stringify({ product_version: '3.0.0' }))
  git('branch', '-f', 'release/test', 'current')
  const cli = path.join(dir, 'fake-npm.cjs')
  const probe = path.join(dir, 'probe.json')
  writeFileSync(cli, [
    "const fs = require('node:fs')",
    "const version = JSON.parse(fs.readFileSync('release.json', 'utf8')).product_version",
    'fs.writeFileSync(process.env.PROBE, JSON.stringify({ cwd: process.cwd(), version, args: process.argv.slice(2) }))',
    'process.exit(1)',
  ].join('\n'))
  const run = async branch => {
    const notifications = []
    await runBuildJob({
      runtime: { node: process.execPath, cli, env: { ...process.env, PROBE: probe } },
      projectDirectory: repo, target: 'win32', destination: dir,
      branch, commit: project.commit,
    }, update => notifications.push(update), () => {})
    return notifications
  }
  assert.match((await run(branches[1])).at(-1).message, /Git 分支已更新/)
  assert.equal(existsSync(probe), false)
  const notifications = await run(project.branch)
  assert.equal(notifications[0].stage, 'source')
  assert.ok(notifications.some(update => update.log?.includes(project.commit)))
  assert.equal(notifications.at(-1).success, false)
  const build = JSON.parse(readFileSync(probe, 'utf8'))
  assert.equal(build.version, '1.2.3')
  assert.deepEqual(build.args, ['ci', '--prefer-offline'])
  assert.notEqual(build.cwd, repo)
  assert.equal(existsSync(build.cwd), false)
  assert.equal(git('worktree', 'list', '--porcelain').match(/^worktree /gm).length, 1)
  assert.equal(readProject(repo).version, '3.0.0')
  assert.equal(git('branch', '--show-current'), 'current')
})

test('受理打包前返回平台提示且拒绝旧版本、同名文件', t => {
  const dir = mkdtempSync(path.join(tmpdir(), 'eeg-packager-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  mkdirSync(path.join(dir, 'scripts'))
  mkdirSync(path.join(dir, 'backend/src/eeg_backend/resources'), { recursive: true })
  writeFileSync(path.join(dir, 'scripts/build-electron-release.mjs'), '')
  writeFileSync(path.join(dir, 'backend/src/eeg_backend/resources/product-specs.json'), '{}')
  writeFileSync(path.join(dir, 'release.json'), JSON.stringify({ product_version: '1.2.3' }))
  const context = { platform: 'darwin', arch: 'arm64' }
  assert.deepEqual(prepareBuildJob({ ...context, target: 'win32' }), {
    message: '请在 Windows x64 上打包 Windows 安装包。',
  })

  const input = {
    ...context, target: 'darwin', projectDirectory: dir, outputDirectory: dir,
    selected: readProject(dir), options: { artifactName: '已存在' }, artifactNames,
  }
  assert.throws(
    () => prepareBuildJob({ ...input, selected: { ...input.selected, version: '1.2.2' } }),
    /发布配置已变更/,
  )
  writeFileSync(path.join(dir, '已存在.dmg'), 'original')
  assert.throws(() => prepareBuildJob(input), /输出目录已有同名安装包/)
  assert.equal(readFileSync(path.join(dir, '已存在.dmg'), 'utf8'), 'original')
})

async function executeFixture(t, { artifact, failAt, alreadyPresent }) {
  const dir = mkdtempSync(path.join(tmpdir(), 'eeg-build-job-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  const cli = path.join(dir, 'fake-npm.cjs')
  const installer = 'build:electron-release:mac'
  writeFileSync(cli, [
    "const fs = require('node:fs')",
    'const [, script, ...args] = process.argv.slice(2)',
    "fs.appendFileSync('commands.jsonl', JSON.stringify({ script, args }) + '\\n')",
    "if (script === process.env.FAIL_AT) process.exit(1)",
    "if (script === 'build:electron-release:mac') {",
    "  console.log('[eeg-release-stage] installer')",
    "  console.log('构建输出')",
    "  if (process.env.ARTIFACT) fs.writeFileSync(process.env.ARTIFACT, 'installer')",
    "}",
  ].join('\n'))
  if (alreadyPresent) writeFileSync(path.join(dir, alreadyPresent), 'original')
  const notifications = []
  let settled = false
  const run = runBuildJob({
    runtime: { node: process.execPath, cli, env: { FAIL_AT: failAt ?? '', ARTIFACT: artifact ?? '' } },
    projectDirectory: dir, script: installer, target: 'darwin', destination: dir,
    initialFiles: new Set(alreadyPresent ? [alreadyPresent] : []),
    artifactStem: '发行包', buildArgs: ['--product-spec=standard'],
  }, message => notifications.push(message), () => { settled = true })
  assert.deepEqual(notifications, [{ stage: 'prepare' }])
  assert.equal(settled, false)
  await run
  assert.equal(settled, true)
  const commands = readFileSync(path.join(dir, 'commands.jsonl'), 'utf8').trim().split('\n')
    .map(line => JSON.parse(line))
  return { notifications, commands }
}

test('打包按版本同步、检查、构建、验收的顺序完成', async t => {
  const { notifications, commands } = await executeFixture(t, { artifact: '发行包.dmg' })
  assert.deepEqual(commands, [
    { script: 'release:sync', args: [] },
    { script: 'release:check', args: [] },
    { script: 'build:electron-release:mac', args: ['--', '--product-spec=standard'] },
  ])
  assert.deepEqual(notifications, [
    { stage: 'prepare' }, { stage: 'build' }, { stage: 'installer' },
    { log: '构建输出\n' }, { stage: 'verify' }, { finished: true, success: true },
  ])
})

test('命令失败时报告失败并结束任务', async t => {
  const { notifications, commands } = await executeFixture(t, { failAt: 'release:check' })
  assert.deepEqual(commands.map(command => command.script), ['release:sync', 'release:check'])
  assert.deepEqual(notifications.at(-1), {
    finished: true, success: false, message: '打包失败，请查看构建日志。',
  })
})

test('子进程成功时仍要求本次构建产生预期文件', async t => {
  for (const options of [{}, { artifact: '发行包.dmg', alreadyPresent: '发行包.dmg' }]) {
    const { notifications } = await executeFixture(t, options)
    assert.deepEqual(notifications.slice(-2), [
      { stage: 'verify' },
      { finished: true, success: false, message: '未在所选输出目录找到新安装包，请检查构建日志和项目版本。' },
    ])
  }
})
