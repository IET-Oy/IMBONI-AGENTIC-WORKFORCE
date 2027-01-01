"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Pencil, Play, Plus } from "lucide-react";
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { MissingDocuments } from "@/components/document-requests";
import { RunStatus } from "@/components/ai-bits";
import { Progress } from "@/components/projects";
import { StartWork } from "@/components/runs";
import { canStartWork, TaskDialog, TaskStatus, useTaskStatus } from "@/components/tasks";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { api, unwrap, type AuditEntry, type TaskDetail, type TaskLink } from "@/lib/api/client";
import { documentsQuery, isLive, runsQuery, taskQuery, workspaceKey } from "@/lib/api/queries";
import { uploadDocument } from "@/lib/documents";
import { changes, describe, words } from "@/lib/labels";

export function TaskPage({ taskId }: { taskId: string }) {
  const { workspace } = useWorkspace();
  const task = useQuery(taskQuery(workspace.id, taskId));
  return (
    <>
      <Link href={`/w/${workspace.id}/tasks`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All tasks</Link>
      <QueryState query={task}>{(data) => <TaskView key={data.id} task={data} />}</QueryState>
    </>
  );
}

const Section = ({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) => (
  <Card className="p-5">
    <div className="mb-3 flex flex-wrap items-center justify-between gap-2"><h2 className="font-semibold">{title}</h2>{action}</div>
    {children}
  </Card>
);

function TaskView({ task }: { task: TaskDetail }) {
  const { workspace, can, open } = useWorkspace();
  const [dialog, setDialog] = useState<"edit" | "subtask" | "start" | "file" | "progress">();
  const status = useTaskStatus(task.id);
  const close = () => setDialog(undefined);
  const talked = task.comments.length > 0;
  const finished = task.status === "done" || task.status === "cancelled";
  const facts: [string, ReactNode][] = [
    ["Assigned to", <>{task.assignee_name ?? "Nobody yet"}{task.assignee_agent_id && " (AI)"}</>],
    ["Department", task.department_name ?? "Whole company"],
    ["Project", task.project_id ? <Link className="text-brand underline underline-offset-4" href={`/w/${workspace.id}/tasks?view=all&project=${task.project_id}`}>{task.project_name}</Link> : "None"],
    ["Priority", words(task.priority)],
    ["Due", <>{task.due_on ? formatDay(task.due_on) : "No date"} {task.is_overdue && <Badge tone="bad">Overdue</Badge>}</>],
    ["Approval", task.requires_approval ? "Someone has to approve the result" : "Not needed"],
    ["Created by", task.created_by_agent_name ? `${task.created_by_agent_name} (AI) for ${task.created_by_name}` : task.created_by_name],
    ["Created", formatDateTime(task.created_at, workspace.timezone)],
  ];
  return (
    <>
      <PageHeader
        title={task.title}
        description={task.parent_task_id && <>Part of <Link className="text-brand underline underline-offset-4" href={`/w/${workspace.id}/tasks/${task.parent_task_id}`}>{task.parent_title}</Link></>}
        action={(
          <div className="flex flex-wrap items-center gap-2 text-sm">
            {task.assignee_agent_id && can("executions.start") && open && canStartWork(task) && <Button variant="secondary" onClick={() => setDialog("start")}><Play aria-hidden className="size-4" /> Start work</Button>}
            {task.can_edit && open && <Button variant="secondary" onClick={() => setDialog("edit")}><Pencil aria-hidden className="size-4" /> Edit</Button>}
            <TaskStatus task={task} change={status} />
          </div>
        )}
      />
      <div className="mb-6 space-y-3 empty:hidden">
        {status.error && <Notice tone="error">{status.error.message}</Notice>}
        {task.status === "in_review" && task.approval_id && (
          <Notice tone="warn">Waiting for someone to approve the result. {can("approvals.read") && <Link href={`/w/${workspace.id}/approvals/${task.approval_id}`} className="font-semibold underline underline-offset-4">Open the approval</Link>}</Notice>
        )}
        {task.escalated_at && !finished && <Notice tone="warn">This is late and was passed on to the manager on {formatDateTime(task.escalated_at, workspace.timezone)}.</Notice>}
        {task.workflow_run_id && <Notice>This is a step of a workflow. <Link href={`/w/${workspace.id}/workflows/runs/${task.workflow_run_id}`} className="font-semibold underline underline-offset-4">See the run</Link></Notice>}
        {task.initiative_id && <Notice>This belongs to a request to the Chief of Staff. <Link href={`/w/${workspace.id}/chief/${task.initiative_id}`} className="font-semibold underline underline-offset-4">See the request</Link></Notice>}
      </div>
      <div className="grid gap-6 lg:grid-cols-[3fr_2fr] lg:items-start">
        <div className="min-w-0 space-y-6">
          {(task.description || !talked) && (
            <Section title="Description">
              <p className="text-sm wrap-break-word whitespace-pre-line">{task.description || <span className="text-muted">No description.</span>}</p>
            </Section>
          )}
          <MissingDocuments taskId={task.id} />
          {talked && <Comments task={task} />}
          <Links task={task} onSubtask={task.can_edit && open && !finished ? () => setDialog("subtask") : undefined} />
          <Files task={task} onAdd={task.can_set_status && open && can("documents.read") ? () => setDialog("file") : undefined} />
          {!talked && <Comments task={task} />}
        </div>
        <div className="min-w-0 space-y-6">
          <Section title="Progress" action={task.can_set_status && open && !finished && !task.subtasks && <Button variant="quiet" onClick={() => setDialog("progress")}>Change progress</Button>}>
            <Progress label="Progress of this task" value={task.progress} />
            {task.subtasks > 0 && <p className="text-muted mt-2 text-sm">Counted from its {task.subtasks === 1 ? "one subtask" : `${task.subtasks} subtasks`}.</p>}
          </Section>
          <Section title="Details">
            <dl className="space-y-3 text-sm">{facts.map(([name, value]) => <div key={name}><dt className="text-muted">{name}</dt><dd className="wrap-break-word">{value}</dd></div>)}</dl>
            {task.assignee_agent_id && <Link href={`/w/${workspace.id}/work?task=${task.id}`} className={`${buttonClass("quiet")} mt-3 -ml-4`}>AI work on this task</Link>}
          </Section>
          <Section title="History">
            <ul className="space-y-3 text-sm">
              {task.history.map((entry, index) => (
                <li key={index}>
                  <p className="wrap-break-word"><strong className="font-medium">{entry.actor_label}</strong> {describe({ ...entry, target_label: "" } as unknown as AuditEntry)}</p>
                  {changes(entry as unknown as AuditEntry).map((line) => <p key={line} className="text-muted wrap-break-word">{line}</p>)}
                  <p className="text-muted">{formatDateTime(entry.created_at, workspace.timezone)}</p>
                </li>
              ))}
            </ul>
          </Section>
        </div>
      </div>
      {dialog === "edit" && <TaskDialog task={task} onClose={close} />}
      {dialog === "subtask" && <TaskDialog start={{ parent_task_id: task.id, project_id: task.project_id, department_id: task.department_id }} onClose={close} />}
      {dialog === "start" && <StartWork task={task} onClose={close} />}
      {dialog === "file" && <AddFile task={task} onClose={close} />}
      {dialog === "progress" && <SetProgress task={task} onClose={close} />}
    </>
  );
}

function Links({ task, onSubtask }: { task: TaskDetail; onSubtask?: () => void }) {
  const { workspace } = useWorkspace();
  const groups: [string, TaskLink[]][] = [["Subtasks", task.subtask_list], ["Waits for", task.waits_for], ["Others wait for this", task.needed_by]];
  const shown = groups.filter(([, links]) => links.length > 0);
  return (
    <Section title="Related tasks" action={onSubtask && <Button variant="quiet" onClick={onSubtask}><Plus aria-hidden className="size-4" /> Add subtask</Button>}>
      {shown.length === 0 && <p className="text-muted text-sm">No subtasks, and it doesn&apos;t wait for anything.</p>}
      <div className="space-y-4">
        {shown.map(([name, links]) => (
          <div key={name}>
            <h3 className="text-muted text-sm">{name}</h3>
            <ul className="divide-line divide-y text-sm">
              {links.map((link) => (
                <li key={link.id} className="flex items-center justify-between gap-3 py-2">
                  <Link href={`/w/${workspace.id}/tasks/${link.id}`} className="min-w-0 py-1 font-medium wrap-break-word underline-offset-4 hover:underline">{link.title}</Link>
                  <Badge tone={link.status === "done" ? "good" : "neutral"}>{words(link.status)}</Badge>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Section>
  );
}

function Files({ task, onAdd }: { task: TaskDetail; onAdd?: () => void }) {
  const { workspace, open } = useWorkspace();
  const remove = useSave({
    save: (document_id: string) => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/tasks/{task_id}/documents/{document_id}", {
      params: { path: { workspace_id: workspace.id, task_id: task.id, document_id } },
    })),
    message: "Removed from the task. The document itself is still under Documents.", refresh: workspaceKey(workspace.id),
  });
  if (!task.documents) return null;
  return (
    <Section title="Files and results" action={onAdd && <Button variant="quiet" onClick={onAdd}><Plus aria-hidden className="size-4" /> Add file</Button>}>
      {remove.error && <Notice tone="error">{remove.error.message}</Notice>}
      {task.documents.length === 0 ? <p className="text-muted text-sm">Nothing here yet.</p> : (
        <ul className="divide-line divide-y text-sm">
          {task.documents.map((file) => (
            <li key={file.document_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
              <FileText aria-hidden className="text-muted size-4 shrink-0" />
              <div className="min-w-0 flex-1"><Link href={`/w/${workspace.id}/documents/${file.document_id}`} className="font-medium wrap-break-word underline-offset-4 hover:underline">{file.name}</Link><p className="text-muted">Added by {file.added_by_name}</p></div>
              <Badge tone={file.kind === "deliverable" ? "good" : "neutral"}>{file.kind === "deliverable" ? "Result" : "Attachment"}</Badge>
              {task.can_set_status && open && <Button variant="quiet" aria-label={`Remove ${file.name}`} disabled={remove.isPending} onClick={() => remove.mutate(file.document_id)}>Remove</Button>}
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function AddFile({ task, onClose }: { task: TaskDetail; onClose: () => void }) {
  const { workspace, can } = useWorkspace();
  const files = useQuery(documentsQuery(workspace.id, { page_size: 100 }));
  const save = useSave({
    save: async (form: FormData) => {
      let document_id = String(form.get("document_id") ?? "");
      const file = form.get("file");
      if (file instanceof File && file.size > 0) {
        document_id = (await uploadDocument(workspace.id, file, { department_id: task.department_id, origin: "task" })).id;
      }
      if (!document_id) throw new Error("Choose a document or a new file.");
      return unwrap(api.POST("/v1/workspaces/{workspace_id}/tasks/{task_id}/documents", {
        params: { path: { workspace_id: workspace.id, task_id: task.id } }, body: { document_id, kind: form.get("kind") as "attachment" | "deliverable" },
      }));
    },
    message: "File added", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Add a file" submit="Add file" saving={save} onSubmit={(_, form) => save.mutate(form)} onClose={onClose}>
      <SelectField label="What is it?" name="kind" options={[{ value: "attachment", label: "Attachment, to work with" }, { value: "deliverable", label: "Result of the work" }]} hint="An AI employee that does this task may search its files" />
      <SelectField label="Choose a document" name="document_id" placeholder="None" options={(files.data?.items ?? []).map((f) => ({ value: f.id, label: f.name }))} />
      {can("documents.upload") && <TextField label="Or upload a new one" name="file" type="file" hint="It belongs to this task only. You can add it to the library later." />}
    </FormDialog>
  );
}

function SetProgress({ task, onClose }: { task: TaskDetail; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/tasks/{task_id}/progress", {
      params: { path: { workspace_id: workspace.id, task_id: task.id } }, body: { progress: values.number("progress") },
    })),
    message: "Progress saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Change progress" submit="Save progress" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="Progress in percent" name="progress" type="number" min={0} max={100} step={1} defaultValue={task.progress} required />
    </FormDialog>
  );
}

const asks = (event: Event) => event instanceof SubmitEvent && event.submitter instanceof HTMLButtonElement && event.submitter.value === "ask";

/** The newest AI work on the task. When it ends, the task is read again, with the answer. */
function useAgentRun(task: TaskDetail) {
  const { workspace, can } = useWorkspace();
  const client = useQueryClient();
  const runs = useQuery({ ...runsQuery(workspace.id, { task_id: task.id, page_size: 1 }), enabled: Boolean(task.assignee_agent_id) && can("agents.read") });
  const run = runs.data?.items[0];
  const ended = run && !isLive(run.status) ? run.id : undefined;
  useEffect(() => {
    if (ended) void client.invalidateQueries({ queryKey: taskQuery(workspace.id, task.id).queryKey });
  }, [client, ended, workspace.id, task.id]);
  return run;
}

export function Comments({ task }: { task: TaskDetail }) {
  const { workspace, can, open } = useWorkspace();
  const run = useAgentRun(task);
  const working = run && isLive(run.status);
  const canAsk = Boolean(task.assignee_agent_id) && !task.initiative_id && !task.workflow_run_id && can("executions.start") && open;
  const [answering, setAnswering] = useState<TaskDetail["comments"][number]>();
  const [body, setBody] = useState("");
  const save = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/tasks/{task_id}/comments", {
      params: { path: { workspace_id: workspace.id, task_id: task.id } }, body: { body, reply_to_id: answering?.id },
    })),
    message: "Comment added", refresh: workspaceKey(workspace.id), onDone: () => { setBody(""); setAnswering(undefined); },
  });
  const ask = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/tasks/{task_id}/ask", {
      params: { path: { workspace_id: workspace.id, task_id: task.id } }, body: { message: body },
    })),
    message: `${task.assignee_name} is working on an answer`, refresh: workspaceKey(workspace.id), onDone: () => { setBody(""); setAnswering(undefined); },
  });
  const ids = new Set(task.comments.map((c) => c.id));
  const threads = task.comments.filter((c) => !c.reply_to_id || !ids.has(c.reply_to_id));
  const show = (comment: TaskDetail["comments"][number]) => (
    <>
      <p className="text-muted">{comment.author_name}, {formatDateTime(comment.created_at, workspace.timezone)}</p>
      <p className="wrap-break-word whitespace-pre-line">{comment.body}</p>
    </>
  );
  return (
    <Section title="Conversation">
      {task.comments.length === 0 && <p className="text-muted text-sm">Nothing written yet.</p>}
      <ul className="space-y-4 text-sm">
        {threads.map((comment) => (
          <li key={comment.id}>
            {show(comment)}
            <ul className="border-line mt-2 space-y-3 border-l-2 pl-4 empty:hidden">
              {task.comments.filter((c) => c.reply_to_id === comment.id).map((reply) => <li key={reply.id}>{show(reply)}</li>)}
            </ul>
            {task.can_comment && open && <Button variant="quiet" className="-ml-4" aria-label={`Reply to ${comment.author_name}`} onClick={() => setAnswering(comment)}>Reply</Button>}
          </li>
        ))}
      </ul>
      {working && (
        <p role="status" className="mt-4 flex flex-wrap items-center gap-2 text-sm">
          <Link href={`/w/${workspace.id}/work/${run.id}`} className="inline-block min-h-6 underline underline-offset-4">{run.agent_name} is on it</Link> <RunStatus run={run} />
        </p>
      )}
      {task.can_comment && open && (
        <form className="mt-4 space-y-3" onSubmit={(event) => { event.preventDefault(); (asks(event.nativeEvent) ? ask : save).mutate(); }}>
          {(save.error ?? ask.error) && <Notice tone="error">{(save.error ?? ask.error)?.message}</Notice>}
          <TextArea label={answering ? `Reply to ${answering.author_name}` : "New comment"} value={body} onChange={(e) => setBody(e.target.value)} maxLength={5000} required hint={task.assignee_agent_id ? "The AI employee reads the comments when it starts, or answers here if you ask" : undefined} />
          <div className="flex flex-wrap gap-2">
            {canAsk && !answering && <Button type="submit" value="ask" busy={ask.isPending} disabled={working}>Ask {task.assignee_name}</Button>}
            <Button type="submit" variant={canAsk && !answering ? "secondary" : "primary"} busy={save.isPending}>Add comment</Button>
            {answering && <Button variant="secondary" onClick={() => setAnswering(undefined)}>Don&apos;t reply</Button>}
          </div>
        </form>
      )}
    </Section>
  );
}
