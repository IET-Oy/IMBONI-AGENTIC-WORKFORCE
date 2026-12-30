"use client";
import { useQuery } from "@tanstack/react-query";
import { Pause, Play, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Fact, Facts } from "@/components/agent-page";
import { Simulated, Values } from "@/components/ai-bits";
import { ICONS, WorkflowCanvas } from "@/components/workflow-canvas";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave } from "@ui/use-save";
import { money } from "@/lib/ai";
import { api, unwrap, type WorkflowRunDetail, type WorkflowStep } from "@/lib/api/client";
import { workflowRunQuery, workspaceKey } from "@/lib/api/queries";
import { duration, inOrder, KINDS, RUN_LOOK, STARTED_BY, STEP_LOOK, type Kind } from "@/lib/workflow";

export function WorkflowRunPage({ runId }: { runId: string }) {
  const { workspace } = useWorkspace();
  const run = useQuery(workflowRunQuery(workspace.id, runId));
  return (
    <>
      <Link href={`/w/${workspace.id}/workflows?tab=runs`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All runs</Link>
      <QueryState query={run}>{(data) => <RunView run={data} />}</QueryState>
    </>
  );
}

function RunView({ run }: { run: WorkflowRunDetail }) {
  const { workspace, open } = useWorkspace();
  const [stopping, setStopping] = useState(false);
  const [chosen, setChosen] = useState<string>();
  const path = { params: { path: { workspace_id: workspace.id, workflow_run_id: run.id } } };
  const control = useSave({
    save: (action: "pause" | "resume" | "retry" | "cancel") => {
      if (action === "pause") return unwrap(api.POST("/v1/workspaces/{workspace_id}/workflow-runs/{workflow_run_id}/pause", path));
      if (action === "resume") return unwrap(api.POST("/v1/workspaces/{workspace_id}/workflow-runs/{workflow_run_id}/resume", path));
      if (action === "retry") return unwrap(api.POST("/v1/workspaces/{workspace_id}/workflow-runs/{workflow_run_id}/retry", path));
      return unwrap(api.POST("/v1/workspaces/{workspace_id}/workflow-runs/{workflow_run_id}/cancel", path));
    },
    message: (_, action) => ({ pause: "Paused", resume: "It goes on", retry: "It tries again from the step that failed", cancel: "The run was stopped" })[action],
    refresh: workspaceKey(workspace.id), onDone: () => setStopping(false),
  });
  const statuses = useMemo(() => new Map(run.steps.map((step) => [step.node_id, step])), [run.steps]);
  const ordered = inOrder(run.graph).flatMap((node) => statuses.get(node.id) ?? []);
  const look = RUN_LOOK[run.status];
  const simulated = run.steps.some((step) => step.simulated);
  const live = !run.finished_at;
  return (
    <>
      <PageHeader
        title={run.workflow_name}
        description={<>Version {run.version}, started {STARTED_BY[run.started_by]}{run.started_by_agent_name && ` (${run.started_by_agent_name})`} for {run.requested_by_name}</>}
        action={open && (run.can_control || run.can_retry) && (
          <div className="flex flex-wrap gap-2">
            {run.can_retry && <Button busy={control.isPending && control.variables === "retry"} onClick={() => control.mutate("retry")}><RotateCcw aria-hidden className="size-4" /> Try again</Button>}
            {run.can_control && run.status === "running" && <Button variant="secondary" busy={control.isPending && control.variables === "pause"} onClick={() => control.mutate("pause")}><Pause aria-hidden className="size-4" /> Pause</Button>}
            {run.can_control && run.status === "paused" && <Button busy={control.isPending && control.variables === "resume"} onClick={() => control.mutate("resume")}><Play aria-hidden className="size-4" /> Resume</Button>}
            {run.can_control && live && <Button variant="danger" onClick={() => setStopping(true)}>Stop</Button>}
          </div>
        )}
      />
      <div className="mb-6 space-y-3">
        <div role="status" className="flex flex-wrap gap-2">
          <Badge tone={look.tone}>{look.label}</Badge>
          {run.needs_person && run.status === "running" && <Badge tone="warn">Waiting for a person</Badge>}
          {simulated && <Simulated />}
        </div>
        {simulated && <Notice tone="warn">Test stand-ins answered in some steps, not real outside services. They are marked below.</Notice>}
        {control.error && !stopping && <Notice tone="error">{control.error.message}</Notice>}
        {run.message && <Notice tone={run.status === "failed" ? "error" : "info"}><span className="whitespace-pre-line">{run.message}</span></Notice>}
        {run.status === "paused" && <Notice tone="warn">No new step starts until someone resumes it. Work an AI employee had already begun may still finish.</Notice>}
      </div>
      <div className="grid gap-6 lg:grid-cols-[3fr_2fr] lg:items-start">
        <div className="min-w-0 space-y-6">
          <WorkflowCanvas graph={run.graph} statuses={statuses} selected={chosen} onSelect={setChosen} className="h-[50vh] min-h-80" />
          <Card className="p-5">
            <h2 className="font-semibold">Steps</h2>
            <ol className="divide-line mt-2 divide-y">{ordered.map((step) => <Step key={`${step.id}${step.node_id === chosen}`} step={step} chosen={step.node_id === chosen} />)}</ol>
          </Card>
        </div>
        <div className="min-w-0 space-y-6">
          <Card className="p-5">
            <h2 className="mb-3 font-semibold">Details</h2>
            <Facts>
              <Fact label="Started">{formatDateTime(run.created_at, workspace.timezone)}</Fact>
              <Fact label={live ? "Has to end by" : "Ended"}>{formatDateTime(run.finished_at ?? run.deadline, workspace.timezone)}</Fact>
              <Fact label="Duration">{duration(run.duration_seconds)}</Fact>
              <Fact label="Estimated AI cost">{`${money(run.cost_micros)} of at most ${money(run.budget_micros)}`}</Fact>
            </Facts>
            <Link href={`/w/${workspace.id}/workflows/${run.workflow_id}`} className={`${buttonClass("quiet")} mt-3 -ml-4`}>Open the workflow</Link>
          </Card>
          {Object.keys(run.input).length > 0 && <Card className="p-5 text-sm"><h2 className="mb-3 text-base font-semibold">What it started with</h2><Values of={run.input} /></Card>}
          <Card className="p-5">
            <h2 className="font-semibold">Log</h2>
            <ol className="mt-3 space-y-3 text-sm">
              {run.log.map((line) => (
                <li key={line.id}>
                  <p className={`wrap-break-word ${line.level === "error" ? "text-bad" : line.level === "warning" ? "text-warn" : ""}`}>{line.level !== "info" && <span className="sr-only">{line.level}: </span>}{line.message}</p>
                  <p className="text-muted">{line.origin === "person" ? "A person" : "Imboni"} · {formatDateTime(line.created_at, workspace.timezone)}</p>
                </li>
              ))}
            </ol>
          </Card>
        </div>
      </div>
      {stopping && (
        <FormDialog title="Stop this run?" submit="Stop run" tone="danger" saving={control} onSubmit={() => control.mutate("cancel")} onClose={() => setStopping(false)}>
          <p className="text-sm">What it already did stays. It can&apos;t continue afterwards, but you can start the workflow again.</p>
        </FormDialog>
      )}
    </>
  );
}

function Step({ step, chosen }: { step: WorkflowStep; chosen: boolean }) {
  const { workspace, can } = useWorkspace();
  const Icon = ICONS[step.kind as Kind];
  const link = "text-brand inline-flex min-h-8 items-center font-semibold underline underline-offset-4";
  const facts = [
    KINDS[step.kind as Kind].label, step.attempt > 1 && `attempt ${step.attempt}`,
    step.finished_at ? formatDateTime(step.finished_at, workspace.timezone) : step.wake_at && `goes on ${formatDateTime(step.wake_at, workspace.timezone)}`,
    step.cost_micros > 0 && money(step.cost_micros),
  ];
  return (
    <li className="py-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Icon aria-hidden className="text-brand size-5 shrink-0" />
        <div className="min-w-0 flex-1"><h3 className="font-medium wrap-break-word">{step.name}</h3><p className="text-muted">{facts.filter(Boolean).join(" · ")}</p></div>
        {step.simulated && <Simulated />}
        <Badge tone={STEP_LOOK[step.status].tone}>{STEP_LOOK[step.status].label}</Badge>
      </div>
      {step.error && <p className="text-bad mt-1 wrap-break-word">{step.error}</p>}
      <div className="flex flex-wrap gap-x-4">
        {step.task_id && can("tasks.read") && <Link className={link} href={`/w/${workspace.id}/tasks/${step.task_id}`}>See the task</Link>}
        {step.execution_id && can("executions.read") && <Link className={link} href={`/w/${workspace.id}/work/${step.execution_id}`}>See the AI work</Link>}
        {step.approval_id && step.status === "waiting" && can("approvals.read") && <Link className={link} href={`/w/${workspace.id}/approvals/${step.approval_id}`}>Open the approval</Link>}
      </div>
      {(step.input || step.output) && (
        <details open={chosen || undefined}>
          <summary className="text-brand flex min-h-8 items-center font-semibold">Show details<span className="sr-only"> of {step.name}</span></summary>
          <div className="mt-1 grid gap-3 md:grid-cols-2">
            {step.input && <div className="bg-sunken min-w-0 rounded-lg p-3"><p className="mb-2 font-medium">Given to the step</p><Values of={step.input} /></div>}
            {step.output && <div className="bg-sunken min-w-0 rounded-lg p-3"><p className="mb-2 font-medium">Result{["ai_agent", "delegate"].includes(step.kind) && ", written by AI"}</p><Values of={step.output} /></div>}
          </div>
        </details>
      )}
    </li>
  );
}
