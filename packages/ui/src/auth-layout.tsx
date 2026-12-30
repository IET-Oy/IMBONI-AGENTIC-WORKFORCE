import type { ReactNode } from "react";
import { Logo } from "./logo";

export function AuthLayout({ title, description, children }: { title: string; description?: ReactNode; children: ReactNode }) {
  return (
    <main className="flex min-h-dvh flex-col justify-center p-(--pane-gap) py-8">
      <div className="glass-card rounded-3xl border mx-auto w-full max-w-lg p-6 sm:p-10">
        <Logo />
        <h1 className="mt-10 text-3xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="text-muted mt-2">{description}</p>}
        <div className="mt-8">{children}</div>
      </div>
    </main>
  );
}
