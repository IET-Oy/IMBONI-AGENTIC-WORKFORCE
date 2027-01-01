"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { DayChart } from "@ui/day-chart";
import { Dialog } from "@ui/dialog";
import { Card, EmptyState, Notice } from "@ui/feedback";
import { SelectField, TextField } from "@ui/field";
import { formatDay, today } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { formatDateTime } from "@ui/time";
import { useUrlState } from "@ui/use-url-state";
import type { ReportAnalytics, ReportChart } from "@/lib/api/client";
import { reportAnalyticsQuery, reportRecordsQuery, type QueryOf } from "@/lib/api/queries";
import { placeOf } from "@/lib/daily";
import { useDepartmentOptions } from "@/lib/options";
import { figure } from "@/lib/performance";

const link = "text-brand font-medium underline underline-offset-4";
const PERIODS = [["30", "Last 30 days"], ["90", "Last 90 days"], ["365", "Last 12 months"], ["own", "Choose dates"]].map(([value, label]) => ({ value: value!, label: label! }));
const REPORTS = [{ value: "week", label: "Weekly reports" }, { value: "day", label: "Daily reports" }];
const FILLS = ["bg-series-1", "bg-series-2", "bg-series-3"];
type Scope = QueryOf<"getReportingAnalytics">;
type Pick = { chart: ReportChart; series: string; day?: string };

export function Analytics() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const departments = useDepartmentOptions();
  const day = today(workspace.timezone);
  const own = url.get("days") === "own";
  const days = PERIODS.find((p) => p.value === url.get("days"))?.value ?? "90";
  const [since, until] = own ? [url.get("from") || today(workspace.timezone, -29), url.get("to") || day] : [today(workspace.timezone, 1 - Number(days)), day];
  const scope: Scope = { since, until, department_id: url.get("department") || undefined, reports: url.get("reports") === "day" ? "day" : "week", currency: url.get("currency") || undefined };
  const found = useQuery(reportAnalyticsQuery(workspace.id, scope));
  const currencies = found.data?.currencies ?? [];
  return (
    <>
      <div className="glass-plate mb-4 grid grid-cols-2 gap-3 rounded-xl p-4 lg:grid-cols-4">
        <SelectField label="Period" options={PERIODS} value={days} onChange={(e) => url.set({ days: e.target.value === "90" ? "" : e.target.value, from: "", to: "" })} />
        <SelectField label="Department" placeholder="Whole company" options={departments} value={url.get("department")} onChange={(e) => url.set({ department: e.target.value })} />
        <SelectField label="Risks and KPIs from" options={REPORTS} value={scope.reports} onChange={(e) => url.set({ reports: e.target.value === "week" ? "" : e.target.value })} />
        {currencies.length > 1 && <SelectField label="Currency" options={currencies.map((c) => ({ value: c, label: c }))} value={url.get("currency") || currencies[0]} onChange={(e) => url.set({ currency: e.target.value })} />}
        {own && <TextField label="From" type="date" value={since} max={until} onChange={(e) => url.set({ from: e.target.value })} />}
        {own && <TextField label="To" type="date" value={until} min={since} max={day} onChange={(e) => url.set({ to: e.target.value })} />}
      </div>
      <QueryState query={found}>{(data) => <Charts data={data} scope={scope} />}</QueryState>
    </>
  );
}

const shown = (chart: ReportChart, value: number) => (chart.unit ? `${figure(value, "")} ${chart.unit}` : figure(value, ""));

function Charts({ data, scope }: { data: ReportAnalytics; scope: Scope }) {
  const [pick, setPick] = useState<Pick>();
  const weeks = data.points_are === "weeks";
  return (
    <div className="space-y-4">
      <div className="grid items-start gap-4 lg:grid-cols-2">
        {data.charts.map((chart) => {
          const empty = chart.points.every((point) => Object.values(point.values).every((value) => value === 0));
          return (
            <Card key={chart.code} className="min-w-0 p-5 text-sm">
              <h2 className="text-lg font-bold">{chart.title}</h2>
              {!empty && (
                <ul aria-label={`${chart.title}: totals`} className="mt-2 flex flex-wrap gap-2">
                  {chart.series.map((series) => (
                    <li key={series.code}>
                      <button type="button" onClick={() => setPick({ chart, series: series.code })} className="bg-(--well) hover:bg-sunken min-h-11 rounded-xl px-3 py-1.5 text-left">
                        <strong className="block text-base tabular-nums">{shown(chart, series.total)}</strong>{series.label}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {chart.level && !empty && <p className="text-muted mt-1 italic">The numbers above are for the last day.</p>}
              {empty ? <p className="text-muted my-3">{chart.note}</p> : (
                <DayChart
                  days={chart.points} caption={chart.title} first={weeks ? "Week from" : "Day"} format={(value) => figure(value, "")}
                  series={chart.series.map((series, i) => ({ label: series.label, fill: FILLS[i]!, value: (point: ReportChart["points"][number]) => point.values[series.code] ?? 0 }))}
                  onPick={(point) => setPick({ chart, series: "", day: point.day })}
                />
              )}
              {!empty && chart.note && <p className="mt-2">{chart.note}</p>}
              <details className="mt-2"><summary className="text-brand min-h-8 cursor-pointer py-1.5 font-medium">How it&apos;s counted<span className="sr-only">: {chart.title}</span></summary><p className="text-muted">{chart.how}</p></details>
            </Card>
          );
        })}
      </div>
      {data.hidden.length > 0 && <Notice>Your role doesn&apos;t include what these charts are made of: {data.hidden.join(", ")}.</Notice>}
      <ByDepartment data={data} />
      {pick && <Records key={`${pick.chart.code} ${pick.day}`} pick={pick} scope={scope} weeks={weeks} onClose={() => setPick(undefined)} />}
    </div>
  );
}

const COLUMNS = [["completion.completed", "Completed"], ["performance.on_time", "On time"], ["performance.late", "Late"], ["outstanding.overdue", "Overdue now"], ["risks.high", "Serious points"], ["compliance.missing", "Missing reports"], ["requests.asked", "Requests"], ["requests.verified", "Verified"], ["recommendations.done", "Carried out"]] as const;

function ByDepartment({ data }: { data: ReportAnalytics }) {
  const { workspace } = useWorkspace();
  const seen = new Set<string>(data.charts.map((chart) => chart.code));
  const columns = COLUMNS.filter(([key]) => seen.has(key.split(".")[0]!));
  if (data.departments.length < 2) return null;
  return (
    <Card>
      <h2 className="p-5 pb-0 text-lg font-bold">By department</h2>
      <div className="overflow-x-auto p-5" tabIndex={0} role="region" aria-label="By department">
        <table className="w-full min-w-3xl text-sm tabular-nums">
          <thead className="border-line border-b text-left"><tr><th scope="col" className="py-2 pr-4">Department</th>{columns.map(([key, name]) => <th key={key} scope="col" className="py-2 pr-4">{name}</th>)}</tr></thead>
          <tbody className="divide-line divide-y">{data.departments.map((one) => <tr key={one.id}><th scope="row" className="py-2 pr-4 text-left font-medium"><Link href={`/w/${workspace.id}/centre?tab=analytics&department=${one.id}`} className={link}>{one.name}</Link></th>{columns.map(([key]) => <td key={key} className="py-2 pr-4">{one.totals[key] ?? 0}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </Card>
  );
}

/** What a bar was counted from. */
function Records({ pick, scope, weeks, onClose }: { pick: Pick; scope: Scope; weeks: boolean; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const { chart, day } = pick;
  const [series, setSeries] = useState(pick.series);
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const records = useQuery(reportRecordsQuery(workspace.id, { ...scope, chart: chart.code, series: series || undefined, day, q: q || undefined, page, page_size: 20 }));
  const label = new Map(chart.series.map((one) => [one.code, one.label]));
  return (
    <Dialog title={chart.title} onClose={onClose}>
      <p className="text-muted mb-3 text-sm">{day ? `${weeks ? "Week from " : ""}${formatDay(day)}` : chart.level ? "Now" : "The whole period"}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <SelectField label="Show" placeholder="All" value={series} options={chart.series.map((one) => ({ value: one.code, label: one.label }))} onChange={(e) => { setSeries(e.target.value); setPage(1); }} />
        <SearchField label="Search records" value={q} onSearch={(next) => { setQ(next); setPage(1); }} />
      </div>
      <QueryState query={records}>
        {(data) => data.items.length === 0 ? <EmptyState title={q ? "Nothing matches" : "No records"} /> : (
          <>
            <ul className="divide-line divide-y text-sm">
              {data.items.map((record, i) => (
                <li key={`${record.id} ${i}`} className="py-3">
                  <p className="flex flex-wrap items-start justify-between gap-2"><Link href={`/w/${workspace.id}/${placeOf(record) ?? ""}`} className={`${link} min-w-0 flex-1 basis-48 wrap-break-word`}>{record.title}</Link><span className="font-medium">{record.amount === null ? label.get(record.series) : `${shown(chart, record.amount)}, ${label.get(record.series)?.toLowerCase()}`}</span></p>
                  <p className="text-muted wrap-break-word">{[record.who, record.department_name, formatDateTime(record.at, workspace.timezone), record.detail].filter(Boolean).join(", ")}</p>
                </li>
              ))}
            </ul>
            <Pagination page={page} pageSize={20} total={data.total} onChange={setPage} />
          </>
        )}
      </QueryState>
    </Dialog>
  );
}
