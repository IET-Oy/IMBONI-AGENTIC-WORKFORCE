"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Evidence } from "@/components/evidence";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, EmptyState, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { QueryState } from "@ui/query-state";
import { Pagination } from "@ui/pagination";
import { SearchField } from "@ui/search-field";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type Proposed } from "@/lib/api/client";
import { decisionsQuery, workspaceKey } from "@/lib/api/queries";
import { PRIORITIES, PROGRESS } from "@/lib/daily";
import { useDepartmentOptions } from "@/lib/options";

const link = "text-brand font-medium underline underline-offset-4";
const ENDED: Proposed["state"][] = ["done", "stopped", "rejected"];

const SHOWN = [["open", "Open"], ["waiting", "To decide"], ["working", "Being carried out"], ["ended", "Ended"], ["all", "All"]] as const;
const PRIORITY_OPTIONS = Object.entries(PRIORITIES).map(([value, { text }]) => ({ value, label: text }));

/** Every recommendation of the executive reports, and what became of it. */
export function Decisions() {
  const { workspace } = useWorkspace();
  return (
    <>
      <nav aria-label="Weekly reports" className="mb-2"><Link href={`/w/${workspace.id}/weekly`} className={`${buttonClass("quiet")} -ml-4`}>Weekly reports</Link></nav>
      <PageHeader title="Decisions" description="What the weekly executive reports recommended, what you decided and what came of it." />
      <Recommendations />
    </>
  );
}

/** Also in the reporting centre. The filters live in the address. */
export function Recommendations() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const one = url.get("recommendation") || undefined;
  const show = SHOWN.find(([key]) => key === url.get("show"))?.[0] ?? "open";
  const departments = useDepartmentOptions();
  const priority = (["high", "medium", "low"] as const).find((p) => p === url.get("priority"));
  const filtered = Boolean(priority || url.get("department") || url.get("q"));
  const found = useQuery(decisionsQuery(workspace.id, one ? { show: "all", recommendation_id: one } : {
    show, priority, department_id: url.get("department") || undefined, q: url.get("q") || undefined, page: url.page, page_size: 20,
  }));
  return (
    <>
      {one ? <div className="mb-4"><Button variant="secondary" onClick={() => url.set({ recommendation: undefined, show: "all" })}>Show all recommendations</Button></div> : (
        <>
          <Segmented label="Which decisions" value={show} options={SHOWN} onChange={(key) => url.set({ show: key === "open" ? undefined : key })} />
          <div className="glass-plate mb-4 grid gap-3 rounded-xl p-4 sm:grid-cols-3">
            <SearchField label="Search recommendations" value={url.get("q")} onSearch={(q) => url.set({ q })} />
            <SelectField label="Responsible department" placeholder="All" options={departments} value={url.get("department")} onChange={(e) => url.set({ department: e.target.value })} />
            <SelectField label="Priority" placeholder="All" options={PRIORITY_OPTIONS} value={priority ?? ""} onChange={(e) => url.set({ priority: e.target.value })} />
          </div>
        </>
      )}
      <QueryState query={found}>
        {({ items, total }) => items.length === 0
          ? <Card><EmptyState title={filtered ? "Nothing matches" : show === "open" ? "Nothing is open" : "No recommendations here"}>They come with the Weekly Executive Report.</EmptyState></Card>
          : (
            <>
              <ul className="space-y-4">{items.map((item) => <ProposalCard key={item.id} one={item} dated />)}</ul>
              {total > items.length && <div className="glass-plate mt-4 rounded-xl"><Pagination page={url.page} pageSize={20} total={total} onChange={(page) => url.set({ page })} /></div>}
            </>
          )}
      </QueryState>
    </>
  );
}

const Detail = ({ name, children }: { name: string; children: ReactNode }) => (
  <div className="min-w-0"><dt className="text-muted">{name}</dt><dd className="font-medium wrap-break-word">{children}</dd></div>
);

type Dialog = "approved" | "rejected" | "analysis" | "assign" | "finish";

export function ProposalCard({ one, dated = false }: { one: Proposed; dated?: boolean }) {
  const { workspace, open } = useWorkspace();
  const [dialog, setDialog] = useState<Dialog>();
  const state = PROGRESS[one.state];
  const Title = dated ? "h2" : "h3";
  const undecided = one.state === "waiting" || one.state === "analysis";
  const act = one.can_decide && open && !ENDED.includes(one.state);
  const loose = one.status === "approved" && !one.task_id && !one.project_id;
  const button = (kind: Dialog, text: string, variant?: "secondary") => <Button variant={variant} aria-label={`${text}: ${one.action}`} onClick={() => setDialog(kind)}>{text}</Button>;
  return (
    <li id={`decision-${one.id}`} className="glass-card min-w-0 scroll-mt-6 rounded-xl border p-5 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <Title className="min-w-0 flex-1 basis-60 text-base font-bold wrap-break-word">{one.action}</Title>
        <span className="flex flex-wrap gap-2"><Badge tone={PRIORITIES[one.priority].tone}>{PRIORITIES[one.priority].text}</Badge><Badge tone={state.tone}>{state.text}</Badge></span>
      </div>
      {dated && <p className="mt-1"><Link href={`/w/${workspace.id}/weekly?week=${one.round_id}`} className={`${link} italic`}>From the week to {formatDay(one.report_date)}</Link></p>}
      <p className="mt-2 wrap-break-word">{one.reason}</p>
      <div className="mt-1"><Evidence refs={one.refs} known={new Map(one.evidence.map((f) => [f.ref, f]))} sources={[]} /></div>
      {one.assumptions.length > 0 && (
        <div className="mt-2"><p className="font-medium">Assumed, not shown by any record</p><ul className="list-disc pl-5">{one.assumptions.map((words) => <li key={words} className="wrap-break-word">{words}</li>)}</ul></div>
      )}
      <dl className="mt-3 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Detail name="Responsible">{one.department_name}{one.agent_name && `, ${one.agent_name} (AI)`}</Detail>
        <Detail name="Expected benefit">{one.benefit}</Detail>
        <Detail name={one.due_on ? "Deadline" : "Suggested by"}>{formatDay(one.due_on ?? one.suggested_due)}</Detail>
        <Detail name="Your approval">{one.needs_approval ? "Required" : "Not required"}</Detail>
      </dl>
      <p className="text-muted mt-3">Weight {one.score} of 15: urgency {one.urgency}, money {one.financial}, daily work {one.operational}, company objectives {one.objectives}.</p>
      {(one.decided_at || one.task_id || one.project_id || one.analysis_task_id) && (
        <div className="border-line mt-3 space-y-1 border-t pt-3">
          {one.decided_at && <p>Decided by {one.decided_by_name}, {formatDateTime(one.decided_at, workspace.timezone)}{one.note && <>: <em>{one.note}</em></>}</p>}
          <p className="flex flex-wrap gap-x-4">
            {one.project_id && <Link href={`/w/${workspace.id}/projects/${one.project_id}`} className={link}>Open the project ({one.tasks_done} of {one.tasks} tasks done)</Link>}
            {one.task_id && <Link href={`/w/${workspace.id}/tasks/${one.task_id}`} className={link}>Open the {one.project_id ? "first " : ""}task</Link>}
            {one.analysis_task_id && <Link href={`/w/${workspace.id}/tasks/${one.analysis_task_id}`} className={link}>{one.analysis_done ? "Read the analysis" : "Open the analysis"}</Link>}
          </p>
          {one.finished_note && <p>Closed with: <em>{one.finished_note}</em></p>}
        </div>
      )}
      {one.updates.length > 0 && (
        <div className="border-line mt-3 border-t pt-3">
          <p className="font-medium">Reported since</p>
          <ul className="mt-1 space-y-2">
            {one.updates.map((update) => (
              <li key={update.report_id}>
                <p className="flex flex-wrap items-center gap-2"><Link href={`/w/${workspace.id}/weekly/${update.report_id}`} className={link}>{update.department_name}, week to {formatDay(update.report_date)}</Link><Badge tone={PROGRESS[update.state].tone}>{PROGRESS[update.state].text}</Badge></p>
                <p className="wrap-break-word whitespace-pre-line">{update.text}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
      {act && (
        <div className="mt-4 flex flex-wrap gap-2 print:hidden">
          {undecided && <>{button("approved", "Approve")}{button("rejected", "Reject", "secondary")}{button("analysis", "Ask for analysis", "secondary")}</>}
          {button("assign", one.task_id || one.project_id ? "Change the deadline" : "Assign", "secondary")}
          {loose && button("finish", "Close", "secondary")}
        </div>
      )}
      {dialog === "assign" ? <AssignDialog one={one} onClose={() => setDialog(undefined)} />
        : dialog === "finish" ? <FinishDialog one={one} onClose={() => setDialog(undefined)} />
          : dialog && <DecideDialog one={one} decision={dialog} onClose={() => setDialog(undefined)} />}
    </li>
  );
}

const TEXTS = {
  approved: { title: "Approve the recommendation", submit: "Approve", done: "Approved" },
  rejected: { title: "Reject the recommendation", submit: "Reject", done: "Rejected" },
  analysis: { title: "Ask for more analysis", submit: "Ask", done: "The analysis was asked for" },
} as const;

function DecideDialog({ one, decision, onClose }: { one: Proposed; decision: keyof typeof TEXTS; onClose: () => void }) {
  const { workspace, can } = useWorkspace();
  const refresh = workspaceKey(workspace.id);
  const [work, setWork] = useState<"task" | "project" | "none">(can("tasks.create") ? "task" : "none");
  const yes = decision === "approved";
  const makes = yes ? work !== "none" : decision === "analysis";
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/weekly-reports/recommendations/{recommendation_id}/decision", {
      params: { path: { workspace_id: workspace.id, recommendation_id: one.id } },
      body: {
        decision, note: values.text("note"), work: yes ? work : "none", project_name: yes && work === "project" ? values.text("project_name") : "",
        due_on: decision === "rejected" ? null : values.id("due_on"), start: makes && values.checked("start"),
      },
    })),
    message: TEXTS[decision].done, refresh, onDone: onClose,
  });
  const soon = one.due_on ?? (one.suggested_due >= new Date().toISOString().slice(0, 10) ? one.suggested_due : "");
  return (
    <FormDialog title={TEXTS[decision].title} submit={TEXTS[decision].submit} tone={decision === "rejected" ? "danger" : undefined} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="wrap-break-word">{one.action}</p>
      {yes && (
        <SelectField
          label="What follows" value={work} onChange={(e) => setWork(e.target.value as typeof work)}
          options={[...(can("tasks.create") ? [{ value: "task", label: `A task for ${one.agent_name ?? one.department_name}` }] : []), ...(can("tasks.create") && can("tasks.manage") ? [{ value: "project", label: "A project with its first task" }] : []), { value: "none", label: "Only note the decision" }]}
        />
      )}
      {yes && work === "project" && <TextField label="Name of the project" name="project_name" required maxLength={120} defaultValue={one.action.slice(0, 120)} />}
      <TextArea label={decision === "analysis" ? "What do you want to know?" : "Note"} name="note" maxLength={1000} required={decision === "analysis"} />
      {decision !== "rejected" && <TextField label="Deadline" name="due_on" type="date" defaultValue={yes ? soon : ""} />}
      {makes && one.agent_name && can("executions.start") && <Checkbox label={`${one.agent_name} starts at once`} name="start" defaultChecked={decision === "analysis"} hint="Sensitive steps in that work still ask for their own approval." />}
    </FormDialog>
  );
}

function AssignDialog({ one, onClose }: { one: Proposed; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const departments = useDepartmentOptions({ id: one.department_id, name: one.department_name });
  const started = Boolean(one.task_id ?? one.project_id);
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/weekly-reports/recommendations/{recommendation_id}", {
      params: { path: { workspace_id: workspace.id, recommendation_id: one.id } },
      body: { department_id: started ? one.department_id! : values.text("department_id"), due_on: values.id("due_on") },
    })),
    message: "Saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title={started ? "Change the deadline" : "Assign the recommendation"} submit="Save" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="wrap-break-word">{one.action}</p>
      {!started && <SelectField key={departments.length} label="Department" name="department_id" required options={departments} defaultValue={one.department_id ?? ""} />}
      <TextField label="Deadline" name="due_on" type="date" defaultValue={one.due_on ?? ""} hint={started ? "Its task and project get the same deadline." : undefined} />
    </FormDialog>
  );
}

function FinishDialog({ one, onClose }: { one: Proposed; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/weekly-reports/recommendations/{recommendation_id}/finish", {
      params: { path: { workspace_id: workspace.id, recommendation_id: one.id } }, body: { note: values.text("note") },
    })),
    message: "Closed", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Close the recommendation" submit="Close it" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="wrap-break-word">{one.action}</p>
      <TextArea label="What came of it?" name="note" required maxLength={1000} />
    </FormDialog>
  );
}
