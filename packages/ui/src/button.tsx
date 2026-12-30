import type { ComponentProps } from "react";
import { LoaderCircle } from "lucide-react";

const VARIANTS = {
  primary: "bg-brand text-on-brand shadow-(--control-lift) hover:bg-brand-strong",
  secondary: "glass-control border border-control text-ink",
  danger: "border border-bad text-bad hover:bg-bad-soft",
  quiet: "text-brand hover:bg-brand-soft",
};

export const buttonClass = (variant: keyof typeof VARIANTS = "primary") =>
  `inline-flex min-h-11 items-center justify-center gap-2 rounded-full px-5 text-sm font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-60 ${VARIANTS[variant]}`;

export function Button({
  variant,
  busy,
  className = "",
  children,
  ...props
}: ComponentProps<"button"> & { variant?: keyof typeof VARIANTS; busy?: boolean }) {
  return (
    <button
      type="button"
      {...props}
      disabled={busy || props.disabled}
      aria-busy={busy || undefined}
      className={`${buttonClass(variant)} ${className}`}
    >
      {busy && <LoaderCircle aria-hidden className="size-4 animate-spin" />}
      {children}
    </button>
  );
}
