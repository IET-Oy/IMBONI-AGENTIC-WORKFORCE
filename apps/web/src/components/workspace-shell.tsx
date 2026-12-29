"use client";
import { useQuery } from "@tanstack/react-query";
import { LayoutDashboard, Plus, ScrollText, Settings, UsersRound } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { Logo } from "@/components/logo";
import { SignOutButton } from "@/components/sign-out";
import { buttonClass } from "@/components/ui/button";
import { ErrorState, Loading, Notice } from "@/components/ui/feedback";
import { SelectField } from "@/components/ui/field";
import type { Me, Permission } from "@/lib/api/client";
import { meQuery, workspaceQuery } from "@/lib/api/queries";
import { WorkspaceContext } from "./workspace-context";

const NAV: { path: string; label: string; icon: typeof Settings; needs?: Permission }[] = [
  { path: "", label: "Overview", icon: LayoutDashboard },
  { path: "/members", label: "People", icon: UsersRound },
  { path: "/audit", label: "Audit log", icon: ScrollText, needs: "audit.read" },
  { path: "/settings", label: "Settings", icon: Settings },
];

function Switcher({ me, id }: { me: Me; id: string }) {
  const router = useRouter();
  return (
    <div className="space-y-2">
      <SelectField
        label="Company"
        value={id}
        onChange={(event) => router.push(`/w/${event.target.value}`)}
        options={me.workspaces.map((w) => ({ value: w.id, label: w.name }))}
      />
      <Link href="/onboarding" className={`${buttonClass("quiet")} w-full justify-start! px-3!`}>
        <Plus aria-hidden className="size-4" /> Add a company
      </Link>
    </div>
  );
}

export function WorkspaceShell({ id, children }: { id: string; children: ReactNode }) {
  const pathname = usePathname();
  const me = useQuery(meQuery());
  const workspace = useQuery(workspaceQuery(id));

  // Once loaded, a failed background refresh must not blank the page,
  // unless access itself has been withdrawn.
  const error = me.error ?? workspace.error;
  const lostAccess = error && "status" in error && [401, 404].includes(Number(error.status));
  if (error && (lostAccess || !me.data || !workspace.data)) {
    return (
      <main className="mx-auto max-w-md space-y-2 px-4 pt-24">
        <h1 className="px-4 text-2xl font-semibold">We can&apos;t open this workspace</h1>
        <ErrorState error={error} retry={() => { me.refetch(); workspace.refetch(); }} />
        <Link href="/" className={buttonClass("quiet")}>Go to your workspaces</Link>
      </main>
    );
  }
  if (!me.data || !workspace.data) {
    return (
      <main className="mx-auto max-w-md pt-24">
        <Loading label="Opening your workspace" />
      </main>
    );
  }

  const items = NAV.filter((item) => !item.needs || workspace.data.my_permissions.includes(item.needs));
  const isCurrent = (path: string) => pathname === `/w/${id}${path}`;

  return (
    <WorkspaceContext value={{ me: me.data, workspace: workspace.data }}>
      <a href="#content" className="bg-brand text-on-brand sr-only z-50 rounded-lg p-3 focus:not-sr-only focus:fixed focus:top-2 focus:left-2">
        Skip to content
      </a>
      <div className="md:grid md:min-h-dvh md:grid-cols-[5rem_1fr] lg:grid-cols-[16rem_1fr]">
        {/* Phone: top bar with a menu. Tablet and desktop: side column. */}
        <header className="border-line bg-surface flex items-center justify-between border-b px-4 py-2 md:hidden">
          <Logo />
          <details className="group relative">
            <summary className={`${buttonClass("quiet")} list-none`}>Account</summary>
            <div className="border-line bg-surface absolute right-0 z-20 mt-2 w-72 space-y-3 rounded-xl border p-4 shadow-xl">
              <p className="text-muted text-sm wrap-break-word">{me.data.email}</p>
              <Switcher me={me.data} id={id} />
              <SignOutButton className="w-full justify-start! px-3!" />
            </div>
          </details>
        </header>

        <aside aria-label="Company and navigation" className="border-line bg-surface md:sticky md:top-0 md:flex md:h-dvh md:flex-col md:overflow-y-auto md:border-r md:p-3 lg:p-4">
          <Link href={`/w/${id}`} className="mb-6 hidden rounded-lg md:flex md:justify-center lg:justify-start">
            <span className="lg:hidden"><Logo compact /></span>
            <span className="hidden lg:inline"><Logo /></span>
          </Link>
          <div className="mb-6 hidden lg:block"><Switcher me={me.data} id={id} /></div>
          <nav
            aria-label="Workspace"
            className="border-line bg-surface fixed inset-x-0 bottom-0 z-10 flex border-t pb-[env(safe-area-inset-bottom)] md:static md:flex-col md:gap-1 md:border-0"
          >
            {items.map(({ path, label, icon: Icon }) => (
              <Link
                key={path}
                href={`/w/${id}${path}`}
                aria-current={isCurrent(path) ? "page" : undefined}
                className="text-muted hover:bg-sunken aria-[current=page]:text-brand md:aria-[current=page]:bg-brand-soft flex min-h-14 flex-1 flex-col items-center justify-center gap-1 text-xs font-medium md:flex-none md:rounded-lg lg:min-h-11 lg:flex-row lg:justify-start lg:gap-3 lg:px-3 lg:text-sm"
              >
                <Icon aria-hidden className="size-5" />
                {label}
              </Link>
            ))}
          </nav>
          <div className="mt-auto hidden pt-6 lg:block">
            <p className="text-muted px-3 text-sm wrap-break-word">{me.data.full_name || me.data.email}</p>
            <SignOutButton className="w-full justify-start! px-3!" />
          </div>
          <details className="relative mt-auto hidden pt-6 md:max-lg:block">
            <summary className={`${buttonClass("quiet")} w-full list-none px-0! text-xs!`}>Account</summary>
            <div className="border-line bg-surface fixed bottom-4 left-22 z-20 w-72 space-y-3 rounded-xl border p-4 shadow-xl">
              <p className="text-muted text-sm wrap-break-word">{me.data.email}</p>
              <Switcher me={me.data} id={id} />
              <SignOutButton className="w-full justify-start! px-3!" />
            </div>
          </details>
        </aside>

        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-6xl min-w-0 px-4 pt-6 pb-28 outline-none md:px-8 md:py-10">
          {workspace.data.status !== "active" && (
            <div className="mb-6">
              <Notice tone="warn">This workspace is {workspace.data.status}. You can view it, but not make changes.</Notice>
            </div>
          )}
          {children}
        </main>
      </div>
    </WorkspaceContext>
  );
}
