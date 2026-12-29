import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { env } from "@/lib/env";

const PUBLIC = ["/login", "/signup", "/forgot-password", "/auth/callback"];

/** Keeps the session fresh and sends visitors to sign in. The API is what enforces access. */
export async function proxy(request: NextRequest) {
  let response = NextResponse.next({ request });
  const client = createServerClient(env.supabaseUrl, env.supabaseKey, {
    cookies: {
      getAll: () => request.cookies.getAll(),
      setAll: (cookies) => {
        cookies.forEach(({ name, value }) => request.cookies.set(name, value));
        response = NextResponse.next({ request });
        cookies.forEach(({ name, value, options }) => response.cookies.set(name, value, options));
      },
    },
  });
  const { data } = await client.auth.getClaims();
  const { pathname, search } = request.nextUrl;
  if (!data?.claims && !PUBLIC.includes(pathname)) {
    const login = new URL("/login", request.url);
    if (pathname !== "/") login.searchParams.set("next", pathname + search);
    return NextResponse.redirect(login);
  }
  return response;
}

export const config = { matcher: ["/((?!_next/|.*\\.(?:svg|ico|png|woff2)$).*)"] };
