// Real-backend e2e: the web app against the real FastAPI api and the real engine (demo mode).
// Build first:  API_ORIGIN=http://127.0.0.1:8000 NEXT_DIST_DIR=.next-real NEXT_PUBLIC_POLL_MS=1000 npx next build
// Run:          npx playwright test -c playwright.real.config.ts --trace off
import { defineConfig } from '@playwright/test';
import fs from 'node:fs';

const CHROMIUM = process.env.PW_CHROMIUM ?? '/opt/pw-browsers/chromium';
const API_PORT = Number(process.env.E2E_API_PORT ?? 8000);
const WEB_PORT = 3020;

export default defineConfig({
  testDir: './e2e-real',
  timeout: 600_000,
  expect: { timeout: 30_000 },
  workers: 1,
  fullyParallel: false,
  reporter: [['list']],
  outputDir: 'test-results-real',
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: 'off',
    video: 'off',
    screenshot: 'off',
    viewport: { width: 1280, height: 900 },
    launchOptions: { ...(fs.existsSync(CHROMIUM) ? { executablePath: CHROMIUM } : {}), args: ['--no-sandbox'] },
  },
  webServer: [
    {
      command: 'bash e2e-real/start-api.sh',
      url: `http://127.0.0.1:${API_PORT}/api/health`,
      reuseExistingServer: true,
      timeout: 60_000,
    },
    {
      command: `NEXT_DIST_DIR=.next-real API_ORIGIN=http://127.0.0.1:${API_PORT} npx next start -p ${WEB_PORT}`,
      url: `http://127.0.0.1:${WEB_PORT}/login`,
      reuseExistingServer: true,
      timeout: 60_000,
    },
  ],
});
