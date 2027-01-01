"use client";
import { useQuery } from "@tanstack/react-query";
import { CircleCheck, FileClock, FileX2, Gavel, Settings } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Portrait } from "@/components/portrait";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { DayChart } from "@ui/day-chart";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { Tile } from "@ui/meter";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type DailySettings, type ReportDay, type ReportLine } from "@/lib/api/client";
import { dailySettingsQuery, reportDayQuery, reportDaysQuery, reportTrendQuery, workspaceKey } from "@/lib/api/queries";
import { count, stateOf } from "@/lib/daily";
import { WEEKDAYS } from "@/lib/labels";
import { usePeopleOptions } from "@/lib/options";

const link = "text-brand font-medium underline underline-offset-4";

export function DailyReports() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [settling, setSettling] = useState(false);
  const day = useQuery(reportDayQuery(workspace.id, url.get("day") || undefined));
  const days = useQuery(reportDaysQuery(workspace.id));
  const settings = useQuery({ ...dailySettingsQuery(workspace.id), enabled: can("reports.read") });
  const ask = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/daily-reports/day", { params: { path: { workspace_id: workspace.id } } })),
    message: "The departments are writing their reports", refresh: workspaceKey(workspace.id), onDone: () => url.set({ day: undefined }),
  });
  const plan = settings.data;
  const canAsk = plan?.ask_for && can("executions.start") && open;
  return (
    <>
      <PageHeader
        title="Daily reports" description="What each department did, what stands in its way and what it needs from you."
        action={
          <div className="flex flex-wrap gap-2">
            {can("ai.manage") && plan && <Button variant="secondary" onClick={() => setSettling(true)}><Settings aria-hidden className="size-4" /> Settings</Button>}
            {canAsk && <Button busy={ask.isPending} onClick={() => ask.mutate()}>Ask for reports now</Button>}
          </div>
        }
      />
      {ask.error && <div className="mb-4"><Notice tone="error">{ask.error.message}</Notice></div>}
      <div className="mb-4 grid items-end gap-4 sm:grid-cols-[minmax(0,18rem)_1fr]">
        {(days.data?.items.length ?? 0) > 0 && (
          <SelectField
            label="Day" value={url.get("day") || days.data?.items[0]?.report_date} onChange={(e) => url.set({ day: e.target.value })}
            options={(days.data?.items ?? []).map((d) => ({ value: d.report_date, label: formatDay(d.report_date) }))}
          />
        )}
        {plan && <p className="glass-loose text-muted rounded-xl px-4 py-3 text-sm sm:col-start-2">{planned(plan)}</p>}
      </div>
      <QueryState query={day}>
        {(data) => data ? <DayReports day={data} /> : (
          <Card><EmptyState title="No daily reports yet">Every active department appears here on its first report day. Activate the AI employees that lead them first.</EmptyState></Card>
        )}
      </QueryState>
      {settling && plan && <SettingsDialog settings={plan} onClose={() => setSettling(false)} />}
    </>
  );
}

function planned(plan: DailySettings) {
  const zone = plan.timezone.replaceAll("_", " ");
  if (!plan.enabled) return "Daily reports are switched off.";
  const next = plan.next_date ? `Next on ${formatDay(plan.next_date)} at ${plan.report_time.slice(0, 5)}, ${zone} time.` : "";
  return `For ${plan.recipient_name}. ${next} Saturday has no reports, and Sunday is kept for the weekly one.`;
}

function DayReports({ day }: { day: ReportDay }) {
  const departments = day.reports.filter((r) => r.kind === "department");
  const internal = day.reports.filter((r) => r.kind === "internal");
  const decisions = departments.reduce((sum, r) => sum + r.decisions + r.recommendations_waiting, 0);
  return (
    <div className="space-y-4">
      {!day.closed_at && <Notice>The reports are being written. They have until {formatDateTime(day.closes_at, day.timezone)}. This page keeps itself up to date.</Notice>}
      <ul aria-label="The day in numbers" className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        {[
          <Tile key="in" label="Submitted" note={`of ${day.expected}`} value={day.submitted} icon={CircleCheck} color="var(--color-series-1)" />,
          <Tile key="missing" label="Missing" value={day.missing} icon={FileX2} color="var(--color-series-2)" urgent={day.missing > 0} />,
          <Tile key="late" label="Late" value={day.late} icon={FileClock} color="var(--color-series-2)" />,
          <Tile key="decide" label="To decide" note="points for you" value={decisions} icon={Gavel} color="var(--color-series-1)" />,
        ].map((tile) => <li key={tile.key} className="glass-card rounded-xl border p-4">{tile}</li>)}
      </ul>
      {day.briefing_status && <Briefing day={day} />}
      <section aria-labelledby="departments">
        <h2 id="departments" className="glass-loose mb-3 inline-block rounded-full px-4 py-1.5 text-lg font-bold">Departments</h2>
        {departments.length === 0 && <Card><EmptyState title={day.closed_at ? "No department that you may see" : "Getting ready"} /></Card>}
        <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {departments.map((report) => <ReportCard key={report.id} report={report} />)}
        </ul>
      </section>
      <InternalReports reports={internal} />
      <Trend state={`${day.report_date} ${day.submitted} ${day.missing}`} />
    </div>
  );
}

export function InternalReports({ reports, base = "daily" }: { reports: ReportLine[]; base?: "daily" | "weekly" }) {
  const { workspace } = useWorkspace();
  if (reports.length === 0) return null;
  return (
    <Card className="p-4 sm:p-5">
      <h2 className="font-semibold">Internal reports</h2>
      <p className="text-muted text-sm italic">For the manager of the department, who brings what matters into its report.</p>
      <ul className="divide-line mt-2 divide-y text-sm">
        {reports.map((report) => (
          <li key={report.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <Link href={`/w/${workspace.id}/${base}/${report.id}`} className={`${link} py-1`}>{report.agent_name}, {report.department_name}</Link>
            <Badge tone={stateOf(report).tone}>{stateOf(report).text}</Badge>
            {report.problem && <p className="text-muted w-full">{report.problem}</p>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function ReportCard({ report, base = "daily" }: { report: ReportLine; base?: "daily" | "weekly" }) {
  const { workspace } = useWorkspace();
  const state = stateOf(report);
  const waiting = report.decisions + report.recommendations_waiting;
  return (
    <li className="glass-card flex min-w-0 flex-col gap-3 rounded-xl border p-4 text-sm sm:p-5">
      <div className="flex items-start gap-3">
        <Portrait id={report.portrait_id} name={report.agent_name || report.department_name} />
        <div className="min-w-0 flex-1">
          <h3 className="text-base font-bold wrap-break-word">
            <Link href={`/w/${workspace.id}/${base}/${report.id}`} className="underline-offset-4 hover:underline">{report.department_name}</Link>
          </h3>
          <p className="text-muted italic">{report.agent_name || "No manager"}</p>
        </div>
      </div>
      <p className="wrap-break-word">{report.headline || report.problem}</p>
      {report.inconsistencies.length > 0 && <Doubts items={report.inconsistencies} />}
      <ul className="mt-auto flex flex-wrap gap-2">
        <li><Badge tone={state.tone}>{state.text}</Badge></li>
        {report.high_concerns > 0 && <li><Badge tone="bad">{count(report.high_concerns, "serious point")}</Badge></li>}
        {waiting > 0 && <li><Badge tone="warn">{waiting} to decide</Badge></li>}
        {report.reviewed_at && <li><Badge>Read</Badge></li>}
      </ul>
    </li>
  );
}

/** Found by comparing the report with the records. No AI is involved. */
export function Doubts({ items }: { items: string[] }) {
  return (
    <Notice tone="warn">
      <p className="font-semibold">Doesn&apos;t fit the records</p>
      <ul className="mt-1 space-y-1">{items.map((item) => <li key={item} className="wrap-break-word">{item}</li>)}</ul>
    </Notice>
  );
}

function Briefing({ day }: { day: ReportDay }) {
  const { workspace } = useWorkspace();
  const body = day.briefing;
  const parts = body ? ([["Decisions", body.decisions], ["Risks", body.risks], ["Recommendations", body.recommendations], ["Contradictions", body.inconsistencies]] as const) : [];
  return (
    <Card className="p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-xl font-bold">Briefing by the Chief of Staff</h2>
        {day.briefing_simulated && <Badge tone="warn">Simulated</Badge>}
      </div>
      {!body && <p className="text-muted mt-2 text-sm">{day.briefing_problem || "It follows when all reports are in, or when their time is up."}</p>}
      {body && (
        <>
          <p className="mt-3 text-lg font-semibold wrap-break-word">{body.headline}</p>
          <p className="mt-1 text-sm wrap-break-word whitespace-pre-line">{body.summary}</p>
          <div className="mt-4 grid gap-5 md:grid-cols-2">
            {parts.filter(([, items]) => items.length > 0).map(([title, items]) => (
              <section key={title}>
                <h3 className="font-semibold">{title}</h3>
                <ul className="mt-1 space-y-2 text-sm">
                  {items.map((item, i) => (
                    <li key={i} className="wrap-break-word">
                      {item.text}{" "}
                      <span className="text-muted">
                        From {item.refs.map((ref, n) => {
                          const from = day.briefing_refs[ref];
                          return from && <span key={ref}>{n > 0 && ", "}<Link href={`/w/${workspace.id}/daily/${from.report_id}`} className={link}>{from.department_name}</Link></span>;
                        })}
                      </span>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
          <p className="text-muted mt-4 text-sm italic">Written by {day.briefing_by} (AI) from the submitted reports. It can&apos;t write a missing one.</p>
        </>
      )}
    </Card>
  );
}

export function Trend({ departmentId, state }: { departmentId?: string; state?: string }) {
  const { workspace } = useWorkspace();
  const trend = useQuery(reportTrendQuery(workspace.id, departmentId, state));
  const days = trend.data ?? [];
  if (days.length < 2) return null;
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Card className="min-w-0 p-4 sm:p-5">
        <h2 className="font-semibold">Tasks in the reports</h2>
        <DayChart days={days} caption="Tasks completed and overdue in the reports of each day" series={[
          { label: "Completed", fill: "bg-series-1", value: (d) => d.completed }, { label: "Overdue", fill: "bg-series-2", value: (d) => d.overdue },
        ]} />
      </Card>
      <Card className="min-w-0 p-4 sm:p-5">
        <h2 className="font-semibold">{departmentId ? "Serious points" : "Reports submitted and missing"}</h2>
        {departmentId
          ? <DayChart days={days} caption="Serious problems and risks in the report of each day" series={[{ label: "Serious points", fill: "bg-series-1", value: (d) => d.high_concerns }]} />
          : <DayChart days={days} caption="Reports submitted and missing on each day" series={[{ label: "Submitted", fill: "bg-series-1", value: (d) => d.submitted }, { label: "Missing", fill: "bg-series-2", value: (d) => d.missing }]} />}
      </Card>
    </div>
  );
}

function SettingsDialog({ settings, onClose }: { settings: DailySettings; onClose: () => void }) {
  const { workspace, open } = useWorkspace();
  const people = usePeopleOptions({ id: settings.recipient_member_id, name: settings.recipient_name });
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/daily-reports/settings", {
      params: { path: { workspace_id: workspace.id } },
      body: {
        enabled: values.checked("enabled"), report_time: values.text("report_time"), grace_minutes: values.number("grace_minutes"),
        days: [1, 2, 3, 4, 5].filter((n) => values.checked(`day${n}`)), recipient_member_id: values.id("recipient_member_id"),
      },
    })),
    message: "Settings saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Settings of the daily reports" submit={open ? "Save settings" : undefined} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <Checkbox label="Every department reports on working days" name="enabled" defaultChecked={settings.enabled} />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label="Time" name="report_time" type="time" defaultValue={settings.report_time.slice(0, 5)} required hint={`${settings.timezone.replaceAll("_", " ")} time, from the company's settings`} />
        <TextField label="Minutes until a report is missing" name="grace_minutes" type="number" min={15} max={360} defaultValue={settings.grace_minutes} required />
      </div>
      <fieldset>
        <legend className="font-medium">Days</legend>
        <div className="mt-1 flex flex-wrap gap-x-5 gap-y-1">
          {WEEKDAYS.slice(0, 5).map((name, i) => <Checkbox key={name} label={name} name={`day${i + 1}`} defaultChecked={settings.days.includes(i + 1)} />)}
        </div>
        <p className="text-muted mt-1 text-sm">Saturday has no reports, and Sunday is kept for the weekly one.</p>
      </fieldset>
      <SelectField label="For whom" name="recipient_member_id" placeholder="The company's owner" options={people.options} defaultValue={settings.recipient_member_id ?? ""} hint="The managers look things up with this person's rights, never with more." />
    </FormDialog>
  );
}
