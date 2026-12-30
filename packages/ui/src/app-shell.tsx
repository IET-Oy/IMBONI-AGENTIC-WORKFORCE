"use client";
import { Menu, UserRound, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";
import { buttonClass } from "./button";
import { Dialog } from "./dialog";
import { FindPage } from "./find-page";
import { GlassMessage, GlassScreen } from "./glass";
import { Logo } from "./logo";
import { LookButton, LookChoice } from "./look";
import { SignOutButton } from "./sign-out";
import { usePageScroll } from "./use-page-scroll";

export type NavItem = { href: string; label: string; icon: LucideIcon; primary?: boolean };
export type NavGroup = { label: string; items: NavItem[] };

/**
 * Desktop: a side column with everything. Tablet: a narrow column.
 * Phone: the primary pages along the bottom, and the rest in a menu.
 */
export function AppShell({ home, groups, navLabel, product, account, switcher, banner, toolbar, shortcuts = [], children }: {
  home: string;
  groups: NavGroup[];
  navLabel: string;
  product?: string;
  account: string;
  switcher?: ReactNode;
  banner?: ReactNode;
  /** Beside the sheet on a large screen. Elsewhere the first one is at the top of every page. */
  shortcuts?: NavItem[];
  /** Controls at the top right of every page. */
  toolbar?: ReactNode;
  children: ReactNode;
}) {
  const pathname = usePathname();
  const content = usePageScroll(pathname);
  const [menu, setMenu] = useState(false);
  const [profile, setProfile] = useState(false);
  const current = (href: string) => (pathname === href || (href !== home && pathname.startsWith(`${href}/`)) ? "page" : undefined);
  const primary = groups.flatMap((group) => group.items).filter((item) => item.primary);
  const tab = "text-muted hover:bg-sunken aria-[current=page]:bg-accent aria-[current=page]:text-white aria-[current=page]:shadow-(--control-shadow) flex min-h-14 flex-col items-center justify-center gap-1 text-center text-xs font-medium";
  const row = "lg:min-h-10 text-muted hover:bg-sunken aria-[current=page]:bg-accent aria-[current=page]:text-white aria-[current=page]:shadow-(--control-shadow) flex min-h-11 items-center gap-3 rounded-full px-2 text-sm font-medium transition-colors";
  const list = (onNavigate?: () => void) =>
    groups.map((group) => (
      <div key={group.label} className="mb-3">
        <p className="px-3 pt-1 pb-1.5 text-sm font-bold">{group.label}</p>
        {group.items.map(({ href, label, icon: Icon }) => (
          <Link key={href} href={href} aria-current={current(href)} onClick={onNavigate} className={row}>
            <span aria-hidden className="app-icon"><Icon className="size-4" /></span> {label}
          </Link>
        ))}
      </div>
    ));
  const first = shortcuts[0];
  const dock = shortcuts.length > 0 && (
    <nav aria-label="Shortcuts" className="glass-dock flex flex-col gap-1.5 rounded-full p-1.5">
      {shortcuts.map(({ href, label, icon: Icon }) => (
        <Link key={href} href={href} aria-label={label} title={label} className="hover:bg-selected grid size-11 place-items-center rounded-full transition-colors"><Icon aria-hidden className="size-5" /></Link>
      ))}
    </nav>
  );
  return (
    <>
      <a href="#content" className="bg-brand text-on-brand sr-only z-50 rounded-lg p-3 focus:not-sr-only focus:fixed focus:top-2 focus:left-2">
        Skip to content
      </a>
      <GlassScreen dock={dock} className="flex flex-col overflow-hidden md:grid md:grid-cols-[6rem_minmax(0,1fr)] lg:grid-cols-[17rem_minmax(0,1fr)]">
        <aside aria-label="Navigation" className="md:relative md:flex md:min-h-0 md:flex-col md:m-2 md:overflow-y-auto md:rounded-[calc(var(--pane-radius)-0.5rem)] md:glass-card md:border md:p-1 lg:m-3 lg:p-4">
          <Link href={home} className="mb-4 hidden rounded-lg pt-1 md:flex md:justify-center lg:justify-start">
            <span className="lg:hidden"><Logo className="h-12" /></span>
            <span className="hidden lg:inline">
              <Logo />
              {product && <span className="text-muted mt-1 block text-sm font-medium">{product}</span>}
            </span>
          </Link>
          {switcher && <div className="mb-5 hidden lg:block">{switcher}</div>}
          <nav aria-label={navLabel}>
            <div className="hidden lg:block">{list()}</div>
            <div className="max-md:glass-float absolute inset-x-2 bottom-[max(0.5rem,env(safe-area-inset-bottom))] z-10 flex rounded-2xl max-md:p-1 md:static md:flex-col md:gap-1 lg:hidden">
              {primary.map(({ href, label, icon: Icon }) => (
                <Link key={href} href={href} aria-current={current(href)} className={`${tab} flex-1 rounded-xl md:flex-none`}>
                  <Icon aria-hidden className="size-5" /> {label}
                </Link>
              ))}
              <button type="button" aria-haspopup="dialog" onClick={() => setMenu(true)} className={`${tab} flex-1 rounded-xl md:flex-none`}>
                <Menu aria-hidden className="size-5" /> Menu
              </button>
            </div>
          </nav>
          <div className="mt-auto hidden pt-4 lg:block">
            <div className="glass-card rounded-xl border p-2">
              <p className="flex items-center gap-3 p-1 text-sm font-semibold">
                <span aria-hidden className="bg-accent grid size-10 shrink-0 place-items-center rounded-full text-white">{initials(account)}</span>
                <span className="min-w-0 wrap-anywhere">{account}</span>
              </p>
              <SignOutButton className="w-full justify-start! px-3!" />
            </div>
          </div>
        </aside>
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          <header className="flex items-center justify-between gap-3 px-3 pt-3 pb-1 md:px-8 md:pt-5">
            <span className="glass-plate shrink-0 rounded-2xl px-2 py-1 md:hidden"><Logo className="h-10" /></span>
            {product && <p className="glass-plate rounded-full px-3 py-1 text-sm font-medium lg:hidden">{product}</p>}
            <div className="flex flex-1 items-center justify-end gap-2 lg:justify-between">
              <FindPage groups={groups} />
              <div className="flex items-center gap-2">
                {first && (
                  <Link href={first.href} className={`${buttonClass("secondary")} rounded-full! whitespace-nowrap max-sm:min-w-11 max-sm:px-3! xl:hidden`}>
                    <first.icon aria-hidden className="size-5" /> <span className="max-sm:sr-only">{first.label}</span>
                  </Link>
                )}
                {toolbar}
                <LookButton />
                <button type="button" aria-haspopup="dialog" aria-label="Your account" onClick={() => setProfile(true)} className="glass-control border-control grid size-11 shrink-0 place-items-center rounded-full border text-sm font-semibold">
                  <UserRound aria-hidden className="size-5" />
                </button>
              </div>
            </div>
          </header>
          <main ref={content} id="content" tabIndex={-1} className="relative min-h-0 flex-1 overflow-y-auto overscroll-contain outline-none">
            <div className="mx-auto w-full max-w-7xl min-w-0 px-4 pt-5 pb-28 md:px-8 md:pt-6 md:pb-10">
              {banner && <div className="mb-6">{banner}</div>}
              {children}
            </div>
          </main>
        </div>
      </GlassScreen>
      {profile && (
        <Dialog title="Your account" onClose={() => setProfile(false)}>
          <p className="mb-5 wrap-break-word">{account}</p>
          <p className="mb-2 text-sm font-medium">Appearance</p>
          <LookChoice />
          <div className="border-line border-t pt-4"><SignOutButton className="px-3!" /></div>
        </Dialog>
      )}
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

const initials = (name: string) => name.split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((word) => word[0]!.toUpperCase()).join("");

/** Shown in place of the whole app when it cannot be opened. */
export function CannotOpen({ title, message, retry, children }: { title: string; message: string; retry: () => void; children?: ReactNode }) {
  return (
    <GlassMessage>
      <h1 className="text-2xl font-semibold">{title}</h1>
      <p role="alert">{message}</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={retry} className={buttonClass("secondary")}>Try again</button>
        {children}
        <SignOutButton />
      </div>
    </GlassMessage>
  );
}
