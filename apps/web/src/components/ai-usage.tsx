"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Simulated } from "@/components/ai-bits";
import { DayChart } from "@/components/trend-chart";
import { useWorkspace } from "@/components/workspace-context";
import { Badge, Card, EmptyState, Notice } from "@ui/feedback";
import { SelectField } from "@ui/field";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useUrlState } from "@ui/use-url-state";
import { money, PURPOSES, seconds, TIERS } from "@/lib/ai";
import type { AIUsage } from "@/lib/api/client";
import { aiRequestsQuery, aiUsageQuery } from "@/lib/api/queries";
import { words } from "@/lib/labels";

const PERIODS = [["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"]].map(([value, label]) => ({ value: value!, label: label! }));

export function Usage() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const days = PERIODS.find((p) => p.value === url.get("days"))?.value ?? "30";
  const usage = useQuery({ ...aiUsageQuery(workspace.id, { days: Number(days) }), refetchInterval: 60_000 });
  return (
    <div className="space-y-4">
      <div className="max-w-xs"><SelectField label="Period" options={PERIODS} value={days} onChange={(e) => url.set({ days: e.target.value })} /></div>
      <QueryState query={usage}>{(data) => <UsageView usage={data} />}</QueryState>
    </div>
  );
}

function UsageView({ usage }: { usage: AIUsage }) {
  const { totals, plan } = usage;
  return (
    <div className="space-y-4">
      {usage.simulated_requests > 0 && <Notice tone="warn">{usage.simulated_requests} of these requests went to a test stand-in, so their costs aren&apos;t real.</Notice>}
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {([
          ["Estimated cost", money(totals.cost_micros)], ["AI requests", totals.requests.toLocaleString("en")],
          ["Pieces of work", usage.runs.toLocaleString("en")], ["Failed work", usage.failed_runs.toLocaleString("en")],
        ] as const).map(([label, value]) => (
          <div key={label} className="border-line bg-surface min-w-0 rounded-xl border p-4"><dt className="text-muted text-sm">{label}</dt><dd className="mt-1 text-2xl font-semibold wrap-break-word">{value}</dd></div>
        ))}
      </dl>
      <Card className="space-y-4 p-4 sm:p-5">
        <h2 className="font-semibold">Limits</h2>
        <Bar label="Your monthly budget" used={usage.month_spent_micros} limit={usage.month_budget_micros} text={`${money(usage.month_spent_micros)} of ${money(usage.month_budget_micros)}`} />
        <Bar label="AI credit in your plan this month" used={usage.credit_used_micros} limit={plan.monthly_ai_credit_usd * 1_000_000} text={`${money(usage.credit_used_micros)} of ${money(plan.monthly_ai_credit_usd * 1_000_000)}`} />
        <Bar label="Work started today" used={plan.ai_runs_today} limit={plan.max_ai_runs_per_day} text={`${plan.ai_runs_today} of ${plan.max_ai_runs_per_day}`} />
        <p className="text-muted text-sm">Requests on your own provider key don&apos;t use the plan&apos;s credit. Your plan allows models up to the {TIERS[plan.max_model_tier].toLowerCase()} level. Months and days follow UTC.</p>
      </Card>
      <Card className="p-4 sm:p-5">
        <h2 className="font-semibold">Estimated cost by day</h2>
        <p className="text-muted text-sm">US dollars, from the providers&apos; list prices. Their invoice decides.</p>
        {totals.requests === 0 ? <EmptyState title="No AI requests in this period" /> : (
          <DayChart days={usage.days} caption="Estimated cost by day" format={money} series={[{ label: "Cost", fill: "bg-series-1", value: (day) => day.cost_micros }]} />
        )}
      </Card>
      {totals.requests > 0 && (
        <div className="grid items-start gap-4 lg:grid-cols-3">
          <Shares title="By AI employee" items={usage.by_agent} />
          <Shares title="By department" items={usage.by_department} />
          <Shares title="By model" items={usage.by_model} />
        </div>
      )}
    </div>
  );
}

function Bar({ label, used, limit, text }: { label: string; used: number; limit: number; text: string }) {
  const share = limit > 0 ? Math.min(100, (used / limit) * 100) : 100;
  return (
    <div>
      <div className="flex flex-wrap justify-between gap-x-3 text-sm"><span>{label}</span><span className="text-muted tabular-nums">{text}{share >= 100 && ", used up"}</span></div>
      <div aria-hidden className="bg-sunken mt-1.5 h-2 overflow-hidden rounded-full"><div className={`h-full rounded-full ${share >= 100 ? "bg-bad" : "bg-brand"}`} style={{ width: `${share}%` }} /></div>
    </div>
  );
}

function Shares({ title, items }: { title: string; items: AIUsage["by_agent"] }) {
  const highest = Math.max(1, ...items.map((item) => item.cost_micros));
  return (
    <Card className="min-w-0 p-4 sm:p-5">
      <h2 className="mb-3 font-semibold">{title}</h2>
      <ul className="space-y-3 text-sm">
        {items.map((item) => (
          <li key={item.id ?? item.name}>
            <div className="flex justify-between gap-3"><span className="min-w-0 wrap-break-word">{item.name}</span><span className="tabular-nums">{money(item.cost_micros)}</span></div>
            <div aria-hidden className="mt-1 h-2"><div className="bg-series-1 h-full rounded-r" style={{ width: `${(item.cost_micros / highest) * 100}%` }} /></div>
            <p className="text-muted">{item.requests} {item.requests === 1 ? "request" : "requests"}{item.failures > 0 && `, ${item.failures} failed`}</p>
          </li>
        ))}
      </ul>
    </Card>
  );
}

const STATUSES = [["succeeded", "Succeeded"], ["failed", "Failed"], ["started", "Not finished"]] as const;

export function Requests() {
  const { workspace, can } = useWorkspace();
  const url = useUrlState();
  const status = STATUSES.find(([key]) => key === url.get("status"))?.[0];
  const requests = useQuery(aiRequestsQuery(workspace.id, { status, page: url.page, page_size: 20 }));
  return (
    <>
      <div className="mb-4 max-w-xs">
        <SelectField label="Result" placeholder="All requests" options={STATUSES.map(([value, label]) => ({ value, label }))} value={status ?? ""} onChange={(e) => url.set({ status: e.target.value })} />
      </div>
      <Card>
        <QueryState query={requests}>
          {(data) => data.items.length === 0 ? <EmptyState title="No AI requests here" /> : (
            <>
              <ul className="divide-line divide-y text-sm">
                {data.items.map((item) => (
                  <li key={item.id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1 px-4 py-3">
                    <div className="min-w-0 flex-1 basis-60">
                      <p className="font-medium wrap-break-word">{PURPOSES[item.purpose] ?? words(item.purpose)}{item.agent_name && ` by ${item.agent_name}`}</p>
                      <p className="text-muted wrap-break-word">
                        {item.served_model ?? item.model} · {item.key_source === "company" ? "your key" : "platform key"} · {seconds(item.latency_ms)} · {formatDateTime(item.created_at, workspace.timezone)}
                      </p>
                      {item.error_code && <p>{words(item.error_code)}</p>}
                      {item.execution_id && can("executions.read") && <Link href={`/w/${workspace.id}/work/${item.execution_id}`} className="text-brand inline-flex min-h-8 items-center underline underline-offset-4">See the work</Link>}
                    </div>
                    <div className="flex items-center gap-2">
                      {item.simulated && <Simulated />}
                      {item.status === "succeeded" ? <span className="tabular-nums">{item.cost_micros === null ? "Cost unknown" : money(item.cost_micros)}</span> : <Badge tone={item.status === "failed" ? "bad" : "neutral"}>{item.status === "failed" ? "Failed" : "Not finished"}</Badge>}
                    </div>
                  </li>
                ))}
              </ul>
              <Pagination page={url.page} pageSize={20} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
    </>
  );
}
