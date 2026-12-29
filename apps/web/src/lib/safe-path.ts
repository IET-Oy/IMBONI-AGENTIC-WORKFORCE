/** Accept only a path on this site, so a crafted link cannot send someone elsewhere after sign-in. */
export function safePath(value: string | null | undefined, fallback = "/"): string {
  if (!value?.startsWith("/")) return fallback;
  try {
    const url = new URL(value, "http://internal.invalid");
    return url.origin === "http://internal.invalid" ? url.pathname + url.search : fallback;
  } catch {
    return fallback;
  }
}
