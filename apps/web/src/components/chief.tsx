"use client";
import { useQuery } from "@tanstack/react-query";
import { Pencil, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { DocumentChoices } from "@/components/agent-fields";
import { Simulated } from "@/components/ai-bits";
import { InitiativeStatus, IssueRow, MessageRow, ReportBody } from "@/components/collaboration";
import { Portrait } from "@/components/portrait";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay, today } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { money, toMicros } from "@/lib/ai";
import { api, unwrap, type ChiefOverview, type ChiefSettings, type InitiativeSummary, type Objective } from "@/lib/api/client";
import {
  chiefQuery, collaborationQuery, executiveReportsQuery, initiativesQuery, issuesQuery, objectivesQuery, playbooksQuery, workspaceKey,
} from "@/lib/api/queries";
import { words } from "@/lib/labels";
import { useAgentOptions } from "@/lib/options";

const PAGE_SIZE = 20;
const TABS = [["requests", "Requests"], ["issues", "Issues"], ["reports", "Reports"], ["delegation", "Delegation"], ["objectives", "Objectives"], ["settings", "Settings"]] as const;
const VIEWS = [["all", "All"], ["waiting", "For you to act on"], ["active", "In progress"], ["finished", "Finished"]] as const;
export const link = "text-brand inline-block min-h-6 font-semibold underline underline-offset-4";

export function ChiefOfStaff() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const overview = useQuery(chiefQuery(workspace.id));
  const tab = TABS.find(([key]) => key === url.get("tab"))?.[0] ?? "requests";
  return (
    <>
      <PageHeader
        title="Chief of Staff"
        description="Say what you want to reach. The Chief of Staff plans the work, coordinates the departments and reports back to you."
      />
      <QueryState query={overview}>{(data) => <Ask overview={data} />}</QueryState>
      <div className="mt-8">
        <Segmented label="Section" value={tab} options={TABS} onChange={(next) => url.set({ tab: next === "requests" ? "" : next, view: "" })} />
        {tab === "requests" && <Requests />}
        {tab === "issues" && <Issues />}
        {tab === "reports" && <Reports />}
        {tab === "delegation" && <Delegation />}
        {tab === "objectives" && <Objectives />}
        {tab === "settings" && <QueryState query={overview}>{(data) => <Settings overview={data} />}</QueryState>}
      </div>
    </>
  );
}

function Ask({ overview }: { overview: ChiefOverview }) {
  const { workspace, can, open } = useWorkspace();
  const router = useRouter();
  const { data: playbooks = [] } = useQuery(playbooksQuery(workspace.id));
  const [playbook, setPlaybook] = useState("");
  const [documents, setDocuments] = useState<string[]>([]);
  const chosen = playbooks.find((p) => p.code === playbook);
  const { chief } = overview;
  const save = useSave({
    save: (form: FormData) => unwrap(api.POST("/v1/workspaces/{workspace_id}/initiatives", {
      params: { path: { workspace_id: workspace.id } },
      body: {
        instruction: String(form.get("instruction")).trim(), due_on: String(form.get("due_on") ?? "") || null,
        document_ids: documents, playbook: playbook || null,
        budget_micros: form.get("budget") ? toMicros(Number(form.get("budget"))) : null,
      },
    })),
    message: "Your request is with the Chief of Staff", refresh: workspaceKey(workspace.id),
    onDone: (saved) => router.push(`/w/${workspace.id}/chief/${saved.id}`),
  });
  const facts = [
    [overview.waiting_for_you, "waiting for you"], [overview.active, "in progress"], [overview.open_issues, "open issues"], [overview.late_items, "late"],
  ] as const;
  const mayAsk = can("executions.start") && can("tasks.create") && open;
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[2fr_1fr]">
      <Card className="min-w-0 p-4 sm:p-5">
        {overview.problem ? (
          <Notice tone="warn">
            {overview.problem}{" "}
            {(!chief || chief.status !== "active") && <Link href={`/w/${workspace.id}/agents`} className="font-semibold underline underline-offset-4">Open AI employees</Link>}
          </Notice>
        ) : !mayAsk ? <p className="text-muted text-sm">Your role can&apos;t start AI work.</p> : (
          <form className="space-y-4" onSubmit={(event) => { event.preventDefault(); save.mutate(new FormData(event.currentTarget)); }}>
            {save.error && <Notice tone="error">{save.error.message}</Notice>}
            <TextArea label={`What should ${chief!.name} take care of?`} name="instruction" rows={4} maxLength={5000} minLength={2} required placeholder={chosen?.ask} hint={chosen?.ask} />
            <details>
              <summary className="text-brand flex min-h-11 items-center text-sm font-semibold">Deadline, files and usual steps</summary>
              <div className="mt-2 space-y-4">
                <SelectField
                  label="Usual steps" placeholder="Let the Chief of Staff decide" value={playbook} onChange={(e) => setPlaybook(e.target.value)}
                  options={playbooks.map((p) => ({ value: p.code, label: p.name }))} hint={chosen?.description}
                />
                <div className="grid gap-4 sm:grid-cols-2">
                  <TextField label="Ready by (optional)" name="due_on" type="date" min={today(workspace.timezone)} />
                  <TextField label="Spending limit in US dollars" name="budget" type="number" min={0.01} step={0.01} placeholder={String(overview.settings.budget_micros / 1e6)} hint="For all AI work on this request" />
                </div>
                <DocumentChoices value={documents} onChange={setDocuments} hint="Only for this request. The plan says who gets which file." />
              </div>
            </details>
            <Button type="submit" busy={save.isPending}>Ask {chief!.name}</Button>
          </form>
        )}
      </Card>
      <Card className="min-w-0 p-4 text-sm sm:p-5">
        {chief && (
          <div className="mb-4 flex items-center gap-3">
            <Portrait id={chief.portrait_id} name={chief.name} />
            <div className="min-w-0">
              <Link href={`/w/${workspace.id}/agents/${chief.id}`} className={`${link} wrap-break-word`}>{chief.name}</Link>
              <p className="text-muted">{chief.team_size === 1 ? "1 active colleague" : `${chief.team_size} active colleagues`}</p>
            </div>
          </div>
        )}
        <dl className="grid grid-cols-2 gap-3">
          {facts.map(([count, label]) => <div key={label} className="flex flex-col-reverse"><dt className="text-muted">{label}</dt><dd className="figure text-3xl tabular-nums">{count}</dd></div>)}
        </dl>
        <p className="text-muted mt-4">As of {formatDateTime(overview.as_of, workspace.timezone)}</p>
        <p className="mt-3">You don&apos;t have to go through the Chief of Staff. <Link href={`/w/${workspace.id}/tasks`} className={link}>Give a department a task directly</Link></p>
      </Card>
    </div>
  );
}

function Requests() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const view = VIEWS.find(([key]) => key === url.get("view"))?.[0] ?? "all";
  const found = useQuery(initiativesQuery(workspace.id, { view, page: url.page, page_size: PAGE_SIZE }));
  return (
    <>
      <div className="glass-plate mb-4 rounded-xl p-4 max-w-xs"><SelectField label="Show" options={VIEWS.map(([value, label]) => ({ value, label }))} value={view} onChange={(e) => url.set({ view: e.target.value === "all" ? "" : e.target.value })} /></div>
      <Card>
        <QueryState query={found}>
          {(data) => data.items.length === 0 ? <EmptyState title="No requests here">What you ask the Chief of Staff appears here, with its progress.</EmptyState> : (
            <>
              <ul className="divide-line divide-y">{data.items.map((item) => <RequestRow key={item.id} item={item} />)}</ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
    </>
  );
}

function RequestRow({ item }: { item: InitiativeSummary }) {
  const { workspace } = useWorkspace();
  const details = [
    `${item.chief_name} for ${item.requested_by_name}`, item.items_total > 0 && `${item.items_finished} of ${item.items_total} parts ended`,
    item.open_issues > 0 && `${item.open_issues} open ${item.open_issues === 1 ? "issue" : "issues"}`, item.due_on && `due ${formatDay(item.due_on)}`, `about ${money(item.cost_micros)}`,
  ].filter(Boolean).join(" · ");
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
      <div className="min-w-0 flex-1 basis-60">
        <Link href={`/w/${workspace.id}/chief/${item.id}`} className="inline-block min-h-6 font-medium wrap-break-word underline-offset-4 hover:underline">{item.title}</Link>
        <p className="text-muted wrap-break-word">{details}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {(item.is_overdue || item.items_late > 0) && <Badge tone="bad">Late</Badge>}
        {item.simulated && <Simulated />}
        <InitiativeStatus of={item} />
      </div>
    </li>
  );
}

/** A card with pages of something. */
function Listing<T extends { id: string }>({ query, empty, children }: { query: ReturnType<typeof useQuery<{ items: T[]; total: number }, Error>>; empty: ReactNode; children: (item: T) => ReactNode }) {
  const url = useUrlState();
  return (
    <Card>
      <QueryState query={query}>
        {(data) => data.items.length === 0 ? empty : (
          <>
            <ul className="divide-line divide-y px-4">{data.items.map(children)}</ul>
            <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
          </>
        )}
      </QueryState>
    </Card>
  );
}

function Issues() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const status = url.get("view") === "resolved" ? "resolved" : "open";
  const issues = useQuery(issuesQuery(workspace.id, { status, page: url.page, page_size: PAGE_SIZE }));
  return (
    <>
      <div className="glass-plate mb-4 rounded-xl p-4 max-w-xs"><SelectField label="Show" options={[{ value: "open", label: "Unresolved" }, { value: "resolved", label: "Resolved" }]} value={status} onChange={(e) => url.set({ view: e.target.value === "open" ? "" : e.target.value })} /></div>
      <Listing query={issues} empty={<EmptyState title={status === "open" ? "Nothing unresolved" : "Nothing here yet"}>Questions, delays, risks and contradictions between departments appear here.</EmptyState>}>
        {(issue) => <IssueRow key={issue.id} issue={issue} linked />}
      </Listing>
    </>
  );
}

function Reports() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const reports = useQuery(executiveReportsQuery(workspace.id, { page: url.page, page_size: PAGE_SIZE }));
  return (
    <Listing query={reports} empty={<EmptyState title="No executive reports yet">When all work on a request has ended, the Chief of Staff writes one.</EmptyState>}>
      {(report) => (
        <li key={report.id} className="py-3 text-sm">
          <details>
            <summary className="flex min-h-11 flex-wrap items-center gap-2 font-medium"><span className="min-w-0 wrap-break-word">{report.body.headline}</span></summary>
            <div className="mt-2"><ReportBody report={report} /></div>
          </details>
          <p className="text-muted">{formatDateTime(report.created_at, workspace.timezone)} · <Link href={`/w/${workspace.id}/chief/${report.initiative_id}`} className={link}>{report.initiative_title}</Link></p>
        </li>
      )}
    </Listing>
  );
}

function Delegation() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const agents = useAgentOptions();
  const messages = useQuery(collaborationQuery(workspace.id, { agent_id: url.get("agent") || undefined, page: url.page, page_size: PAGE_SIZE }));
  return (
    <>
      <div className="glass-plate mb-4 rounded-xl p-4 max-w-md"><SelectField label="AI employee" placeholder="All AI employees" options={agents} value={url.get("agent")} onChange={(e) => url.set({ agent: e.target.value })} /></div>
      <Listing query={messages} empty={<EmptyState title="Nothing passed on yet">Every message between AI employees is kept here: who asked whom for what, and what came back.</EmptyState>}>
        {(message) => <MessageRow key={message.id} message={message} linked />}
      </Listing>
    </>
  );
}

const PRIORITIES = ["high", "normal", "low"].map((value) => ({ value, label: words(value) }));
const STATES = ["active", "achieved", "dropped"].map((value) => ({ value, label: words(value) }));

function Objectives() {
  const { workspace, can, open } = useWorkspace();
  const objectives = useQuery(objectivesQuery(workspace.id));
  const [editing, setEditing] = useState<Objective | "new">();
  const editable = can("workspace.update") && open;
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-muted text-sm">The Chief of Staff reads the active ones before it plans.</p>
        {editable && <Button onClick={() => setEditing("new")}><Plus aria-hidden className="size-4" /> Add objective</Button>}
      </div>
      <Card>
        <QueryState query={objectives}>
          {(data) => data.length === 0 ? <EmptyState title="No objectives yet">Say what the company wants to reach, so plans serve it.</EmptyState> : (
            <ul className="divide-line divide-y">
              {data.map((objective) => (
                <li key={objective.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
                  <div className="min-w-0 flex-1 basis-60">
                    <p className="font-medium wrap-break-word">{objective.title}</p>
                    {objective.details && <p className="wrap-break-word whitespace-pre-wrap">{objective.details}</p>}
                    <p className="text-muted">{words(objective.priority)} priority{objective.due_on && ` · by ${formatDay(objective.due_on)}`}</p>
                  </div>
                  <Badge tone={objective.status === "dropped" ? "neutral" : "good"}>{words(objective.status)}</Badge>
                  {editable && <Button variant="quiet" aria-label={`Edit ${objective.title}`} onClick={() => setEditing(objective)}><Pencil aria-hidden className="size-4" /> Edit</Button>}
                </li>
              ))}
            </ul>
          )}
        </QueryState>
      </Card>
      {editing && <ObjectiveDialog objective={editing === "new" ? undefined : editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}

function ObjectiveDialog({ objective, onClose }: { objective?: Objective; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => {
      const body = {
        title: values.text("title"), details: values.text("details"), due_on: values.id("due_on"),
        priority: values.text("priority") as Objective["priority"], status: (values.text("status") || "active") as Objective["status"],
      };
      return unwrap(objective
        ? api.PUT("/v1/workspaces/{workspace_id}/objectives/{objective_id}", { params: { path: { workspace_id: workspace.id, objective_id: objective.id } }, body })
        : api.POST("/v1/workspaces/{workspace_id}/objectives", { params: { path: { workspace_id: workspace.id } }, body }));
    },
    message: "Objective saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title={objective ? "Objective" : "New objective"} submit="Save objective" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="Objective" name="title" defaultValue={objective?.title} minLength={2} maxLength={200} required />
      <TextArea label="Details" name="details" defaultValue={objective?.details} maxLength={2000} />
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField label="Priority" name="priority" options={PRIORITIES} defaultValue={objective?.priority ?? "normal"} />
        <TextField label="By" name="due_on" type="date" defaultValue={objective?.due_on ?? ""} />
      </div>
      {objective && <SelectField label="Status" name="status" options={STATES} defaultValue={objective.status} />}
    </FormDialog>
  );
}

function Settings({ overview }: { overview: ChiefOverview }) {
  const { workspace, can, open } = useWorkspace();
  const { settings, chief } = overview;
  const [who, setWho] = useState(settings.chief_agent_id ?? "");
  const agents = useAgentOptions({ activeOnly: true, current: settings.chief_agent_id && chief ? [{ id: chief.id, name: chief.name }] : [] });
  const editable = can("ai.manage") && open;
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/chief/settings", {
      params: { path: { workspace_id: workspace.id } },
      body: {
        chief_agent_id: who || null, max_items: values.number("max_items"), max_rounds: values.number("max_rounds"),
        item_hours: values.number("item_hours"), budget_micros: toMicros(values.number("budget")),
      } satisfies ChiefSettings,
    })),
    message: "Settings saved", refresh: workspaceKey(workspace.id),
  });
  return (
    <Card className="p-4 sm:p-5">
      <form className="max-w-2xl space-y-5" onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        save.mutate({ text: (k) => String(form.get(k)), id: () => null, number: (k) => Number(form.get(k)), checked: (k) => form.has(k) });
      }}>
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <fieldset disabled={!editable} className="min-w-0 space-y-5">
          <legend className="sr-only">Settings of the Chief of Staff</legend>
          <SelectField label="Who is the Chief of Staff?" placeholder="The default Chief of Staff" options={agents} value={who} onChange={(e) => setWho(e.target.value)} hint="It can pass work to AI employees that report to it or that it works with." />
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField label="Pieces of work in one request" name="max_items" type="number" min={1} max={20} defaultValue={settings.max_items} required />
            <TextField label="Plans for one request" name="max_rounds" type="number" min={1} max={5} defaultValue={settings.max_rounds} required hint="So it can't go on planning for ever" />
            <TextField label="Hours for one piece of work" name="item_hours" type="number" min={1} max={720} defaultValue={settings.item_hours} required hint="After that it is stopped and you decide" />
            <TextField label="Spending limit in US dollars" name="budget" type="number" min={0.01} max={1000} step={0.01} defaultValue={settings.budget_micros / 1e6} required hint="For one request, estimated from list prices" />
          </div>
        </fieldset>
        {editable ? <Button type="submit" busy={save.isPending}>Save settings</Button> : <p className="text-muted text-sm">Only people who manage AI settings can change this.</p>}
        <p className="text-muted text-sm">
          You approve every plan before work starts, unless the Chief of Staff&apos;s own profile is set to work with controlled autonomy.
          It can never give anyone more freedom or approve anything itself.
        </p>
      </form>
    </Card>
  );
}
