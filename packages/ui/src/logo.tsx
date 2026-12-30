import eye from "./imboni-eye.webp";

/** The company's own logo, cut out of its background, with the name beside it. The picture is small already, so it is used as it is. */
export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <span className="flex items-center gap-2 font-semibold tracking-tight">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={eye.src} width={eye.width} height={eye.height} alt="" className="h-8 w-auto shrink-0" />
      <span className={compact ? "sr-only" : "text-lg"}>Imboni</span>
    </span>
  );
}
