import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { fileURLToPath } from 'node:url'
import type { Plugin } from 'vite'

const run = promisify(execFile)
const script = fileURLToPath(new URL('./dev-display-geometry.swift', import.meta.url))
const loopbackAddresses = new Set(['127.0.0.1', '::1', '::ffff:127.0.0.1'])

export function devDisplayGeometry(): Plugin {
  return {
    name: 'eeg-dev-display-geometry',
    apply: 'serve',
    configureServer(server) {
      if (process.platform !== 'darwin' || server.config.server.port !== 5173) return
      let cached: Promise<string> | undefined
      let expires = 0
      server.middlewares.use('/__eeg_dev/display-geometry', async (request, response) => {
        const site = request.headers['sec-fetch-site']
        if (request.method !== 'GET' || !loopbackAddresses.has(request.socket.remoteAddress ?? '') ||
          (site && site !== 'same-origin' && site !== 'none')) {
          response.statusCode = 403
          response.end()
          return
        }
        if (!cached || Date.now() >= expires) {
          expires = Date.now() + 5_000
          cached = run('/usr/bin/swift', [script], { timeout: 4_000, maxBuffer: 32_768 })
            .then(({ stdout }) => stdout)
            .catch(() => '[]')
        }
        response.setHeader('Content-Type', 'application/json')
        response.setHeader('Cache-Control', 'no-store')
        response.end(await cached)
      })
    },
  }
}
