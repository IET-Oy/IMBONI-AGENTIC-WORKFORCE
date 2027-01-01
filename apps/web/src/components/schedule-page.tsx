"use client";
import { useQuery } from "@tanstack/react-query";
import { Pause, Pencil, Play } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Fact, Facts } from "@/components/agent-page";
import { ScheduleDialog } from "@/components/schedule-dialog";
import { ScheduleRuns } from "@/components/schedules";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave } from "@ui/use-save";
import { api, unwrap, type ScheduleDetail } from "@/lib/api/client";
import { scheduleQuery, workspaceKey } from "@/lib/api/queries";
import { SCHEDULE_LOOK, setUpAt } from "@/lib/schedules";

export function SchedulePage({ scheduleId }: { scheduleId: string }) {
  const { workspace } = useWorkspace();
  const schedule = useQuery(scheduleQuery(workspace.id, scheduleId));
  return (
    <>
      <Link href={`/w/${workspace.id}/schedules`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All schedules</Link>
      <QueryState query={schedule}>{(data) => <View schedule={data} />}</QueryState>
    </>
  );
}

function View({ schedule }: { schedule: ScheduleDetail }) {
  const { workspace, open } = useWorkspace();
  const [dialog, setDialog] = useState<"edit" | "off">();
  const path = { params: { path: { workspace_id: workspace.id, schedule_id: schedule.id } } };
  const refresh = workspaceKey(workspace.id);
  const change = useSave({
    save: (status: ScheduleDetail["status"]) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/schedules/{schedule_id}/status", { ...path, body: { status } })),
    message: (_, status) => ({ active: "Schedule is active", paused: "Schedule paused", inactive: "Schedule switched off" })[status], refresh, onDone: () => setDialog(undefined),
  });
  const run = useSave({ save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/schedules/{schedule_id}/runs", path)), message: "Started. Follow it below.", refresh });
  const editable = schedule.can_edit && open;
  const { status } = schedule;
  const place = setUpAt(schedule);
  const error = change.error ?? run.error;
  return (
    <>
      <PageHeader
        title={schedule.name} description={schedule.what}
        action={(
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={SCHEDULE_LOOK[status].tone}>{SCHEDULE_LOOK[status].label}</Badge>
            {editable && <Button variant="secondary" onClick={() => setDialog("edit")}><Pencil aria-hidden className="size-4" /> Change</Button>}
            {editable && status === "active" && <Button variant="secondary" busy={change.isPending} onClick={() => change.mutate("paused")}><Pause aria-hidden className="size-4" /> Pause</Button>}
            {editable && status !== "active" && <Button busy={change.isPending} onClick={() => change.mutate("active")}><Play aria-hidden className="size-4" /> {status === "paused" ? "Resume" : "Switch on"}</Button>}
            {editable && status === "active" && <Button busy={run.isPending} onClick={() => run.mutate()}><Play aria-hidden className="size-4" /> Run now</Button>}
          </div>
        )}
      />
      {error && <div className="mb-4"><Notice tone="error">{error.message}</Notice></div>}
      {schedule.pause_reason && <div className="mb-4"><Notice tone="warn">{schedule.pause_reason}</Notice></div>}
      <div className="mb-6 grid gap-6 lg:grid-cols-2 lg:items-start">
        <Card className="p-5">
          <h2 className="mb-3 font-semibold">Plan</h2>
          <Facts>
            <Fact label="When">{schedule.when}</Fact>
            <Fact label="Next time">{schedule.next_at ? formatDateTime(schedule.next_at, workspace.timezone) : "Not planned"}</Fact>
            {schedule.agent_name && <Fact label="AI employee">{schedule.agent_name}</Fact>}
            {schedule.owner_name && <Fact label="With the rights of">{schedule.owner_name}</Fact>}
            {schedule.plan && <Fact label="If it fails">{schedule.plan.max_retries ? `Up to ${schedule.plan.max_retries} more tries` : "No more tries"}</Fact>}
            {schedule.plan?.trigger.kind === "time" && <Fact label="If the time was missed">{schedule.plan.if_missed === "run" ? "Made up for once" : "Left out"}</Fact>}
          </Facts>
          {place && <p className="mt-4 text-sm">Built in. <Link href={`/w/${workspace.id}/${place}`} className="text-brand inline-flex min-h-8 items-center font-semibold underline underline-offset-4">Change it where it is set up</Link></p>}
          {editable && status !== "inactive" && <Button variant="secondary" className="mt-4" onClick={() => setDialog("off")}>Switch off</Button>}
        </Card>
        <Card className="p-5">
          <h2 className="font-semibold">Versions</h2>
          <ul className="divide-line mt-2 max-h-80 divide-y overflow-y-auto text-sm" tabIndex={0} aria-label="Versions">
            {schedule.versions.map((v) => (
              <li key={v.number} className="py-2">
                <p className="font-medium wrap-break-word">Version {v.number} {v.number === schedule.version && <Badge tone="good">In use</Badge>}</p>
                <p className="wrap-break-word">{v.when}. {v.what}.</p>
                <p className="text-muted wrap-break-word italic">{v.created_by_name ?? "Imboni"}, {formatDateTime(v.created_at, workspace.timezone)}</p>
              </li>
            ))}
          </ul>
        </Card>
      </div>
      <h2 className="sr-only">Executions</h2>
      <ScheduleRuns scheduleId={schedule.id} />
      {dialog === "edit" && <ScheduleDialog schedule={schedule} onClose={() => setDialog(undefined)} />}
      {dialog === "off" && (
        <FormDialog title={`Switch off ${schedule.name}?`} submit="Switch off" tone="danger" saving={change} onSubmit={() => change.mutate("inactive")} onClose={() => setDialog(undefined)}>
          <p className="text-sm">It no longer runs. Its versions and executions stay, and you can switch it on again.</p>
        </FormDialog>
      )}
    </>
  );
}
