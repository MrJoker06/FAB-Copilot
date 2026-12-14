const { defineConfig, devices } = require('@playwright/test');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const port = Number(process.env.PLAYWRIGHT_PORT || 8899);
// The test runner outlives its web server, including on Windows where Playwright
// can terminate the server before Python gets to run its finally block.
if (!process.env.FAB_PW_SNAPSHOT_NAME) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'fab-insight-browser-'));
  process.env.FAB_PW_SNAPSHOT_NAME = path.basename(root);
  process.once('exit', () => {
    fs.rmSync(root, { recursive: true, force: true, maxRetries: 4, retryDelay: 150 });
  });
}

module.exports = defineConfig({
  testDir: './tests/e2e',
  testIgnore: /live-(?:provider|admin-governance)\.spec\.js$/,
  timeout: 30_000,
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: 1,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    locale: 'zh-CN',
    timezoneId: 'Asia/Hong_Kong',
    colorScheme: 'light',
    deviceScaleFactor: 1,
    reducedMotion: 'reduce',
  },
  expect: {
    toHaveScreenshot: {
      animations: 'disabled',
      caret: 'hide',
      scale: 'css',
      maxDiffPixelRatio: 0.0005,
    },
  },
  projects: [{
    name: 'chromium-desktop',
    use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } },
  }],
  webServer: {
    command: `python scripts/run_browser_test_server.py --port ${port}`,
    gracefulShutdown: { signal: 'SIGTERM', timeout: 10000 },
    url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: false,
    timeout: 300_000,
    stdout: 'pipe',
    stderr: 'pipe',
  },
});
