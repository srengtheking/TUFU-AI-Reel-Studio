// Browser tests against a real server with an empty scratch folder: publishing, Telegram and online voices stay off.
// npm run test:e2e            uses the installed Chrome (PW_CHANNEL=chromium for Playwright's own browser)
// E2E_BASE=http://localhost:8090 npm run test:e2e   tests a server that already runs (creates test projects there!)
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { defineConfig } from "@playwright/test";

const root = join(import.meta.dirname, "..", "..", "..");
const python = process.env.PYTHON || join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const port = process.env.E2E_PORT || "8197";
const base = process.env.E2E_BASE || `http://127.0.0.1:${port}`;
const isolated = !process.env.E2E_BASE && !process.env.E2E_DATA;
if (isolated) process.env.TUFU_BROWSER_TEMP ||= mkdtempSync(join(tmpdir(), "tufu-e2e-"));

export default defineConfig({
  globalSetup: isolated ? "./setup-login.mjs" : undefined,
  testDir: ".",
  outputDir: join(tmpdir(), "tufu-e2e-results"),
  workers: 1,
  timeout: 240_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: { actionTimeout: 15_000, baseURL: base, channel: process.env.PW_CHANNEL || "chrome", viewport: { width: 1440, height: 900 }, screenshot: "only-on-failure",
    storageState: isolated ? join(process.env.TUFU_BROWSER_TEMP, "browser.json") : undefined },
  webServer: process.env.E2E_BASE
    ? undefined
    : {
        command: `"${python}" -m uvicorn app.main:app --host 127.0.0.1 --port ${port}`,
        cwd: root,
        url: `${base}/api/health`,
        timeout: 90_000,
        env: {
          ...process.env,
          DATA_DIR: process.env.E2E_DATA || process.env.TUFU_BROWSER_TEMP,
          WORKER_MODE: "embedded",
          AUTO_PUBLISH_ENABLED: "false",
          TELEGRAM_BOT_ENABLED: "false",
          EDGE_TTS_ENABLED: "false",
          OPENVERSE_ENABLED: "false",
          WIKIMEDIA_ENABLED: "false",
          OLLAMA_URL: "http://127.0.0.1:9",
          MIN_FREE_DISK_GB: "1",
        },
      },
});
