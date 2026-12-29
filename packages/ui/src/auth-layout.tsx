import type { ReactNode } from "react";
import { Logo } from "./logo";

export function AuthLayout({ title, description, children }: { title: string; description?: ReactNode; children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col justify-center px-4 py-10">
      <Logo />
      <h1 className="mt-10 text-3xl font-semibold tracking-tight">{title}</h1>
      {description && <p className="text-muted mt-2">{description}</p>}
      <div className="mt-8">{children}</div>
    </main>
  );
}
