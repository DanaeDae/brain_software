import { defineConfig, devices } from '@playwright/test'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))

export default defineConfig({
  testDir: './tests',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: 'list',
  use: {
    baseURL: 'http://127.0.0.1:5174',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: {
    ...devices['Desktop Chrome'],
    launchOptions: process.env.EEG_BROWSER_EXECUTABLE ? { executablePath: process.env.EEG_BROWSER_EXECUTABLE } : {},
  } }],
  webServer: [
    {
      command: 'uv run --project backend python -m scripts.e2e_backend',
      cwd: root,
      url: 'http://127.0.0.1:8001/api/health',
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      command: 'npm run dev --workspace frontend -- --port 5174',
      cwd: root,
      url: 'http://127.0.0.1:5174',
      env: { EEG_API_PROXY_TARGET: 'http://127.0.0.1:8001' },
      reuseExistingServer: false,
      timeout: 30_000,
    },
  ],
})
