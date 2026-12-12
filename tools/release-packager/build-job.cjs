const { spawn } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const { createInterface } = require('node:readline')
const { branchCommit, readBranchFiles, checkoutBranch } = require('./git-source.cjs')

const releaseFile = 'release.json'
const buildFile = 'scripts/build-electron-release.mjs'
const productSpecsFile = 'backend/src/eeg_backend/resources/product-specs.json'
const invalidProject = '请选择包含 release.json 和打包脚本的工作站项目目录。'

const platforms = {
  win32: { name: 'Windows x64', script: 'build:electron-release:win', arches: ['x64'] },
  darwin: { name: 'macOS', script: 'build:electron-release:mac', arches: ['arm64', 'x64'] },
}

function planBuild(platform, arch, target) {
  if (!Object.hasOwn(platforms, target)) throw new Error('请选择有效的目标平台。')
  const { name, script, arches } = platforms[target]
  return platform === target && arches.includes(arch)
    ? { script }
    : { message: `请在 ${name} 上打包 ${target === 'win32' ? 'Windows' : 'macOS'} 安装包。` }
}

function readProject(directory) {
  let release
  try {
    fs.accessSync(path.join(directory, buildFile))
    release = fs.readFileSync(path.join(directory, releaseFile), 'utf8')
  } catch {
    throw new Error(invalidProject)
  }
  const catalog = path.join(directory, productSpecsFile)
  return projectMetadata(directory, release, fs.existsSync(catalog) ? fs.readFileSync(catalog, 'utf8') : undefined)
}

async function readBranchProject(directory, branch) {
  const commit = await branchCommit(directory, branch.ref)
  const [release, script, catalog] = await readBranchFiles(directory, commit, [releaseFile, buildFile, productSpecsFile])
  if (release === undefined || script === undefined) {
    throw new Error('所选 Git 分支缺少 release.json 或打包脚本。')
  }
  return { ...projectMetadata(directory, release, catalog), branch, commit }
}

function projectMetadata(directory, release, catalog) {
  let manifest
  let productSpecs
  try {
    manifest = JSON.parse(release)
    productSpecs = catalog === undefined ? [] : Object.keys(JSON.parse(catalog).specifications ?? {})
  } catch {
    throw new Error('无法读取发布配置，请检查 release.json 和产品规格配置。')
  }
  const version = manifest?.product_version
  if (typeof version !== 'string' || !/^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$/.test(version)) {
    throw new Error('项目的软件版本无效，请检查 release.json。')
  }
  const history = Array.isArray(manifest.update_history) ? manifest.update_history.filter(
    entry => typeof entry?.version === 'string' && Array.isArray(entry.changes) &&
      entry.changes.every(change => typeof change === 'string'),
  ) : []
  return {
    directory, version, history, productSpecs, supportsProductSpecs: catalog !== undefined,
    productSpec: manifest.product_spec ?? 'full',
  }
}

function findProject(start) {
  for (let directory = path.resolve(start); ; directory = path.dirname(directory)) {
    try { return readProject(directory) } catch { /* Keep looking in the parent. */ }
    if (directory === path.dirname(directory)) return null
  }
}

function npmEnvironment(env, home, platform) {
  const folders = (env.PATH || '').split(path.delimiter).filter(Boolean)
  if (platform === 'darwin') {
    const nvm = path.join(env.NVM_DIR || path.join(home, '.nvm'), 'versions', 'node')
    if (fs.existsSync(nvm)) {
      const versions = fs.readdirSync(nvm).filter(name => /^v\d+\.\d+\.\d+$/.test(name))
      versions.sort((a, b) => b.localeCompare(a, undefined, { numeric: true }))
      folders.push(...versions.map(version => path.join(nvm, version, 'bin')))
    }
    folders.push('/opt/homebrew/bin', '/usr/local/bin', path.join(home, '.local', 'bin'), '/usr/bin', '/bin')
  }
  const windows = platform === 'win32'
  for (const folder of folders) {
    const node = path.join(folder, windows ? 'node.exe' : 'node')
    const npm = path.join(folder, windows ? 'npm.cmd' : 'npm')
    if (!fs.existsSync(node) || !fs.existsSync(npm)) continue
    const cli = windows
      ? path.join(folder, 'node_modules', 'npm', 'bin', 'npm-cli.js')
      : fs.realpathSync(npm)
    if (path.basename(cli) === 'npm-cli.js' && fs.existsSync(cli)) {
      const buildEnv = { ...env, PATH: [...new Set([folder, ...folders])].join(path.delimiter) }
      // The log reader expects UTF-8, but Python pipes default to the Windows code page.
      if (windows) buildEnv.PYTHONIOENCODING = 'utf-8'
      return { node, cli, env: buildEnv }
    }
  }
  throw new Error('找不到 Node.js 和 npm。请先配置工作站所需的构建环境，再打开打包工具。')
}

function prepareBuildJob({
  platform, arch, target, projectDirectory, selected, outputDirectory, options, env, getHome, artifactNames,
}) {
  const plan = planBuild(platform, arch, target)
  if (plan.message) return { message: plan.message }
  if (!selected) throw new Error('请先选择项目目录。')
  const project = selected.branch ? selected : readProject(projectDirectory)
  if (JSON.stringify(selected) !== JSON.stringify(project)) {
    throw new Error('发布配置已变更，请重新选择项目目录。')
  }
  if (!outputDirectory) throw new Error('请先选择输出目录。')
  const destination = outputDirectory
  const initialFiles = new Set(fs.readdirSync(destination))
  const productSpec = options?.productSpec ?? project.productSpec
  if (productSpec !== project.productSpec && !project.productSpecs.includes(productSpec)) {
    throw new Error('请选择有效的产品规格。')
  }
  const buildArgs = project.supportsProductSpecs && productSpec !== project.productSpec
    ? [`--product-spec=${productSpec}`] : []
  const { defaultArtifactStem, validateArtifactStem } = artifactNames
  const artifactStem = project.supportsProductSpecs
    ? validateArtifactStem(options?.artifactName ?? defaultArtifactStem(productSpec, project.version))
    : undefined
  const extension = target === 'win32' ? '.exe' : '.dmg'
  if (artifactStem && initialFiles.has(artifactStem + extension)) throw new Error('输出目录已有同名安装包。')
  const runtime = npmEnvironment(env, getHome(), platform)
  return {
    runtime, projectDirectory, script: plan.script, target, destination, initialFiles, artifactStem, buildArgs,
    branch: project.branch, commit: project.commit,
  }
}

function runCommand(command, args, { cwd, env, update, reportStages = false }) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd, env, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true,
    })
    for (const stream of [child.stdout, child.stderr]) {
      stream.setEncoding('utf8')
    }
    child.stderr.on('data', chunk => update({ log: chunk }))
    if (reportStages) {
      createInterface({ input: child.stdout, crlfDelay: Infinity }).on('line', line => {
        const stage = /^\[eeg-release-stage\] (frontend|backend|installer)$/.exec(line)?.[1]
        if (stage) update({ stage })
        else update({ log: line + '\n' })
      })
    } else {
      child.stdout.on('data', chunk => update({ log: chunk }))
    }
    child.on('error', reject)
    child.on('close', code => {
      if (code === 0) resolve()
      else {
        update({ log: `\n${path.basename(command)} 执行失败（退出码 ${code}）。\n` })
        reject(new Error('打包失败，请查看构建日志。'))
      }
    })
  })
}

function runScript({ node, cli, env }, cwd, script, update, args = [], reportStages = false) {
  return runCommand(node, [cli, 'run', script, ...(args.length ? ['--', ...args] : [])], { cwd, env, update, reportStages })
}

async function prepareBranchDependencies({ node, cli, env }, cwd, target, update) {
  const context = { cwd, env, update }
  await runCommand(node, [cli, 'ci', '--prefer-offline'], context)
  await runCommand(node, [cli, 'ci', '--prefer-offline', '--prefix', 'client'], context)
  await runCommand('uv', ['sync', '--project', 'backend', '--locked', '--python', '3.12'], context)
  const python = path.join(env.UV_PROJECT_ENVIRONMENT, target === 'win32' ? 'Scripts/python.exe' : 'bin/python')
  await runCommand('uv', ['pip', 'install', '--python', python, 'pyinstaller==6.22.3'], context)
}

async function runBuildJob({
  runtime, projectDirectory, script, target, destination, initialFiles, artifactStem, buildArgs, branch, commit,
}, update, onSettled) {
  let worktree
  let result
  try {
    if (branch) {
      update({ stage: 'source' })
      if (await branchCommit(projectDirectory, branch.ref) !== commit) {
        throw new Error('所选 Git 分支已更新，请重新选择分支。')
      }
      update({ log: `Git 分支：${branch.label}\n源码提交：${commit}\n` })
      worktree = await checkoutBranch(projectDirectory, commit)
      projectDirectory = worktree.directory
      runtime = {
        ...runtime,
        env: { ...runtime.env, UV_PROJECT_ENVIRONMENT: path.join(projectDirectory, 'backend', '.venv') },
      }
      await prepareBranchDependencies(runtime, projectDirectory, target, update)
    }
    update({ stage: 'prepare' })
    await runScript(runtime, projectDirectory, 'release:sync', update)
    await runScript(runtime, projectDirectory, 'release:check', update)
    update({ stage: 'build' })
    await runScript({
      ...runtime, env: {
        ...runtime.env,
        EEG_RELEASE_OUTPUT_DIR: destination,
        EEG_RELEASE_ARTIFACT_NAME: artifactStem ?? '',
        EEG_RELEASE_REPORT_STAGES: '1',
      },
    }, projectDirectory, script, update, buildArgs, true)
    update({ stage: 'verify' })
    const extension = target === 'win32' ? '.exe' : '.dmg'
    const delivered = fs.readdirSync(destination, { withFileTypes: true }).some(
      file => file.isFile() && !initialFiles.has(file.name) &&
        (artifactStem ? file.name === artifactStem + extension : file.name.endsWith(extension)),
    )
    if (!delivered) throw new Error('未在所选输出目录找到新安装包，请检查构建日志和项目版本。')
    result = { finished: true, success: true }
  } catch (error) {
    result = { finished: true, success: false, message: error.message }
  } finally {
    if (worktree) {
      try {
        await worktree.remove()
      } catch (error) {
        update({ log: `无法清理临时工作树 ${worktree.directory}：${error.message}\n` })
      }
    }
    onSettled()
  }
  update(result)
}

module.exports = { findProject, npmEnvironment, planBuild, prepareBuildJob, readProject, readBranchProject, runBuildJob }
