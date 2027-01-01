"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { MessageRow } from "@/components/collaboration";
import { useWorkspace } from "@/components/workspace-context";
import { Badge, Card } from "@ui/feedback";
import { SelectField } from "@ui/field";
import { formatDay } from "@ui/format";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import type { ArchivedReport, ComparedFigure, ReportAuthor } from "@/lib/api/client";
import { reportArchiveQuery, reportComparisonQuery, reportConnectionsQuery } from "@/lib/api/queries";
import { compared, periodOf, reportPlace } from "@/lib/daily";
import { words } from "@/lib/labels";
import { figure, KPI_STATES } from "@/lib/performance";

const link = "text-brand font-medium underline underline-offset-4";

/** Jumps to the sections of a report. It lists the headings that are there, so none can be forgotten. */
export function Contents({ of }: { of: string }) {
  const [parts, setParts] = useState<string[]>([]);
  const headings = () => [...(document.getElementById(of)?.querySelectorAll("h2") ?? [])];
  useEffect(() => {
    const box = document.getElementById(of);
    if (!box) return;
    const look = () => setParts((before) => {
      const now = [...box.querySelectorAll("h2")].map((h) => h.textContent ?? "");
      return now.join("\n") === before.join("\n") ? before : now;
    });
    const frame = requestAnimationFrame(look);
    const watch = new MutationObserver(look);
    watch.observe(box, { childList: true, subtree: true });
    return () => { cancelAnimationFrame(frame); watch.disconnect(); };
  }, [of]);
  if (parts.length < 2) return null;
  function go(at: number) {
    const heading = headings()[at];
    if (!heading) return;
    heading.tabIndex = -1;
    heading.focus({ preventScroll: true });
    heading.style.scrollMarginTop = "7rem";
    heading.scrollIntoView({ block: "start" });
  }
  return (
    <nav aria-label="Sections of the report" className="glass-plate sticky top-2 z-20 rounded-xl px-4 py-3 print:hidden">
      <SelectField
        label="Go to section" value="" placeholder="Choose a section" onChange={(e) => go(Number(e.target.value))}
        options={parts.map((text, i) => ({ value: String(i), label: text }))}
      />
    </nav>
  );
}

const Part = ({ title, note, children }: { title: string; note?: string; children: ReactNode }) => (
  <Card className="min-w-0 p-5">
    <h2 className="text-lg font-bold">{title}</h2>
    {note && <p className="text-muted text-sm italic">{note}</p>}
    <div className="mt-3 text-sm">{children}</div>
  </Card>
);
const None = ({ children }: { children: ReactNode }) => <p className="text-muted text-sm">{children}</p>;

/** What the report is tied to today: its tasks, documents and messages, and who wrote it. */
export function ReportLinks({ reportId }: { reportId: string }) {
  const { workspace, can } = useWorkspace();
  const found = useQuery(reportConnectionsQuery(workspace.id, reportId));
  return (
    <QueryState query={found}>
      {({ author, tasks, documents, messages, not_shown }) => (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          <Part title="Linked tasks" note="As they are today. The report shows them as they were.">
            {tasks.length === 0 ? <None>{can("tasks.read") ? "No task is linked." : "Your role doesn't include tasks."}</None> : (
              <ul className="divide-line divide-y">
                {tasks.map((task) => (
                  <li key={task.id} className="flex flex-wrap items-start justify-between gap-2 py-2">
                    <span className="min-w-0 flex-1 basis-40 wrap-break-word"><Link href={`/w/${workspace.id}/tasks/${task.id}`} className={link}>{task.title}</Link><span className="text-muted block">{[task.who, task.due_on && `due ${formatDay(task.due_on)}`].filter(Boolean).join(", ")}</span></span>
                    <Badge tone={task.status === "done" ? "good" : "neutral"}>{words(task.status)}</Badge>
                  </li>
                ))}
              </ul>
            )}
          </Part>
          <Part title="Related documents">
            {documents.length === 0 ? <None>{can("documents.read") ? "No document is linked." : "Your role doesn't include documents."}</None> : (
              <ul className="space-y-1">{documents.map((one) => <li key={one.id} className="wrap-break-word"><Link href={`/w/${workspace.id}/documents/${one.id}`} className={link}>{one.name}</Link></li>)}</ul>
            )}
            {not_shown > 0 && <p className="text-muted mt-3">{not_shown} more {not_shown === 1 ? "record isn't" : "records aren't"} shown: deleted since, or not open to you.</p>}
          </Part>
          <Part title="Messages between AI employees" note="About these tasks, and to or from the author in the time of the report.">
            {messages.length === 0 ? <None>None that you may see.</None> : <ul className="divide-line divide-y">{messages.map((one) => <MessageRow key={one.id} message={one} linked />)}</ul>}
          </Part>
          {author && <Author author={author} />}
        </div>
      )}
    </QueryState>
  );
}

const Row = ({ name, children }: { name: string; children: ReactNode }) => (
  <div className="min-w-0"><dt className="text-muted">{name}</dt><dd className="font-medium wrap-break-word whitespace-pre-line">{children}</dd></div>
);

function Author({ author }: { author: ReportAuthor }) {
  const { workspace } = useWorkspace();
  const { profile } = author;
  const changed = author.version !== null && author.version !== author.current_version;
  return (
    <Part title="Who wrote it" note="The AI employee as it was then. Later changes don't alter this.">
      <dl className="grid grid-cols-2 gap-3">
        <Row name="Name then">{author.name}</Row>
        <Row name="Version">{author.version ?? "Unknown"}</Row>
        {profile && <><Row name="Job title">{profile.job_title}</Row><Row name="Hashtag">#{profile.hashtag}</Row></>}
        <Row name="Department then">{author.department_name || "The whole company"}</Row>
        <Row name="AI model">{author.model ? `${author.model} (${words(author.provider)})${author.simulated ? ", simulated" : ""}` : "None was used"}</Row>
      </dl>
      <p className="mt-3">
        {changed ? <>Changed since: it is now version {author.current_version}{author.name_now !== author.name && <> and called <strong>{author.name_now}</strong></>}{author.department_now && author.department_now !== author.department_name && <>, in {author.department_now}</>}. </> : "It hasn't changed since. "}
        <Link href={`/w/${workspace.id}/agents/${author.agent_id}`} className={link}>Open it as it is now</Link>
      </p>
      {profile && (
        <details className="mt-2">
          <summary className="text-brand min-h-8 cursor-pointer py-1.5 font-medium">Its setup at the time</summary>
          <dl className="bg-(--well) mt-1 space-y-3 rounded-xl p-3">
            {author.version_from && <Row name="Saved">{formatDateTime(author.version_from, workspace.timezone)}{author.changed_by && `, ${author.changed_by}`}</Row>}
            <Row name="Independence">{words(profile.autonomy ?? "advisory")}</Row>
            <Row name="Responsibilities">{profile.responsibilities?.join("\n") || "None"}</Row>
            <Row name="Instructions">{profile.system_instructions || "None of its own"}</Row>
            <Row name="Tools">{profile.tools?.map(words).join(", ") || "None"}</Row>
            <Row name="KPIs">{profile.kpis?.map((kpi) => `${kpi.name}: ${kpi.target}`).join("\n") || "None"}</Row>
          </dl>
        </details>
      )}
    </Part>
  );
}

/** A report next to an earlier one of the same kind. */
export function ReportComparison({ reportId }: { reportId: string }) {
  const { workspace } = useWorkspace();
  const [other, setOther] = useState("");
  const found = useQuery(reportComparisonQuery(workspace.id, reportId, other));
  return <QueryState query={found}>{(data) => <Compared now={data.now} before={data.before} figures={data.figures} kpis={data.kpis} texts={data.texts} onChoose={setOther} />}</QueryState>;
}

function Compared({ now, before, figures, kpis, texts, onChoose }: {
  now: ArchivedReport; before: ArchivedReport | null; figures: ComparedFigure[]; kpis: ComparedFigure[];
  texts: { title: string; now: string[]; before: string[] }[]; onChoose: (id: string) => void;
}) {
  const { workspace } = useWorkspace();
  const others = useQuery(reportArchiveQuery(workspace.id, { kind: now.kind, period: now.period, department_id: now.department_id ?? undefined, status: "submitted", page_size: 60 }));
  const choices = (others.data?.items ?? []).filter((one) => one.id !== now.id);
  if (!before) return <Part title="Compared with an earlier report"><None>There is no earlier report of this kind yet.</None></Part>;
  return (
    <Part title="Compared with an earlier report" note="The figures were counted by Imboni when each report was written.">
      <div className="max-w-sm"><SelectField label="Compare with" value={before.id} options={(choices.some((one) => one.id === before.id) ? choices : [before, ...choices]).map((one) => ({ value: one.id, label: periodOf(one) }))} onChange={(e) => onChoose(e.target.value)} /></div>
      <Table title="Figures" rows={figures} now={now} before={before} />
      {kpis.length > 0 && <Table title="KPIs" rows={kpis} now={now} before={before} kpis />}
      <details className="mt-4">
        <summary className="text-brand min-h-8 cursor-pointer py-1.5 font-medium">What the two reports say</summary>
        <div className="mt-2 space-y-4">
          {texts.map((text) => (
            <section key={text.title}>
              <h3 className="font-semibold">{text.title}</h3>
              <div className="mt-1 grid gap-3 sm:grid-cols-2">
                {([[now, text.now], [before, text.before]] as const).map(([report, lines]) => (
                  <div key={report.id} className="bg-(--well) min-w-0 rounded-xl p-3">
                    <p className="text-muted italic">{periodOf(report)}</p>
                    {lines.length === 0 ? <p>Nothing</p> : <ul className="mt-1 space-y-1">{lines.map((line, i) => <li key={i} className="wrap-break-word">{line}</li>)}</ul>}
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>
      </details>
      <p className="mt-2"><Link href={`/w/${workspace.id}/${reportPlace(before)}`} className={link}>Open the earlier report</Link></p>
    </Part>
  );
}

const TONES = { good: "text-good", bad: "text-bad", neutral: "text-muted" } as const;

function Table({ title, rows, now, before, kpis = false }: { title: string; rows: ComparedFigure[]; now: ArchivedReport; before: ArchivedReport; kpis?: boolean }) {
  return (
    <div className="mt-4 overflow-x-auto" tabIndex={0} role="region" aria-label={title}>
      <table className="w-full min-w-md tabular-nums">
        <thead className="border-line border-b text-left"><tr><th scope="col" className="py-2 pr-4">{title}</th><th scope="col" className="py-2 pr-4">{periodOf(now)}</th><th scope="col" className="py-2 pr-4">{periodOf(before)}</th><th scope="col" className="py-2">Change</th></tr></thead>
        <tbody className="divide-line divide-y">
          {rows.map((row) => {
            const change = compared(row);
            const cell = (value: number | null, state: string) => <>{figure(value, row.unit ?? "")}{kpis && state in KPI_STATES && <span className="text-muted block">{KPI_STATES[state as keyof typeof KPI_STATES].label}</span>}</>;
            return (
              <tr key={row.name}>
                <th scope="row" className="py-2 pr-4 text-left font-medium">{row.name}</th>
                <td className="py-2 pr-4">{cell(row.now, row.state_now ?? "")}</td>
                <td className="py-2 pr-4">{cell(row.before, row.state_before ?? "")}</td>
                <td className={`py-2 ${TONES[change.tone]}`}>{change.text}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
