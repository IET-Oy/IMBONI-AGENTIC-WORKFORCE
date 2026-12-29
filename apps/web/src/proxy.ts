import { sessionProxy } from "@ui/session-proxy";

export const proxy = sessionProxy(["/login", "/signup", "/forgot-password", "/auth/callback"]);

export const config = { matcher: ["/((?!_next/|.*\\.(?:svg|ico|png|woff2)$).*)"] };
