"use client";
import { useQuery } from "@tanstack/react-query";
import { Pencil, Play, Save } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Fact, Facts } from "@/components/agent-page";
import { useDraft, WorkflowBuilder } from "@/components/workflow-builder";
import { WorkflowCanvas } from "@/components/workflow-canvas";
import { RunList, SettingsDialog, TRIGGER_TEXT, WORKFLOW_LOOK } from "@/components/workflows";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { money } from "@/lib/ai";
import { api, unwrap, type Workflow } from "@/lib/api/client";
import { workflowQuery, workspaceKey } from "@/lib/api/queries";

const TABS = [["about", "Overview"], ["builder", "Builder"], ["runs", "Runs"]] as const;
type Version = Workflow["versions"][number];
type Dialog = { kind: "settings" | "start" | "version" | "off" | "archive" } | { kind: "activate" | "look"; version: Version };

export function WorkflowPage({ workflowId }: { workflowId: string }) {
  const { workspace } = useWorkspace();
  const workflow = useQuery(workflowQuery(workspace.id, workflowId));
  return (
    <>
      <Link href={`/w/${workspace.id}/workflows`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All workflows</Link>
      <QueryState query={workflow}>{(data) => <WorkflowView key={data.id} workflow={data} />}</QueryState>
    </>
  );
}

function WorkflowView({ workflow }: { workflow: Workflow }) {
  const { can, open } = useWorkspace();
  const url = useUrlState();
  const [dialog, setDialog] = useState<Dialog>();
  const close = () => setDialog(undefined);
  const tabs = TABS.filter(([key]) => (key === "builder" ? workflow.can_edit : key === "runs" ? can("workflows.read") : true));
  const tab = tabs.find(([key]) => key === url.get("tab"))?.[0] ?? "about";
  const look = WORKFLOW_LOOK[workflow.status];
  return (
    <>
      <PageHeader
        title={workflow.name}
        description={workflow.description}
        action={(
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={look.tone}>{look.label}</Badge>
            {workflow.can_edit && open && <Button variant="secondary" onClick={() => setDialog({ kind: "settings" })}><Pencil aria-hidden className="size-4" /> Settings</Button>}
            {workflow.can_start && open && <Button onClick={() => setDialog({ kind: "start" })}><Play aria-hidden className="size-4" /> Start</Button>}
          </div>
        )}
      />
      {tabs.length > 1 && <Segmented label="Part" value={tab} options={tabs} onChange={(next) => url.set({ tab: next === "about" ? "" : next, view: "" })} />}
      {tab === "about" && <About workflow={workflow} onOpen={setDialog} />}
      {tab === "builder" && <Builder workflow={workflow} onSaveVersion={() => setDialog({ kind: "version" })} />}
      {tab === "runs" && <RunList workflowId={workflow.id} />}
      {dialog?.kind === "settings" && <SettingsDialog workflow={workflow} onClose={close} />}
      {dialog?.kind === "start" && <StartDialog workflow={workflow} onClose={close} />}
      {dialog?.kind === "version" && <VersionDialog workflow={workflow} onSaved={(version) => setDialog(workflow.problems.length ? undefined : { kind: "activate", version })} onClose={close} />}
      {dialog?.kind === "activate" && <ActivateDialog workflow={workflow} version={dialog.version} onClose={close} />}
      {(dialog?.kind === "off" || dialog?.kind === "archive") && <OffDialog workflow={workflow} archive={dialog.kind === "archive"} onClose={close} />}
      {dialog?.kind === "look" && (
        <FormDialog title={`Version ${dialog.version.number}`} submit="Close" saving={{ isPending: false, error: null }} onSubmit={close} onClose={close}>
          <WorkflowCanvas graph={dialog.version.graph} onSelect={() => undefined} className="h-96" />
        </FormDialog>
      )}
    </>
  );
}

function About({ workflow, onOpen }: { workflow: Workflow; onOpen: (dialog: Dialog) => void }) {
  const { workspace, open } = useWorkspace();
  const active = workflow.versions.find((v) => v.is_active);
  const shown = active?.graph ?? workflow.draft;
  const editable = workflow.can_edit && open;
  return (
    <div className="grid gap-6 lg:grid-cols-[3fr_2fr] lg:items-start">
      <div className="min-w-0 space-y-6">
        <section>
          <h2 className="mb-2 font-semibold">{active ? `Version ${active.number}, in use` : "Draft"}</h2>
          <WorkflowCanvas key={active?.id ?? workflow.revision} graph={shown} onSelect={() => undefined} className="h-[50vh] min-h-80" />
        </section>
        {workflow.starts.length > 0 && (
          <Card className="p-5">
            <h2 className="font-semibold">Schedule and events</h2>
            <ul className="divide-line mt-2 divide-y text-sm">
              {workflow.starts.map((start, index) => (
                <li key={index} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <div className="min-w-0"><p>{formatDateTime(start.due_at, workspace.timezone)}, by {start.kind === "schedule" ? "schedule" : "event"}</p>{start.reason && <p className="text-muted wrap-break-word">{start.reason}</p>}</div>
                  {start.run_id ? <Link className="text-brand inline-flex min-h-8 items-center font-semibold underline underline-offset-4" href={`/w/${workspace.id}/workflows/runs/${start.run_id}`}>See the run</Link>
                    : <Badge tone={start.status === "skipped" ? "warn" : "neutral"}>{start.status === "skipped" ? "Skipped" : "Planned"}</Badge>}
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>
      <div className="min-w-0 space-y-6">
        <Card className="p-5">
          <h2 className="mb-3 font-semibold">Details</h2>
          <Facts>
            <Fact label="How it starts">{workflow.trigger ? TRIGGER_TEXT[workflow.trigger] : "Not active yet"}</Fact>
            {workflow.next_due_at && <Fact label="Next start">{formatDateTime(workflow.next_due_at, workspace.timezone)}</Fact>}
            <Fact label="Department">{workflow.department_name ?? "Whole company"}</Fact>
            {workflow.activated_by_name && <Fact label="Activated by">{workflow.activated_by_name}. By schedule or event, it runs with this person&apos;s rights.</Fact>}
            <Fact label="Limits for each run">{`${workflow.run_hours} hours, ${money(workflow.budget_micros)} for AI`}</Fact>
          </Facts>
          {editable && (
            <div className="mt-4 flex flex-wrap gap-2">
              {workflow.status === "active" && <Button variant="secondary" onClick={() => onOpen({ kind: "off" })}>Switch off</Button>}
              {workflow.status !== "archived" && <Button variant="secondary" onClick={() => onOpen({ kind: "archive" })}>Archive</Button>}
            </div>
          )}
        </Card>
        <Card className="p-5">
          <h2 className="font-semibold">Versions</h2>
          {workflow.versions.length === 0 ? <p className="text-muted mt-2 text-sm">None yet. Save the draft as a version in the builder, then activate it.</p> : (
            <ul className="divide-line mt-2 divide-y text-sm">
              {workflow.versions.map((version) => (
                <li key={version.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <div className="min-w-0 flex-1 basis-40">
                    <p className="font-medium">Version {version.number} {version.is_active && <Badge tone="good">In use</Badge>}</p>
                    <p className="text-muted wrap-break-word">{version.note && `${version.note} · `}{version.created_by_name}, {formatDateTime(version.created_at, workspace.timezone)}</p>
                  </div>
                  <div className="flex">
                    <Button variant="quiet" aria-label={`Look at version ${version.number}`} onClick={() => onOpen({ kind: "look", version })}>Look</Button>
                    {editable && !version.is_active && <Button variant="quiet" aria-label={`Activate version ${version.number}`} onClick={() => onOpen({ kind: "activate", version })}>Activate</Button>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}

function Builder({ workflow, onSaveVersion }: { workflow: Workflow; onSaveVersion: () => void }) {
  const { workspace, open } = useWorkspace();
  const draft = useDraft(workflow.draft);
  const [saved, setSaved] = useState({ graph: workflow.draft, revision: workflow.revision });
  const dirty = draft.graph !== saved.graph;
  const save = useSave({
    save: (graph: Workflow["draft"]) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/workflows/{workflow_id}", {
      params: { path: { workspace_id: workspace.id, workflow_id: workflow.id } },
      body: { name: workflow.name, description: workflow.description, department_id: workflow.department_id, run_hours: workflow.run_hours, budget_micros: workflow.budget_micros, graph, revision: saved.revision },
    })).then((result) => ({ result, graph })),
    message: "Draft saved", refresh: workspaceKey(workspace.id), onDone: ({ result, graph }) => setSaved({ graph, revision: result.revision }),
  });
  // The settings are saved apart from the drawing. They move the revision on, but not the draft.
  const newer = workflow.revision > saved.revision;
  const sameDrawing = JSON.stringify(workflow.draft) === JSON.stringify(saved.graph);
  if (newer && sameDrawing) setSaved({ graph: saved.graph, revision: workflow.revision });
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  if (!open) return <Notice>This company is closed, so nothing can be changed.</Notice>;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p role="status" className="text-muted text-sm">
          {dirty ? "You have changes that aren't saved." : workflow.has_changes ? "Saved as a draft. Save a version to be able to activate it." : "This is the same as the newest version."}
        </p>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" busy={save.isPending} disabled={!dirty} onClick={() => save.mutate(draft.graph)}><Save aria-hidden className="size-4" /> Save draft</Button>
          <Button disabled={dirty || !workflow.has_changes} onClick={onSaveVersion}>Save version</Button>
        </div>
      </div>
      {save.error && <Notice tone="error">{save.error.message}</Notice>}
      {newer && !sameDrawing && !save.isPending && <Notice tone="warn">Someone else changed this workflow. Reload the page to work on the newest draft.</Notice>}
      <WorkflowBuilder draft={draft} />
    </div>
  );
}

const at = (workspace_id: string, workflow_id: string) => ({ params: { path: { workspace_id, workflow_id } } });

function VersionDialog({ workflow, onSaved, onClose }: { workflow: Workflow; onSaved: (version: Version) => void; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/workflows/{workflow_id}/versions", { ...at(workspace.id, workflow.id), body: { revision: workflow.revision, note: values.text("note") } })),
    message: "Version saved", refresh: workspaceKey(workspace.id),
    onDone: (saved) => onSaved(saved.versions.reduce((a, b) => (b.number > a.number ? b : a))),
  });
  return (
    <FormDialog title="Save a version" submit="Save version" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="text-sm">A version never changes. Runs that are going on keep the version they started with.</p>
      <TextArea label="What changed (optional)" name="note" maxLength={300} />
    </FormDialog>
  );
}

function ActivateDialog({ workflow, version, onClose }: { workflow: Workflow; version: Version; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/workflows/{workflow_id}/activate", { ...at(workspace.id, workflow.id), body: { version_id: version.id } })),
    message: `Version ${version.number} is active`, refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  const trigger = version.graph.nodes.find((n) => ["start", "schedule", "event"].includes(n.type))?.type;
  return (
    <FormDialog title={`Activate version ${version.number}?`} submit="Activate" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm">
        {trigger === "start" ? "People who may run workflows can start it from now on." : "From now on it starts by itself, with your rights and in your name. If you leave the company, it stops starting."}
      </p>
    </FormDialog>
  );
}

function OffDialog({ workflow, archive, onClose }: { workflow: Workflow; archive: boolean; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: () => unwrap(api.PUT("/v1/workspaces/{workspace_id}/workflows/{workflow_id}/status", { ...at(workspace.id, workflow.id), body: { status: archive ? "archived" : "inactive" } })),
    message: archive ? "Workflow archived" : "Workflow switched off", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title={archive ? "Archive this workflow?" : "Switch this workflow off?"} submit={archive ? "Archive" : "Switch off"} tone="danger" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm">{archive ? "It can't start any more. Its versions and runs stay, and activating a version brings it back." : "Nothing new starts. Runs that are going on continue, unless you stop them."}</p>
    </FormDialog>
  );
}

function StartDialog({ workflow, onClose }: { workflow: Workflow; onClose: () => void }) {
  const { workspace, can } = useWorkspace();
  const router = useRouter();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/workflows/{workflow_id}/runs", {
      ...at(workspace.id, workflow.id), body: { input: Object.fromEntries(workflow.fields.map((f) => [f.key, values.text(f.key)])) },
    })),
    message: "Workflow started", refresh: workspaceKey(workspace.id),
    onDone: (run) => { onClose(); if (can("workflows.read")) router.push(`/w/${workspace.id}/workflows/runs/${run.id}`); },
  });
  return (
    <FormDialog title={`Start ${workflow.name}`} submit="Start workflow" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="text-sm">It works for you and can do only what you may do.</p>
      {workflow.fields.map((f) => <TextField key={f.key} label={f.label} name={f.key} required={f.required} maxLength={5000} />)}
    </FormDialog>
  );
}
