import { defineConfig, devices } from "@playwright/test";

/** Runs the production build against an API whose database holds the demo market
 * (`make demo`). Both servers are started here. */
const API_PORT = Number(process.env.E2E_API_PORT ?? 8001);
const WEB_PORT = Number(process.env.E2E_WEB_PORT ?? 3001);
const API = `http://127.0.0.1:${API_PORT}/api/v1`;

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    trace: "retain-on-failure",
    locale: "tr-TR",
    timezoneId: "Europe/Istanbul",
  },
  projects: [
    {
      name: "desktop",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1280, height: 900 },
      },
      testIgnore: "phone.spec.ts",
    },
    { name: "mobile", use: devices["Pixel 7"] },
  ],
  webServer: [
    {
      command: `uv run uvicorn app.main:app --port ${API_PORT}`,
      cwd: "../backend",
      url: `${API}/health`,
      env: { KAP_CORS_ORIGINS: `["http://localhost:${WEB_PORT}"]` },
    },
    {
      command: `npm run build && npm run start -- --port ${WEB_PORT}`,
      url: `http://localhost:${WEB_PORT}`,
      timeout: 300_000,
      env: { API_URL: API, NEXT_PUBLIC_API_URL: API },
    },
  ],
});
