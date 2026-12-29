import { createServerClient } from "@supabase/ssr";
import { cookies } from "next/headers";
import { NextResponse, type NextRequest } from "next/server";
import { env } from "@ui/env";
import { safePath } from "@ui/safe-path";

/** Where links in confirmation and password emails land. */
export async function GET(request: NextRequest) {
  const code = request.nextUrl.searchParams.get("code");
  const next = safePath(request.nextUrl.searchParams.get("next"));
  if (code) {
    const store = await cookies();
    const client = createServerClient(env.supabaseUrl, env.supabaseKey, {
      cookieOptions: env.cookieOptions,
      cookies: {
        getAll: () => store.getAll(),
        setAll: (items) => items.forEach((c) => store.set(c.name, c.value, c.options)),
      },
    });
    const { error } = await client.auth.exchangeCodeForSession(code);
    if (!error) return redirect(next);
  }
  // Expected when the link is opened in another browser: the address is confirmed,
  // but this browser has no sign-in to complete.
  return redirect(`/login?notice=link&next=${encodeURIComponent(next)}`);
}

// Relative, so it stays correct behind a proxy that changes the host name.
function redirect(location: string) {
  return new NextResponse(null, { status: 303, headers: { Location: location } });
}
