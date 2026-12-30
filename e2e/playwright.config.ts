import { defineConfig, devices } from "@playwright/test";

const STAND_IN = 8200;
const AI = {
  // Every browser here has the same address.
  RATE_LIMIT_ADDRESS: "60000", RATE_LIMIT_REFUSED: "6000",
  IMBONI_AI_TEST_SERVER: `http://127.0.0.1:${STAND_IN}`,
  // Workflows send here as well, instead of to outside addresses.
  IMBONI_WEBHOOK_TEST_SERVER: `http://127.0.0.1:${STAND_IN}`,
  // Finds the harmless test virus only.
  IMBONI_VIRUS_SCANNER: `127.0.0.1:${STAND_IN + 1}`,
  // And the payment service: its page pays at once, and no money moves.
  IMBONI_FLUTTERWAVE_TEST_SERVER: `http://127.0.0.1:${STAND_IN}/flutterwave`, IMBONI_FLUTTERWAVE_KEY: "FLWSECK_TEST-stand-in", IMBONI_FLUTTERWAVE_WEBHOOK_HASH: "word_stand_in",
  IMBONI_ANTHROPIC_API_KEY: "simulated", IMBONI_OPENAI_API_KEY: "simulated", IMBONI_GOOGLE_API_KEY: "",
  // The same stand-in plays the outside services. Only these two are registered.
  IMBONI_INTEGRATION_TEST_SERVER: `http://127.0.0.1:${STAND_IN}/outside`,
  IMBONI_OAUTH_GOOGLE_CLIENT_ID: "google-client", IMBONI_OAUTH_GOOGLE_CLIENT_SECRET: "google-secret",
  IMBONI_OAUTH_SLACK_CLIENT_ID: "slack-client", IMBONI_OAUTH_SLACK_CLIENT_SECRET: "slack-secret",
};

const api = (factory: string, port: number) => ({
  command: `uv run uvicorn --factory ${factory} --port ${port} --log-level warning`,
  cwd: "../services/backend",
  env: AI,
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
  use: { baseURL: "http://127.0.0.1:3000", trace: "off", actionTimeout: 15_000 },
  projects: [
    { name: "desktop", use: { viewport: { width: 1366, height: 850 } } },
    { name: "tablet", use: { viewport: { width: 820, height: 1180 }, hasTouch: true } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
    // The other tests run in the day look, which is the default.
    { name: "evening", grep: /every page(?! floats over)/, use: { viewport: { width: 1366, height: 850 }, storageState: { cookies: [], origins: ["http://127.0.0.1:3000", "http://127.0.0.1:3100"].map((origin) => ({ origin, localStorage: [{ name: "imboni-look", value: "evening" }] })) } } },
  ],
  webServer: [
    // Answers in place of every AI provider, so no real key is used and nothing is paid.
    {
      command: `uv run python -m tests.stand_in ${STAND_IN}`, cwd: "../services/backend", url: `http://127.0.0.1:${STAND_IN}`,
      reuseExistingServer: !process.env.CI,
    },
    { command: "uv run python -m imboni.engine", cwd: "../services/backend", env: AI, wait: { stderr: /engine started/ } },
    api("imboni.main:create_app", 8000),
    api("imboni.platform.main:create_platform_app", 8100),
    site("web", 3000),
    site("admin", 3100),
  ],
});
