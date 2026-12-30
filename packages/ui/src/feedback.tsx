import type { ReactNode } from "react";
import { CircleAlert, Info } from "lucide-react";
import { Button } from "./button";

export function Notice({ tone = "info", children }: { tone?: "info" | "warn" | "error"; children: ReactNode }) {
  const style = {
    info: "bg-brand-soft text-ink",
    warn: "bg-warn-soft text-warn",
    error: "bg-bad-soft text-bad",
  }[tone];
  const Icon = tone === "info" ? Info : CircleAlert;
  return (
    <div role={tone === "error" ? "alert" : undefined} className="glass-loose rounded-lg text-sm">
      <div className={`flex gap-2.5 rounded-[inherit] p-3 ${style}`}>
        <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
        <div className="min-w-0">{children}</div>
      </div>
    </div>
  );
}

export function ErrorState({ error, retry }: { error: Error; retry: () => void }) {
  return (
    <div className="space-y-4 p-4">
      <Notice tone="error">{error.message}</Notice>
      <Button variant="secondary" onClick={retry}>
        Try again
      </Button>
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="glass-loose rounded-xl px-4 py-12 text-center">
      <p className="text-lg font-bold">{title}</p>
      {children && <div className="text-muted mt-1 text-sm">{children}</div>}
    </div>
  );
}

export function Loading({ rows = 4, label = "Loading" }: { rows?: number; label?: string }) {
  return (
    <div role="status" className="space-y-3 p-4">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="bg-sunken h-11 animate-pulse rounded-lg" />
      ))}
    </div>
  );
}

export function Badge({ tone = "neutral", children }: { tone?: "neutral" | "good" | "warn" | "bad"; children: ReactNode }) {
  const style = {
    neutral: "bg-sunken text-ink",
    good: "bg-good-soft text-good",
    warn: "bg-warn-soft text-warn",
    bad: "bg-bad-soft text-bad",
  }[tone];
  return (
    <span className="glass-loose inline-block rounded-full text-xs font-semibold whitespace-nowrap">
      <span className={`block rounded-full px-2.5 py-0.5 ${style}`}>{children}</span>
    </span>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`glass-card rounded-xl border ${className}`}>{children}</section>;
}

export function PageHeader({ title, description, action }: { title: string; description?: ReactNode; action?: ReactNode }) {
  return (
    <header className="glass-plate mb-4 flex flex-wrap items-center justify-between gap-4 rounded-xl px-5 py-4">
      <div className="min-w-0">
        <h1 className="text-3xl wrap-break-word md:text-4xl">{title}</h1>
        {description && <p className="text-muted mt-1.5 italic">{description}</p>}
      </div>
      {action}
    </header>
  );
}
