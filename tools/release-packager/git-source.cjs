const { execFile } = require('node:child_process')
const { mkdtemp, rmdir } = require('node:fs/promises')
const { tmpdir } = require('node:os')
const path = require('node:path')
const { promisify } = require('node:util')

const exec = promisify(execFile)

async function git(directory, ...args) {
  const { stdout } = await exec('git', ['--no-replace-objects', '-c', 'core.longpaths=true', ...args], {
    cwd: directory, windowsHide: true,
  })
  return stdout
}

async function listBranches(directory) {
  try {
    if ((await git(directory, 'rev-parse', '--show-prefix')).trim()) return { branches: [] }
  } catch {
    return { branches: [] }
  }
  const [head, refs] = await Promise.all([
    git(directory, 'symbolic-ref', '--quiet', '--short', 'HEAD').catch(() => ''),
    git(directory, 'for-each-ref', '--format=%(refname)%09%(symref)', 'refs/heads/', 'refs/remotes/'),
  ])
  const branches = refs.trimEnd().split(/\r?\n/).filter(Boolean).flatMap(line => {
    const [ref, symbolicTarget] = line.split('\t')
    if (symbolicTarget) return []
    const remote = ref.startsWith('refs/remotes/')
    const name = ref.slice(remote ? 'refs/remotes/'.length : 'refs/heads/'.length)
    return [{ ref, label: `${name} · ${remote ? '远端' : '本地'}` }]
  })
  return { head: head.trim(), branches }
}

async function branchCommit(directory, ref) {
  try {
    const commit = (await git(directory, 'show-ref', '--verify', '--hash', ref)).trim()
    if (/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(commit)) return commit
  } catch { /* The ref may have been removed since the project was opened. */ }
  throw new Error('所选 Git 分支已删除或无法读取，请重新选择项目目录。')
}

async function readBranchFiles(directory, commit, files) {
  const entries = await git(directory, 'ls-tree', '-r', '--name-only', commit, '--', ...files)
  const present = new Set(entries.trim().split(/\r?\n/))
  return Promise.all(files.map(file => present.has(file) ? git(directory, 'show', `${commit}:${file}`) : undefined))
}

async function checkoutBranch(directory, commit) {
  const worktree = await mkdtemp(path.join(tmpdir(), 'eeg-packager-'))
  const remove = () => git(directory, 'worktree', 'remove', '--force', '--', worktree)
  try {
    // Detach at the reviewed commit so later ref movements cannot change this build.
    await git(directory, 'worktree', 'add', '--detach', '--', worktree, commit)
  } catch (error) {
    await remove().catch(() => rmdir(worktree).catch(() => {}))
    throw error
  }
  return { directory: worktree, remove }
}

module.exports = { listBranches, branchCommit, readBranchFiles, checkoutBranch }
