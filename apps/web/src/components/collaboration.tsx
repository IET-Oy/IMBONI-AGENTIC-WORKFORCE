"use client";
import Link from "next/link";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Simulated } from "@/components/ai-bits";
import { Button } from "@ui/button";
import { Badge, Notice } from "@ui/feedback";
import { TextArea } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { api, unwrap, type CollaborationMessage, type ExecutiveReport, type InitiativeSummary, type Issue } from "@/lib/api/client";
import { workspaceKey } from "@/lib/api/queries";
import { money } from "@/lib/ai";

type Tone = "neutral" | "good" | "warn" | "bad";
const STATUS: Record<InitiativeSummary["status"], { label: string; tone: Tone }> = {
  planning: { label: "Thinking it through", tone: "good" }, plan_review: { label: "Plan to look at", tone: "warn" },
  active: { label: "In progress", tone: "good" }, needs_answer: { label: "Needs an answer", tone: "warn" },
  reporting: { label: "Bringing it together", tone: "good" }, report_review: { label: "Report to review", tone: "warn" },
  answered: { label: "Answered", tone: "neutral" }, done: { label: "Done", tone: "good" }, stopped: { label: "Stopped", tone: "neutral" },
};
export const InitiativeStatus = ({ of }: { of: Pick<InitiativeSummary, "status"> }) => <Badge tone={STATUS[of.status].tone}>{STATUS[of.status].label}</Badge>;

const ISSUE: Record<Issue["kind"], string> = {
  question: "Question", blocked: "Stuck", late: "Late", risk: "Risk", conflict: "Contradiction", decision: "Decision",
};

/** `named` turns the keys of the work it is about into titles. */
export function IssueRow({ issue, named, linked }: { issue: Issue; named?: Record<string, string>; linked?: boolean }) {
  const { workspace, open } = useWorkspace();
  const [step, setStep] = useState<"continue" | "skip" | "note">();
  const resolve = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/issues/{issue_id}/resolve", {
      params: { path: { workspace_id: workspace.id, issue_id: issue.id } }, body: { action: step!, note: values.text("note") },
    })),
    message: "Your decision is saved", refresh: workspaceKey(workspace.id), onDone: () => setStep(undefined),
  });
  const about = issue.about.map((key) => named?.[key]).filter(Boolean);
  const texts = {
    continue: { title: "Go on with this work", submit: "Go on", label: "Your answer (optional)", hint: "Its owner sees this and starts again." },
    skip: { title: "Leave this work out?", submit: "Leave it out", label: "Why (optional)", hint: "The rest goes on without it. The report says that it is missing." },
    note: { title: "Your decision", submit: "Save decision", label: "What you decided", hint: "The Chief of Staff sees this next time it works on the request." },
  } as const;
  return (
    <li className="py-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={issue.status === "resolved" ? "neutral" : issue.severity === "high" ? "bad" : "warn"}>{ISSUE[issue.kind]}</Badge>
        {issue.status === "resolved" && <Badge tone="good">Resolved</Badge>}
        <h3 className="min-w-0 font-medium wrap-break-word">{issue.title}</h3>
      </div>
      {issue.details && <p className="mt-1 wrap-break-word whitespace-pre-wrap">{issue.details}</p>}
      {about.length > 1 && <p className="text-muted mt-1 wrap-break-word">Between: {about.join(" and ")}</p>}
      <p className="text-muted mt-1 wrap-break-word">
        {issue.raised_by_name ? `Raised by ${issue.raised_by_name} (AI)` : "Noticed by Imboni"} · {formatDateTime(issue.created_at, workspace.timezone)}
        {linked && <> · <Link href={`/w/${workspace.id}/chief/${issue.initiative_id}`} className="text-brand inline-block min-h-6 font-semibold underline underline-offset-4">{issue.initiative_title}</Link></>}
      </p>
      {issue.resolution && <p className="bg-sunken mt-2 rounded-lg p-3 wrap-break-word whitespace-pre-wrap">{issue.resolved_by_name ? `${issue.resolved_by_name}: ` : ""}{issue.resolution}</p>}
      {issue.can_resolve && open && (
        <div className="mt-2 flex flex-wrap gap-2">
          {issue.needs_step ? (
            <>
              <Button variant="secondary" aria-label={`${issue.kind === "question" ? "Answer" : "Try again"}: ${issue.title}`} onClick={() => setStep("continue")}>{issue.kind === "question" ? "Answer" : "Try again"}</Button>
              <Button variant="quiet" aria-label={`Leave out: ${issue.title}`} onClick={() => setStep("skip")}>Leave it out</Button>
            </>
          ) : <Button variant="secondary" aria-label={`Decide: ${issue.title}`} onClick={() => setStep("note")}>Decide</Button>}
        </div>
      )}
      {step && (
        <FormDialog title={texts[step].title} submit={texts[step].submit} saving={resolve} onSubmit={(values) => resolve.mutate(values)} onClose={() => setStep(undefined)}>
          <p className="text-sm wrap-break-word">{issue.title}</p>
          <TextArea label={texts[step].label} name="note" maxLength={5000} hint={texts[step].hint} required={step === "note"} />
        </FormDialog>
      )}
    </li>
  );
}

const KIND: Record<CollaborationMessage["kind"], string> = {
  instruction: "Instruction", reply: "Reply", assignment: "Work passed on", handover: "Result handed over", question: "Question", guidance: "Answer from a person", result: "Result",
};
const MESSAGE: Record<CollaborationMessage["status"], { label: string; tone: Tone }> = {
  sent: { label: "Not read yet", tone: "neutral" }, received: { label: "Being worked on", tone: "good" }, answered: { label: "Answered", tone: "good" },
  failed: { label: "Failed", tone: "bad" }, withdrawn: { label: "Withdrawn", tone: "neutral" },
};

/** One message of the protocol between AI employees, with everything it carried. */
export function MessageRow({ message, linked }: { message: CollaborationMessage; linked?: boolean }) {
  const { workspace } = useWorkspace();
  const { documents, results_of: results } = message.data_scope;
  const shared = [...documents, ...results.map((key) => `the result of ${key}`)];
  // A result needs no answer, so what became of it says nothing.
  const status = message.kind === "result" ? undefined : MESSAGE[message.status];
  return (
    <li className="py-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="min-w-0 font-medium wrap-break-word">{message.sender_name} <span aria-hidden>→</span><span className="sr-only">to</span> {message.recipient_name}</span>
        <Badge>{KIND[message.kind]}</Badge>
        {status && <Badge tone={status.tone}>{status.label}</Badge>}
      </div>
      <p className="mt-1 line-clamp-3 wrap-break-word whitespace-pre-wrap">{message.instruction}</p>
      <p className="text-muted mt-1 wrap-break-word">
        {formatDateTime(message.created_at, workspace.timezone)}
        {linked && message.initiative_id && <> · <Link href={`/w/${workspace.id}/chief/${message.initiative_id}`} className="text-brand inline-block min-h-6 font-semibold underline underline-offset-4">{message.initiative_title}</Link></>}
      </p>
      <details>
        <summary className="text-brand flex min-h-8 items-center font-semibold">Show everything<span className="sr-only"> from {message.sender_name} to {message.recipient_name}</span></summary>
        <dl className="bg-sunken mt-1 space-y-3 rounded-lg p-3 wrap-break-word whitespace-pre-wrap">
          <Row label="Task">{message.task_title}</Row>
          <Row label="Message">{message.instruction}</Row>
          <Row label="Context">{message.context}</Row>
          <Row label="Expected">{message.deliverable}</Row>
          <Row label="Deadline and priority">{`${message.due_on ? formatDay(message.due_on) : "No deadline"}, ${message.priority} priority`}</Row>
          <Row label="Data it may use for this">{shared.length > 0 ? shared.join(", ") : "Nothing extra"}</Row>
        </dl>
        {message.execution_id && <Link href={`/w/${workspace.id}/work/${message.execution_id}`} className="text-brand mt-2 inline-block min-h-6 font-semibold underline underline-offset-4">Open the work<span className="sr-only"> of {KIND[message.kind].toLowerCase()} from {message.sender_name}</span></Link>}
      </details>
    </li>
  );
}
const Row = ({ label, children }: { label: string; children: string }) => children && <div><dt className="text-muted">{label}</dt><dd>{children}</dd></div>;

const REVIEW = {
  waiting: { label: "To review", tone: "warn" }, accepted: { label: "Accepted", tone: "good" },
  changes_requested: { label: "Changes asked", tone: "neutral" }, replaced: { label: "Replaced", tone: "neutral" },
} as const;

export const ReviewBadge = ({ report }: { report: ExecutiveReport }) => <Badge tone={REVIEW[report.review].tone}>{REVIEW[report.review].label}</Badge>;

export function ReportBody({ report }: { report: ExecutiveReport }) {
  const { workspace } = useWorkspace();
  const { body, facts } = report;
  const items = Object.fromEntries(facts.items.map((item) => [item.key, item]));
  return (
    <div className="space-y-5 text-sm">
      {report.simulated && <Notice tone="warn">A test stand-in wrote this, not a real AI service.</Notice>}
      <div>
        <div className="flex flex-wrap items-center gap-2"><ReviewBadge report={report} />{report.simulated && <Simulated />}<span className="text-muted">Version {report.version}, {formatDateTime(report.created_at, workspace.timezone)}</span></div>
        <h3 className="mt-2 text-lg font-semibold wrap-break-word">{body.headline}</h3>
        <p className="mt-1 wrap-break-word whitespace-pre-wrap">{body.summary}</p>
      </div>
      {body.decisions.length > 0 && <List title="For you to decide" items={body.decisions} />}
      <div>
        <h4 className="font-semibold">By department</h4>
        <ul className="divide-line divide-y">
          {body.findings.map((finding) => {
            const item = items[finding.item_key];
            return (
              <li key={finding.item_key} className="py-3">
                <p className="font-medium wrap-break-word">{item?.owner ?? "Nobody"}: {item?.title ?? finding.item_key}{item?.status === "skipped" && " (left out)"}</p>
                <p className="wrap-break-word whitespace-pre-wrap">{finding.finding}</p>
              </li>
            );
          })}
        </ul>
      </div>
      {body.next_steps.length > 0 && <List title="Suggested next steps" items={body.next_steps} />}
      <div className="bg-sunken rounded-lg p-3">
        <h4 className="font-semibold">Counted by Imboni</h4>
        <p className="text-muted">From its own records when the report was written, not from the AI.</p>
        <p className="mt-1">{facts.delivered} of {facts.items.length} delivered · {facts.skipped} left out · {facts.late} late · {facts.open_issues} open issues · about {money(facts.cost_micros)}</p>
      </div>
      {report.review_note && <p className="wrap-break-word whitespace-pre-wrap"><span className="font-medium">{report.reviewed_by_name} wrote:</span> {report.review_note}</p>}
      <p className="text-muted">Written by {report.written_by} (AI). Check it before you rely on it.</p>
    </div>
  );
}
const List = ({ title, items }: { title: string; items: string[] }) => (
  <div><h4 className="font-semibold">{title}</h4><ul className="mt-1 list-disc space-y-1 pl-5">{items.map((item, i) => <li key={i} className="wrap-break-word">{item}</li>)}</ul></div>
);
