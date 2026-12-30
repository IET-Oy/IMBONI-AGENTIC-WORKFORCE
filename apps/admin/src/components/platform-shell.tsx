"use client";
import { useQuery } from "@tanstack/react-query";
import { Activity, Building2, ChartNoAxesColumn, CreditCard, Gauge, ReceiptText, ScrollText, Settings, ShieldUser, UsersRound } from "lucide-react";
import type { ReactNode } from "react";
import { GlassMessage } from "@ui/glass";
import { AppShell, CannotOpen, type NavGroup } from "@ui/app-shell";
import { Loading } from "@ui/feedback";
import { TwoStep } from "@ui/two-step";
import { ApiError, sessionQuery } from "@/lib/api";

const GROUPS: NavGroup[] = [
  {
    label: "Customers",
    items: [
      { href: "/", label: "Overview", icon: Gauge, primary: true },
      { href: "/companies", label: "Companies", icon: Building2, primary: true },
      { href: "/accounts", label: "Accounts", icon: UsersRound },
      { href: "/billing", label: "Billing", icon: ReceiptText, primary: true },
      { href: "/usage", label: "Usage and costs", icon: ChartNoAxesColumn },
    ],
  },
  {
    label: "Service",
    items: [
      { href: "/health", label: "Health", icon: Activity },
      { href: "/plans", label: "Plans", icon: CreditCard },
      { href: "/settings", label: "Settings", icon: Settings },
      { href: "/staff", label: "Administrators", icon: ShieldUser },
      { href: "/audit", label: "Audit log", icon: ScrollText },
    ],
  },
];

export function PlatformShell({ children }: { children: ReactNode }) {
  const session = useQuery(sessionQuery());
  if (session.error instanceof ApiError && session.error.code === "two_step_required") {
    return <TwoStep done={() => session.refetch()} />;
  }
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
