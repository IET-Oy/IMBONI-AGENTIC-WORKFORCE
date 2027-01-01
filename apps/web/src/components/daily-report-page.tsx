"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus, Printer } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Doubts, Trend } from "@/components/daily-reports";
import { Portrait } from "@/components/portrait";
import { Comments } from "@/components/task-page";
import { TaskDialog } from "@/components/tasks";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave } from "@ui/use-save";
import { api, unwrap, type DailyReport, type Fact } from "@/lib/api/client";
import { dailyReportQuery, departmentReportsQuery, taskQuery, workspaceKey } from "@/lib/api/queries";
import { FLAGS, LABELS, placeOf, stateOf } from "@/lib/daily";
import { words } from "@/lib/labels";

const link = "text-brand font-medium underline underline-offset-4";
const baseOf = (period: DailyReport["period"]) => (period === "week" ? "weekly" : "daily");
type Body = NonNullable<DailyReport["body"]>;
export type Line = Body["activities"][number] & { severity?: "low" | "medium" | "high" };

export function DailyReportPage({ reportId }: { reportId: string }) {
  const { workspace } = useWorkspace();
  const report = useQuery(dailyReportQuery(workspace.id, reportId));
  return (
    <QueryState query={report}>
      {(data) => (
        <>
          <nav aria-label="Reports" className="mb-2 flex flex-wrap items-center justify-between gap-x-4 print:hidden">
            <Link href={data.period === "week" ? `/w/${workspace.id}/weekly?week=${data.round_id}&show=departments` : `/w/${workspace.id}/daily?day=${data.report_date}`} className={`${buttonClass("quiet")} -ml-4`}>All reports of this {data.period}</Link>
            <span className="flex gap-2">
              {data.previous_id && <Link href={`/w/${workspace.id}/${baseOf(data.period)}/${data.previous_id}`} className={buttonClass("quiet")}>Earlier</Link>}
              {data.next_id && <Link href={`/w/${workspace.id}/${baseOf(data.period)}/${data.next_id}`} className={buttonClass("quiet")}>Later</Link>}
            </span>
          </nav>
          <ReportView key={data.id} report={data} />
        </>
      )}
    </QueryState>
  );
}

export const Section = ({ title, note, children }: { title: string; note?: string; children: ReactNode }) => (
  <Card className="min-w-0 p-5">
    <h2 className="text-lg font-bold">{title}</h2>
    {note && <p className="text-muted text-sm italic">{note}</p>}
    <div className="mt-3">{children}</div>
  </Card>
);

function ReportView({ report }: { report: DailyReport }) {
  const { workspace, can, open } = useWorkspace();
  const [adding, setAdding] = useState(false);
  const refresh = workspaceKey(workspace.id);
  const path = { workspace_id: workspace.id, daily_report_id: report.id };
  const read = useSave({ save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/daily-reports/{daily_report_id}/read", { params: { path } })), message: "Marked as read", refresh });
  const again = useSave({ save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/daily-reports/{daily_report_id}/again", { params: { path } })), message: `${report.agent_name} is writing the report`, refresh });
  const state = stateOf(report);
  const error = read.error ?? again.error;
  const facts = report.facts;
  const week = report.period === "week";
  return (
    <div className="space-y-4">
      <PageHeader
        title={report.kind === "internal" ? `Internal report, ${report.department_name}` : report.department_name}
        description={`${week ? "Weekly report, week to " : ""}${formatDay(report.report_date)}, for ${report.recipient_name}`}
        action={
          <div className="flex flex-wrap gap-2 print:hidden">
            {report.can_ask_again && open && <Button busy={again.isPending} onClick={() => again.mutate()}>Ask again</Button>}
            {report.can_decide && open && report.status === "submitted" && !report.reviewed_at && <Button busy={read.isPending} onClick={() => read.mutate()}>Mark as read</Button>}
            {report.agent_id && can("tasks.create") && open && <Button variant="secondary" onClick={() => setAdding(true)}><Plus aria-hidden className="size-4" /> Give {report.agent_name} a task</Button>}
            {report.body && <Button variant="secondary" onClick={() => window.print()}><Printer aria-hidden className="size-4" /> Print</Button>}
          </div>
        }
      />
      {error && <Notice tone="error">{error.message}</Notice>}
      <Card className="flex flex-wrap items-center gap-4 p-5">
        <Portrait id={report.portrait_id} name={report.agent_name || report.department_name} />
        <div className="min-w-0 flex-1 basis-56 text-sm">
          <p className="text-base font-semibold">{report.agent_id ? <Link href={`/w/${workspace.id}/agents/${report.agent_id}`} className="underline-offset-4 hover:underline">{report.agent_name} (AI)</Link> : "No manager"}</p>
          <p className="text-muted">
            {report.submitted_at ? `Submitted ${formatDateTime(report.submitted_at, report.timezone)}` : `Expected by ${formatDateTime(report.closes_at, report.timezone)}`}
            {report.reviewed_by_name && `. Read by ${report.reviewed_by_name}`}
          </p>
          {facts && <p className="text-muted">Covers {formatDateTime(facts.since, facts.timezone)} to {formatDateTime(facts.until, facts.timezone)}</p>}
        </div>
        <span className="flex flex-wrap gap-2"><Badge tone={state.tone}>{state.text}</Badge>{report.simulated && <Badge tone="warn">Simulated</Badge>}</span>
      </Card>
      {report.status === "missing" && <Notice tone="warn"><p className="font-semibold">This report is missing.</p><p>{report.problem} Nobody writes it in {report.agent_name || "the manager"}&apos;s place.</p></Notice>}
      {report.inconsistencies.length > 0 && <Doubts items={report.inconsistencies} />}
      {report.body && facts && <Written report={report} body={report.body} />}
      {report.task_id && report.status === "submitted" && can("tasks.read") && <Conversation taskId={report.task_id} />}
      {report.kind === "department" && report.department_id && <>{!week && <Trend departmentId={report.department_id} />}<Earlier departmentId={report.department_id} period={report.period} current={report.id} /></>}
      {adding && <TaskDialog start={{ department_id: report.department_id, assignee_agent_id: report.agent_id }} onClose={() => setAdding(false)} />}
    </div>
  );
}

function Written({ report, body }: { report: DailyReport; body: Body }) {
  const week = report.period === "week";
  const facts = report.facts?.items ?? [];
  const total = report.facts?.counts ?? {};
  const known = new Map(facts.map((f) => [f.ref, f]));
  const evidence = (refs: string[]) => <Evidence refs={refs} known={known} sources={report.sources} />;
  const lines = (items: Line[], none: string) => <Lines items={items} none={none} evidence={evidence} />;
  const found = (group: Fact["group"], none: string) => <Facts items={facts.filter((f) => f.group === group)} total={total[group] ?? 0} none={none} />;
  return (
    <>
      <Card className="p-5 sm:p-6">
        <h2 className="text-2xl font-bold wrap-break-word">{body.headline}</h2>
        <p className="mt-2 wrap-break-word whitespace-pre-line">{body.summary}</p>
      </Card>
      {report.kind === "department" && (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          <Section title="Decisions for you">{lines(body.decisions, "Nothing needs your decision.")}</Section>
          <Section title="Recommendations" note={week ? "They went to the Chief of Staff, who weighs them for the executive report." : "A yes records your decision. It never carries anything out by itself."}>
            {week ? <Advice items={body.recommendations} evidence={evidence} /> : <Recommendations report={report} evidence={evidence} />}
          </Section>
        </div>
      )}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Section title="Activities completed">{lines(body.activities, "No finished activity was recorded.")}</Section>
        <Section title="Achievements and deliverables">{lines(body.achievements, week ? "None this week." : "None today.")}</Section>
        {week && <Section title="Important developments">{lines(body.developments, "None was reported.")}</Section>}
        {week && report.kind === "department" && <Section title="Earlier decisions" note="What came of what the CEO decided.">{lines(body.follow_up, "No decision had to be followed up.")}</Section>}
        <Section title="Tasks in progress">{found("in_progress", "No task is in progress.")}</Section>
        <Section title="Outstanding tasks">{found("outstanding", "No task is outstanding.")}</Section>
        <Section title="Problems and challenges">{lines(body.problems, "No problem was reported.")}</Section>
        <Section title="Risks and emerging concerns">{lines(body.risks, "No risk was reported.")}</Section>
        <Section title="New opportunities">{lines(body.opportunities, "None was reported.")}</Section>
        <Section title="Missing information and documents">
          {(body.missing_information.length > 0 || !total.missing) && lines(body.missing_information, "Nothing was reported as missing.")}
          {Boolean(total.missing) && <div className="mt-3">{found("missing", "")}</div>}
          {(report.facts?.gaps ?? []).length > 0 && <ul className="mt-3 space-y-1 text-sm">{report.facts?.gaps.map((gap) => <li key={gap}>{gap}</li>)}</ul>}
        </Section>
        <Section title="Pending approvals">{found("approvals", "Nothing waits for approval.")}</Section>
        {body.security.length > 0 && <Section title="Cybersecurity">{lines(body.security, "")}</Section>}
        <Section title={week ? "Priorities for the coming week" : "Priorities for the next working day"}>{lines(body.priorities, "None was named.")}</Section>
      </div>
      <Section title="KPIs and performance">
        {body.performance.length > 0 && <div className="mb-4">{lines(body.performance, "")}</div>}
        {found("kpis", "This department has no KPIs yet.")}
      </Section>
      <AllFacts report={report} />
      <p className="glass-loose text-muted rounded-xl px-4 py-3 text-sm">
        Written by {report.agent_name} (AI). Imboni collected the facts and refused references and figures that they don&apos;t hold. The judgement in it is the AI&apos;s, so check what matters.
      </p>
    </>
  );
}

export function Lines({ items, none, evidence }: { items: Line[]; none: string; evidence: (refs: string[]) => ReactNode }) {
  if (items.length === 0) return <p className="text-muted text-sm">{none}</p>;
  return (
    <ul className="space-y-3 text-sm">
      {items.map((line, i) => (
        <li key={i}>
          <p className="wrap-break-word">{line.text}</p>
          <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1">
            {line.severity && line.severity !== "low" && <Badge tone={line.severity === "high" ? "bad" : "warn"}>{line.severity === "high" ? "Serious" : "Medium"}</Badge>}
            <Badge tone={LABELS[line.label].tone}>{LABELS[line.label].text}</Badge>
            {evidence(line.refs)}
          </p>
        </li>
      ))}
    </ul>
  );
}

/** Links to the records that a line rests on. */
export function Evidence({ refs, known, sources }: { refs: string[]; known: Map<string, Fact>; sources: DailyReport["sources"] }) {
  const { workspace } = useWorkspace();
  const found = refs.flatMap((ref) => {
    const fact = known.get(ref);
    if (fact) return [{ ref, text: fact.label, place: placeOf(fact) }];
    const passage = sources.find((s) => s.ref === ref);
    return passage ? [{ ref, text: [passage.document, passage.place].filter(Boolean).join(", "), place: `documents/${passage.document_id}` }] : [];
  });
  if (found.length === 0) return <span className="text-muted">No evidence given</span>;
  return (
    <span className="min-w-0 wrap-break-word">
      <span className="text-muted">Evidence: </span>
      {found.map(({ ref, text, place }, i) => (
        <span key={ref}>{i > 0 && ", "}{place ? <Link href={`/w/${workspace.id}/${place}`} className={link}>{text}</Link> : text}</span>
      ))}
    </span>
  );
}

export function Facts({ items, total, none }: { items: Fact[]; total: number; none: string }) {
  const { workspace } = useWorkspace();
  if (total === 0) return <p className="text-muted text-sm">{none}</p>;
  return (
    <>
      <ul className="divide-line divide-y text-sm">
        {items.map((fact) => {
          const place = placeOf(fact);
          return (
            <li key={fact.ref} className="py-2">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <span className="min-w-0 flex-1 basis-40 wrap-break-word">{place ? <Link href={`/w/${workspace.id}/${place}`} className={link}>{fact.label}</Link> : fact.label}</span>
                <span className="flex flex-wrap gap-1.5">
                  {fact.flag && <Badge tone="bad">{FLAGS[fact.flag]}</Badge>}
                  <Badge tone={LABELS[fact.status].tone}>{LABELS[fact.status].text}</Badge>
                </span>
              </div>
              {fact.detail && <p className="text-muted wrap-break-word whitespace-pre-line">{fact.detail}</p>}
            </li>
          );
        })}
      </ul>
      {total > items.length && <p className="text-muted mt-2 text-sm">And {total - items.length} more.</p>}
    </>
  );
}

function AllFacts({ report }: { report: DailyReport }) {
  if (!report.facts) return null;
  const { counts, items } = report.facts;
  const groups = Object.entries(counts).filter(([, n]) => n > 0) as [Fact["group"], number][];
  return (
    <Section title="Everything it was written on" note="As the records were when the report was asked for.">
      {groups.length === 0 && <p className="text-muted text-sm">Nothing was recorded in this period.</p>}
      {groups.map(([group, total]) => (
        <details key={group} className="border-line border-b text-sm last:border-0">
          <summary className="flex min-h-11 cursor-pointer items-center justify-between gap-3 font-medium"><span>{report.group_titles[group]}</span><span className="text-muted tabular-nums">{total}</span></summary>
          <div className="pb-3"><Facts items={items.filter((f) => f.group === group)} total={total} none="" /></div>
        </details>
      ))}
    </Section>
  );
}

function Advice({ items, evidence }: { items: Body["recommendations"]; evidence: (refs: string[]) => ReactNode }) {
  if (items.length === 0) return <p className="text-muted text-sm">None was made.</p>;
  return (
    <ul className="space-y-4 text-sm">
      {items.map((one, i) => <li key={i}><p className="font-medium wrap-break-word">{one.text}</p><p className="wrap-break-word">{one.why}</p><p className="mt-1">{evidence(one.refs)}</p></li>)}
    </ul>
  );
}

type Recommendation = DailyReport["recommendations"][number];

function Recommendations({ report, evidence }: { report: DailyReport; evidence: (refs: string[]) => ReactNode }) {
  const { workspace, open } = useWorkspace();
  const [deciding, setDeciding] = useState<{ on: Recommendation; decision: "approved" | "rejected" }>();
  if (report.recommendations.length === 0) return <p className="text-muted text-sm">None was made.</p>;
  return (
    <>
      <ul className="space-y-5 text-sm">
        {report.recommendations.map((one) => (
          <li key={one.id}>
            <p className="font-medium wrap-break-word">{one.text}</p>
            <p className="wrap-break-word">{one.why}</p>
            <p className="mt-1">{evidence(one.refs)}</p>
            {one.status !== "waiting" ? (
              <p className="mt-2 flex flex-wrap items-center gap-2">
                <Badge tone={one.status === "approved" ? "good" : "bad"}>{words(one.status)}</Badge>
                <span className="text-muted">by {one.decided_by_name}{one.decided_at && `, ${formatDateTime(one.decided_at, workspace.timezone)}`}</span>
                {one.task_id && <Link href={`/w/${workspace.id}/tasks/${one.task_id}`} className={link}>Open the task</Link>}
                {one.note && <span className="w-full wrap-break-word italic">{one.note}</span>}
              </p>
            ) : report.can_decide && open ? (
              <div className="mt-2 flex flex-wrap gap-2 print:hidden">
                <Button aria-label={`Approve: ${one.text}`} onClick={() => setDeciding({ on: one, decision: "approved" })}>Approve</Button>
                <Button variant="secondary" aria-label={`Reject: ${one.text}`} onClick={() => setDeciding({ on: one, decision: "rejected" })}>Reject</Button>
              </div>
            ) : <p className="mt-2"><Badge>Waiting</Badge></p>}
          </li>
        ))}
      </ul>
      {deciding && <Decide report={report} {...deciding} onClose={() => setDeciding(undefined)} />}
    </>
  );
}

function Decide({ report, on, decision, onClose }: { report: DailyReport; on: Recommendation; decision: "approved" | "rejected"; onClose: () => void }) {
  const { workspace, can } = useWorkspace();
  const [task, setTask] = useState(false);
  const yes = decision === "approved";
  const save = useSave({
    save: (body: { decision: "approved" | "rejected"; note: string; make_task: boolean; due_on: string | null }) =>
      unwrap(api.POST("/v1/workspaces/{workspace_id}/daily-reports/recommendations/{recommendation_id}/decision", {
        params: { path: { workspace_id: workspace.id, recommendation_id: on.id } }, body,
      })),
    message: (_, { make_task }) => (yes ? (make_task ? "Approved, and the task was created" : "Approved") : "Rejected"),
    refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog
      title={yes ? "Approve the recommendation" : "Reject the recommendation"} submit={yes ? "Approve" : "Reject"} tone={yes ? undefined : "danger"} saving={save} onClose={onClose}
      onSubmit={(values) => save.mutate({ decision, note: values.text("note"), make_task: task, due_on: task ? values.id("due_on") : null })}
    >
      <p className="wrap-break-word">{on.text}</p>
      <TextArea label="Note" name="note" maxLength={1000} />
      {yes && can("tasks.create") && <Checkbox label={`Make it a task for ${report.agent_name}`} checked={task} onChange={(e) => setTask(e.target.checked)} hint="Sensitive steps in that work still ask for their own approval." />}
      {task && <TextField label="Due date" name="due_on" type="date" />}
    </FormDialog>
  );
}

function Conversation({ taskId }: { taskId: string }) {
  const { workspace } = useWorkspace();
  const task = useQuery(taskQuery(workspace.id, taskId));
  return <div className="print:hidden"><QueryState query={task}>{(data) => <Comments task={data} />}</QueryState></div>;
}

function Earlier({ departmentId, period, current }: { departmentId: string; period: DailyReport["period"]; current: string }) {
  const { workspace } = useWorkspace();
  const [page, setPage] = useState(1);
  const reports = useQuery(departmentReportsQuery(workspace.id, departmentId, page, period));
  if ((reports.data?.total ?? 0) < 2) return null;
  return (
    <Section title={`All ${period === "week" ? "weekly" : "daily"} reports of this department`}>
      <ul className="divide-line divide-y text-sm">
        {reports.data?.items.map((one) => (
          <li key={one.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <Link href={`/w/${workspace.id}/${baseOf(period)}/${one.id}`} aria-current={one.id === current ? "page" : undefined} className={`${link} py-1`}>{formatDay(one.report_date)}</Link>
            <span className="min-w-0 flex-1 basis-40 wrap-break-word">{one.headline || one.problem}</span>
            <Badge tone={stateOf(one).tone}>{stateOf(one).text}</Badge>
          </li>
        ))}
      </ul>
      <Pagination page={page} pageSize={10} total={reports.data?.total ?? 0} onChange={setPage} />
    </Section>
  );
}
