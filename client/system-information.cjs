const os = require('node:os');
const fs = require('node:fs/promises');
const path = require('node:path');

function attempt(fn) { try { return fn(); } catch { return null; } }
function readInformation(system = os, screen) {
  const cpu = attempt(() => [...new Set(system.cpus().map(item => item.model.trim()).filter(Boolean))].join(' / ') || null);
  const memory = attempt(() => system.totalmem());
  const resolution = attempt(() => screen.getAllDisplays().map(display => `${Math.round(display.size.width * display.scaleFactor)} × ${Math.round(display.size.height * display.scaleFactor)}`).join(' / ') || null);
  const operatingSystem = attempt(() => `${system.version()} ${system.arch() === 'x64' ? '64 位' : system.arch()}`);
  const computer = attempt(() => system.hostname() || null);
  const networks = attempt(() => Object.entries(system.networkInterfaces()).flatMap(([name, items]) => {
    const active = (items || []).filter(item => !item.internal && item.address);
    if (!active.length) return [];
    const mac = active.find(item => item.mac && item.mac !== '00:00:00:00:00:00')?.mac;
    return [{ name, addresses: [...new Set(active.map(item => item.address))], mac: mac ? mac.toUpperCase() : null }];
  }));
  return { cpu, memory_bytes: memory > 0 ? memory : null, resolution, operating_system: operatingSystem, computer_name: computer, networks, reason: '' };
}
async function readDisk(directory, statfs = fs.statfs) {
  try {
    const { bsize, blocks, bfree, bavail } = await statfs(directory);
    const total_bytes = bsize * blocks, used_bytes = bsize * (blocks - bfree), available_bytes = bsize * bavail;
    if (![total_bytes, used_bytes, available_bytes].every(value => Number.isSafeInteger(value) && value >= 0) || !total_bytes) return null;
    return { total_bytes, used_bytes, available_bytes };
  } catch { return null; }
}
async function readInstallationTime({ platform, packaged, executable }) {
  if (platform !== 'win32' || !packaged) return null;
  try {
    const record = JSON.parse(await fs.readFile(path.join(path.dirname(executable), 'installation.json'), 'utf8'));
    const value = record.installed_at;
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value)) return null;
    return new Date(value).toISOString().replace('.000Z', 'Z') === value ? value : null;
  } catch { return null; }
}
module.exports = { readInformation, readDisk, readInstallationTime };
