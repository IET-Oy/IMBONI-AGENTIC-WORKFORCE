"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { ScheduleDialog } from "@/components/schedule-dialog";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { SelectField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { useUrlState } from "@ui/use-url-state";
import type { Schedule, ScheduleRun } from "@/lib/api/client";
import { scheduleRunQuery, scheduleRunsQuery, schedulesQuery } from "@/lib/api/queries";
import { resultOf, SCHEDULE_LOOK, SCHEDULE_RUN_LOOK, SCHEDULE_STARTED, told } from "@/lib/schedules";

const PAGE_SIZE = 20;
const TABS = [["schedules", "Schedules"], ["runs", "Executions"]] as const;
const VIEWS = [["all", "All"], ["going", "Going on"], ["succeeded", "Done"], ["failed", "Failed"], ["missed", "Missed"], ["skipped", "Left out"]] as const;

export function Schedules() {
  const { workspace, can, open } = useWorkspace();
  const router = useRouter();
  const url = useUrlState();
  const schedules = useQuery(schedulesQuery(workspace.id));
  const [adding, setAdding] = useState(false);
  const tab = TABS.find(([key]) => key === url.get("tab"))?.[0] ?? "schedules";
  return (
    <>
      <PageHeader
        title="Schedules" description={`Everything that runs by itself, in the time of ${workspace.timezone.replaceAll("_", " ")}.`}
        action={can("workflows.manage") && open && <Button onClick={() => setAdding(true)}><Plus aria-hidden className="size-4" /> New schedule</Button>}
      />
      <QueryState query={schedules}>
        {({ numbers, items }) => (
          <>
            <dl className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-5">
              <Tile label="Active">{numbers.active}</Tile>
              <Tile label="Going on" view="going">{numbers.going}</Tile>
              <Tile label="Done, 30 days" view="succeeded">{numbers.succeeded}</Tile>
              <Tile label="Failed, 30 days" view="failed">{numbers.failed}</Tile>
              <Tile label="Missed, 30 days" view="missed">{numbers.missed}</Tile>
            </dl>
            <div><Segmented label="Part" value={tab} options={TABS} onChange={(next) => url.set({ tab: next === "schedules" ? "" : next, view: "" })} /></div>
            {tab === "runs" ? <ScheduleRuns /> : (
              <div className="space-y-6">
                <Group title="Your schedules" items={items.filter((s) => s.kind === "custom")} empty="Have a task, a report or a check come back by itself, or whenever something happens." />
                <Group title="Built in" note="They follow the settings of reports, requests and workflows." items={items.filter((s) => s.kind !== "custom")} />
              </div>
            )}
          </>
        )}
      </QueryState>
      {adding && <ScheduleDialog onSaved={(id) => router.push(`/w/${workspace.id}/schedules/${id}`)} onClose={() => setAdding(false)} />}
    </>
  );
}

function Tile({ label, view, children }: { label: string; view?: string; children: ReactNode }) {
  const { workspace } = useWorkspace();
  return (
    <div className="glass-card rounded-xl border p-4">
      <dt className="text-muted text-sm">{label}</dt>
      <dd className="figure mt-2 text-3xl tabular-nums">{children}</dd>
      {view && <dd><Link href={`/w/${workspace.id}/schedules?tab=runs&view=${view}`} className="text-brand mt-1 inline-flex min-h-8 items-center text-sm font-semibold underline underline-offset-4">See them<span className="sr-only">: {label}</span></Link></dd>}
    </div>
  );
}

function Group({ title, note, items, empty }: { title: string; note?: string; items: Schedule[]; empty?: string }) {
  const { workspace } = useWorkspace();
  return (
    <Card>
      <div className="px-4 pt-4"><h2 className="font-semibold">{title}</h2>{note && <p className="text-muted text-sm italic">{note}</p>}</div>
      {items.length === 0 ? <EmptyState title="None yet">{empty}</EmptyState> : (
        <ul className="divide-line mt-2 divide-y">
          {items.map((s) => (
            <li key={s.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
              <div className="min-w-0 flex-1 basis-60">
                <Link href={`/w/${workspace.id}/schedules/${s.id}`} className="inline-block min-h-8 font-medium wrap-break-word underline-offset-4 hover:underline">{s.name}</Link>
                <p className="text-muted wrap-break-word">{[s.when, s.agent_name, s.next_at && `next ${formatDateTime(s.next_at, workspace.timezone)}`].filter(Boolean).join(" · ")}</p>
                {s.pause_reason && <p className="text-bad wrap-break-word">{s.pause_reason}</p>}
              </div>
              {s.last_run && <Badge tone={SCHEDULE_RUN_LOOK[s.last_run.status].tone}>Last time: {SCHEDULE_RUN_LOOK[s.last_run.status].label.toLowerCase()}</Badge>}
              <Badge tone={SCHEDULE_LOOK[s.status].tone}>{SCHEDULE_LOOK[s.status].label}</Badge>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function ScheduleRuns({ scheduleId }: { scheduleId?: string }) {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const view = VIEWS.find(([key]) => key === url.get("view"))?.[0] ?? "all";
  const runs = useQuery(scheduleRunsQuery(workspace.id, { view, schedule_id: scheduleId, page: url.page, page_size: PAGE_SIZE }));
  const [shown, setShown] = useState<string>();
  return (
    <>
      <div className="glass-plate mb-4 max-w-xs rounded-xl p-4"><SelectField label="Show executions" options={VIEWS.map(([value, label]) => ({ value, label }))} value={view} onChange={(e) => url.set({ view: e.target.value === "all" ? "" : e.target.value })} /></div>
      <Card>
        <QueryState query={runs}>
          {(data) => data.items.length === 0 ? <EmptyState title="No executions here">Each time a schedule runs, it is written down here.</EmptyState> : (
            <>
              <ul className="divide-line divide-y">{data.items.map((run) => <RunRow key={run.id} run={run} named={!scheduleId} onShow={() => setShown(run.id)} />)}</ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
      {shown && <RunDialog id={shown} onClose={() => setShown(undefined)} />}
    </>
  );
}

function RunRow({ run, named, onShow }: { run: ScheduleRun; named: boolean; onShow: () => void }) {
  const { workspace } = useWorkspace();
  const when = formatDateTime(run.due_at, workspace.timezone);
  const result = resultOf(run);
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
      <div className="min-w-0 flex-1 basis-60">
        <p className="font-medium wrap-break-word">{named ? `${run.schedule_name}, ${when}` : when}</p>
        <p className="text-muted wrap-break-word">{[`Started ${SCHEDULE_STARTED[run.started_by]}`, run.agent_name, run.retries > 0 && `tried again ${run.retries} ${run.retries === 1 ? "time" : "times"}`, run.result].filter(Boolean).join(" · ")}</p>
        {run.error && <p className="text-bad wrap-break-word">{run.error}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-x-2">
        {result && <Link href={`/w/${workspace.id}/${result.path}`} className="text-brand inline-flex min-h-11 items-center px-2 font-semibold underline underline-offset-4">{result.label}</Link>}
        <Button variant="quiet" aria-label={`Details of ${run.schedule_name}, ${when}`} onClick={onShow}>Details</Button>
      </div>
      <Badge tone={SCHEDULE_RUN_LOOK[run.status].tone}>{SCHEDULE_RUN_LOOK[run.status].label}</Badge>
    </li>
  );
}

function RunDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const run = useQuery(scheduleRunQuery(workspace.id, id));
  const at = (iso: string | null) => (iso ? formatDateTime(iso, workspace.timezone) : "Not yet");
  return (
    <FormDialog title="Execution" saving={{ isPending: false, error: null }} onSubmit={() => undefined} onClose={onClose}>
      <QueryState query={run}>
        {(data) => (
          <div className="space-y-4 text-sm">
            <p className="text-base font-semibold wrap-break-word">{data.schedule_name} <Badge tone={SCHEDULE_RUN_LOOK[data.status].tone}>{SCHEDULE_RUN_LOOK[data.status].label}</Badge></p>
            {data.error && <Notice tone="error">{data.error}</Notice>}
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
              {([
                ["Plan", `${data.when} (version ${data.version})`], ["Does", data.what], ["AI employee", data.agent_name], ["Timezone", data.timezone],
                ["Planned for", at(data.due_at)], ["Started", at(data.started_at)], ["Ended", at(data.finished_at)], ["Tried again", data.retries === 0 ? "Not needed" : data.retries === 1 ? "Once" : `${data.retries} times`],
                ["Next try", data.next_try_at && at(data.next_try_at)], ["Result", data.result], ["Told", told(data.delivery)],
              ] as const).filter(([, value]) => value).map(([label, value]) => <div key={label} className="contents"><dt className="text-muted">{label}</dt><dd className="min-w-0 wrap-break-word">{value}</dd></div>)}
            </dl>
            <h3 className="font-semibold">Log</h3>
            <ol className="divide-line max-h-64 divide-y overflow-y-auto" tabIndex={0} aria-label="Log">
              {data.log.map((entry, i) => (
                <li key={i} className="py-2"><p className="font-medium">{SCHEDULE_RUN_LOOK[entry.status].label}</p>{entry.message && <p className="wrap-break-word">{entry.message}</p>}<p className="text-muted italic">{at(entry.created_at)}</p></li>
              ))}
            </ol>
          </div>
        )}
      </QueryState>
    </FormDialog>
  );
}
