import { defineConfig, devices } from "@playwright/test";

/** Needs `supabase start`, services/backend/.env and a production build. See docs/development.md. */
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  workers: 3,
  retries: 0,
  reporter: "list",
  use: { baseURL: "http://127.0.0.1:3000", trace: "off" },
  projects: [
    { name: "desktop", use: { viewport: { width: 1366, height: 850 } } },
    { name: "tablet", use: { viewport: { width: 820, height: 1180 }, hasTouch: true } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: [
    {
      command: "uv run uvicorn --factory imboni.main:create_app --port 8000 --log-level warning",
      cwd: "../../services/backend",
      url: "http://127.0.0.1:8000/ready",
      reuseExistingServer: !process.env.CI,
    },
    { command: "pnpm start", url: "http://127.0.0.1:3000/login", reuseExistingServer: !process.env.CI },
  ],
});
