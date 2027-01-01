"use client";
import { useQuery } from "@tanstack/react-query";
import { Play, Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { StartWork } from "@/components/runs";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { Segmented } from "@ui/segmented";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type Task } from "@/lib/api/client";
import { tasksQuery, workspaceKey } from "@/lib/api/queries";
import { words } from "@/lib/labels";
import { useAgentOptions, useDepartmentOptions, useOpenTaskOptions, usePeopleOptions, useProjectOptions } from "@/lib/options";

const PAGE_SIZE = 20;
const VIEWS = [["active", "Active"], ["mine", "Mine"], ["overdue", "Overdue"], ["all", "All"]] as const;
const STATUSES = ["open", "in_progress", "blocked", "done", "cancelled"] as const;
const PRIORITIES = ["low", "normal", "high", "urgent"] as const;
const TONE = { open: "neutral", in_progress: "good", blocked: "bad", in_review: "warn", done: "good", cancelled: "neutral" } as const;
const options = (values: readonly string[]) => values.map((value) => ({ value, label: words(value) }));

export function Tasks() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [adding, setAdding] = useState(false);
  const projects = useProjectOptions();
  const departments = useDepartmentOptions();
  const view = VIEWS.find(([key]) => key === url.get("view"))?.[0] ?? "active";
  const tasks = useQuery(tasksQuery(workspace.id, {
    view, q: url.get("q") || undefined, department_id: url.get("department") || undefined,
    project_id: url.get("project") || undefined, page: url.page, page_size: PAGE_SIZE,
  }));
  return (
    <>
      <PageHeader
        title="Tasks" description="Work for people and AI employees."
        action={(
          <div className="flex flex-wrap gap-2">
            <Link href={`/w/${workspace.id}/projects`} className={buttonClass("secondary")}>Projects</Link>
            {can("tasks.create") && open && <Button onClick={() => setAdding(true)}><Plus aria-hidden className="size-4" /> New task</Button>}
          </div>
        )}
      />
      <Segmented label="View" value={view} options={VIEWS} onChange={(next) => url.set({ view: next === "active" ? "" : next })} />
      <div className="glass-plate mb-4 rounded-xl p-4 grid gap-3 sm:grid-cols-[2fr_1fr_1fr]">
        <SearchField label="Search tasks" value={url.get("q")} onSearch={(q) => url.set({ q })} />
        <SelectField label="Department" placeholder="All departments" options={departments} value={url.get("department")} onChange={(e) => url.set({ department: e.target.value })} />
        <SelectField label="Project" placeholder="All projects" options={projects} value={url.get("project")} onChange={(e) => url.set({ project: e.target.value })} />
      </div>
      <Card>
        <QueryState query={tasks}>
          {(data) => data.items.length === 0 ? (
            <EmptyState title="No tasks here">Try another view, or create a task.</EmptyState>
          ) : (
            <>
              <ul className="divide-line divide-y">
                {data.items.map((task) => <TaskRow key={task.id} task={task} />)}
              </ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
      {adding && <TaskDialog start={{ project_id: url.get("project") || null }} onClose={() => setAdding(false)} />}
    </>
  );
}

export function TaskRow({ task }: { task: Task }) {
  const { workspace, can, open } = useWorkspace();
  const [starting, setStarting] = useState(false);
  const change = useTaskStatus(task.id);
  const details = [
    task.department_name ?? "Whole company",
    task.assignee_name ? `for ${task.assignee_name}` : "not assigned",
    task.due_on && `due ${formatDay(task.due_on)}`,
    task.project_name,
    task.subtasks > 0 && `${task.subtasks - task.open_subtasks} of ${task.subtasks} subtasks done`,
    task.waiting_for > 0 && `waits for ${task.waiting_for} other ${task.waiting_for === 1 ? "task" : "tasks"}`,
  ].filter(Boolean).join(" · ");
  return (
    <li className="px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 basis-60">
          <Link href={`/w/${workspace.id}/tasks/${task.id}`} className="inline-block min-h-8 font-medium wrap-break-word underline-offset-4 hover:underline">{task.title}</Link>
          <p className="text-muted wrap-break-word">{details}</p>
        </div>
        {task.assignee_agent_id && (
          <div className="flex gap-1">
            {task.initiative_id && <Link href={`/w/${workspace.id}/chief/${task.initiative_id}`} aria-label={`Chief of Staff request of ${task.title}`} className={buttonClass("quiet")}>Request</Link>}
            {can("executions.start") && open && canStartWork(task) && (
              <Button variant="secondary" aria-label={`Start work on ${task.title}`} onClick={() => setStarting(true)}><Play aria-hidden className="size-4" /> Start work</Button>
            )}
            <Link href={`/w/${workspace.id}/work?task=${task.id}`} aria-label={`AI work on ${task.title}`} className={buttonClass("quiet")}>AI work</Link>
          </div>
        )}
        {task.is_overdue && <Badge tone="bad">Overdue</Badge>}
        {(task.priority === "high" || task.priority === "urgent") && <Badge tone="warn">{words(task.priority)}</Badge>}
        <TaskStatus task={task} change={change} />
      </div>
      {starting && <StartWork task={task} onClose={() => setStarting(false)} />}
      {change.error && <div className="mt-2"><Notice tone="error">{change.error.message}</Notice></div>}
    </li>
  );
}

export const canStartWork = (task: Task) => !task.initiative_id && !task.workflow_run_id && ["open", "in_progress", "blocked"].includes(task.status);

export function useTaskStatus(taskId: string) {
  const { workspace } = useWorkspace();
  return useSave({
    save: (status: Task["status"]) =>
      unwrap(api.PUT("/v1/workspaces/{workspace_id}/tasks/{task_id}/status", {
        params: { path: { workspace_id: workspace.id, task_id: taskId } }, body: { status },
      })),
    message: (saved) => (saved.status === "in_review" ? `“${saved.title}” was sent for approval` : `“${saved.title}” is now ${words(saved.status).toLowerCase()}`),
    refresh: workspaceKey(workspace.id),
  });
}

export function TaskStatus({ task, change }: { task: Task; change: ReturnType<typeof useTaskStatus> }) {
  const { open } = useWorkspace();
  if (!task.can_set_status || !open) return <Badge tone={TONE[task.status]}>{words(task.status)}</Badge>;
  return (
    <select
      aria-label={`Status of ${task.title}`} value={change.isPending ? change.variables : task.status} disabled={change.isPending}
      onChange={(e) => change.mutate(e.target.value as Task["status"])}
      className="border-control glass-control min-h-11 rounded-lg border px-3"
    >
      {/* Only Done leads to a review, so it can't be chosen by itself. */}
      {task.status === "in_review" && <option value="in_review">In review</option>}
      {options(STATUSES).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}

export function TaskDialog({ task, start, onClose }: { task?: Task; start?: Partial<Pick<Task, "project_id" | "parent_task_id" | "department_id" | "assignee_agent_id">>; onClose: () => void }) {
  const { workspace, can, open } = useWorkspace();
  const departments = useDepartmentOptions(task && { id: task.department_id ?? null, name: task.department_name });
  const people = usePeopleOptions(task && { id: task.assignee_member_id ?? null, name: task.assignee_name });
  const agents = useAgentOptions({
    activeOnly: true, current: task?.assignee_agent_id ? [{ id: task.assignee_agent_id, name: task.assignee_name ?? "Current AI employee" }] : [],
  });
  const assignees = [
    ...people.options.map((o) => ({ ...o, value: `member:${o.value}` })),
    ...agents.map((o) => ({ value: `agent:${o.value}`, label: `AI: ${o.label}` })),
  ];
  const agent = task?.assignee_agent_id ?? start?.assignee_agent_id;
  const assigned = agent ? `agent:${agent}` : task?.assignee_member_id ? `member:${task.assignee_member_id}` : "";
  // Kept here, so a choice survives when the lists finish loading.
  const [assignee, setAssignee] = useState(assigned);
  const [department, setDepartment] = useState(task?.department_id ?? start?.department_id ?? "");
  const [project, setProject] = useState(task?.project_id ?? start?.project_id ?? "");
  const [before, setBefore] = useState(task?.depends_on ?? []);
  const projects = useProjectOptions(task && { id: task.project_id ?? null, name: task.project_name });
  const others = useOpenTaskOptions(task?.id);
  const editable = open && (task ? task.can_edit : true);
  const save = useSave({
    save: (values: FormValues) => {
      const [kind, id = null] = values.text("assignee").split(":");
      const body = {
        title: values.text("title"), description: values.text("description"), due_on: values.id("due_on"),
        priority: values.text("priority") as Task["priority"], department_id: values.id("department_id"),
        assignee_member_id: kind === "member" ? id : null, assignee_agent_id: kind === "agent" ? id : null,
        project_id: values.id("project_id"), parent_task_id: task ? task.parent_task_id : start?.parent_task_id, depends_on: before,
        requires_approval: values.checked("requires_approval"),
      };
      return unwrap(task
        ? api.PUT("/v1/workspaces/{workspace_id}/tasks/{task_id}", { params: { path: { workspace_id: workspace.id, task_id: task.id } }, body })
        : api.POST("/v1/workspaces/{workspace_id}/tasks", { params: { path: { workspace_id: workspace.id } }, body }));
    },
    message: task ? "Task saved" : "Task created",
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog
      title={task ? "Task" : "New task"} submit={editable ? (task ? "Save task" : "Create task") : undefined}
      saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}
    >
      <TextField label="Title" name="title" defaultValue={task?.title} minLength={2} maxLength={200} required />
      <TextArea label="Description" name="description" defaultValue={task?.description} maxLength={5000} />
      <div className="grid grid-cols-2 gap-4">
        <SelectField label="Priority" name="priority" options={options(PRIORITIES)} defaultValue={task?.priority ?? "normal"} />
        <TextField label="Due date" name="due_on" type="date" defaultValue={task?.due_on ?? ""} />
      </div>
      <SelectField label="Department" name="department_id" placeholder="Whole company" options={departments} value={department} onChange={(e) => setDepartment(e.target.value)} />
      {(can("members.read") || assignees.length > 0) && (
        <SelectField
          label="Assign to" name="assignee" placeholder="Nobody yet" options={assignees} value={assignee} onChange={(e) => setAssignee(e.target.value)}
          hint={people.truncated ? "Shows the first 100 people" : undefined}
        />
      )}
      <SelectField label="Project" name="project_id" placeholder="No project" options={projects} value={project} onChange={(e) => setProject(e.target.value)} />
      <div className="space-y-2">
        <SelectField
          label="Has to wait for" placeholder={before.length ? "Add another task" : "Nothing"} options={others.filter((o) => !before.includes(o.value))} value=""
          onChange={(e) => e.target.value && setBefore([...before, e.target.value])}
        />
        <ul className="space-y-1 text-sm">
          {before.map((id) => {
            const title = others.find((o) => o.value === id)?.label ?? "A task that has ended";
            return (
              <li key={id} className="bg-sunken flex items-center justify-between gap-2 rounded-lg pl-3">
                <span className="min-w-0 wrap-break-word">{title}</span>
                <Button variant="quiet" aria-label={`Don't wait for ${title}`} onClick={() => setBefore(before.filter((other) => other !== id))}>Remove</Button>
              </li>
            );
          })}
        </ul>
      </div>
      <Checkbox label="Someone has to approve the result" name="requires_approval" defaultChecked={task?.requires_approval} hint="It only counts as done after that. Nobody can approve their own work." />
      {task && <p className="text-muted text-sm">Created by {task.created_by_agent_name ? `${task.created_by_agent_name} (AI) for ${task.created_by_name}` : task.created_by_name}</p>}
    </FormDialog>
  );
}
