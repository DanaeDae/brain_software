const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readInformation, readDisk, readInstallationTime } = require('./system-information.cjs');

test('reads system details and disk containing the supplied data directory', async () => {
  const os = { cpus: () => [{ model: 'Test CPU' }], totalmem: () => 1024, version: () => 'Windows 11', arch: () => 'x64', hostname: () => 'TEST', networkInterfaces: () => ({ LAN: [{ internal: false, address: '10.0.0.2', mac: 'aa:bb:cc:dd:ee:ff' }] }) };
  const screen = { getAllDisplays: () => [{ size: { width: 960, height: 600 }, scaleFactor: 2 }] };
  const info = readInformation(os, screen);
  assert.equal(info.cpu, 'Test CPU'); assert.equal(info.memory_bytes, 1024);
  assert.equal(info.resolution, '1920 × 1200'); assert.equal(info.computer_name, 'TEST');
  assert.deepEqual(info.networks[0], { name: 'LAN', addresses: ['10.0.0.2'], mac: 'AA:BB:CC:DD:EE:FF' });
  const disk = await readDisk('D:\\data', async path => { assert.equal(path, 'D:\\data'); return { bsize: 4096, blocks: 100, bavail: 40, bfree: 50 }; });
  assert.deepEqual(disk, { total_bytes: 409600, used_bytes: 204800, available_bytes: 163840 });
});

test('individual native failures remain missing so the backend can provide them', async () => {
  const bad = () => { throw new Error('unavailable') };
  const info = readInformation({ cpus: bad, totalmem: () => 42, version: bad, hostname: bad, networkInterfaces: bad }, { getAllDisplays: bad });
  assert.equal(info.cpu, null); assert.equal(info.memory_bytes, 42); assert.equal(info.resolution, null); assert.equal(info.networks, null);
  assert.equal(await readDisk('x', async () => { throw new Error('unavailable') }), null);
});


test('installed Windows client reads the installer timestamp without replacing it on launch', async t => {
  const fs = require('node:fs/promises');
  const path = require('node:path');
  const os = require('node:os');
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), 'eeg-install-time-'));
  t.after(() => fs.rm(directory, { recursive: true, force: true }));
  const marker = path.join(directory, 'installation.json');
  const environment = { platform: 'win32', packaged: true, executable: path.join(directory, 'eeg.exe') };
  assert.equal(await readInstallationTime(environment), null);
  await fs.writeFile(marker, JSON.stringify({ installed_at: '2026-11-09T02:30:45Z' }));
  assert.equal(await readInstallationTime(environment), '2026-11-09T02:30:45Z');
  assert.equal(await readInstallationTime(environment), '2026-11-09T02:30:45Z');
  assert.equal(await fs.readFile(marker, 'utf8'), '{"installed_at":"2026-11-09T02:30:45Z"}');
  assert.equal(await readInstallationTime({ ...environment, platform: 'darwin' }), null);
  assert.equal(await readInstallationTime({ ...environment, packaged: false }), null);
  for (const value of ['invalid json', '{}', '{"installed_at":"bad date"}', '{"installed_at":"2026-02-30T02:30:45Z"}']) {
    await fs.writeFile(marker, value);
    assert.equal(await readInstallationTime(environment), null);
  }
});
