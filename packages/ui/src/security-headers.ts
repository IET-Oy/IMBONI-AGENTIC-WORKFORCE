const origin = (address?: string) => (address ? new URL(address).origin : "");

// Only these addresses can be asked for data, so a script that gets in can't send any elsewhere.
const services = [process.env.NEXT_PUBLIC_API_URL, process.env.NEXT_PUBLIC_SUPABASE_URL].map(origin).join(" ");
const developing = process.env.NODE_ENV === "development";

const POLICY = [
  "default-src 'self'",
  // Next.js puts small scripts into the page. The front page unpacks its planet with WebAssembly.
  `script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'${developing ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  `connect-src 'self' data: blob: ${services}${developing ? " ws:" : ""}`,
  "worker-src 'self' blob:",
  "frame-src 'none'",
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "object-src 'none'",
];

export const SECURITY_HEADERS = [
  { key: "Content-Security-Policy", value: POLICY.join("; ") },
  // Browsers ignore this without https, so it changes nothing on a developer's machine.
  { key: "Strict-Transport-Security", value: "max-age=31536000" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  // Invitation links carry a token in the address.
  { key: "Referrer-Policy", value: "no-referrer" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
];
