"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { DayChart } from "@ui/day-chart";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, PageHeader } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { money } from "@/lib/ai";
import { api, unwrap, type Workflow, type WorkflowOverview, type WorkflowRun, type WorkflowSummary } from "@/lib/api/client";
import { workflowOverviewQuery, workflowRunsQuery, workflowsQuery, workspaceKey } from "@/lib/api/queries";
import { useDepartmentOptions } from "@/lib/options";
import { duration, RUN_LOOK, STARTED_BY } from "@/lib/workflow";

const PAGE_SIZE = 20;
const TABS = [["workflows", "Workflows"], ["runs", "Runs"], ["overview", "Overview"]] as const;
const LISTS = [["current", "In use"], ["draft", "Drafts"], ["active", "Active"], ["inactive", "Switched off"], ["archived", "Archived"]] as const;
export const RUN_VIEWS = [["all", "All"], ["live", "Going on"], ["waiting", "Waiting for a person"], ["paused", "Paused"], ["succeeded", "Finished"], ["failed", "Failed"], ["cancelled", "Stopped"]] as const;

export const WORKFLOW_LOOK = {
  draft: { label: "Draft", tone: "neutral" }, active: { label: "Active", tone: "good" }, inactive: { label: "Switched off", tone: "warn" }, archived: { label: "Archived", tone: "neutral" },
} as const;
export const TRIGGER_TEXT = { start: "Started by hand", schedule: "Runs on a schedule", event: "Runs when something happens" } as const;

export function Workflows() {
  const { can, open } = useWorkspace();
  const url = useUrlState();
  const [adding, setAdding] = useState(false);
  const tabs = can("workflows.read") ? TABS : TABS.slice(0, 1);
  const tab = tabs.find(([key]) => key === url.get("tab"))?.[0] ?? "workflows";
  return (
    <>
      <PageHeader
        title="Workflows" description="Steps that people and AI employees go through the same way each time."
        action={can("workflows.manage") && open && <Button onClick={() => setAdding(true)}><Plus aria-hidden className="size-4" /> New workflow</Button>}
      />
      {tabs.length > 1 && <div><Segmented label="Part" value={tab} options={tabs} onChange={(next) => url.set({ tab: next === "workflows" ? "" : next, view: "", q: "", days: "" })} /></div>}
      {tab === "workflows" && <WorkflowList />}
      {tab === "runs" && <Runs />}
      {tab === "overview" && <Overview />}
      {adding && <SettingsDialog onClose={() => setAdding(false)} />}
    </>
  );
}

function WorkflowList() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const view = LISTS.find(([key]) => key === url.get("view"))?.[0] ?? "current";
  const workflows = useQuery(workflowsQuery(workspace.id, { status: view === "current" ? undefined : view, q: url.get("q") || undefined, page: url.page, page_size: PAGE_SIZE }));
  return (
    <>
      <div className="glass-plate mb-4 rounded-xl p-4 grid gap-4 sm:max-w-2xl sm:grid-cols-2">
        <SearchField label="Search workflows" value={url.get("q")} onSearch={(q) => url.set({ q })} />
        <SelectField label="Show" options={LISTS.map(([value, label]) => ({ value, label }))} value={view} onChange={(e) => url.set({ view: e.target.value === "current" ? "" : e.target.value })} />
      </div>
      <Card>
        <QueryState query={workflows}>
          {(data) => data.items.length === 0 ? <EmptyState title="No workflows here">A workflow repeats the same steps for you, by hand, on a schedule or when something happens.</EmptyState> : (
            <>
              <ul className="divide-line divide-y">{data.items.map((item) => <WorkflowRow key={item.id} item={item} />)}</ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
    </>
  );
}

function WorkflowRow({ item }: { item: WorkflowSummary }) {
  const { workspace } = useWorkspace();
  const facts = [
    item.trigger && TRIGGER_TEXT[item.trigger], item.department_name ?? "Whole company",
    item.next_due_at && `next ${formatDateTime(item.next_due_at, workspace.timezone)}`,
    item.runs > 0 && `${item.runs} ${item.runs === 1 ? "run" : "runs"}`, item.failed_runs > 0 && `${item.failed_runs} failed`,
  ];
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
      <div className="min-w-0 flex-1 basis-60">
        <Link href={`/w/${workspace.id}/workflows/${item.id}`} className="inline-block min-h-8 font-medium wrap-break-word underline-offset-4 hover:underline">{item.name}</Link>
        <p className="text-muted wrap-break-word">{facts.filter(Boolean).join(" · ")}</p>
      </div>
      {item.live_runs > 0 && <Badge tone="warn">{item.live_runs} going on</Badge>}
      <Badge tone={WORKFLOW_LOOK[item.status].tone}>{WORKFLOW_LOOK[item.status].label}</Badge>
    </li>
  );
}

export function RunLine({ run, named = true }: { run: WorkflowRun; named?: boolean }) {
  const { workspace } = useWorkspace();
  const when = formatDateTime(run.created_at, workspace.timezone);
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
      <div className="min-w-0 flex-1 basis-60">
        <Link href={`/w/${workspace.id}/workflows/runs/${run.id}`} className="inline-block min-h-8 font-medium wrap-break-word underline-offset-4 hover:underline">{named ? `${run.workflow_name}, ${when}` : when}</Link>
        <p className="text-muted wrap-break-word">
          {[`Started ${STARTED_BY[run.started_by]} for ${run.requested_by_name}`, `${run.steps_done} of ${run.steps_total} steps`, duration(run.duration_seconds), run.cost_micros > 0 && money(run.cost_micros)].filter(Boolean).join(" · ")}
        </p>
        {!run.finished_at && run.waiting_on.length > 0 && <p className="wrap-break-word">Now: {run.waiting_on.join(", ")}</p>}
        {run.status === "failed" && run.message && <p className="text-bad wrap-break-word">{run.message}</p>}
      </div>
      {run.needs_person && run.status === "running" && <Badge tone="warn">Waiting for a person</Badge>}
      <Badge tone={RUN_LOOK[run.status].tone}>{RUN_LOOK[run.status].label}</Badge>
    </li>
  );
}

export function RunList({ workflowId }: { workflowId?: string }) {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const view = RUN_VIEWS.find(([key]) => key === url.get("view"))?.[0] ?? "all";
  const runs = useQuery(workflowRunsQuery(workspace.id, { view, workflow_id: workflowId, page: url.page, page_size: PAGE_SIZE }));
  return (
    <>
      <div className="glass-plate mb-4 rounded-xl p-4 max-w-xs"><SelectField label="Show runs" options={RUN_VIEWS.map(([value, label]) => ({ value, label }))} value={view} onChange={(e) => url.set({ view: e.target.value === "all" ? "" : e.target.value })} /></div>
      <Card>
        <QueryState query={runs}>
          {(data) => data.items.length === 0 ? <EmptyState title="No runs here">Each time a workflow starts, you can follow it here.</EmptyState> : (
            <>
              <ul className="divide-line divide-y">{data.items.map((run) => <RunLine key={run.id} run={run} named={!workflowId} />)}</ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
    </>
  );
}
const Runs = () => <RunList />;

function Overview() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const days = [7, 30, 90].find((n) => String(n) === url.get("days")) ?? 30;
  const overview = useQuery(workflowOverviewQuery(workspace.id, days));
  return (
    <>
      <Segmented label="Period" value={String(days)} options={[["7", "7 days"], ["30", "30 days"], ["90", "90 days"]]} onChange={(next) => url.set({ days: next === "30" ? "" : next })} />
      <QueryState query={overview}>{(data) => <Figures data={data} />}</QueryState>
    </>
  );
}

function Tile({ label, value, note, view }: { label: string; value: ReactNode; note?: string; view?: string }) {
  const { workspace } = useWorkspace();
  return (
    <div className="glass-card rounded-xl border p-4">
      <dt className="text-muted text-sm">{label}</dt>
      <dd className="figure mt-2 text-3xl tabular-nums">{value}</dd>
      {note && <dd className="text-muted text-sm">{note}</dd>}
      {view && <dd><Link href={`/w/${workspace.id}/workflows?tab=runs&view=${view}`} className="text-brand mt-1 inline-flex min-h-8 items-center text-sm font-semibold underline underline-offset-4">See runs<span className="sr-only">: {label}</span></Link></dd>}
    </div>
  );
}

function Figures({ data }: { data: WorkflowOverview }) {
  const { workspace } = useWorkspace();
  const ended = data.succeeded + data.failed;
  return (
    <div className="space-y-6">
      <section aria-labelledby="now">
        <h2 id="now" className="mb-2 font-semibold">Now</h2>
        <dl className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Tile label="Running" value={data.running} view="live" />
          <Tile label="Waiting for a person" value={data.waiting_for_person} view="waiting" />
          <Tile label="Paused" value={data.paused} view="paused" />
          <Tile label="Active workflows" value={data.active_workflows} note={`${data.max_workflows} in your plan · ${data.runs_today} of ${data.max_runs_per_day} runs used today`} />
        </dl>
      </section>
      <section aria-labelledby="period">
        <h2 id="period" className="mb-2 font-semibold">Started in the last {data.days} days</h2>
        <dl className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Tile label="Finished" value={data.succeeded} note={ended ? `${Math.round((100 * data.succeeded) / ended)}% of those that finished or failed` : undefined} view="succeeded" />
          <Tile label="Failed" value={data.failed} view="failed" />
          <Tile label="Average duration" value={data.average_seconds === null ? "–" : duration(data.average_seconds)} note="Of finished runs, waiting included" />
          <Tile label="AI cost" value={money(data.cost_micros)} note="Estimated from list prices" />
        </dl>
      </section>
      <Card className="p-5">
        <h2 className="mb-2 font-semibold">Runs that ended, by day</h2>
        <DayChart
          days={data.by_day} caption="Runs that ended, by day"
          series={[{ label: "Finished", fill: "bg-series-1", value: (d) => d.succeeded }, { label: "Failed", fill: "bg-series-2", value: (d) => d.failed }]}
        />
      </Card>
      <Card className="p-5">
        <h2 className="font-semibold">Steps that fail most</h2>
        {data.failing_steps.length === 0 ? <p className="text-muted mt-2 text-sm">No step ended as failed. Steps that worked at a later try don&apos;t count.</p> : (
          <ul className="divide-line mt-2 divide-y text-sm">
            {data.failing_steps.map((step) => (
              <li key={`${step.workflow_id}${step.step_name}`} className="flex flex-wrap items-start justify-between gap-2 py-3">
                <div className="min-w-0 flex-1 basis-60">
                  <Link href={`/w/${workspace.id}/workflows/${step.workflow_id}?tab=runs&view=failed`} className="inline-block min-h-6 font-medium wrap-break-word underline-offset-4 hover:underline">{step.workflow_name}: {step.step_name}</Link>
                  {step.last_error && <p className="text-muted wrap-break-word">{step.last_error}</p>}
                </div>
                <Badge tone="bad">{step.failures} {step.failures === 1 ? "time" : "times"}</Badge>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <p className="text-muted text-sm">As of {formatDateTime(data.as_of, workspace.timezone)}.</p>
    </div>
  );
}

export function SettingsDialog({ workflow, onClose }: { workflow?: Workflow; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const router = useRouter();
  const departments = useDepartmentOptions(workflow && { id: workflow.department_id, name: workflow.department_name });
  const [department, setDepartment] = useState(workflow?.department_id ?? "");
  const save = useSave({
    save: async (values: FormValues) => {
      const settings = {
        name: values.text("name"), description: values.text("description"), department_id: values.id("department_id"),
        run_hours: values.number("run_hours"), budget_micros: Math.round(values.number("budget") * 1_000_000),
      };
      if (workflow) {
        return unwrap(api.PUT("/v1/workspaces/{workspace_id}/workflows/{workflow_id}", { params: { path: { workspace_id: workspace.id, workflow_id: workflow.id } }, body: { ...settings, graph: workflow.draft, revision: workflow.revision } }));
      }
      return unwrap(api.POST("/v1/workspaces/{workspace_id}/workflows", { params: { path: { workspace_id: workspace.id } }, body: settings }));
    },
    message: workflow ? "Settings saved" : "Workflow created", refresh: workspaceKey(workspace.id),
    onDone: (saved) => { onClose(); if (!workflow) router.push(`/w/${workspace.id}/workflows/${saved.id}?tab=builder`); },
  });
  return (
    <FormDialog title={workflow ? "Workflow settings" : "New workflow"} submit={workflow ? "Save settings" : "Create workflow"} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="Name" name="name" defaultValue={workflow?.name} minLength={2} maxLength={120} required />
      <TextArea label="Description" name="description" defaultValue={workflow?.description} maxLength={1000} />
      <SelectField label="Department" name="department_id" placeholder="Whole company" options={departments} value={department} onChange={(e) => setDepartment(e.target.value)} />
      <TextField label="Hours a run may take" name="run_hours" type="number" min={1} max={2160} defaultValue={workflow?.run_hours ?? 168} required hint="A run that takes longer stops as failed" />
      <TextField label="AI spending limit for each run (US$)" name="budget" type="number" min={0.01} max={1000} step={0.01} defaultValue={(workflow?.budget_micros ?? 5_000_000) / 1_000_000} required />
    </FormDialog>
  );
}
