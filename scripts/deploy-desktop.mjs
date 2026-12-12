/** Deploy only application files. INI bytes outside managed ASCII keys are preserved. */
import { copyFileSync, cpSync, existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { resolve, join, isAbsolute } from 'node:path'
import { pathToFileURL } from 'node:url'

const asciiJson = value => 'json:' + JSON.stringify(value).replace(/[^\x00-\x7F]/g, char => `\\u${char.charCodeAt(0).toString(16).padStart(4, '0')}`)
function updateIni(bytes, entries) {
  // latin1 is a lossless byte view, including existing GBK comments/product names.
  let text = bytes.toString('latin1')
  if (text.startsWith('\xff\xfe') || text.startsWith('\xfe\xff')) throw new Error('UTF-16 INI is not supported; preserve the original DragonDesk configuration encoding')
  text = text.replace(/^[ \t]*disable-web-security[ \t]*=.*(?:\r?\n|$)/gm, '')
  for (const [section, keys] of Object.entries(entries)) {
    const lines = text.split(/\r?\n/)
    let start = lines.findIndex(line => line.trim() === `[${section}]`)
    if (start < 0) { lines.push(`[${section}]`); start = lines.length - 1 }
    let end = start + 1
    while (end < lines.length && !/^\[.*\]$/.test(lines[end].trim())) end++
    for (const [key, value] of Object.entries(keys)) {
      const index = lines.findIndex((line, n) => n > start && n < end && new RegExp(`^\\s*${key}\\s*=`).test(line))
      if (index >= 0) lines[index] = `${key}=${value}`
      else { lines.splice(end++, 0, `${key}=${value}`) }
    }
    text = lines.join('\r\n')
  }
  return Buffer.from(text, 'latin1')
}

export function deployDesktop({ target, frontend, backend, programData = process.env.ProgramData }) {
  for (const value of [target, frontend, backend, programData]) if (!value || !isAbsolute(value)) throw new Error('Deployment paths must be absolute')
  target = resolve(target); frontend = resolve(frontend); backend = resolve(backend)
  if (![join(target, 'iShell.exe'), join(target, 'iShell.ini'), join(frontend, 'index.html'), join(backend, 'eeg-backend.exe')].every(existsSync)) throw new Error('Client, frontend or backend files missing')
  if (target === frontend || target === backend || frontend.startsWith(target + '\\') || backend.startsWith(target + '\\')) throw new Error('Build inputs must be outside deployment directory')
  const ini = join(target, 'iShell.ini')
  const stamp = `${Date.now()}-${process.pid}`
  const runtimeFile = join(programData, 'Aible', 'DigitalEEG', 'data', 'runtime', 'desktop.json')
  const updated = updateIni(readFileSync(ini), {
    MAIN_WINDOW: { url_page: `${pathToFileURL(join(target, 'frontend', 'index.html')).href}#/login` },
    OTHER: { download: '1' },
    AppendSwitch: { 'allow-file-access-from-files': '' },
    EEG_BACKEND: { executable: asciiJson(join(target, 'backend', 'eeg-backend.exe')),
      runtime_file: asciiJson(runtimeFile), frontend_dir: asciiJson(join(target, 'frontend')), startup_timeout_ms: '30000' },
  })
  // Stage first; validation or copy failures cannot alter installed configuration.
  const stage = join(target, `.deployment-${stamp}`)
  mkdirSync(stage)
  cpSync(frontend, join(stage, 'frontend'), { recursive: true })
  cpSync(backend, join(stage, 'backend'), { recursive: true })
  const installedAccounts = join(target, 'backend', 'bootstrap.ini')
  if (existsSync(installedAccounts)) copyFileSync(installedAccounts, join(stage, 'backend', 'bootstrap.ini'))
  copyFileSync(ini, `${ini}.backup-${stamp}`)
  const replaced = [], installed = []
  try {
    for (const name of ['frontend', 'backend']) {
      const old = join(target, name)
      if (existsSync(old)) { renameSync(old, join(stage, `${name}.previous`)); replaced.push(name) }
      renameSync(join(stage, name), old)
      installed.push(name)
    }
    writeFileSync(join(stage, 'iShell.ini.new'), updated)
    renameSync(join(stage, 'iShell.ini.new'), ini)
  } catch (error) {
    for (const name of installed.reverse()) renameSync(join(target, name), join(stage, `${name}.failed`))
    for (const name of replaced.reverse()) renameSync(join(stage, `${name}.previous`), join(target, name))
    throw error
  }
  return { target, runtimeFile, backup: `${ini}.backup-${stamp}` }
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const target = process.argv[2]
  if (!target) throw new Error('Usage: node scripts/deploy-desktop.mjs ABSOLUTE_CLIENT_DIRECTORY')
  console.log(deployDesktop({ target, frontend: resolve('frontend/dist'), backend: resolve('.runtime-tools/frozen-dist/backend') }))
}
