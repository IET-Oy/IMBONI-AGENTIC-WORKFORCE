import type { NextConfig } from "next";
import { SECURITY_HEADERS } from "../../packages/ui/src/security-headers";

const config: NextConfig = {
  poweredByHeader: false,
  headers: async () => [{ source: "/:path*", headers: SECURITY_HEADERS }],
};

export default config;
