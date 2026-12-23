import { defineConfig, devices } from "@playwright/test";
import { ADMIN_EMAIL, ADMIN_PASSWORD, API_URL, WEB_URL } from "./e2e/support";

/**
 * Browser tests: production frontend build + real FastAPI app on a throwaway SQLite database and storage folder.
 * OCR, Gemini and embeddings are fakes (backend/tests/e2e_server.py). Both ports must be free: a server that is
 * already running is never reused, so a developer's own backend and database are never touched. Set E2E_API_URL and
 * E2E_WEB_URL (e.g. http://localhost:8100 and http://localhost:3100) to test while SNAPTIX itself is running.
 */
export default defineConfig({
  testDir: "./e2e",
  workers: 1, // one SQLite database
  forbidOnly: !!process.env.CI,
  retries: 0, // a flaky test is a failure to investigate, not to hide
  timeout: 45_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [["list"], ["github"]] : "list",
  use: { ...devices["Desktop Chrome"], baseURL: WEB_URL, trace: "retain-on-failure" },
  webServer: [
    {
      command: `"${process.env.SNAPTIX_PYTHON ?? "python3"}" ../backend/tests/e2e_server.py`,
      url: `${API_URL}/health`,
      reuseExistingServer: false,
      gracefulShutdown: { signal: "SIGTERM", timeout: 5_000 }, // lets it delete its temp directory
      env: {
        E2E_BACKEND_PORT: new URL(API_URL).port,
        E2E_FRONTEND_URL: WEB_URL,
        E2E_ADMIN_EMAIL: ADMIN_EMAIL,
        E2E_ADMIN_PASSWORD: ADMIN_PASSWORD,
      },
    },
    {
      // Set explicitly so a developer's .env.local cannot point the tests at another backend.
      command: `npm run build && npm run start -- -p ${new URL(WEB_URL).port || "3000"}`,
      url: WEB_URL,
      reuseExistingServer: false,
      timeout: 240_000,
      env: { NEXT_PUBLIC_API_URL: API_URL },
    },
  ],
});
