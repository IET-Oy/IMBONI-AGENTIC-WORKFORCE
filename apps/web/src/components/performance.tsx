"use client";
import { useQuery } from "@tanstack/react-query";
import { TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { DayChart } from "@ui/day-chart";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Dialog } from "@ui/dialog";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay, today } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type KpiStatus, type Measure, type Performance as Data, type PerformanceRecord, type Permission } from "@/lib/api/client";
import { kpiResultsQuery, performanceQuery, performanceRecordsQuery, workspaceKey, type QueryOf } from "@/lib/api/queries";
import { figure, KPI_STATES, MEASURES, movement } from "@/lib/performance";
import { useAgentOptions, useDepartmentOptions } from "@/lib/options";

const link = "text-brand font-semibold underline underline-offset-4";
const PERIODS = [["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"], ["365", "Last 12 months"], ["own", "Choose dates"]].map(([value, label]) => ({ value: value!, label: label! }));
const COMPARE = [["previous", "The period before"], ["year", "The same period last year"], ["none", "Nothing"]].map(([value, label]) => ({ value: value!, label: label! }));
/** What someone needs to open the records behind a figure. */
const NEEDS: Record<Measure["code"], Permission> = {
  tasks_completed: "tasks.read", on_time_rate: "tasks.read", first_time_rate: "tasks.read", rework_rate: "tasks.read", response_hours: "tasks.read",
  approval_hours: "approvals.read", failure_rate: "executions.read", ai_cost: "executions.read", cost_per_task: "executions.read",
};
type Scope = Pick<QueryOf<"getPerformance">, "department_id" | "agent_id" | "since" | "until">;

export function Performance() {
  const { workspace, can } = useWorkspace();
  const url = useUrlState();
  const departments = useDepartmentOptions();
  const agents = useAgentOptions();
  const allowed = can("reports.read");
  const day = today(workspace.timezone);
  const own = url.get("days") === "own";
  const days = PERIODS.find((p) => p.value === url.get("days"))?.value ?? "30";
  const [since, until] = own ? [url.get("from") || today(workspace.timezone, -29), url.get("to") || day] : [today(workspace.timezone, 1 - Number(days)), day];
  const compare = (COMPARE.find((c) => c.value === url.get("compare"))?.value ?? "previous") as QueryOf<"getPerformance">["compare"];
  const scope: Scope = { department_id: url.get("agent") ? undefined : url.get("department") || undefined, agent_id: url.get("agent") || undefined, since, until };
  const performance = useQuery({ ...performanceQuery(workspace.id, { ...scope, compare }), enabled: allowed, refetchInterval: 60_000 });
  if (!allowed) return <Notice tone="warn">Your role doesn&apos;t include reports.</Notice>;
  return (
    <>
      <PageHeader
        title="Performance"
        description={performance.data && `${performance.data.name}, updated ${formatDateTime(performance.data.generated_at, workspace.timezone)}`}
      />
      <div className="glass-plate mb-4 rounded-xl p-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <SelectField label="Department" placeholder="Whole company" options={departments} value={url.get("department")} onChange={(e) => url.set({ department: e.target.value, agent: "" })} />
        {can("agents.read") && <SelectField label="AI employee" placeholder="All" options={agents} value={url.get("agent")} onChange={(e) => url.set({ agent: e.target.value, department: "" })} />}
        <SelectField label="Period" options={PERIODS} value={days} onChange={(e) => url.set({ days: e.target.value === "30" ? "" : e.target.value, from: "", to: "" })} />
        <SelectField label="Compare with" options={COMPARE} value={compare} onChange={(e) => url.set({ compare: e.target.value === "previous" ? "" : e.target.value })} />
        {own && <TextField label="From" type="date" value={since} max={until} onChange={(e) => url.set({ from: e.target.value })} />}
        {own && <TextField label="To" type="date" value={until} min={since} max={day} onChange={(e) => url.set({ to: e.target.value })} />}
      </div>
      <QueryState query={performance}>{(data) => <View data={data} scope={scope} />}</QueryState>
    </>
  );
}

function View({ data, scope }: { data: Data; scope: Scope }) {
  const [measure, setMeasure] = useState<Measure>();
  const compared = data.compared_with;
  return (
    <div className="space-y-6">
      <Alerts data={data} scope={scope} />
      <section aria-labelledby="figures">
        <div className="glass-plate mb-3 w-fit rounded-xl px-4 py-3">
        <h2 id="figures" className="font-semibold">{formatDay(data.period.since)} to {formatDay(data.period.until)}</h2>
        <p className="text-muted text-sm">Counted from this company&apos;s own records. {compared ? `Compared with ${formatDay(compared.since)} to ${formatDay(compared.until)}.` : ""}</p>
        </div>
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{data.measures.map((m) => <Figure key={m.code} measure={m} onOpen={() => setMeasure(m)} />)}</ul>
      </section>
      <Charts data={data} />
      <Kpis data={data} />
      {data.breakdown_by && <Breakdown data={data} />}
      {measure && <Records measure={measure} scope={scope} onClose={() => setMeasure(undefined)} />}
    </div>
  );
}

function Alerts({ data, scope }: { data: Data; scope: Scope }) {
  const { workspace } = useWorkspace();
  if (data.alerts.length === 0) return null;
  const filter = scope.department_id ? `&department=${scope.department_id}` : "";
  const agent = scope.agent_id ? `agent=${scope.agent_id}` : "";
  const places = { overdue_tasks: `/tasks?view=overdue${filter}`, waiting_approvals: `/approvals?${agent}`, failed_runs: `/work?view=failed&${agent}`, kpis_off_target: "" };
  return (
    <Card className="p-4 sm:p-5">
      <h2 className="flex items-center gap-2 font-semibold"><TriangleAlert aria-hidden className="text-warn size-4" /> Needs attention now</h2>
      <ul className="mt-2 space-y-1 text-sm">
        {data.alerts.map((alert) => (
          <li key={alert.kind}>
            {alert.kind === "kpis_off_target" ? <a href="#kpis" className={`${link} inline-flex min-h-8 items-center`}>{alert.message}</a> : <Link href={`/w/${workspace.id}${places[alert.kind]}`} className={`${link} inline-flex min-h-8 items-center`}>{alert.message}</Link>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

const TONES = { good: "text-good", bad: "text-bad", neutral: "text-muted" } as const;

function Figure({ measure, onOpen }: { measure: Measure; onOpen: () => void }) {
  const { can } = useWorkspace();
  const moved = movement(measure);
  return (
    <li className="glass-card min-w-0 rounded-xl border p-4 text-sm">
      <h3 className="text-muted">{measure.name}</h3>
      <p className="figure mt-2 text-3xl">{measure.value === null ? "No data" : figure(measure.value, measure.unit)}</p>
      {moved && <p className={TONES[moved.tone]}>{moved.text}</p>}
      <p className="text-muted mt-1">{measure.counted.charAt(0).toUpperCase() + measure.counted.slice(1)}: {measure.sample.toLocaleString("en")}</p>
      <details className="mt-1">
        <summary className="min-h-8 py-1.5 font-medium">How it&apos;s calculated<span className="sr-only">: {measure.name}</span></summary>
        <p className="text-muted wrap-break-word">{measure.how}</p>
        {measure.missing.length > 0 && <><p className="mt-2 font-medium">Not included or not certain</p><ul className="text-muted list-disc pl-5">{measure.missing.map((line) => <li key={line}>{line}</li>)}</ul></>}
      </details>
      {can(NEEDS[measure.code]) && measure.sample > 0 && <Button variant="quiet" className="-ml-4" aria-label={`See the records: ${measure.name}`} onClick={onOpen}>See the records</Button>}
    </li>
  );
}

function Charts({ data }: { data: Data }) {
  const { points } = data;
  const by = data.points_are === "weeks" ? "week" : "day";
  const first = by === "week" ? "Week from" : "Day";
  const empty = <p className="text-muted mt-2 text-sm">Nothing in this period.</p>;
  return (
    <div className="grid items-start gap-4 lg:grid-cols-3">
      <Card className="min-w-0 p-4 sm:p-5">
        <h2 className="font-semibold">Tasks completed by {by}</h2>
        {points.some((p) => p.tasks_completed) ? <DayChart days={points} first={first} caption={`Tasks completed by ${by}`} series={[{ label: "Completed", fill: "bg-series-1", value: (p) => p.tasks_completed }]} /> : empty}
      </Card>
      <Card className="min-w-0 p-4 sm:p-5">
        <h2 className="font-semibold">AI work by {by}</h2>
        {points.some((p) => p.runs_ended) ? (
          <DayChart days={points} first={first} caption={`AI work by ${by}`} series={[{ label: "Succeeded", fill: "bg-series-1", value: (p) => p.runs_ended - p.runs_failed }, { label: "Failed", fill: "bg-series-2", value: (p) => p.runs_failed }]} />
        ) : empty}
      </Card>
      <Card className="min-w-0 p-4 sm:p-5">
        <h2 className="font-semibold">Estimated AI cost by {by}</h2>
        {points.some((p) => p.ai_cost) ? <DayChart days={points} first={first} caption={`Estimated AI cost by ${by}`} format={(value) => figure(value, "USD")} series={[{ label: "Cost", fill: "bg-series-1", value: (p) => p.ai_cost }]} /> : empty}
      </Card>
    </div>
  );
}

const SHOWN = ["tasks_completed", "on_time_rate", "rework_rate", "failure_rate", "ai_cost"] as const;

function Breakdown({ data }: { data: Data }) {
  const { workspace, can } = useWorkspace();
  const agents = data.breakdown_by === "agent";
  const title = agents ? "By AI employee" : "By department";
  const unit = (code: Measure["code"]) => data.measures.find((m) => m.code === code)?.unit ?? "";
  return (
    <Card>
      <h2 className="p-4 pb-0 font-semibold sm:p-5 sm:pb-0">{title}</h2>
      {agents && <p className="text-muted px-4 text-sm sm:px-5">What people did themselves is one line. Imboni doesn&apos;t compare people.</p>}
      <div className="overflow-x-auto p-4 sm:p-5" tabIndex={0} role="region" aria-label={title}>
        <table className="w-full min-w-xl text-sm tabular-nums">
          <thead className="border-line border-b text-left"><tr><th scope="col" className="py-2 pr-4">Name</th>{SHOWN.map((code) => <th key={code} scope="col" className="py-2 pr-4 font-medium">{MEASURES[code]}</th>)}</tr></thead>
          <tbody className="divide-line divide-y">
            {data.breakdown.map((row) => (
              <tr key={row.id ?? "none"}>
                <th scope="row" className="py-2 pr-4 text-left font-medium">{row.id && (!agents || can("agents.read")) ? <Link href={`/w/${workspace.id}/performance?${agents ? "agent" : "department"}=${row.id}`} className={link}>{row.name}</Link> : row.name}</th>
                {SHOWN.map((code) => <td key={code} className="py-2 pr-4">{figure(row.values[code], unit(code))}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

const KPIS_SHOWN = 10;

function Kpis({ data }: { data: Data }) {
  const { workspace, open } = useWorkspace();
  const [recording, setRecording] = useState<KpiStatus>();
  const [history, setHistory] = useState<KpiStatus>();
  const [page, setPage] = useState(1);
  const [state, setState] = useState("");
  const [q, setQ] = useState("");
  // What needs attention comes first.
  const found = Object.keys(KPI_STATES).flatMap((key) => data.kpis.filter((kpi) => kpi.state === key))
    .filter((kpi) => (!state || kpi.state === state) && `${kpi.name} ${kpi.owner_name}`.toLowerCase().includes(q.toLowerCase()));
  const current = Math.min(page, Math.max(1, Math.ceil(found.length / KPIS_SHOWN)));
  return (
    <Card>
      <div className="border-line border-b p-4 sm:p-5">
        <h2 id="kpis" className="scroll-mt-20 font-semibold">KPIs</h2>
        <p className="text-muted text-sm">Each one over its own period that is running now, not the dates chosen above.</p>
        {data.kpis.length > KPIS_SHOWN && (
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <SearchField label="Search KPIs" value={q} onSearch={(next) => { setQ(next); setPage(1); }} />
            <SelectField label="Status" placeholder="All" value={state} options={Object.entries(KPI_STATES).map(([value, { label }]) => ({ value, label }))} onChange={(e) => { setState(e.target.value); setPage(1); }} />
          </div>
        )}
      </div>
      {data.kpis.length === 0 ? <EmptyState title="No KPIs yet">Add them on the page of a department or an AI employee.</EmptyState> : found.length === 0 ? <EmptyState title="Nothing matches" /> : (
        <ul className="divide-line divide-y text-sm">
          {found.slice((current - 1) * KPIS_SHOWN, current * KPIS_SHOWN).map((kpi) => {
            const state = KPI_STATES[kpi.state];
            return (
              <li key={`${kpi.owner_id}${kpi.kpi_id}`} className="px-4 py-3 sm:px-5">
                <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
                  <div className="min-w-0 flex-1 basis-60">
                    <h3 className="font-medium wrap-break-word">{kpi.name}</h3>
                    <p className="text-muted wrap-break-word"><Link href={`/w/${workspace.id}/${kpi.owner_type === "agent" ? "agents" : "departments"}/${kpi.owner_id}`} className="underline underline-offset-4">{kpi.owner_name}</Link> · target: {kpi.target}, {kpi.period}</p>
                  </div>
                  <p className="flex items-center gap-2"><strong className="tabular-nums">{figure(kpi.value, kpi.unit)}</strong> <Badge tone={state.tone}>{state.label}</Badge></p>
                </div>
                <p className="text-muted mt-1 wrap-break-word">{kpi.note}</p>
                {!kpi.measure && (
                  <div className="-ml-4 flex flex-wrap">
                    {kpi.can_record && open && <Button variant="quiet" aria-label={`Record a result for ${kpi.name}, ${kpi.owner_name}`} onClick={() => setRecording(kpi)}>Record a result</Button>}
                    {kpi.state !== "no_data" && <Button variant="quiet" aria-label={`All results of ${kpi.name}, ${kpi.owner_name}`} onClick={() => setHistory(kpi)}>All results</Button>}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {found.length > KPIS_SHOWN && <Pagination page={current} pageSize={KPIS_SHOWN} total={found.length} onChange={setPage} />}
      {recording && <RecordDialog kpi={recording} onClose={() => setRecording(undefined)} />}
      {history && <ResultsDialog kpi={history} onClose={() => setHistory(undefined)} />}
    </Card>
  );
}

function RecordDialog({ kpi, onClose }: { kpi: KpiStatus; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const day = today(workspace.timezone);
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/performance/kpi-results", {
      params: { path: { workspace_id: workspace.id } },
      body: {
        [kpi.owner_type === "agent" ? "agent_id" : "department_id"]: kpi.owner_id, kpi_id: kpi.kpi_id, value: values.number("value"),
        measured_on: values.text("measured_on"), source: values.text("source"),
      },
    })),
    message: "Result recorded",
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title={`Record a result: ${kpi.name}`} submit="Record" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="text-muted text-sm">Target: {kpi.target}, {kpi.period}</p>
      <div className="grid grid-cols-2 gap-4">
        <TextField label={kpi.unit ? `Result (${kpi.unit})` : "Result"} name="value" type="number" step="any" required />
        <TextField label="Date" name="measured_on" type="date" max={day} defaultValue={day} required />
      </div>
      <TextArea label="Where the figure comes from" name="source" rows={2} minLength={2} maxLength={500} required hint="So that others can check it. Results aren't changed later. Record a new one to correct a mistake." />
    </FormDialog>
  );
}

function ResultsDialog({ kpi, onClose }: { kpi: KpiStatus; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const [page, setPage] = useState(1);
  const results = useQuery(kpiResultsQuery(workspace.id, { kpi_id: kpi.kpi_id, owner_id: kpi.owner_id, page, page_size: 20 }));
  return (
    <Dialog title={`Results: ${kpi.name}`} onClose={onClose}>
      <QueryState query={results}>
        {(data) => (
          <>
            <ul className="divide-line divide-y text-sm">
              {data.items.map((result) => (
                <li key={result.id} className="py-3">
                  <p className="flex justify-between gap-3"><span>{formatDay(result.measured_on)}</span><strong className="tabular-nums">{figure(result.value, kpi.unit)}</strong></p>
                  <p className="text-muted wrap-break-word">{result.source} · recorded by {result.recorded_by_name}, {formatDateTime(result.created_at, workspace.timezone)}</p>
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

const RECORD_PLACES = { task: "tasks", approval: "approvals", run: "work", other: "" } as const;
const JUDGED: Partial<Record<Measure["code"], [good: string, bad: string]>> = {
  on_time_rate: ["On time", "Late"], first_time_rate: ["Accepted first time", "Sent back"], rework_rate: ["No rework", "Rework"], failure_rate: ["Succeeded", "Failed"],
};

function Records({ measure, scope, onClose }: { measure: Measure; scope: Scope; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [problems, setProblems] = useState(false);
  const judged = JUDGED[measure.code];
  const records = useQuery(performanceRecordsQuery(workspace.id, { ...scope, measure: measure.code, q: q || undefined, problems_only: problems, page, page_size: 20 }));
  const value = (record: PerformanceRecord) => (record.value === null ? undefined : record.unit === "times sent back" ? (record.value > 0 ? `Sent back ${record.value}×` : undefined) : figure(record.value, record.unit));
  return (
    <Dialog title={`Records: ${measure.name}`} onClose={onClose}>
      <SearchField label="Search records" value={q} onSearch={(next) => { setQ(next); setPage(1); }} />
      {judged && <Checkbox label={`Only: ${judged[1].toLowerCase()}`} checked={problems} onChange={(e) => { setProblems(e.target.checked); setPage(1); }} />}
      <QueryState query={records}>
        {(data) => data.items.length === 0 ? <EmptyState title="Nothing matches" /> : (
          <>
            <ul className="divide-line divide-y text-sm">
              {data.items.map((record, index) => (
                <li key={record.id || index} className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1 py-3">
                  <div className="min-w-0 flex-1 basis-52">
                    <p className="font-medium wrap-break-word">{record.id && RECORD_PLACES[record.type] ? <Link href={`/w/${workspace.id}/${RECORD_PLACES[record.type]}/${record.id}`} className="underline underline-offset-4">{record.title}</Link> : record.title}</p>
                    <p className="text-muted wrap-break-word">{[record.who, record.department_name, formatDateTime(record.at, workspace.timezone)].filter(Boolean).join(" · ")}</p>
                  </div>
                  <p className="flex items-center gap-2">{value(record)}{judged && record.good !== null && <Badge tone={record.good ? "good" : "bad"}>{judged[record.good ? 0 : 1]}</Badge>}</p>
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
