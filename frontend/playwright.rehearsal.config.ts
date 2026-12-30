import { randomBytes } from "node:crypto";
import { resolve } from "node:path";
import { defineConfig, devices } from "@playwright/test";

/**
 * A rehearsal of docs/DEMO.md in a browser, with the real services: scripts/demo.sh rehearse. Not part of CI, because it needs PaddleOCR
 * and, for the AI's proposals, a Gemini key. Unlike playwright.config.ts nothing is a stand-in (backend/scripts/rehearse.py).
 */
const api = (process.env.REHEARSAL_API_URL ??= "http://localhost:8100");
const web = (process.env.REHEARSAL_WEB_URL ??= "http://localhost:3100");
process.env.REHEARSAL_DIR ??= resolve(__dirname, "rehearsal-results");
process.env.REHEARSAL_PASSWORD ??= randomBytes(18).toString("base64url"); // for this run only; the workers inherit it

export default defineConfig({
  testDir: "./rehearsal",
  outputDir: "./test-results",
  workers: 1,
  retries: 0,
  timeout: 30 * 60_000, // the first sheet waits for the models of PaddleOCR, and Gemini may ask to wait
  expect: { timeout: 20_000 },
  reporter: "list",
  use: { ...devices["Desktop Chrome"], baseURL: web, trace: "off", actionTimeout: 30_000 },
  webServer: [
    {
      command: `"${process.env.SNAPTIX_PYTHON ?? "python3"}" -m backend.scripts.rehearse`,
      cwd: resolve(__dirname, ".."),
      url: `${api}/health`,
      reuseExistingServer: false,
      timeout: 180_000,
      gracefulShutdown: { signal: "SIGTERM", timeout: 5_000 },
      env: { REHEARSAL_API_PORT: new URL(api).port },
    },
    {
      command: `npm run build && npm run start -- -p ${new URL(web).port}`,
      url: web,
      reuseExistingServer: false,
      timeout: 240_000,
      env: { NEXT_PUBLIC_API_URL: api },
    },
  ],
});
