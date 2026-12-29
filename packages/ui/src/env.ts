function required(name: string, value: string | undefined): string {
  if (!value) throw new Error(`${name} is not set. See the app's .env.example.`);
  return value;
}

// Written out in full because Next.js replaces these names at build time.
export const env = {
  supabaseUrl: required("NEXT_PUBLIC_SUPABASE_URL", process.env.NEXT_PUBLIC_SUPABASE_URL),
  supabaseKey: required(
    "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY",
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY,
  ),
  apiUrl: required("NEXT_PUBLIC_API_URL", process.env.NEXT_PUBLIC_API_URL),
  // Cookies ignore the port, so two apps on one host need separate names.
  cookieOptions: process.env.NEXT_PUBLIC_SESSION_COOKIE
    ? { name: process.env.NEXT_PUBLIC_SESSION_COOKIE }
    : undefined,
};
