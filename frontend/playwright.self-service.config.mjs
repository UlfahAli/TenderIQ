import { defineConfig } from '@playwright/test'
import { fileURLToPath } from 'node:url'

const port = Number(process.env.TENDERIQ_BROWSER_PORT || 3194)
const baseURL = 'http://127.0.0.1:' + port

export default defineConfig({
  testDir: './self-service-tests',
  use: { baseURL, launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE } },
  webServer: {
    command: 'python -m tests.self_service_browser_server',
    cwd: fileURLToPath(new URL('../', import.meta.url)),
    env: { TENDERIQ_BROWSER_PORT: String(port) },
    url: baseURL + '/health',
  },
})
