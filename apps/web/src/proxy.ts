import { sessionProxy } from "@ui/session-proxy";

export const proxy = sessionProxy(["/login", "/signup", "/forgot-password", "/auth/callback"], "/landing/index.html");

export const config = { matcher: ["/((?!_next/|landing/|.*\\.(?:svg|ico|png|woff2)$).*)"] };
