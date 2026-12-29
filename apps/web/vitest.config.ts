import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: {
      "@ui": fileURLToPath(new URL("../../packages/ui/src", import.meta.url)),
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    } },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    env: {
      NEXT_PUBLIC_SUPABASE_URL: "http://auth.test",
      NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY: "test",
      NEXT_PUBLIC_API_URL: "http://api.test",
    },
  },
});
