"use client";
import { Menu, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";
import { buttonClass } from "./button";
import { Dialog } from "./dialog";
import { Logo } from "./logo";
import { SignOutButton } from "./sign-out";

export type NavItem = { href: string; label: string; icon: LucideIcon; primary?: boolean };
export type NavGroup = { label: string; items: NavItem[] };

/**
 * Desktop: a side column with everything. Tablet: a narrow column.
 * Phone: the primary pages along the bottom, and the rest in a menu.
 */
export function AppShell({ home, groups, navLabel, product, account, switcher, banner, children }: {
  home: string;
  groups: NavGroup[];
  navLabel: string;
  product?: string;
  account: string;
  switcher?: ReactNode;
  banner?: ReactNode;
  children: ReactNode;
}) {
  const pathname = usePathname();
  const [menu, setMenu] = useState(false);
  const current = (href: string) => (pathname === href || (href !== home && pathname.startsWith(`${href}/`)) ? "page" : undefined);
  const primary = groups.flatMap((group) => group.items).filter((item) => item.primary);
  const tab = "text-muted hover:bg-sunken aria-[current=page]:text-brand flex min-h-14 flex-col items-center justify-center gap-1 text-center text-xs font-medium";
  const row = "lg:min-h-9 text-muted hover:bg-sunken aria-[current=page]:bg-brand-soft aria-[current=page]:text-brand flex min-h-11 items-center gap-3 rounded-lg px-3 text-sm font-medium";
  const list = (onNavigate?: () => void) =>
    groups.map((group) => (
      <div key={group.label} className="mb-3">
        <p className="text-muted px-3 pb-1 text-xs font-semibold">{group.label}</p>
        {group.items.map(({ href, label, icon: Icon }) => (
          <Link key={href} href={href} aria-current={current(href)} onClick={onNavigate} className={row}>
            <Icon aria-hidden className="size-5" /> {label}
          </Link>
        ))}
      </div>
    ));
  return (
    <>
      <a href="#content" className="bg-brand text-on-brand sr-only z-50 rounded-lg p-3 focus:not-sr-only focus:fixed focus:top-2 focus:left-2">
        Skip to content
      </a>
      <div className="md:grid md:min-h-dvh md:grid-cols-[6rem_1fr] lg:grid-cols-[16rem_1fr]">
        <header className="border-line bg-surface flex items-center justify-between gap-3 border-b px-4 py-2 md:hidden">
          <Logo />
          {product && <p className="text-muted text-sm font-medium">{product}</p>}
        </header>
        <aside aria-label="Navigation" className="border-line bg-surface md:sticky md:top-0 md:flex md:h-dvh md:flex-col md:overflow-y-auto md:border-r md:p-2 lg:p-4">
          <Link href={home} className="mb-4 hidden rounded-lg pt-1 md:flex md:justify-center lg:justify-start">
            <span className="lg:hidden"><Logo compact /></span>
            <span className="hidden lg:inline">
              <Logo />
              {product && <span className="text-muted mt-1 block text-sm font-medium">{product}</span>}
            </span>
          </Link>
          {switcher && <div className="mb-5 hidden lg:block">{switcher}</div>}
          <nav aria-label={navLabel}>
            <div className="hidden lg:block">{list()}</div>
            <div className="border-line bg-surface fixed inset-x-0 bottom-0 z-10 flex border-t pb-[env(safe-area-inset-bottom)] md:static md:flex-col md:gap-1 md:border-0 lg:hidden">
              {primary.map(({ href, label, icon: Icon }) => (
                <Link key={href} href={href} aria-current={current(href)} className={`${tab} flex-1 md:aria-[current=page]:bg-brand-soft md:flex-none md:rounded-lg`}>
                  <Icon aria-hidden className="size-5" /> {label}
                </Link>
              ))}
              <button type="button" aria-haspopup="dialog" onClick={() => setMenu(true)} className={`${tab} flex-1 md:flex-none md:rounded-lg`}>
                <Menu aria-hidden className="size-5" /> Menu
              </button>
            </div>
          </nav>
          <div className="mt-auto hidden pt-4 lg:block">
            <p className="text-muted px-3 text-sm wrap-break-word">{account}</p>
            <SignOutButton className="w-full justify-start! px-3!" />
          </div>
        </aside>
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-6xl min-w-0 px-4 pt-6 pb-28 outline-none md:px-8 md:py-10">
          {banner && <div className="mb-6">{banner}</div>}
          {children}
        </main>
      </div>
      {menu && (
        <Dialog title="Menu" onClose={() => setMenu(false)}>
          {switcher && <div className="mb-5">{switcher}</div>}
          <nav aria-label="All pages">{list(() => setMenu(false))}</nav>
          <div className="border-line border-t pt-4">
            <p className="text-muted px-3 text-sm wrap-break-word">{account}</p>
            <SignOutButton className="w-full justify-start! px-3!" />
          </div>
        </Dialog>
      )}
    </>
  );
}

/** Shown in place of the whole app when it cannot be opened. */
export function CannotOpen({ title, message, retry, children }: { title: string; message: string; retry: () => void; children?: ReactNode }) {
  return (
    <main className="mx-auto max-w-md space-y-4 px-4 pt-24">
      <h1 className="text-2xl font-semibold">{title}</h1>
      <p role="alert">{message}</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={retry} className={buttonClass("secondary")}>Try again</button>
        {children}
        <SignOutButton />
      </div>
    </main>
  );
}
