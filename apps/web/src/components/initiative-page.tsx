"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Fact, Facts } from "@/components/agent-page";
import { RunStatus, Simulated } from "@/components/ai-bits";
import { InitiativeStatus, IssueRow, MessageRow, ReportBody, ReviewBadge } from "@/components/collaboration";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { money, toMicros } from "@/lib/ai";
import { api, unwrap, type ExecutiveReport, type Initiative, type Run, type WorkItem } from "@/lib/api/client";
import { initiativeQuery, workspaceKey } from "@/lib/api/queries";
import { words } from "@/lib/labels";

const link = "text-brand inline-block min-h-6 font-semibold underline underline-offset-4";

export function InitiativePage({ initiativeId }: { initiativeId: string }) {
  const { workspace } = useWorkspace();
  const found = useQuery(initiativeQuery(workspace.id, initiativeId));
  return (
    <>
      <Link href={`/w/${workspace.id}/chief`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All requests</Link>
      <QueryState query={found}>{(data) => <View of={data} />}</QueryState>
    </>
  );
}

function View({ of }: { of: Initiative }) {
  const { workspace, open } = useWorkspace();
  const [dialog, setDialog] = useState<"stop" | "limits">();
  const names = Object.fromEntries(of.items.map((item) => [item.key, item.title]));
  const path = { params: { path: { workspace_id: workspace.id, initiative_id: of.id } } };
  const options = { refresh: workspaceKey(workspace.id), onDone: () => setDialog(undefined) };
  const stop = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/initiatives/{initiative_id}/stop", path)), message: "The request was stopped", ...options,
  });
  const limits = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/initiatives/{initiative_id}/limits", {
      ...path, body: { budget_micros: toMicros(values.number("budget")), due_on: values.id("due_on") },
    })),
    message: "Limits saved", ...options,
  });
  const [latest, ...older] = of.reports;
  const working = Boolean(of.chief_work) || of.items.some((item) => item.status === "working");
  const unresolved = of.issues.filter((issue) => issue.status === "open");
  const resolved = of.issues.filter((issue) => issue.status === "resolved");
  return (
    <>
      <PageHeader
        title={of.title} description={`${of.chief_name} (AI) for ${of.requested_by_name}`}
        action={open && (of.can_act || of.can_stop) && (
          <div className="flex gap-2">
            {of.can_act && <Button variant="secondary" onClick={() => setDialog("limits")}>Limits</Button>}
            {of.can_stop && <Button variant="danger" onClick={() => setDialog("stop")}>Stop</Button>}
          </div>
        )}
      />
      <div className="mb-6 space-y-3">
        <div role="status" className="flex flex-wrap gap-2">
          <InitiativeStatus of={of} />
          {(of.is_overdue || of.items_late > 0) && <Badge tone="bad">Late</Badge>}
          {of.simulated && <Simulated />}
        </div>
        {of.simulated && <Notice tone="warn">A test stand-in answered here, not a real AI service. The recorded steps are real, but the text and costs aren&apos;t.</Notice>}
        {of.stop_reason && <Notice>{of.stop_reason}</Notice>}
        {of.chief_work && (
          <p className="text-sm">{of.chief_name} is {of.chief_work.reason === "report" ? "bringing the results together" : "working on your message"}. <Link href={`/w/${workspace.id}/work/${of.chief_work.run_id}`} className={link}>See how</Link></p>
        )}
      </div>
      <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
        <div className="contents lg:grid lg:min-w-0 lg:gap-4">
          {of.plan && <Plan of={of} plan={of.plan} names={names} />}
          {latest && <Report of={of} report={latest} older={older} />}
          {unresolved.length > 0 && <Section title="Unresolved issues"><ul className="divide-line divide-y">{unresolved.map((issue) => <IssueRow key={issue.id} issue={issue} named={names} />)}</ul></Section>}
          {of.items.length > 0 && (
            <Section title="Who does what" note="From Imboni's own records.">
              <ul className="divide-line divide-y">{of.items.map((item) => <Part key={item.id} item={item} names={names} />)}</ul>
            </Section>
          )}
          <div className="order-1 min-w-0 lg:order-none">
            {of.messages.length > 0 && (
              <Section title="Between AI employees" note="Each one sees only the messages addressed to it.">
                <details>
                  <summary className="text-brand flex min-h-11 items-center text-sm font-semibold">Show {of.messages.length} messages</summary>
                  <ol className="divide-line divide-y">{of.messages.map((message) => <MessageRow key={message.id} message={message} />)}</ol>
                </details>
              </Section>
            )}
          </div>
          {resolved.length > 0 && <Section title="Resolved issues"><ul className="divide-line divide-y">{resolved.map((issue) => <IssueRow key={issue.id} issue={issue} named={names} />)}</ul></Section>}
        </div>
        <div className="grid min-w-0 gap-4">
          <Conversation of={of} />
          <Section title="Details">
            <Facts>
              <Fact label="Ready by">{of.due_on ? formatDay(of.due_on) : "No deadline"}</Fact>
              <Fact label="Estimated cost">{`${money(of.cost_micros)} of at most ${money(of.budget_micros)}${working ? ". Includes money set aside for work in progress" : ""}`}</Fact>
              <Fact label="Attached files">{of.documents.length > 0 ? of.documents.join("\n") : "None"}</Fact>
              <Fact label="Asked on">{formatDateTime(of.created_at, workspace.timezone)}</Fact>
              {of.finished_at && <Fact label="Ended on">{formatDateTime(of.finished_at, workspace.timezone)}</Fact>}
            </Facts>
          </Section>
        </div>
      </div>
      {dialog === "stop" && (
        <FormDialog title="Stop this request?" submit="Stop request" tone="danger" saving={stop} onSubmit={() => stop.mutate()} onClose={() => setDialog(undefined)}>
          <p className="text-sm">All work on it stops and its open tasks are cancelled. Actions already taken stay. It can&apos;t go on afterwards.</p>
        </FormDialog>
      )}
      {dialog === "limits" && (
        <FormDialog title="Limits" submit="Save limits" saving={limits} onSubmit={(values) => limits.mutate(values)} onClose={() => setDialog(undefined)}>
          <TextField label="Spending limit in US dollars" name="budget" type="number" min={0.01} max={1000} step={0.01} defaultValue={of.budget_micros / 1e6} required hint="For all AI work on this request. Work stops when it is reached." />
          <TextField label="Ready by" name="due_on" type="date" defaultValue={of.due_on ?? ""} />
        </FormDialog>
      )}
    </>
  );
}

function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <Card className="min-w-0 p-4 sm:p-5">
      <h2 className="font-semibold">{title}</h2>
      {note && <p className="text-muted text-sm">{note}</p>}
      <div className="mt-3">{children}</div>
    </Card>
  );
}

function Plan({ of, plan, names }: { of: Initiative; plan: NonNullable<Initiative["plan"]>; names: Record<string, string> }) {
  const { workspace, open } = useWorkspace();
  const titles = { ...names, ...Object.fromEntries(plan.items.map((item) => [item.key, item.title])) };
  const start = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/initiatives/{initiative_id}/plan/confirm", {
      params: { path: { workspace_id: workspace.id, initiative_id: of.id } }, body: { version: plan.version },
    })),
    message: "The work starts now", refresh: workspaceKey(workspace.id),
  });
  return (
    <Section title="Proposed plan" note="Written by AI. Nobody has started.">
      <p className="text-sm wrap-break-word whitespace-pre-wrap">{plan.summary}</p>
      <ol className="divide-line mt-3 divide-y">
        {plan.items.map((item) => (
          <li key={item.key} className="py-3 text-sm">
            <h3 className="font-medium wrap-break-word">{item.title}</h3>
            <p className="wrap-break-word">{item.agent_name}{item.department_name && `, ${item.department_name}`} · {item.due_on ? `by ${formatDay(item.due_on)}` : "no deadline"} · {item.priority} priority</p>
            <p className="text-muted wrap-break-word">{item.depends_on.length > 0 ? `After: ${item.depends_on.map((key) => titles[key] ?? key).join(", ")}` : "Starts right away"}</p>
            <details>
              <summary className="text-brand flex min-h-8 items-center font-semibold">Show the instruction<span className="sr-only"> for {item.title}</span></summary>
              <dl className="bg-sunken mt-1 space-y-3 rounded-lg p-3 wrap-break-word whitespace-pre-wrap">
                <div><dt className="text-muted">What to do</dt><dd>{item.instruction}</dd></div>
                {item.context && <div><dt className="text-muted">What it is told</dt><dd>{item.context}</dd></div>}
                <div><dt className="text-muted">Expected result</dt><dd>{item.deliverable}</dd></div>
                <div><dt className="text-muted">Files it gets</dt><dd>{item.documents.length > 0 ? item.documents.join(", ") : "None"}</dd></div>
                <div><dt className="text-muted">Its way of working</dt><dd>{words(item.autonomy)}. This plan doesn&apos;t change it.</dd></div>
              </dl>
            </details>
          </li>
        ))}
      </ol>
      {of.can_act && open && (
        <div className="mt-3 space-y-3">
          {start.error && <Notice tone="error">{start.error.message}</Notice>}
          <Button busy={start.isPending} onClick={() => start.mutate()}>Start this plan</Button>
          <p className="text-muted text-sm">To change something, write to {of.chief_name}. Starting it doesn&apos;t approve any sensitive action: those still ask you one by one.</p>
        </div>
      )}
    </Section>
  );
}

function Report({ of, report, older }: { of: Initiative; report: ExecutiveReport; older: ExecutiveReport[] }) {
  const { workspace, open } = useWorkspace();
  const [asking, setAsking] = useState(false);
  const review = useSave({
    save: (body: { decision: "accepted" | "changes_requested"; note: string }) =>
      unwrap(api.POST("/v1/workspaces/{workspace_id}/initiatives/{initiative_id}/reports/{executive_report_id}/review", {
        params: { path: { workspace_id: workspace.id, initiative_id: of.id, executive_report_id: report.id } }, body,
      })),
    message: (_, { decision }) => (decision === "accepted" ? "Report accepted. The request is done" : "Your changes were asked for"),
    refresh: workspaceKey(workspace.id), onDone: () => setAsking(false),
  });
  return (
    <Section title="Executive report">
      <ReportBody report={report} />
      {of.can_act && open && of.status === "report_review" && report.review === "waiting" && (
        <div className="mt-4 space-y-3">
          {review.error && !asking && <Notice tone="error">{review.error.message}</Notice>}
          <div className="flex flex-wrap gap-2">
            <Button busy={review.isPending && !asking} onClick={() => review.mutate({ decision: "accepted", note: "" })}>Accept and finish</Button>
            <Button variant="secondary" onClick={() => setAsking(true)}>Ask for changes</Button>
          </div>
        </div>
      )}
      {older.length > 0 && (
        <details className="mt-4 text-sm">
          <summary className="text-brand flex min-h-11 items-center font-semibold">Earlier versions</summary>
          <ul className="space-y-6">{older.map((old) => <li key={old.id}><details><summary className="flex min-h-11 items-center gap-2">Version {old.version} <ReviewBadge report={old} /></summary><ReportBody report={old} /></details></li>)}</ul>
        </details>
      )}
      {asking && (
        <FormDialog title="Ask for changes" submit="Ask for changes" saving={review} onSubmit={(values) => review.mutate({ decision: "changes_requested", note: values.text("note") })} onClose={() => setAsking(false)}>
          <TextArea label="What should change?" name="note" maxLength={5000} required />
        </FormDialog>
      )}
    </Section>
  );
}

const PART = {
  waiting: { label: "Not started", tone: "neutral" }, working: { label: "Working", tone: "good" }, blocked: { label: "Stands still", tone: "bad" },
  delivered: { label: "Delivered", tone: "good" }, skipped: { label: "Left out", tone: "neutral" },
} as const;

function Part({ item, names }: { item: WorkItem; names: Record<string, string> }) {
  const { workspace } = useWorkspace();
  const details = [
    item.owner_name ?? "Nobody", item.department_name, item.due_on && `due ${formatDay(item.due_on)}`, item.cost_micros > 0 && `about ${money(item.cost_micros)}`,
  ].filter(Boolean).join(" · ");
  return (
    <li className="py-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="min-w-0 font-medium wrap-break-word">{item.title}</h3>
        <div className="flex gap-2">
          {item.is_late && <Badge tone="bad">Late</Badge>}
          {item.status === "working" && item.run_status
            ? <RunStatus run={{ status: item.run_status as Run["status"], outcome: null }} /> : <Badge tone={PART[item.status].tone}>{PART[item.status].label}</Badge>}
        </div>
      </div>
      <p className="text-muted wrap-break-word">{details}</p>
      {item.depends_on.length > 0 && <p className="text-muted wrap-break-word">After: {item.depends_on.map((key) => names[key] ?? key).join(", ")}</p>}
      {item.status === "working" && item.run_status === "waiting_approval" && <p><Link href={`/w/${workspace.id}/approvals`} className={link}>Open approvals<span className="sr-only"> for {item.title}</span></Link></p>}
      {item.summary && <p className="mt-1 wrap-break-word whitespace-pre-wrap">{item.summary}</p>}
      {item.answer && (
        <details>
          <summary className="text-brand flex min-h-8 items-center font-semibold">Show the full result<span className="sr-only"> of {item.title}</span></summary>
          <p className="bg-sunken mt-1 rounded-lg p-3 wrap-break-word whitespace-pre-wrap">{item.answer}</p>
        </details>
      )}
      {item.run_id && <Link href={`/w/${workspace.id}/work/${item.run_id}`} className={link}>See how it was done<span className="sr-only">: {item.title}</span></Link>}
    </li>
  );
}

function Conversation({ of }: { of: Initiative }) {
  const { workspace, open } = useWorkspace();
  const path = { params: { path: { workspace_id: workspace.id, initiative_id: of.id } } };
  const refresh = workspaceKey(workspace.id);
  const [sent, setSent] = useState(0); // a new form after each message, so it is empty again
  const send = useSave({
    save: (body: string) => unwrap(api.POST("/v1/workspaces/{workspace_id}/initiatives/{initiative_id}/messages", { ...path, body: { body } })),
    message: `Sent to ${of.chief_name}`, refresh, onDone: () => setSent(sent + 1),
  });
  const close = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/initiatives/{initiative_id}/close", path)), message: "The request is done", refresh,
  });
  return (
    <Section title="Conversation">
      <ol className="space-y-3 text-sm">
        {of.conversation.map((message) => (
          <li key={message.id} className={`rounded-lg p-3 ${message.kind === "instruction" ? "bg-brand-soft ml-6" : "bg-sunken mr-6"}`}>
            <p className="font-medium wrap-break-word">{message.sender_name}{message.kind === "reply" && " (AI)"}</p>
            <p className="wrap-break-word whitespace-pre-wrap">{message.instruction}</p>
            <p className="mt-1 text-xs">{formatDateTime(message.created_at, workspace.timezone)}</p>
          </li>
        ))}
      </ol>
      {of.can_act && open && (
        <form key={sent} className="mt-4 space-y-3" onSubmit={(event) => { event.preventDefault(); send.mutate(String(new FormData(event.currentTarget).get("body"))); }}>
          {(send.error ?? close.error) && <Notice tone="error">{(send.error ?? close.error)!.message}</Notice>}
          <TextArea label={`Write to ${of.chief_name}`} name="body" rows={3} maxLength={5000} required hint={of.plan ? "This sets the proposed plan aside and asks for a new one." : undefined} />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" busy={send.isPending}>Send</Button>
            {of.status === "answered" && <Button variant="secondary" busy={close.isPending} onClick={() => close.mutate()}>That&apos;s all, close it</Button>}
          </div>
        </form>
      )}
    </Section>
  );
}
