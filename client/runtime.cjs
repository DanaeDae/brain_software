const path = require('node:path');
function getRuntime(clientDir, platform = process.platform, paths = path, env = process.env, options = {}) {
  if (options.packaged) {
    if (!['win32', 'darwin'].includes(platform)) throw new Error('正式版仅支持 Windows 和 macOS');
    if (!options.resources) throw new Error('必须提供应用资源目录');
    const home = platform === 'win32' ? env.ProgramData : env.HOME;
    if (!env.EEG_ELECTRON_DATA_DIR && !home) throw new Error('无法确定本地数据目录');
    return {
      frontend: paths.join(options.resources, 'frontend'),
      executable: paths.join(options.resources, 'backend', platform === 'win32' ? 'eeg-backend.exe' : 'eeg-backend'),
      prefix: [],
      data: env.EEG_ELECTRON_DATA_DIR || (platform === 'win32'
        ? paths.join(home, 'Aible', 'DigitalEEG', 'data')
        : paths.join(home, 'Library', 'Application Support', 'Aible', 'DigitalEEG', 'data')),
      pythonPath: undefined,
    };
  }
  const project = paths.resolve(clientDir, '..');
  return {
    frontend: paths.join(project, 'frontend', 'dist'),
    executable: platform === 'win32' ? paths.join(project, 'backend', '.venv', 'Scripts', 'python.exe') : paths.join(project, 'backend', '.venv', 'bin', 'python'),
    prefix: ['-m', 'eeg_backend.cli'],
    data: env.EEG_ELECTRON_DATA_DIR || paths.join(project, '.runtime-tools', 'electron-data'),
    pythonPath: paths.join(project, 'backend', 'src'),
  };
}
module.exports = { getRuntime };
