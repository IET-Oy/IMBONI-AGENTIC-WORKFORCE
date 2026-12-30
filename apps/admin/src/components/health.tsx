"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { ReactNode } from "react";
import { buttonClass } from "@ui/button";
import { DayChart } from "@ui/day-chart";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { formatBytes } from "@ui/format";
import { QueryState } from "@ui/query-state";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { useUrlState } from "@ui/use-url-state";
import { FAILED, HealthList, Numbers } from "@/components/reports";
import { operationsQuery, usageQuery, type Operations } from "@/lib/api";
import { SERVICE_STATE, SERVICES, words, ZONE } from "@/lib/labels";

const PERIODS = [["1", "1 hour"], ["24", "24 hours"], ["168", "7 days"]] as const;
const count = (value: number) => value.toLocaleString("en");
const at = (time?: string | null) => (time ? formatDateTime(time, ZONE) : "never");
const clock = (time: string, day: boolean) =>
  new Intl.DateTimeFormat("en-GB", { ...(day && { day: "numeric", month: "short" }), hour: "2-digit", minute: "2-digit", timeZone: ZONE }).format(new Date(time));

const Tile = ({ label, value, note }: { label: string; value: string; note?: string }) => (
  <div className="glass-card min-w-0 rounded-xl border p-4"><dt className="text-sm font-semibold">{label}</dt><dd className="figure mt-2 text-3xl wrap-break-word">{value}</dd>{note && <dd className="text-muted text-sm italic">{note}</dd>}</div>
);
const State = ({ state }: { state: keyof typeof SERVICE_STATE }) => <Badge tone={SERVICE_STATE[state].tone}>{SERVICE_STATE[state].label}</Badge>;
const Row = ({ name, text, children }: { name: string; text: ReactNode; children?: ReactNode }) => (
  <li className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-3"><div className="min-w-0 flex-1 basis-56"><p className="font-semibold wrap-break-word">{name}</p><p className="text-muted wrap-break-word">{text}</p></div>{children}</li>
);
const Rows = ({ title, note, empty, children }: { title: string; note?: string; empty?: string; children: ReactNode[] }) => (
  <Card className="p-5 text-sm"><h2 className="text-lg">{title}</h2>{note && <p className="text-muted italic">{note}</p>}{children.length === 0 ? <p className="mt-3">{empty}</p> : <ul className="divide-line mt-1 divide-y">{children}</ul>}</Card>
);

/** How long 95 of 100 answers took at most. The API can't tell more exactly above its slowest step. */
const took = (ms: number | null, data: Operations, asked: number) => (asked === 0 ? "–" : ms === null ? `over ${data.slowest_step_ms / 1000} s` : ms < 1000 ? `${ms} ms` : `${ms / 1000} s`);

export function HealthPage() {
  const url = useUrlState();
  const hours = PERIODS.find(([key]) => key === url.get("hours"))?.[0] ?? "24";
  const operations = useQuery({ ...operationsQuery(Number(hours)), refetchInterval: 60_000 });
  const report = useQuery(usageQuery(7));
  return (
    <>
      <PageHeader title="Health" description="Whether Imboni itself works. Checked every minute while this page is open." />
      <div className="space-y-6">
        {operations.data?.jobs.filter((job) => job.state === "late" || job.state === "down").map((job) => (
          <Notice key={job.name} tone="error">{job.state === "down" ? `The job “${words(job.name)}” has stopped. It last ran ${at(job.last_success_at)}.` : `The job “${words(job.name)}” fails${job.last_error ? `: ${job.last_error}` : ""}. Last tried ${at(job.last_failure_at)}.`}</Notice>
        ))}
        <Card className="pt-4"><h2 className="px-5 text-lg">Services</h2><HealthList /></Card>
        <Segmented label="Period" value={hours} options={PERIODS} onChange={(value) => url.set({ hours: value })} />
        <QueryState query={operations}>
          {(data) => (
            <div className="space-y-6">
              {data.traffic.map((api) => (
                <section key={api.service} aria-label={SERVICES[api.service]} className="space-y-3">
                  <h2 className="text-xl">{SERVICES[api.service]}</h2>
                  <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                    <Tile label="Requests" value={count(api.requests)} note={`${count(api.refused)} refused`} />
                    <Tile label="Failed" value={count(api.errors)} note={api.requests ? `${((api.errors / api.requests) * 100).toFixed(2)}% of all` : undefined} />
                    <Tile label="Too many at once" value={count(api.limited)} note="Turned away by the limit" />
                    <Tile label="Answer time" value={took(api.most_ms, data, api.requests)} note={`95 of 100 within this, half within ${took(api.half_ms, data, api.requests)}`} />
                  </dl>
                </section>
              ))}
              <Card className="p-5">
                <h2 className="text-lg">Requests <em>over time</em></h2>
                {data.moments.length === 0 ? <EmptyState title="Nothing measured in this period" /> : (
                  <DayChart days={data.moments.map((moment) => ({ ...moment, day: moment.at }))} caption="Requests and failures over time, in UTC" first="Time" name={(time) => clock(time, true)} brief={(time) => clock(time, hours === "168")} format={count}
                    series={[{ label: "Requests", fill: "bg-series-1", value: (moment) => moment.requests }, { label: "Failed", fill: "bg-series-2", value: (moment) => moment.errors }]} />
                )}
              </Card>
              <div className="grid items-start gap-6 lg:grid-cols-2">
                <Rows title="Running now" note="Each process, with what it uses" empty="No process has reported in the last two minutes.">
                  {data.instances.map((one) => <Row key={one.started_at + one.service} name={SERVICES[one.service]} text={<>Since {at(one.started_at)}. {formatBytes(one.memory_bytes)} of memory, {one.cpu_percent}% of a processor, {one.connections} of {one.connections_max} database connections{one.waiting > 0 && <strong>, {one.waiting} requests waiting for one</strong>}</>} />)}
                </Rows>
                <Rows title="Database" note="Right now">
                  {[
                    <Row key="size" name="Size" text="All companies together"><span className="figure text-xl">{formatBytes(data.database.size_bytes)}</span></Row>,
                    <Row key="connections" name="Connections" text={`Of at most ${data.database.connections_max}`}><span className="figure text-xl">{data.database.connections}</span></Row>,
                    <Row key="cache" name="Read from memory" text="Under 99% for long means that the database needs more memory"><span className="figure text-xl">{data.database.cache_hits === null ? "–" : `${(data.database.cache_hits * 100).toFixed(1)}%`}</span></Row>,
                    <Row key="long" name="Longest work under way" text={data.database.blocked > 0 ? `${data.database.blocked} waiting for others` : "Nothing waits for others"}><span className="figure text-xl">{data.database.longest_seconds} s</span></Row>,
                  ]}
                </Rows>
                <Rows title="Scheduled jobs">
                  {data.jobs.map((job) => <Row key={job.name} name={words(job.name)} text={`${job.every_minutes === 1 ? "Every half minute" : job.every_minutes < 60 ? `Every ${job.every_minutes} minutes` : "Once a day"}. Last worked ${at(job.last_success_at)}`}><State state={job.state} /></Row>)}
                </Rows>
                <Rows title="AI services" note="In the last hour, real requests only" empty="No real AI requests in the last hour, so nothing is known.">
                  {data.providers.map((one) => <Row key={one.provider} name={words(one.provider)} text={`${count(one.requests)} requests, ${count(one.failed)} failed at the service${one.latency_ms === null ? "" : `, usually ${(one.latency_ms / 1000).toFixed(1)} s`}${one.last_problem ? `. Last problem: ${words(one.last_problem).toLowerCase()}, ${at(one.last_failure_at)}` : ""}`}><State state={one.state} /></Row>)}
                </Rows>
              </div>
              <Rows title="Errors" note="What failed and where. Search the logs for the reference to read more." empty="None in this period.">
                {data.problems.map((one) => <Row key={one.service + one.place + one.kind} name={one.kind} text={<>{SERVICES[one.service]}: {one.place}. Last {at(one.last_at)}{one.last_reference && <>, reference <code>{one.last_reference}</code></>}</>}><span className="figure text-xl">{count(one.times)}×</span></Row>)}
              </Rows>
            </div>
          )}
        </QueryState>
        <section aria-labelledby="failed" className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3"><h2 id="failed" className="text-xl">What failed for companies in <em>7 days</em></h2><Link href="/usage?show=agent_runs_failed" className={buttonClass("quiet")}>See it by day</Link></div>
          <QueryState query={report}>
            {(data) => (
              <div className="space-y-3">
                <Numbers data={data} metrics={FAILED} />
                <Rows title="Connected services with failed calls" empty="None in this period.">
                  {data.integration_failures.map((item) => <Row key={item.connector} name={words(item.connector)} text={`In ${item.companies} ${item.companies === 1 ? "company" : "companies"}`}><span className="figure text-xl">{item.failures}</span></Row>)}
                </Rows>
              </div>
            )}
          </QueryState>
        </section>
      </div>
    </>
  );
}
