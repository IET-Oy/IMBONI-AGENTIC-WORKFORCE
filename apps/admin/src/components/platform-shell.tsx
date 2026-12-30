"use client";
import { useQuery } from "@tanstack/react-query";
import { Building2, CreditCard, Gauge, ScrollText, Settings, ShieldUser, UsersRound } from "lucide-react";
import type { ReactNode } from "react";
import { GlassMessage } from "@ui/glass";
import { AppShell, CannotOpen, type NavGroup } from "@ui/app-shell";
import { Loading } from "@ui/feedback";
import { ApiError, sessionQuery } from "@/lib/api";

const GROUPS: NavGroup[] = [
  {
    label: "Customers",
    items: [
      { href: "/", label: "Overview", icon: Gauge, color: "#2f74e0", primary: true },
      { href: "/companies", label: "Companies", icon: Building2, color: "#c95f17", primary: true },
      { href: "/accounts", label: "Accounts", icon: UsersRound, color: "#128089", primary: true },
    ],
  },
  {
    label: "Service",
    items: [
      { href: "/plans", label: "Plans", icon: CreditCard, color: "#1f8a50" },
      { href: "/settings", label: "Settings", icon: Settings, color: "#6b6f78" },
      { href: "/staff", label: "Administrators", icon: ShieldUser, color: "#5560d8" },
      { href: "/audit", label: "Audit log", icon: ScrollText, color: "#cf433b" },
    ],
  },
];

export function PlatformShell({ children }: { children: ReactNode }) {
  const session = useQuery(sessionQuery());
  const lostAccess = session.error instanceof ApiError && [401, 403].includes(session.error.status);
  if (session.error && (lostAccess || !session.data)) {
    return <CannotOpen title="You can't open platform administration" message={session.error.message} retry={() => session.refetch()} />;
  }
  if (!session.data) {
    return <GlassMessage><Loading label="Opening platform administration" /></GlassMessage>;
  }
  return (
    <AppShell home="/" groups={GROUPS} navLabel="Platform" product="Platform administration" account={session.data.full_name || session.data.email}>
      {children}
    </AppShell>
  );
}
