const { contextBridge, ipcRenderer } = require('electron');
const callbacks = new Map();
contextBridge.exposeInMainWorld('eegSystem', {
  reconnectBackend: () => ipcRenderer.invoke('reconnect-backend'),
  onBackendExited(listener) {
    const notify = () => listener();
    ipcRenderer.on('backend-process-exited', notify);
    return () => ipcRenderer.off('backend-process-exited', notify);
  },
  information: () => ipcRenderer.invoke('system-information'),
  disk: () => ipcRenderer.invoke('system-disk'),
  saveDiagnosticsBundle: (range, kind) => ipcRenderer.invoke('save-diagnostics-bundle', range, kind),
  saveRecording: request => ipcRenderer.invoke('save-recording', request),
  chooseRecordingFile: filename => ipcRenderer.invoke('choose-recording-file', filename),
  saveRecordingToFile: request => ipcRenderer.invoke('save-recording-to-file', request),
  releaseRecordingFile: saveId => ipcRenderer.invoke('release-recording-file', saveId),
});
let next = 0;
ipcRenderer.on('host-event', (_event, id, code, data) => callbacks.get(id)?.(code, data));
contextBridge.exposeInMainWorld('CefClient', {
  SetCallback(fn) { const id = String(++next); callbacks.set(id, fn); return id; },
  RemoveCallback(id) { callbacks.delete(String(id)); },
  Call(id, plugin, method, ...args) {
    ipcRenderer.invoke('host-call', String(id), plugin, method, args)
      .then(result => { if (result && id !== '0') callbacks.get(String(id))?.(result.code, result.data ?? ''); })
      .catch(() => { if (id !== '0') callbacks.get(String(id))?.(-1, ''); });
  }
});
