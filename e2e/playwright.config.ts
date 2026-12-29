import { defineConfig, devices } from "@playwright/test";

const api = (factory: string, port: number) => ({
  command: `uv run uvicorn --factory ${factory} --port ${port} --log-level warning`,
  cwd: "../services/backend",
  url: `http://127.0.0.1:${port}/ready`,
  reuseExistingServer: !process.env.CI,
});
const site = (app: string, port: number) => ({
  command: "pnpm start",
  cwd: `../apps/${app}`,
  url: `http://127.0.0.1:${port}/login`,
  reuseExistingServer: !process.env.CI,
});

/** Needs `supabase start`, scripts/local-env.sh and production builds of both apps. See docs/development.md. */
export default defineConfig({
  testDir: "tests",
  fullyParallel: true,
  workers: 3,
  retries: 0,
  timeout: 60_000,
  reporter: "list",
  use: { baseURL: "http://127.0.0.1:3000", trace: "off" },
  projects: [
    { name: "desktop", use: { viewport: { width: 1366, height: 850 } } },
    { name: "tablet", use: { viewport: { width: 820, height: 1180 }, hasTouch: true } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
    { name: "dark", grep: /every page/, use: { viewport: { width: 1366, height: 850 }, colorScheme: "dark" } },
  ],
  webServer: [
    api("imboni.main:create_app", 8000),
    api("imboni.platform.main:create_platform_app", 8100),
    site("web", 3000),
    site("admin", 3100),
  ],
});
