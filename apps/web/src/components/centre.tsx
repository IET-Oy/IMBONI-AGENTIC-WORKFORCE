"use client";
import { useQuery } from "@tanstack/react-query";
import { CalendarCheck, CalendarRange, FileClock, FileQuestion, FileX2, Gavel, ShieldCheck, TriangleAlert, type LucideIcon } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { Analytics } from "@/components/centre-analytics";
import { Archive, Departments } from "@/components/centre-archive";
import { Recommendations } from "@/components/decisions";
import { useWorkspace } from "@/components/workspace-context";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { formatDay } from "@ui/format";
import { Tile } from "@ui/meter";
import { QueryState } from "@ui/query-state";
import { Segmented } from "@ui/segmented";
import { smooth } from "@ui/smooth";
import { formatDateTime } from "@ui/time";
import { useUrlState } from "@ui/use-url-state";
import type { CentreOverview, ReportLine } from "@/lib/api/client";
import { centreQuery } from "@/lib/api/queries";
import { count, periodOf, PRIORITIES, PROGRESS, reportPlace, stateOf } from "@/lib/daily";

const link = "text-brand font-medium underline underline-offset-4";
const TABS = [["overview", "Overview"], ["departments", "Departments"], ["recommendations", "Recommendations"], ["analytics", "Analytics"], ["archive", "Archive"]] as const;

/** Everything that the departments report, in one place for the CEO. */
export function ReportingCentre() {
  const { can } = useWorkspace();
  const url = useUrlState();
  const tab = TABS.find(([key]) => key === url.get("tab"))?.[0] ?? "overview";
  if (!can("reports.read")) return <Notice tone="warn">Your role doesn&apos;t include reports.</Notice>;
  // Each part has filters of its own, so none of them is taken along.
  const clear = Object.fromEntries(["show", "recommendation", "priority", "department", "q", "days", "reports", "currency", "period", "status", "agent", "from", "to"].map((key) => [key, undefined]));
  return (
    <>
      <PageHeader title="Reporting centre" description="What the departments report, what is missing and what waits for you." />
      <Segmented label="Part of the reporting centre" value={tab} options={TABS} onChange={(key) => url.set({ ...clear, tab: key === "overview" ? undefined : key })} />
      {tab === "overview" ? <Overview /> : tab === "departments" ? <Departments /> : tab === "recommendations" ? <Recommendations /> : tab === "analytics" ? <Analytics /> : <Archive />}
    </>
  );
}

function Overview() {
  const { workspace } = useWorkspace();
  const centre = useQuery(centreQuery(workspace.id));
  return <QueryState query={centre}>{(data) => <Everything data={data} />}</QueryState>;
}

type Widget = { label: string; value: number; note?: string; icon: LucideIcon; path: string; color?: string; urgent?: boolean };

function Everything({ data }: { data: CentreOverview }) {
  const { workspace } = useWorkspace();
  const { daily, weekly, requests, approvals, recommendations } = data;
  const serious = data.risks.length;
  const widgets: Widget[] = [
    { label: "Daily reports", value: daily?.submitted ?? 0, note: daily ? `of ${daily.expected}, ${formatDay(daily.report_date)}` : "None yet", icon: CalendarCheck, path: "daily" },
    { label: "Weekly reports", value: weekly?.submitted ?? 0, note: weekly ? `of ${weekly.expected}, week to ${formatDay(weekly.report_date)}` : "None yet", icon: CalendarRange, path: "weekly" },
    { label: "Missing reports", value: data.missing_total, note: "in the last 14 days", icon: FileX2, path: "centre?tab=archive&status=missing", urgent: data.missing_total > 0 },
    { label: "Serious points", value: serious, note: "in the newest reports", icon: TriangleAlert, path: "centre?tab=analytics", urgent: serious > 0 },
    { label: "To decide", value: recommendations.waiting, note: "proposals for you", icon: Gavel, path: "centre?tab=recommendations&show=waiting" },
    ...(approvals ? [{ label: "Approvals", value: approvals.pending, note: `${approvals.for_me} for you to decide`, icon: ShieldCheck, path: "approvals" }] : []),
    { label: "Open requests", value: requests.open, note: "for information", icon: FileQuestion, path: "requests" },
    { label: "Overdue documents", value: requests.overdue, note: requests.to_check > 0 ? `${requests.to_check} to check` : "asked for and not received", icon: FileClock, path: "requests?show=overdue", urgent: requests.overdue > 0 },
  ];
  return (
    <div className="space-y-4">
      <ul aria-label="Now" className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        {widgets.map(({ label, value, note, icon, path, urgent }, i) => (
          <li key={label}><Link href={`/w/${workspace.id}/${path}`} className="glass-card hover:border-control hover:bg-sunken block h-full rounded-xl border p-4 transition-colors"><Tile label={label} value={value} note={note} icon={icon} color={i % 2 ? "var(--color-series-2)" : "var(--color-series-1)"} urgent={urgent} /></Link></li>
        ))}
      </ul>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Waiting data={data} />
        <Block title="High-priority risks and problems" note="What the departments called serious in their newest reports." none={serious === 0 && "No department reported anything serious."}>
          {data.risks.slice(0, 8).map((one, i) => <Said key={i} one={one} />)}
        </Block>
        <Block title="Earlier decisions" note={Object.entries(data.decided_states).map(([state, n]) => `${n} ${PROGRESS[state as keyof typeof PROGRESS].text.toLowerCase()}`).join(", ")} none={data.decided.length === 0 && "You haven't decided on a recommendation yet."} more={["centre?tab=recommendations&show=all", "All recommendations"]}>
          {data.decided.map((one) => (
            <li key={one.id} className="py-2.5">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <Link href={`/w/${workspace.id}/${one.period === "week" ? `centre?tab=recommendations&recommendation=${one.id}` : `daily/${one.report_id}`}`} className={`${link} min-w-0 flex-1 basis-48 wrap-break-word`}>{one.action}</Link>
                <Badge tone={PROGRESS[one.state].tone}>{PROGRESS[one.state].text}</Badge>
              </div>
              <p className="text-muted">{[one.department_name, `decided ${formatDateTime(one.decided_at, data.timezone)}`, one.tasks > 0 && `${one.tasks_done} of ${one.tasks} tasks done`, one.due_on && `due ${formatDay(one.due_on)}`].filter(Boolean).join(", ")}</p>
              {one.outcome && <p className="wrap-break-word">Outcome: <em>{one.outcome}</em></p>}
            </li>
          ))}
        </Block>
        <div className="space-y-4">
          <Block title="Missing reports" none={data.missing.length === 0 && "None in the last 14 days."} more={data.missing_total > data.missing.length ? ["centre?tab=archive&status=missing", `All ${data.missing_total}`] : undefined}>
            {data.missing.map((one) => <li key={one.id} className="py-2.5"><Link href={`/w/${workspace.id}/${reportPlace(one)}`} className={link}>{one.department_name}, {periodOf(one)}</Link><p className="text-muted wrap-break-word">{one.problem}</p></li>)}
          </Block>
          <Block title="Overdue documents and information" none={requests.latest.length === 0 && "Nothing is overdue."} more={requests.overdue > requests.latest.length ? ["requests?show=overdue", `All ${requests.overdue}`] : undefined}>
            {requests.latest.map((one) => <li key={one.id} className="py-2.5"><Link href={`/w/${workspace.id}/requests/${one.id}`} className={link}>{one.title}</Link><p className="text-muted">Request {one.number}, asked of {one.requested_from_name}, due {formatDay(one.due_on)}</p></li>)}
          </Block>
        </div>
      </div>
      <DepartmentTable data={data} />
      <p className="glass-loose text-muted rounded-xl px-4 py-3 text-sm">Counted from this company&apos;s own records, {formatDateTime(data.as_of, data.timezone)}. What is called serious was judged by the AI employee that wrote the report.</p>
    </div>
  );
}

/** A card with a list. Without anything in it, it says so. */
function Block({ title, note, none, more, children }: { title: string; note?: string; none: string | false; more?: [path: string, text: string]; children: ReactNode }) {
  const { workspace } = useWorkspace();
  return (
    <Card className="min-w-0 p-5 text-sm">
      <h2 className="text-lg font-bold">{title}</h2>
      {note && <p className="text-muted italic">{note}</p>}
      {none ? <p className="text-muted mt-2">{none}</p> : <ul className="divide-line mt-1 divide-y">{children}</ul>}
      {more && <p className="mt-2"><Link href={`/w/${workspace.id}/${more[0]}`} className={link}>{more[1]}</Link></p>}
    </Card>
  );
}

function Said({ one }: { one: CentreOverview["risks"][number] }) {
  const { workspace } = useWorkspace();
  return (
    <li className="py-2.5">
      <p className="wrap-break-word">{one.text}</p>
      <p className="text-muted"><Link href={`/w/${workspace.id}/${one.period === "week" ? "weekly" : "daily"}/${one.report_id}`} className={link}>{one.department_name}</Link>, {one.kind}, {formatDay(one.report_date)}</p>
    </li>
  );
}

function Waiting({ data }: { data: CentreOverview }) {
  const { workspace } = useWorkspace();
  const { recommendations, approvals, decisions } = data;
  const nothing = recommendations.waiting === 0 && decisions.length === 0 && !approvals?.pending;
  return (
    <Card className="min-w-0 p-5 text-sm">
      <h2 className="text-lg font-bold">Waiting for your decision</h2>
      {nothing && <p className="text-muted mt-2">Nothing waits for you.</p>}
      {recommendations.weekly.length > 0 && (
        <section className="mt-3">
          <h3 className="font-semibold">Recommendations of the executive report</h3>
          <ul className="divide-line divide-y">
            {recommendations.weekly.map((one) => (
              <li key={one.id} className="flex flex-wrap items-start justify-between gap-2 py-2.5">
                <span className="min-w-0 flex-1 basis-48 wrap-break-word"><Link href={`/w/${workspace.id}/centre?tab=recommendations&recommendation=${one.id}`} className={link}>{one.action}</Link><span className="text-muted block">{one.department_name}, by {formatDay(one.due_on ?? one.suggested_due)}</span></span>
                <Badge tone={PRIORITIES[one.priority].tone}>{PRIORITIES[one.priority].text}</Badge>
              </li>
            ))}
          </ul>
          {recommendations.weekly_waiting > recommendations.weekly.length && <Link href={`/w/${workspace.id}/centre?tab=recommendations&show=waiting`} className={link}>All {recommendations.weekly_waiting}</Link>}
        </section>
      )}
      {recommendations.daily.length > 0 && (
        <section className="mt-3">
          <h3 className="font-semibold">Recommendations of daily reports</h3>
          <ul className="divide-line divide-y">{recommendations.daily.slice(0, 5).map((one) => <li key={one.id} className="py-2.5"><Link href={`/w/${workspace.id}/daily/${one.report_id}`} className={link}>{one.text}</Link><span className="text-muted block">{one.department_name}, {formatDay(one.report_date)}</span></li>)}</ul>
          {recommendations.daily_waiting > 5 && <p className="text-muted">And {recommendations.daily_waiting - 5} more, in the <Link href={`/w/${workspace.id}/daily`} className={link}>daily reports</Link>.</p>}
        </section>
      )}
      {decisions.length > 0 && <section className="mt-3"><h3 className="font-semibold">Decisions that departments asked for</h3><ul className="divide-line divide-y">{decisions.slice(0, 5).map((one, i) => <Said key={i} one={one} />)}</ul></section>}
      {approvals && approvals.oldest.length > 0 && (
        <section className="mt-3">
          <h3 className="font-semibold">Approvals waiting longest</h3>
          <ul className="divide-line divide-y">{approvals.oldest.map((one) => <li key={one.id} className="py-2.5"><Link href={`/w/${workspace.id}/approvals/${one.id}`} className={link}>{one.title}</Link><span className="text-muted block">{[one.asked_by, one.department_name, formatDateTime(one.created_at, data.timezone)].filter(Boolean).join(", ")}</span></li>)}</ul>
        </section>
      )}
    </Card>
  );
}

function DepartmentTable({ data }: { data: CentreOverview }) {
  const { workspace } = useWorkspace();
  const report = (line: ReportLine | null, base: string) => line ? <Link href={`/w/${workspace.id}/${base}/${line.id}`} aria-label={`${base === "daily" ? "Daily" : "Weekly"} report of ${line.department_name}: ${stateOf(line).text}`}><Badge tone={stateOf(line).tone}>{stateOf(line).text}</Badge></Link> : "–";
  return (
    <Card>
      <div className="p-5 pb-0"><h2 className="text-lg font-bold">Department performance</h2><p className="text-muted text-sm italic">Tasks over the last 30 days. KPIs over their own period. A dash means that there is nothing to count or that your role doesn&apos;t include it.</p></div>
      <div className="overflow-x-auto p-5" tabIndex={0} role="region" aria-label="Department performance">
        <table className="w-full min-w-3xl text-sm tabular-nums">
          <thead className="border-line border-b text-left"><tr>{["Department", "Daily", "Weekly", "Completed", "On time", "Overdue", "KPIs on target", "Day by day"].map((name) => <th key={name} scope="col" className="py-2 pr-4">{name}</th>)}</tr></thead>
          <tbody className="divide-line divide-y">
            {data.departments.map((one) => {
              const judged = (one.on_time ?? 0) + (one.late ?? 0);
              const kpis = one.kpis_on_target + one.kpis_off_target;
              const top = Math.max(1, ...one.days);
              return (
                <tr key={one.id}>
                  <th scope="row" className="py-2 pr-4 text-left font-medium"><Link href={`/w/${workspace.id}/centre?tab=departments&department=${one.id}`} className={link}>{one.name}</Link></th>
                  <td className="py-2 pr-4">{report(one.daily, "daily")}</td>
                  <td className="py-2 pr-4">{report(one.weekly, "weekly")}</td>
                  <td className="py-2 pr-4">{one.completed ?? "–"}</td>
                  <td className="py-2 pr-4 whitespace-nowrap">{judged > 0 ? `${Math.round(((one.on_time ?? 0) / judged) * 100)}% of ${judged}` : "–"}</td>
                  <td className={`py-2 pr-4 ${one.overdue ? "text-bad font-semibold" : ""}`}>{one.overdue ?? "–"}</td>
                  <td className="py-2 pr-4">{kpis > 0 ? `${one.kpis_on_target} of ${kpis}` : one.kpis_no_data > 0 ? "No data" : "–"}</td>
                  <td className="w-28 py-2">{one.completed ? <svg role="img" aria-label={`${count(one.completed, "task")} completed in 30 days`} viewBox="0 0 100 30" preserveAspectRatio="none" className="block h-6 w-24 overflow-visible"><path d={smooth(one.days.map((n, i) => [(i / Math.max(1, one.days.length - 1)) * 100, 28 - (n / top) * 24]))} fill="none" stroke="var(--series-1)" strokeWidth={2} strokeLinecap="round" vectorEffect="non-scaling-stroke" /></svg> : "–"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
