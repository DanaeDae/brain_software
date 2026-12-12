import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, mkdir, writeFile, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { checkRelease } from './release.mjs'
import { buildReleaseManifest } from './electron-release-config.mjs'

const script = fileURLToPath(new URL('./release.mjs', import.meta.url))
const manifest = { product_version: '1.2.3', released_at: null, components: {
  frontend: { version: '0.2.0' }, backend: { version: '0.3.0' }, desktop: { version: null },
} }
async function fixture(t) {
  const root = await mkdtemp(join(tmpdir(), 'eeg-release-test-'))
  t.after(() => rm(root, { recursive: true, force: true }))
  await mkdir(join(root, 'frontend'))
  await mkdir(join(root, 'backend'))
  await writeFile(join(root, 'release.json'), JSON.stringify(manifest))
  await writeFile(join(root, 'package.json'), JSON.stringify({ version: '1.2.3' }))
  await writeFile(join(root, 'frontend/package.json'), JSON.stringify({ version: '0.2.0' }))
  await writeFile(join(root, 'backend/pyproject.toml'), '[project]\nname = "test"\nversion = "0.3.0"\n')
  return root
}
function run(root, mode) { return spawnSync(process.execPath, [script, mode, root], { encoding: 'utf8' }) }

test('check validates independent package versions without rewriting source', async t => {
  const root = await fixture(t)
  assert.equal(run(root, 'check').status, 0)
  await writeFile(join(root, 'frontend/package.json'), '{"version":"9.0.0"}')
  assert.notEqual(run(root, 'check').status, 0)
  assert.equal(await readFile(join(root, 'frontend/package.json'), 'utf8'), '{"version":"9.0.0"}')
})

test('sync explicitly aligns metadata and prepare embeds exact manifest', async t => {
  const root = await fixture(t)
  const withHistory = { ...manifest, update_history: [
    { version: '1.2.3', released_at: null, changes: ['显示装机时间'] },
  ] }
  const source = join(root, 'release.json')
  const original = JSON.stringify(withHistory)
  await writeFile(source, original)
  await writeFile(join(root, 'package.json'), '{"version":"9.0.0"}')
  assert.equal(run(root, 'sync').status, 0)
  assert.equal(JSON.parse(await readFile(join(root, 'package.json'), 'utf8')).version, '1.2.3')
  assert.equal(run(root, 'prepare').status, 0)
  assert.deepEqual(JSON.parse(await readFile(join(root, 'backend/src/eeg_backend/resources/release.json'), 'utf8')), withHistory)
  assert.equal(await readFile(source, 'utf8'), original)
})

test('sync aligns desktop package and lock with the release manifest and check detects drift', async t => {
  const root = await fixture(t)
  await mkdir(join(root, 'client'))
  await writeFile(join(root, 'client/package.json'), JSON.stringify({ name: 'desktop', version: '0.1.0' }))
  await writeFile(join(root, 'client/package-lock.json'), JSON.stringify({ version: '0.1.0', packages: { '': { version: '0.1.0' } } }))
  await writeFile(join(root, 'release.json'), JSON.stringify({ ...manifest, components: {
    ...manifest.components, desktop: { version: '1.0.0' },
  }, update_history: [] }))
  assert.equal(run(root, 'sync').status, 0)
  assert.equal(JSON.parse(await readFile(join(root, 'client/package.json'), 'utf8')).version, '1.0.0')
  const lock = JSON.parse(await readFile(join(root, 'client/package-lock.json'), 'utf8'))
  assert.equal(lock.version, '1.0.0')
  assert.equal(lock.packages[''].version, '1.0.0')
  await writeFile(join(root, 'client/package.json'), '{"version":"9.0.0"}')
  assert.notEqual(run(root, 'check').status, 0)
})

for (const value of ['2026-02-31T00:00:00Z', '2026-10-16T10:00:00', 123]) {
  test(`reject invalid release timestamp ${value}`, async t => {
    const root = await fixture(t)
    await writeFile(join(root, 'release.json'), JSON.stringify({ ...manifest, released_at: value }))
    assert.notEqual(run(root, 'check').status, 0)
  })
}

test('rejects invalid product versions without rewriting the release manifest', async t => {
  const root = await fixture(t)
  const source = join(root, 'release.json')
  for (const product_version of ['V1.0.1.', '1.0', '01.0.0', '1.0.0-01', '1.0.0+']) {
    const original = JSON.stringify({ ...manifest, product_version })
    await writeFile(source, original)
    assert.notEqual(run(root, 'sync').status, 0)
    assert.equal(await readFile(source, 'utf8'), original)
  }
})

test('build manifest uses the source version and notes without rewriting the project release file', async t => {
  const root = await fixture(t)
  const resources = join(root, 'backend/src/eeg_backend/resources')
  await mkdir(resources, { recursive: true })
  await writeFile(join(resources, 'product-specs.json'), '{"specifications":{"full":{},"NS-M0801":{}},"bandpass":{}}')
  const source = { ...manifest, product_spec: 'full', update_history: [
    { version: '1.2.3', released_at: null, changes: ['第一项', '第二项'] },
  ] }
  const path = join(root, 'release.json')
  const original = JSON.stringify(source, null, 2) + '\n'
  await writeFile(path, original)
  assert.deepEqual(buildReleaseManifest(root), source)
  const selected = buildReleaseManifest(root, 'NS-M0801')
  assert.deepEqual(selected, { ...source, product_spec: 'NS-M0801' })
  const snapshot = join(root, 'snapshot.json')
  await writeFile(snapshot, JSON.stringify(selected))
  assert.equal(checkRelease(root, snapshot).product_spec, 'NS-M0801')
  assert.throws(() => buildReleaseManifest(root, 'NS-M6401'), /产品规格/)
  assert.equal(await readFile(path, 'utf8'), original)
})
