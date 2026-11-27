import { defineConfig } from '@playwright/test';
import fs from 'node:fs';

const CHROMIUM = process.env.PW_CHROMIUM ?? '/opt/pw-browsers/chromium';
const launchOptions = {
  ...(fs.existsSync(CHROMIUM) ? { executablePath: CHROMIUM } : {}),
  args: ['--no-sandbox'],
};

const MOCK_PORT = 4010;
const WEB_PORT = 3010;

export default defineConfig({
  testDir: './e2e',
  timeout: 120_000,
  expect: { timeout: 15_000 },
  workers: 1,
  fullyParallel: false,
  reporter: [['list']],
  outputDir: 'test-results',
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: 'off',
    video: 'off',
    screenshot: 'off',
    launchOptions,
    deviceScaleFactor: 1,
  },
  projects: [
    { name: 'mobile', use: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 } },
    { name: 'desktop', use: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 } },
  ],
  webServer: [
    {
      command: 'node mock-api/server.mjs',
      url: `http://127.0.0.1:${MOCK_PORT}/api/auth/me`,
      // 401 is a valid answer: the server is up.
      ignoreHTTPSErrors: true,
      reuseExistingServer: !process.env.CI,
      env: { MOCK_PORT: String(MOCK_PORT), MOCK_FAST: '1' },
    },
    {
      command: `NEXT_DIST_DIR=.next-e2e API_ORIGIN=http://127.0.0.1:${MOCK_PORT} npx next start -p ${WEB_PORT}`,
      url: `http://127.0.0.1:${WEB_PORT}/login`,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
  ],
});
