export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <span className="flex items-center gap-2.5 font-semibold tracking-tight">
      <svg aria-hidden viewBox="0 0 32 32" className="size-8 shrink-0 rounded-lg" style={{ background: "linear-gradient(135deg, #d355e8, #6a4bf0 45%, #1f7cf0 80%, #2cc4e6)" }}>
        <path d="M4 16c3.4-5.6 7.4-8.4 12-8.4S24.6 10.4 28 16c-3.4 5.6-7.4 8.4-12 8.4S7.4 21.6 4 16Z" fill="#fff" />
        <circle cx="16" cy="16" r="5.6" fill="#3b35c4" />
        <circle cx="18" cy="14" r="1.7" fill="#fff" />
      </svg>
      <span className={compact ? "sr-only" : "text-lg"}>Imboni</span>
    </span>
  );
}
