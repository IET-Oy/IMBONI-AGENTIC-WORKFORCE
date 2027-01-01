"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { ReportCard } from "@/components/daily-reports";
import { ReportComparison } from "@/components/report-reader";
import { useWorkspace } from "@/components/workspace-context";
import { buttonClass } from "@ui/button";
import { Badge, Card, EmptyState } from "@ui/feedback";
import { SelectField, TextField } from "@ui/field";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { useUrlState } from "@ui/use-url-state";
import type { ArchivedReport } from "@/lib/api/client";
import { centreQuery, performanceQuery, reportArchiveQuery } from "@/lib/api/queries";
import { count, periodOf, reportPlace, stateOf } from "@/lib/daily";
import { useAgentOptions, useDepartmentOptions } from "@/lib/options";
import { figure, KPI_STATES } from "@/lib/performance";

const link = "text-brand font-medium underline underline-offset-4";
const KINDS = [["department", "Departments"], ["internal", "Internal reports"], ["briefing", "Chief of Staff"]].map(([value, label]) => ({ value: value!, label: label! }));
const STATES = [["submitted", "Submitted"], ["late", "Late"], ["missing", "Missing"]].map(([value, label]) => ({ value: value!, label: label! }));
const chosen = <T extends string>(value: string, all: readonly T[]) => all.find((one) => one === value);

/** All reports there ever were, as they were written. */
export function Archive() {
  const { workspace, can } = useWorkspace();
  const url = useUrlState();
  const departments = useDepartmentOptions();
  const agents = useAgentOptions();
  const found = useQuery(reportArchiveQuery(workspace.id, {
    q: url.get("q") || undefined, period: chosen(url.get("period"), ["day", "week"] as const), kind: chosen(url.get("show"), ["department", "internal", "briefing"] as const),
    status: chosen(url.get("status"), ["submitted", "late", "missing"] as const), department_id: url.get("department") || undefined, agent_id: url.get("agent") || undefined,
    since: url.get("from") || undefined, until: url.get("to") || undefined, page: url.page, page_size: 20,
  }));
  return (
    <>
      <div className="glass-plate mb-4 grid grid-cols-2 gap-3 rounded-xl p-4 lg:grid-cols-4">
        <div className="col-span-2"><SearchField label="Search all reports" value={url.get("q")} onSearch={(q) => url.set({ q })} /></div>
        <SelectField label="Daily or weekly" placeholder="Both" options={[{ value: "day", label: "Daily" }, { value: "week", label: "Weekly" }]} value={url.get("period")} onChange={(e) => url.set({ period: e.target.value })} />
        <SelectField label="Written by" placeholder="Everyone" options={KINDS} value={url.get("show")} onChange={(e) => url.set({ show: e.target.value })} />
        <SelectField label="Department" placeholder="All" options={departments} value={url.get("department")} onChange={(e) => url.set({ department: e.target.value })} />
        {can("agents.read") && <SelectField label="AI employee" placeholder="All" options={agents} value={url.get("agent")} onChange={(e) => url.set({ agent: e.target.value })} hint="Also finds what it wrote under an earlier name." />}
        <SelectField label="Status" placeholder="All" options={STATES} value={url.get("status")} onChange={(e) => url.set({ status: e.target.value })} />
        <div className="col-span-2 grid grid-cols-2 gap-3 lg:col-span-1">
          <TextField label="From" type="date" value={url.get("from")} onChange={(e) => url.set({ from: e.target.value })} />
          <TextField label="To" type="date" value={url.get("to")} onChange={(e) => url.set({ to: e.target.value })} />
        </div>
      </div>
      <QueryState query={found}>{(data) => <Found items={data.items} total={data.total} page={url.page} onPage={(page) => url.set({ page })} />}</QueryState>
    </>
  );
}

function Found({ items, total, page, onPage }: { items: ArchivedReport[]; total: number; page: number; onPage: (page: number) => void }) {
  const { workspace } = useWorkspace();
  if (items.length === 0) return <Card><EmptyState title="No report matches">Reports stay here for good, with who wrote them and how that AI employee was set up then.</EmptyState></Card>;
  return (
    <Card className="min-w-0">
      <ul className="divide-line divide-y text-sm" aria-label="Reports">
        {items.map((one) => (
          <li key={one.id} className="px-5 py-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <span className="min-w-0 flex-1 basis-56 wrap-break-word"><Link href={`/w/${workspace.id}/${reportPlace(one)}`} className={link}>{one.kind === "briefing" ? (one.period === "week" ? "Weekly Executive Report" : "Daily briefing") : one.department_name}, {periodOf(one)}</Link></span>
              <span className="flex flex-wrap gap-1.5">{one.high_concerns > 0 && <Badge tone="bad">{count(one.high_concerns, "serious point")}</Badge>}{one.reviewed_at && <Badge>Read</Badge>}<Badge tone={stateOf(one).tone}>{stateOf(one).text}</Badge></span>
            </div>
            <p className="wrap-break-word">{one.headline || one.problem}</p>
            <p className="text-muted">{[one.period === "week" ? "Weekly" : "Daily", one.agent_name ? `${one.agent_name} (AI)${one.agent_version ? `, version ${one.agent_version}` : ""}` : "no manager", one.submitted_at && formatDateTime(one.submitted_at, workspace.timezone)].filter(Boolean).join(", ")}</p>
          </li>
        ))}
      </ul>
      <Pagination page={page} pageSize={20} total={total} onChange={onPage} />
    </Card>
  );
}

/** One department: its newest reports, KPIs, earlier reports and how two of them differ. */
export function Departments() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const centre = useQuery(centreQuery(workspace.id));
  return (
    <QueryState query={centre}>
      {(data) => {
        const one = data.departments.find((d) => d.id === url.get("department")) ?? data.departments[0];
        if (!one) return <Card><EmptyState title="No department that you may see" /></Card>;
        return (
          <div className="space-y-4">
            <div className="glass-plate max-w-md rounded-xl p-4"><SelectField label="Department" value={one.id} options={data.departments.map((d) => ({ value: d.id, label: d.name }))} onChange={(e) => url.set({ department: e.target.value })} /></div>
            <h2 className="glass-loose inline-block rounded-full px-4 py-1.5 text-lg font-bold">Newest reports of {one.name}</h2>
            <ul className="grid gap-4 md:grid-cols-2">
              {([["Daily", one.daily, "daily"], ["Weekly", one.weekly, "weekly"]] as const).map(([name, report, base]) => report ? <ReportCard key={name} report={report} base={base} /> : <li key={name} className="glass-card text-muted rounded-xl border p-5 text-sm">No {name.toLowerCase()} report yet.</li>)}
            </ul>
            <p className="flex flex-wrap gap-2">
              <Link href={`/w/${workspace.id}/centre?tab=analytics&department=${one.id}`} className={buttonClass("secondary")}>Charts of this department</Link>
              <Link href={`/w/${workspace.id}/performance?department=${one.id}`} className={buttonClass("secondary")}>Performance</Link>
            </p>
            <Kpis departmentId={one.id} />
            <History key={one.id} departmentId={one.id} />
          </div>
        );
      }}
    </QueryState>
  );
}

function Kpis({ departmentId }: { departmentId: string }) {
  const { workspace } = useWorkspace();
  const found = useQuery(performanceQuery(workspace.id, { department_id: departmentId, compare: "none" }));
  return (
    <Card className="min-w-0 p-5 text-sm">
      <h2 className="text-lg font-bold">KPIs now</h2>
      <QueryState query={found}>
        {({ kpis }) => kpis.length === 0 ? <p className="text-muted mt-2">This department has no KPIs yet.</p> : (
          <ul className="divide-line mt-1 divide-y">
            {kpis.map((kpi) => (
              <li key={`${kpi.owner_id}${kpi.kpi_id}`} className="flex flex-wrap items-start justify-between gap-2 py-2.5">
                <span className="min-w-0 flex-1 basis-56 wrap-break-word"><span className="font-medium">{kpi.name}</span><span className="text-muted block">{kpi.owner_name}, target: {kpi.target}, {kpi.period}</span></span>
                <span className="flex items-center gap-2"><strong className="tabular-nums">{figure(kpi.value, kpi.unit)}</strong><Badge tone={KPI_STATES[kpi.state].tone}>{KPI_STATES[kpi.state].label}</Badge></span>
              </li>
            ))}
          </ul>
        )}
      </QueryState>
    </Card>
  );
}

function History({ departmentId }: { departmentId: string }) {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const period = url.get("period") === "day" ? "day" : "week";
  const found = useQuery(reportArchiveQuery(workspace.id, { department_id: departmentId, kind: "department", period, page: url.page, page_size: 20 }));
  const newest = found.data?.items.find((one) => one.status === "submitted");
  return (
    <div>
      <Segmented label="Which reports" value={period} options={[["week", "Weekly reports"], ["day", "Daily reports"]]} onChange={(key) => url.set({ period: key === "week" ? undefined : key })} />
      <div className="space-y-4">
        {newest && <ReportComparison key={newest.id} reportId={newest.id} />}
        <QueryState query={found}>{(data) => <Found items={data.items} total={data.total} page={url.page} onPage={(page) => url.set({ page })} />}</QueryState>
      </div>
    </div>
  );
}
