import logo from "./imboni-logo.webp";

/** The company's own logo, complete and unchanged: only its background was cut away. It holds the name already. */
export const Logo = ({ className = "h-20" }: { className?: string }) => (
  // The picture is small already, so it is used as it is.
  // eslint-disable-next-line @next/next/no-img-element
  <img src={logo.src} width={logo.width} height={logo.height} alt="Imboni" className={`w-auto max-w-none ${className}`} />
);
