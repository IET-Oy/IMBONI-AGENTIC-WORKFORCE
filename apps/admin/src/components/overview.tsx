"use client";
import { useQuery } from "@tanstack/react-query";
import { Building2, CircleOff, CirclePause, Hourglass, LifeBuoy, Sparkles, UserRoundX, UsersRound, Wallet } from "lucide-react";
import Link from "next/link";
import { MoneyTiles } from "@/components/billing";
import { HealthList, UsageChart } from "@/components/reports";
import { buttonClass } from "@ui/button";
import { Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { formatBytes } from "@ui/format";
import { Tile } from "@ui/meter";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { overviewQuery, revenueQuery, usageQuery } from "@/lib/api";
import { ZONE } from "@/lib/labels";

const Head = ({ title, href, more }: { title: string; href: string; more: string }) => (
  <div className="flex items-center justify-between gap-3"><h2 className="text-xl">{title}</h2><Link href={href} className={buttonClass("quiet")}>{more}</Link></div>
);

export function Overview() {
  const overview = useQuery({ ...overviewQuery(), refetchInterval: 60_000 });
  const revenue = useQuery(revenueQuery(30));
  const usage = useQuery(usageQuery(30));
  return (
    <>
      <PageHeader title="Overview" description={overview.data && `Updated ${formatDateTime(overview.data.as_of, ZONE)}`} />
      <div className="space-y-6">
        <QueryState query={overview}>
          {(data) => {
            const tiles = [
              ["Active companies", data.companies_active, "/companies?status=active", Building2, "#1f5fe0"],
              ["New in 30 days", data.companies_new_30_days, "/companies", Sparkles, "#8a3ddb"],
              ["In a trial", data.trials_running, "/companies?subscription=trialing", Hourglass, "#0f7f9c"],
              ["Suspended companies", data.companies_suspended, "/companies?status=suspended", CirclePause, "#d96a00"],
              ["Of those, unpaid", data.companies_suspended_for_billing, "/companies?status=suspended&subscription=suspended", Wallet, "#c9437c"],
              ["Need help", data.support_open, "/companies?support=open", LifeBuoy, "#c22f22"],
              ["Active accounts", data.accounts_active, "/accounts?status=active", UsersRound, "#128a68"],
              ["Suspended accounts", data.accounts_suspended, "/accounts?status=suspended", UserRoundX, "#d96a00"],
              ["Deactivated companies", data.companies_cancelled, "/companies?status=cancelled", CircleOff, "#5f6377"],
            ] as const;
            return (
              <div className="space-y-4">
                <ul className="grid grid-cols-2 gap-3 md:grid-cols-3 md:gap-4">
                  {tiles.map(([label, value, href, icon, color]) => (
                    <li key={label}><Link href={href} className="glass-card hover:border-control hover:bg-sunken block h-full rounded-xl border p-4 transition-colors"><Tile label={label} value={value} icon={icon} color={color} /></Link></li>
                  ))}
                </ul>
                {data.trials_ended > 0 && <Notice tone="warn">{data.trials_ended} {data.trials_ended === 1 ? "company has" : "companies have"} passed the end of a trial and can still work. <Link href="/companies?subscription=trialing" className="font-semibold underline underline-offset-4">See trials</Link></Notice>}
                <p className="text-muted text-sm italic">Customers store {formatBytes(data.storage_bytes)} of documents.</p>
              </div>
            );
          }}
        </QueryState>
        <section className="space-y-3">
          <Head title="Revenue" href="/billing" more="Open billing" />
          <QueryState query={revenue}>
            {(data) => data.currencies.length === 0 ? <Card><EmptyState title="No revenue yet" /></Card> : <div className="space-y-3">{data.currencies.map((money) => <MoneyTiles key={money.currency} money={money} />)}</div>}
          </QueryState>
        </section>
        <section className="space-y-3">
          <Head title="AI work" href="/usage" more="Usage and costs" />
          <Card className="p-5"><QueryState query={usage}>{(data) => <UsageChart data={data} metric="agent_runs" />}</QueryState></Card>
        </section>
        <section className="space-y-3">
          <Head title="Platform health" href="/health" more="Details" />
          <Card><HealthList /></Card>
        </section>
      </div>
    </>
  );
}
