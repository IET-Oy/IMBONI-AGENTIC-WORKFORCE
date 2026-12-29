import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { env } from "./env";

/** Keeps the session fresh and sends visitors to sign in. The API is what enforces access. */
export function sessionProxy(publicPaths: string[]) {
  return async function proxy(request: NextRequest) {
    let response = NextResponse.next({ request });
    const client = createServerClient(env.supabaseUrl, env.supabaseKey, {
      cookieOptions: env.cookieOptions,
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
    if (!data?.claims && !publicPaths.includes(pathname)) {
      const login = new URL("/login", request.url);
      if (pathname !== "/") login.searchParams.set("next", pathname + search);
      return NextResponse.redirect(login);
    }
    return response;
  };
}
