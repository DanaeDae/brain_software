import { readFileSync, writeFileSync, mkdirSync, existsSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const defaultRoot = fileURLToPath(new URL('..', import.meta.url))
import { semver } from './semver.mjs'
const json = path => JSON.parse(readFileSync(path, 'utf8'))
const writeJson = (path, value) => writeFileSync(path, JSON.stringify(value, null, 2) + '\n')
const catalogFile = 'backend/src/eeg_backend/resources/product-specs.json'

export function productProfile(root, specification) {
  const catalog = json(resolve(root, catalogFile))
  if (typeof specification !== 'string' || !Object.hasOwn(catalog.specifications, specification)) {
    throw new Error('请选择有效的产品规格。')
  }
  const entry = catalog.specifications[specification]
  return { specification, channel_counts: entry.channel_counts, bandpass: catalog.bandpass[entry.bandpass] }
}

function exactKeys(value, keys) {
  if (!value || Array.isArray(value) || typeof value !== 'object' ||
    Object.keys(value).sort().join(',') !== [...keys].sort().join(',')) throw new Error('发布清单字段不完整或包含未知字段')
}
function checkReleaseTime(releasedAt) {
  if (releasedAt !== null) {
    const match = typeof releasedAt === 'string' && releasedAt.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:Z|[+-](\d{2}):(\d{2}))$/)
    if (!match) throw new Error('发布时间必须是带时区的 ISO 8601 时间')
    const [, y, m, d, h, min, sec, oh = '0', om = '0'] = match.map((v, i) => i ? Number(v) : v)
    const dayCount = new Date(Date.UTC(Number(y), Number(m), 0)).getUTCDate()
    if (Number(y) < 1000 || Number(m) < 1 || Number(m) > 12 || Number(d) < 1 || Number(d) > dayCount ||
      Number(h) > 23 || Number(min) > 59 || Number(sec) > 59 || Number(oh) > 23 || Number(om) > 59 ||
      !Number.isFinite(Date.parse(releasedAt))) throw new Error('非法发布时间')
  }
}

export function loadRelease(root = defaultRoot, manifestPath = resolve(root, 'release.json')) {
  const info = json(manifestPath)
  const keys = ['product_version', 'released_at', 'components']
  const hasHistory = Object.hasOwn(info ?? {}, 'update_history')
  if (hasHistory) keys.push('update_history')
  const hasSpecification = Object.hasOwn(info ?? {}, 'product_spec')
  if (hasSpecification) keys.push('product_spec')
  exactKeys(info, keys)
  if (hasSpecification) productProfile(root, info.product_spec)
  exactKeys(info.components, ['frontend', 'backend', 'desktop'])
  for (const [key, component] of Object.entries(info.components)) {
    exactKeys(component, ['version'])
    if (!(key === 'desktop' && component.version === null) &&
      (typeof component.version !== 'string' || !semver.test(component.version))) throw new Error(`非法组件版本: ${key}`)
  }
  if (typeof info.product_version !== 'string' || !semver.test(info.product_version)) throw new Error('非法产品版本')
  checkReleaseTime(info.released_at)
  if (hasHistory) {
    if (!Array.isArray(info.update_history)) throw new Error('更新记录必须是列表')
    for (const entry of info.update_history) {
      exactKeys(entry, ['version', 'released_at', 'changes'])
      if (typeof entry.version !== 'string' || !semver.test(entry.version)) throw new Error('非法更新记录版本')
      checkReleaseTime(entry.released_at)
      if (!Array.isArray(entry.changes) || !entry.changes.length ||
        entry.changes.some(change => typeof change !== 'string' || !change.trim())) throw new Error('更新内容必须为非空文字')
    }
  }
  return info
}

export function checkRelease(root = defaultRoot, manifestPath) {
  const info = loadRelease(root, manifestPath)
  const packages = [['package.json', info.product_version], ['frontend/package.json', info.components.frontend.version]]
  if (existsSync(resolve(root, 'client/package.json'))) packages.push(['client/package.json', info.components.desktop.version ?? info.product_version])
  for (const [path, wanted] of packages) {
    if (json(resolve(root, path)).version !== wanted) throw new Error(`${path} 版本不一致，请运行 npm run release:sync`)
  }
  const pyproject = readFileSync(resolve(root, 'backend/pyproject.toml'), 'utf8')
  const project = pyproject.match(/\[project\]([\s\S]*?)(?=\n\[|$)/)?.[1]
  if (project?.match(/^version\s*=\s*"([^"]+)"/m)?.[1] !== info.components.backend.version) throw new Error('Python 包版本与清单不一致')
  return info
}

export function release(mode, root = defaultRoot) {
  if (!['check', 'sync', 'prepare'].includes(mode)) throw new Error('用法: release.mjs check|sync|prepare [root]')
  const info = loadRelease(root)
  if (mode === 'sync') {
    const packages = [['package.json', info.product_version], ['frontend/package.json', info.components.frontend.version]]
    if (existsSync(resolve(root, 'client/package.json'))) packages.push(['client/package.json', info.components.desktop.version ?? info.product_version])
    for (const [path, version] of packages) {
      const target = resolve(root, path)
      writeJson(target, { ...json(target), version })
    }
    const path = resolve(root, 'backend/pyproject.toml')
    const text = readFileSync(path, 'utf8')
    writeFileSync(path, text.replace(/(\[project\][\s\S]*?\nversion\s*=\s*")[^"]+("[\s\S]*)/, `$1${info.components.backend.version}$2`))
    const lockPath = resolve(root, 'package-lock.json')
    if (existsSync(lockPath)) {
      const lock = json(lockPath)
      lock.version = info.product_version
      if (lock.packages?.['']) lock.packages[''].version = info.product_version
      if (lock.packages?.frontend) lock.packages.frontend.version = info.components.frontend.version
      writeJson(lockPath, lock)
    }
    const desktopLockPath = resolve(root, 'client/package-lock.json')
    if (existsSync(desktopLockPath)) {
      const lock = json(desktopLockPath)
      const version = info.components.desktop.version ?? info.product_version
      lock.version = version
      if (lock.packages?.['']) lock.packages[''].version = version
      writeJson(desktopLockPath, lock)
    }
  }
  checkRelease(root)
  if (mode !== 'check') {
    const resource = resolve(root, 'backend/src/eeg_backend/resources/release.json')
    mkdirSync(dirname(resource), { recursive: true })
    writeJson(resource, info)
  }
  return info
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { release(process.argv[2], process.argv[3] ? resolve(process.argv[3]) : defaultRoot) }
  catch (error) { console.error(error.message); process.exitCode = 1 }
}
