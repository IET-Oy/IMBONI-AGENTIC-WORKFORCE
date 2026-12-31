"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { RunStatus, Simulated } from "@/components/ai-bits";
import { useWorkspace } from "@/components/workspace-context";
import { Card, EmptyState, PageHeader } from "@ui/feedback";
import { SelectField, TextArea } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { money } from "@/lib/ai";
import { api, unwrap, type Agent, type Run, type RunDetail, type Task } from "@/lib/api/client";
import { runsQuery, workspaceKey } from "@/lib/api/queries";
import { useAgentOptions } from "@/lib/options";

const PAGE_SIZE = 20;
const VIEWS = [["all", "All"], ["live", "In progress"], ["waiting", "Waiting"], ["finished", "Finished"], ["failed", "Failed"]] as const;

export function Runs() {
  const { workspace, can } = useWorkspace();
  const url = useUrlState();
  const agents = useAgentOptions();
  const view = VIEWS.find(([key]) => key === url.get("view"))?.[0] ?? "all";
  const runs = useQuery(runsQuery(workspace.id, {
    view, agent_id: url.get("agent") || undefined, task_id: url.get("task") || undefined, page: url.page, page_size: PAGE_SIZE,
  }));
  return (
    <>
      <PageHeader title="AI work" description={can("executions.read") ? "Everything AI employees have been asked to do." : "What you asked AI employees to do."} />
      <Segmented label="View" value={view} options={VIEWS} onChange={(next) => url.set({ view: next === "all" ? "" : next })} />
      <div className="glass-plate mb-4 max-w-md rounded-xl p-4">
        <SelectField label="AI employee" placeholder="All AI employees" options={agents} value={url.get("agent")} onChange={(e) => url.set({ agent: e.target.value })} />
      </div>
      {url.get("task") && <p className="mb-4 text-sm">Showing one task. <button type="button" className="text-brand min-h-8 font-semibold underline underline-offset-4" onClick={() => url.set({ task: "" })}>Show all</button></p>}
      <Card>
        <QueryState query={runs}>
          {(data) => data.items.length === 0 ? (
            <EmptyState title="No AI work here">Give a task to an active AI employee, then choose Start work under Tasks.</EmptyState>
          ) : (
            <>
              <ul className="divide-line divide-y">{data.items.map((run) => <RunRow key={run.id} run={run} />)}</ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
    </>
  );
}

export function RunRow({ run }: { run: Run }) {
  const { workspace } = useWorkspace();
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
      <div className="min-w-0 flex-1 basis-60">
        <Link href={`/w/${workspace.id}/work/${run.id}`} className="inline-block min-h-6 font-medium wrap-break-word underline-offset-4 hover:underline">{run.task_title}</Link>
        <p className="text-muted wrap-break-word">{run.agent_name} for {run.requested_by_name} · {formatDateTime(run.created_at, workspace.timezone)} · about {money(run.cost_micros)}</p>
        {(run.summary || run.error_message) && <p className="mt-1 line-clamp-2 wrap-break-word">{run.error_message ?? run.summary}</p>}
      </div>
      <div className="flex gap-2">{run.simulated && <Simulated />}<RunStatus run={run} /></div>
    </li>
  );
}

const CATEGORIES = [["general", "General"], ["writing", "Writing"], ["summary", "Summary"], ["analysis", "Analysis"], ["planning", "Planning"]].map(([value, label]) => ({ value: value!, label: label! }));
const COMPLEXITY = [["auto", "Decide for me"], ["simple", "Simple, on an economy model"], ["standard", "Standard"], ["complex", "Complex, on an advanced model"]].map(([value, label]) => ({ value: value!, label: label! }));

export function StartWork({ task, onClose }: { task: Task; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const router = useRouter();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/tasks/{task_id}/executions", {
      params: { path: { workspace_id: workspace.id, task_id: task.id } },
      body: {
        instruction: values.text("instruction"), category: values.text("category") as Run["category"],
        complexity: values.text("complexity") as Run["complexity"] | "auto",
      },
    })),
    message: (run: RunDetail) => `${run.agent_name} will start on “${run.task_title}”`,
    refresh: workspaceKey(workspace.id),
    onDone: (run) => { onClose(); router.push(`/w/${workspace.id}/work/${run.id}`); },
  });
  return (
    <FormDialog title={`Ask ${task.assignee_name} to start`} submit="Start work" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="text-sm wrap-break-word">{task.title}</p>
      <TextArea label="Anything to add? (optional)" name="instruction" maxLength={5000} hint="It already sees the task's title and description." />
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField label="Kind of work" name="category" options={CATEGORIES} defaultValue="general" />
        <SelectField label="Difficulty" name="complexity" options={COMPLEXITY} defaultValue="auto" hint="Only matters if its profile leaves the model open" />
      </div>
      <p className="text-muted text-sm">It works with your rights, and never more than its own profile allows. You can stop it at any time.</p>
    </FormDialog>
  );
}

/** Starts a conversation. It lives on as a task, so everything about it stays in one place. */
export function TalkDialog({ agent, onClose }: { agent: Agent; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const router = useRouter();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/agents/{agent_id}/conversations", {
      params: { path: { workspace_id: workspace.id, agent_id: agent.id } }, body: { message: values.text("message") },
    })),
    message: `${agent.display_name} is working on an answer`, refresh: workspaceKey(workspace.id),
    onDone: (run: RunDetail) => { onClose(); router.push(`/w/${workspace.id}/tasks/${run.task_id}`); },
  });
  return (
    <FormDialog title={`Talk to ${agent.display_name}`} submit="Send" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextArea label="Your message" name="message" maxLength={5000} required hint="It answers in the conversation of a new task, with your rights and never more than its own." />
    </FormDialog>
  );
}
