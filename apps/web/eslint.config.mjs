import next from "eslint-config-next/core-web-vitals";
import typescript from "eslint-config-next/typescript";

const config = [
  { ignores: [".next/**", "public/landing/vendor/**", "next-env.d.ts", "playwright-report/**"] },
  ...next,
  ...typescript,
  {
    // Full page loads are deliberate when the session changes: they clear the previous
    // person's data from memory.
    rules: { "@next/next/no-location-assign-relative-destination": "off" },
  },
];
export default config;
