import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { componentLab } from './component-lab-plugin'
import { devDisplayGeometry } from './dev-display-geometry-plugin'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

// Use the same validation for direct frontend builds and root builds.
const require = createRequire(import.meta.url)
const { checkRelease, productProfile } = require('../scripts/release.mjs')
const root = fileURLToPath(new URL('..', import.meta.url))
export default defineConfig(({ command }) => {
  const release = checkRelease(root, command === 'build' ? process.env.EEG_RELEASE_MANIFEST_PATH : undefined)
  const specification = (command === 'serve' ? process.env.EEG_PRODUCT_SPEC : undefined) ?? release.product_spec ?? 'full'
  return {
    plugins: [vue(), componentLab(), devDisplayGeometry()],
    base: './',
    define: {
      __PRODUCT_VERSION__: JSON.stringify(release.product_version),
      __PRODUCT_PROFILE__: JSON.stringify(productProfile(root, specification)),
    },
    server: {
      proxy: {
        '/api': { target: process.env.EEG_API_PROXY_TARGET ?? 'http://127.0.0.1:8000', ws: true },
      },
    },
  }
})
