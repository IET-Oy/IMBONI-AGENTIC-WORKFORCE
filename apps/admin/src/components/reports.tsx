"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { METRICS, showMetric, type Metric } from "@ui/billing";
import { buttonClass } from "@ui/button";
import { DayChart } from "@ui/day-chart";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { SelectField } from "@ui/field";
import { QueryState } from "@ui/query-state";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { useUrlState } from "@ui/use-url-state";
import { PERIODS } from "@/components/billing";
import { healthQuery, overviewQuery, usageQuery, type UsageReport } from "@/lib/api";
import { SERVICE_STATE, SERVICES, known, toOptions, words, ZONE } from "@/lib/labels";

const TOTALS = ["agent_runs", "workflow_runs", "ai_tokens", "ai_cost_micros"] as const;
const FAILED = ["agent_runs_failed", "workflow_runs_failed", "files_failed", "integration_failures"] as const;
const total = (days: UsageReport["days"], metric: Metric) => days.reduce((sum, day) => sum + (day.values[metric] ?? 0), 0);

const Numbers = ({ data, metrics }: { data: UsageReport; metrics: readonly Metric[] }) => (
  <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
    {metrics.map((metric) => (
      <div key={metric} className="glass-card min-w-0 rounded-xl border p-4"><dt className="text-sm font-semibold">{METRICS[metric].label}</dt><dd className="figure mt-2 text-3xl wrap-break-word">{showMetric(metric, total(data.days, metric))}</dd></div>
    ))}
  </dl>
);

/** Levels are only drawn for days on which they were measured. */
export function UsageChart({ data, metric }: { data: UsageReport; metric: Metric }) {
  const { label, level } = METRICS[metric];
  const days = data.days.filter((day) => !level || day.values[metric] !== undefined);
  if (!days.some((day) => day.values[metric])) return <EmptyState title="Nothing recorded in this period" />;
  return <DayChart days={days} caption={`${label} by day`} format={(value) => showMetric(metric, value)} series={[{ label, fill: "bg-series-1", value: (day) => day.values[metric] ?? 0 }]} />;
}

export function UsagePage() {
  const url = useUrlState();
  const days = PERIODS.find(([key]) => key === url.get("days"))?.[0] ?? "30";
  const metric = known(url.get("show"), METRICS) ?? "agent_runs";
  const report = useQuery(usageQuery(Number(days)));
  return (
    <>
      <PageHeader title="Usage and costs" description={report.data?.measured_at ? `Measured ${formatDateTime(report.data.measured_at, ZONE)}` : "Written down by the background worker"} />
      <Segmented label="Period" value={days} options={PERIODS} onChange={(value) => url.set({ days: value })} />
      <QueryState query={report}>
        {(data) => (
          <div className="space-y-6">
            <Numbers data={data} metrics={TOTALS} />
            <Card className="p-5">
              <h2 className="text-lg">All companies together</h2>
              <div className="my-3 max-w-xs"><SelectField label="What" options={toOptions(METRICS)} value={metric} onChange={(e) => url.set({ show: e.target.value })} /></div>
              <UsageChart data={data} metric={metric} />
            </Card>
            <Card className="p-5 text-sm">
              <h2 className="text-lg">AI services</h2>
              <p className="text-muted italic">Estimated from list prices. The invoice of the service decides.</p>
              {data.providers.length === 0 ? <EmptyState title="No AI requests in this period" /> : (
                <ul className="divide-line mt-2 divide-y">
                  {data.providers.map((use) => (
                    <li key={`${use.provider}${use.key_source}${use.simulated}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
                      <div className="min-w-0 flex-1 basis-48"><p className="font-semibold">{words(use.provider)} {use.simulated && <Badge tone="warn">Simulated</Badge>}</p>
                        <p className="text-muted">{use.key_source === "platform" ? "Imboni pays" : "The companies pay"} · {use.requests.toLocaleString("en")} requests, {use.failures.toLocaleString("en")} failed · {use.tokens.toLocaleString("en")} tokens</p></div>
                      <span className="figure text-xl">{showMetric("ai_cost_micros", use.cost_micros)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
            <Card className="p-5 text-sm">
              <h2 className="text-lg">Companies that use most</h2>
              <p className="text-muted italic">By what their AI work costs Imboni</p>
              {data.top_companies.length === 0 ? <EmptyState title="Nothing used in this period" /> : (
                <ol className="divide-line mt-2 divide-y">
                  {data.top_companies.map((company) => (
                    <li key={company.company_id}>
                      <Link href={`/companies/${company.company_id}`} className="hover:bg-sunken flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg py-3">
                        <span className="min-w-0 flex-1 basis-48 wrap-break-word"><span className="block font-semibold">{company.name}</span><em className="text-muted">{company.agent_runs.toLocaleString("en")} pieces of AI work{company.failed > 0 && `, ${company.failed} failed`}{company.integration_failures > 0 && `, ${company.integration_failures} failed calls to services`}</em></span>
                        <span className="figure text-xl">{showMetric("ai_cost_micros", company.ai_cost_micros)}</span>
                      </Link>
                    </li>
                  ))}
                </ol>
              )}
            </Card>
          </div>
        )}
      </QueryState>
    </>
  );
}

export function HealthList() {
  const health = useQuery({ ...healthQuery(), refetchInterval: 60_000 });
  return (
    <QueryState query={health}>
      {(data) => (
        <ul className="divide-line divide-y text-sm">
          {data.map((service) => (
            <li key={service.name} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3">
              <div className="min-w-0"><p className="font-semibold">{SERVICES[service.name]}</p><p className="text-muted wrap-break-word">{service.detail}{service.last_seen_at && <em>, last seen {formatDateTime(service.last_seen_at, ZONE)}</em>}</p></div>
              <Badge tone={SERVICE_STATE[service.state].tone}>{SERVICE_STATE[service.state].label}</Badge>
            </li>
          ))}
        </ul>
      )}
    </QueryState>
  );
}

export function HealthPage() {
  const report = useQuery(usageQuery(7));
  const jobs = useQuery(overviewQuery()).data?.jobs ?? [];
  const failing = jobs.filter((job) => job.last_failure_at && (!job.last_success_at || job.last_failure_at > job.last_success_at));
  return (
    <>
      <PageHeader title="Health" description="Whether Imboni itself works. Checked every minute while this page is open." />
      <div className="space-y-6">
        {failing.map((job) => <Notice key={job.name} tone="error">The job “{words(job.name)}” fails{job.last_error && `: ${job.last_error}`}. Last tried {formatDateTime(job.last_failure_at!, ZONE)}.</Notice>)}
        <Card className="pt-4"><h2 className="px-5 text-lg">Services</h2><HealthList /></Card>
        <section aria-labelledby="failed" className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3"><h2 id="failed" className="text-xl">What failed in <em>7 days</em></h2><Link href="/usage?show=agent_runs_failed" className={buttonClass("quiet")}>See it by day</Link></div>
          <QueryState query={report}>
            {(data) => (
              <div className="space-y-3">
                <Numbers data={data} metrics={FAILED} />
                <Card className="p-5 text-sm">
                  <h3 className="font-semibold">Connected services with failed calls</h3>
                  {data.integration_failures.length === 0 ? <p className="text-muted mt-2">None in this period.</p> : (
                    <ul className="divide-line mt-1 divide-y">
                      {data.integration_failures.map((item) => <li key={item.connector} className="flex justify-between gap-4 py-2"><span>{words(item.connector)}</span><span className="tabular-nums">{item.failures} in {item.companies} {item.companies === 1 ? "company" : "companies"}</span></li>)}
                    </ul>
                  )}
                </Card>
              </div>
            )}
          </QueryState>
        </section>
      </div>
    </>
  );
}
