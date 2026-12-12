import type { Plugin } from 'vite'
import { createHash } from 'node:crypto'
import { readFile, realpath, writeFile } from 'node:fs/promises'
import { dirname, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { isCatalogComponent } from './src/component-lab/catalog'

const root = resolve(dirname(fileURLToPath(import.meta.url)), 'src/components')
const digest = (text: string) => createHash('sha256').update(text).digest('hex')

export function componentLab(): Plugin {
  return {
    name: 'component-lab',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use('/__component-lab/source', async (req, res) => {
        const reply = (status: number, body: object) => { res.statusCode = status; res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify(body)) }
        try {
          const address = req.socket.remoteAddress || ''
          if (!['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(address)) return reply(403, { error: '仅支持本机访问' })
          const origin = req.headers.origin
          if (req.method === 'PUT' && !origin) return reply(403, { error: '请求来源无效' })
          if (origin && new URL(origin).host !== req.headers.host) return reply(403, { error: '请求来源无效' })
          if (!['GET', 'PUT'].includes(req.method || '')) return reply(405, { error: '不支持此操作' })
          const name = new URL(req.url || '/', 'http://localhost').searchParams.get('path') || ''
          if (!name.endsWith('.vue')) return reply(400, { error: '只能编辑 Vue 组件' })
          if (!isCatalogComponent(name)) return reply(403, { error: '文件不在可编辑组件目录中' })
          const path = await realpath(resolve(root, name))
          const rel = relative(await realpath(root), path)
          if (!rel || rel.startsWith('..' + sep) || rel === '..' || resolve(root, name) !== path) return reply(403, { error: '文件不在组件目录中' })
          const current = await readFile(path, 'utf8')
          if (req.method === 'GET') return reply(200, { source: current, version: digest(current) })
          let body = ''
          for await (const chunk of req) { body += chunk; if (body.length > 2_000_000) return reply(413, { error: '文件过大' }) }
          const data = JSON.parse(body) as { source?: unknown; version?: unknown }
          if (typeof data.source !== 'string' || typeof data.version !== 'string') return reply(400, { error: '内容无效' })
          if (data.version !== digest(current)) return reply(409, { error: '文件已在其他位置修改，请重新加载后再保存' })
          await writeFile(path, data.source, 'utf8')
          reply(200, { version: digest(data.source) })
        } catch { reply(400, { error: '无法读取或保存组件文件' }) }
      })
    },
  }
}
