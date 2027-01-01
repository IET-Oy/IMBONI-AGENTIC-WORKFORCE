"use client";
import { useQuery } from "@tanstack/react-query";
import { CircleCheck, FileX2, Gavel, ListChecks, Printer, Settings } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Facts, Lines, type Line } from "@/components/daily-report-page";
import { InternalReports, ReportCard } from "@/components/daily-reports";
import { ProposalCard } from "@/components/decisions";
import { Evidence } from "@/components/evidence";
import { Contents, ReportComparison, ReportLinks } from "@/components/report-reader";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { Tile } from "@ui/meter";
import { QueryState } from "@ui/query-state";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type Fact, type ReportWeek, type WeeklySettings } from "@/lib/api/client";
import { reportWeekQuery, reportWeeksQuery, weeklySettingsQuery, workspaceKey } from "@/lib/api/queries";
import { PROGRESS } from "@/lib/daily";

const link = "text-brand font-medium underline underline-offset-4";
type Report = NonNullable<ReportWeek["executive"]>;

export function WeeklyReports() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [settling, setSettling] = useState(false);
  const week = useQuery(reportWeekQuery(workspace.id, url.get("week") || undefined));
  const weeks = useQuery(reportWeeksQuery(workspace.id));
  const settings = useQuery({ ...weeklySettingsQuery(workspace.id), enabled: can("reports.read") });
  const ask = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/weekly-reports/weeks", { params: { path: { workspace_id: workspace.id } } })),
    message: "The departments are writing their weekly reports", refresh: workspaceKey(workspace.id), onDone: () => url.set({ week: undefined, show: undefined }),
  });
  const plan = settings.data;
  const list = weeks.data?.items ?? [];
  return (
    <>
      <PageHeader
        title="Weekly reports" description="One report on the whole company, made from what every department reported."
        action={
          <div className="flex flex-wrap gap-2 print:hidden">
            {can("reports.read") && <Link href={`/w/${workspace.id}/weekly/decisions`} className={buttonClass("secondary")}><ListChecks aria-hidden className="size-4" /> Decisions</Link>}
            {can("ai.manage") && plan && <Button variant="secondary" onClick={() => setSettling(true)}><Settings aria-hidden className="size-4" /> Settings</Button>}
            {plan?.ask_for && can("executions.start") && open && <Button busy={ask.isPending} onClick={() => ask.mutate()}>Ask for this week now</Button>}
          </div>
        }
      />
      {ask.error && <div className="mb-4"><Notice tone="error">{ask.error.message}</Notice></div>}
      <div className="mb-4 grid items-end gap-4 sm:grid-cols-[minmax(0,20rem)_1fr] print:hidden">
        {list.length > 0 && (
          <SelectField
            label="Week" value={url.get("week") || list[0]?.id} onChange={(e) => url.set({ week: e.target.value })}
            options={list.map((w) => ({ value: w.id, label: `${formatDay(w.starts_on)} to ${formatDay(w.report_date)}${w.early ? ", asked for early" : ""}` }))}
          />
        )}
        {plan && <p className="glass-loose text-muted rounded-xl px-4 py-3 text-sm sm:col-start-2">{planned(plan)}</p>}
      </div>
      <QueryState query={week}>
        {(data) => data ? <WeekReports week={data} /> : (
          <Card><EmptyState title="No weekly reports yet">The first ones come at the end of the week. Activate the AI employees that lead your departments first.</EmptyState></Card>
        )}
      </QueryState>
      {settling && plan && <SettingsDialog settings={plan} onClose={() => setSettling(false)} />}
    </>
  );
}

const clock = (time: string) => time.slice(0, 5);

function planned(plan: WeeklySettings) {
  if (!plan.enabled) return "Weekly reports are switched off.";
  const next = plan.next_date ? ` The next covers the week to ${formatDay(plan.next_date)}.` : "";
  return `Every ${plan.weekday === 7 ? "Sunday" : "Monday"}: departments at ${clock(plan.report_time)}, the Chief of Staff at ${clock(plan.consolidate_time)}, for ${plan.recipient_name} at ${clock(plan.deliver_time)}, ${plan.timezone.replaceAll("_", " ")} time.${next}`;
}

function WeekReports({ week }: { week: ReportWeek }) {
  const url = useUrlState();
  const departments = week.reports.filter((r) => r.kind === "department");
  const waiting = week.recommendations.filter((r) => r.state === "waiting").length;
  const show = week.executive && url.get("show") !== "departments" ? "executive" : "departments";
  return (
    <div className="space-y-4">
      {!week.closed_at && (
        <Notice>
          The departments write until {formatDateTime(week.closes_at, week.timezone)}. The executive report follows by {formatDateTime(week.deliver_at, week.timezone)}. This page keeps itself up to date.
        </Notice>
      )}
      <div className="glass-loose rounded-xl px-4 py-3 text-sm">
        <p><strong>Covers {formatDay(week.starts_on)} to {formatDateTime(week.cutoff_at, week.timezone)}.</strong> {week.incomplete_week && <em>What happened after that, until the end of Sunday, wasn&apos;t known yet. It is in the next weekly report.</em>}</p>
      </div>
      <ul aria-label="The week in numbers" className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        {[
          <Tile key="in" label="Submitted" note={`of ${week.expected}`} value={week.submitted} icon={CircleCheck} color="var(--color-series-1)" />,
          <Tile key="missing" label="Missing" value={week.missing} icon={FileX2} color="var(--color-series-2)" urgent={week.missing > 0} />,
          ...(week.executive ? [<Tile key="decide" label="To decide" note="recommendations" value={waiting} icon={Gavel} color="var(--color-series-1)" />] : []),
        ].map((tile) => <li key={tile.key} className="glass-card rounded-xl border p-4">{tile}</li>)}
      </ul>
      {week.executive && <div className="print:hidden"><Segmented label="Which reports" value={show} options={[["executive", "Executive report"], ["departments", "Departments"]]} onChange={(key) => url.set({ show: key === "departments" ? key : undefined })} /></div>}
      {show === "executive" && week.executive ? <ExecutivePart week={week} report={week.executive} /> : (
        <>
          <h2 className="glass-loose inline-block rounded-full px-4 py-1.5 text-lg font-bold">Departments</h2>
          <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{departments.map((report) => <ReportCard key={report.id} report={report} base="weekly" />)}</ul>
          {departments.length === 0 && <Card><EmptyState title={week.closed_at ? "No department that you may see" : "Getting ready"} /></Card>}
          <InternalReports reports={week.reports.filter((r) => r.kind === "internal")} base="weekly" />
        </>
      )}
    </div>
  );
}

function ExecutivePart({ week, report }: { week: ReportWeek; report: Report }) {
  const { workspace, can, open } = useWorkspace();
  const again = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/weekly-reports/weeks/{report_round_id}/again", { params: { path: { workspace_id: workspace.id, report_round_id: week.id } } })),
    message: `${report.agent_name} is writing the executive report`, refresh: workspaceKey(workspace.id),
  });
  if (report.status !== "submitted") {
    return (
      <Card className="p-5 sm:p-6">
        <h2 className="text-xl font-bold">Weekly Executive Report</h2>
        {again.error && <div className="mt-3"><Notice tone="error">{again.error.message}</Notice></div>}
        <p className="text-muted mt-2 text-sm">{report.status === "missing" ? `It is missing. ${report.problem} Nobody writes it in ${report.agent_name || "the Chief of Staff"}'s place.` : report.status === "writing" ? `${report.agent_name} is writing it.` : "It follows when all departments have reported, or when their time is up."}</p>
        {report.can_ask_again && open && <div className="mt-4"><Button busy={again.isPending} onClick={() => again.mutate()}>Ask again</Button></div>}
      </Card>
    );
  }
  const gaps = report.departments.filter((d) => d.state === "not_covered");
  return (
    <>
    <article className="space-y-4" aria-label="Weekly Executive Report">
      <div className="glass-loose flex flex-wrap items-center justify-between gap-3 rounded-xl px-4 py-3 text-sm">
        <p className="min-w-0 flex-1 basis-60">Written by {report.agent_name} (AI) for {week.recipient_name}{report.submitted_at && `, ${formatDateTime(report.submitted_at, week.timezone)}`}{report.late && ", late"}. Imboni refused references and figures that the reports and records don&apos;t hold. The judgement in it is the AI&apos;s.</p>
        <span className="flex flex-wrap items-center gap-2">
          {report.simulated && <Badge tone="warn">Simulated</Badge>}
          {report.task_id && can("tasks.read") && <Link href={`/w/${workspace.id}/tasks/${report.task_id}`} className={`${buttonClass("secondary")} print:hidden`}>Ask {report.agent_name}</Link>}
          <span className="print:hidden"><Button variant="secondary" onClick={() => window.print()}><Printer aria-hidden className="size-4" /> Print</Button></span>
        </span>
      </div>
      {gaps.length > 0 && <Notice tone="warn"><p className="font-semibold">The picture is incomplete.</p><p>No report from {gaps.map((d) => d.department_name).join(", ")}. What that means is said in their sections.</p></Notice>}
      <Contents of="report" />
      <div id="report"><Sections week={week} report={report} /></div>
    </article>
    {can("reports.read") && <><ReportComparison reportId={report.report_id} /><ReportLinks reportId={report.report_id} /></>}
    </>
  );
}

const Numbered = ({ n, title, children, wide = false }: { n: number; title: string; children: ReactNode; wide?: boolean }) => (
  <section aria-labelledby={`part-${n}`} className={`glass-card min-w-0 rounded-xl border p-5 ${wide ? "lg:col-span-2" : ""}`}>
    <h2 id={`part-${n}`} className="text-lg font-bold wrap-break-word"><span className="text-muted font-medium tabular-nums">{n}.</span> {title}</h2>
    <div className="mt-3">{children}</div>
  </section>
);

/** The sections in the order the CEO gets them every week. Recommendations are always the last. */
function Sections({ week, report }: { week: ReportWeek; report: Report }) {
  const { workspace } = useWorkspace();
  const known = new Map(report.facts.map((f) => [f.ref, f]));
  const evidence = (refs: string[]) => <Evidence refs={refs} known={known} sources={[]} />;
  const lines = (items: Line[], none: string) => <Lines items={items} none={none} evidence={evidence} />;
  const facts = (group: Fact["group"]) => report.facts.filter((f) => f.group === group);
  const figures = facts("company");
  const after = 2 + report.departments.length;
  const waiting = [...facts("approvals"), ...facts("pending")];
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Numbered n={1} title="Executive summary" wide>
        <p className="text-2xl font-bold wrap-break-word">{report.headline}</p>
        <p className="mt-2 wrap-break-word whitespace-pre-line">{report.summary}</p>
      </Numbered>
      <Numbered n={2} title="Company performance" wide>
        <ul aria-label="Counted by Imboni" className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-3">
          {figures.map((f) => {
            const [name, value] = f.label.split(": ");
            return <li key={f.ref} className="bg-(--well) rounded-xl p-3 text-sm"><span className="figure block text-3xl">{value}</span><span className="font-semibold">{name}</span>{f.detail && <em className="text-muted block">{f.detail}</em>}</li>;
          })}
        </ul>
        {lines(report.performance, "The Chief of Staff added nothing to the figures.")}
      </Numbered>
      {report.departments.map((d, i) => (
        <Numbered key={d.report_id ?? d.title} n={3 + i} title={d.title}>
          {d.state === "none" && <p className="text-muted text-sm">The company has no active department for this.</p>}
          {d.state === "not_covered" && (
            <div className="space-y-1 text-sm">
              <p><Badge tone="bad">No report</Badge></p>
              <p className="wrap-break-word">{d.problem}</p>
              <p className="wrap-break-word"><strong>What that means:</strong> {d.implication}</p>
              {d.came_later && <p><em>Its report came after this one was written.</em></p>}
            </div>
          )}
          {d.state === "covered" && <><p className="mb-3 text-sm wrap-break-word whitespace-pre-line">{d.summary}</p>{d.points.length > 0 && lines(d.points, "")}</>}
          {d.report_id && (d.state === "covered" || d.came_later) && <p className="mt-3 text-sm"><Link href={`/w/${workspace.id}/weekly/${d.report_id}`} className={link}>Full report by {d.agent_name || d.department_name}</Link></p>}
        </Numbered>
      ))}
      <Numbered n={after + 1} title="Outstanding issues and risks" wide>
        {lines(report.issues, "None was reported.")}
        {report.inconsistencies.length > 0 && (
          <div className="mt-4"><h3 className="font-semibold">Contradictions</h3><ul className="mt-1 space-y-2 text-sm">{report.inconsistencies.map((one, i) => <li key={i} className="wrap-break-word">{one.text} {evidence(one.refs)}</li>)}</ul></div>
        )}
        {week.updates.length > 0 && (
          <div className="mt-4">
            <h3 className="font-semibold">What came of earlier decisions</h3>
            <ul className="mt-1 space-y-3 text-sm">
              {week.updates.map((u) => (
                <li key={`${u.report_id} ${u.recommendation_id}`}>
                  <p className="flex flex-wrap items-center gap-2"><Link href={`/w/${workspace.id}/weekly/decisions?recommendation=${u.recommendation_id}`} className={link}>{u.action}</Link><Badge tone={PROGRESS[u.state].tone}>{PROGRESS[u.state].text}</Badge></p>
                  <p className="wrap-break-word whitespace-pre-line"><em>{u.department_name}:</em> {u.text}</p>
                </li>
              ))}
            </ul>
          </div>
        )}
      </Numbered>
      <Numbered n={after + 2} title="Pending CEO decisions" wide>
        {report.decisions.length > 0 && <div className="mb-4">{lines(report.decisions, "")}</div>}
        {waiting.length > 0 ? <Facts items={waiting} total={waiting.length} none="" /> : report.decisions.length === 0 && <p className="text-muted text-sm">Nothing waits for you apart from the recommendations below.</p>}
      </Numbered>
      <section aria-labelledby={`part-${after + 3}`} className="min-w-0 lg:col-span-2">
        <h2 id={`part-${after + 3}`} className="glass-loose mb-3 inline-block rounded-full px-4 py-1.5 text-lg font-bold">{after + 3}. Recommendations and proposed actions</h2>
        {week.recommendations.length === 0 && <Card><EmptyState title="No recommendation was made" /></Card>}
        <ol className="space-y-4">{week.recommendations.map((one) => <ProposalCard key={one.id} one={one} />)}</ol>
        {report.left_out.length > 0 && (
          <details className="glass-card mt-4 rounded-xl border px-5 py-2 text-sm">
            <summary className="flex min-h-11 cursor-pointer items-center font-medium">Recommendations of departments that the Chief of Staff didn&apos;t take up ({report.left_out.length})</summary>
            <ul className="space-y-2 pb-3">{report.left_out.map((one, i) => <li key={i} className="wrap-break-word"><Link href={`/w/${workspace.id}/weekly/${one.report_id}`} className={link}>{one.department_name}</Link>: {one.text}</li>)}</ul>
          </details>
        )}
      </section>
    </div>
  );
}

function SettingsDialog({ settings, onClose }: { settings: WeeklySettings; onClose: () => void }) {
  const { workspace, open } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/weekly-reports/settings", {
      params: { path: { workspace_id: workspace.id } },
      body: {
        enabled: values.checked("enabled"), weekday: values.text("weekday") === "1" ? 1 : 7,
        report_time: values.text("report_time"), consolidate_time: values.text("consolidate_time"), deliver_time: values.text("deliver_time"),
      },
    })),
    message: "Settings saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  const time = (label: string, name: "report_time" | "consolidate_time" | "deliver_time") => <TextField label={label} name={name} type="time" required defaultValue={clock(settings[name])} />;
  return (
    <FormDialog title="Settings of the weekly reports" submit={open ? "Save settings" : undefined} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <Checkbox label="Every department reports once a week" name="enabled" defaultChecked={settings.enabled} />
      <SelectField
        label="Day" name="weekday" defaultValue={String(settings.weekday)} hint="The week always runs from Monday to Sunday."
        options={[{ value: "7", label: "Sunday, with what is known by then" }, { value: "1", label: "Monday after, with the whole Sunday" }]}
      />
      <div className="grid gap-4 sm:grid-cols-3">{time("Departments", "report_time")}{time("Chief of Staff", "consolidate_time")}{time("Delivery", "deliver_time")}</div>
      <p className="text-muted text-sm">{settings.timezone.replaceAll("_", " ")} time, from the company&apos;s settings. The report goes to {settings.recipient_name}, who is chosen in the settings of the daily reports.</p>
    </FormDialog>
  );
}
