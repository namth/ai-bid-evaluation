import { defineConfig } from '@playwright/test'

// Chạy với compose test (API localhost:8000, admin tạo bằng bootstrap_admin) + vite dev; xem docs/15.
export default defineConfig({
  testDir: 'e2e',
  use: { baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:5173', locale: 'vi-VN' },
  webServer: process.env.E2E_BASE_URL ? undefined : { command: 'pnpm dev', port: 5173, reuseExistingServer: true },
})
