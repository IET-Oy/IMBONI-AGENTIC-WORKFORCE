"use client";
import { useQuery } from "@tanstack/react-query";
import { Check, CircleCheck, CircleX, Download } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { AnswerDialog, StatusBadge } from "@/components/document-requests";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { api, unwrap, type RequestDetail } from "@/lib/api/client";
import { requestQuery, workspaceKey } from "@/lib/api/queries";
import { useDownload } from "@/lib/documents";
import { EVENTS, FREQUENCIES } from "@/lib/information";
import { usePeopleOptions } from "@/lib/options";

const link = "text-brand font-medium underline underline-offset-4";
type Decision = "verify" | "incomplete" | "reject";

export function RequestPage({ requestId }: { requestId: string }) {
  const { workspace } = useWorkspace();
  const request = useQuery(requestQuery(workspace.id, requestId));
  return (
    <>
      <Link href={`/w/${workspace.id}/requests`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All requests</Link>
      <QueryState query={request}>{(data) => <RequestView request={data} />}</QueryState>
    </>
  );
}

function RequestView({ request }: { request: RequestDetail }) {
  const { workspace, open } = useWorkspace();
  const [dialog, setDialog] = useState<"answer" | "cancel" | "reassign" | Decision>();
  const close = () => setDialog(undefined);
  const here = `/w/${workspace.id}`;
  const path = { workspace_id: workspace.id, request_id: request.id };
  const confirm = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/information-requests/{request_id}/record", { params: { path } })),
    message: "Entry brought up to date", refresh: workspaceKey(workspace.id),
  });
  const list = request.register_id && `${here}/records/${request.register_id}`;
  const facts: [string, ReactNode][] = [
    ["Asked by", <Link key="a" href={`${here}/agents/${request.agent_id}`} className={link}>{request.agent_name} (AI)</Link>],
    ["Department", request.department_name ?? "None"],
    ["Asked of", request.requested_from_name],
    ...(request.escalated_to_name ? [["Passed on to", request.escalated_to_name] as [string, ReactNode]] : []),
    ["Due", formatDay(request.due_on)],
    ["How often", request.frequency === "once" ? "Once" : FREQUENCIES[request.frequency]],
    ["Reminders", request.reminders],
    ...(request.task_id ? [["Task", <Link key="t" href={`${here}/tasks/${request.task_id}`} className={link}>{request.task_title}</Link>] as [string, ReactNode]] : []),
    ...(list ? [[request.record_label ? "Entry" : "List", <Link key="l" href={list} className={link}>{[request.record_label, request.register_name].filter(Boolean).join(", ")}</Link>] as [string, ReactNode]] : []),
    ...(request.valid_until ? [["Valid until", formatDay(request.valid_until)] as [string, ReactNode]] : []),
  ];
  return (
    <div className="space-y-4">
      <PageHeader
        title={request.title} description={`Request ${request.number}`}
        action={open && (
          <div className="flex flex-wrap gap-2">
            {request.can_answer && request.wants === "file" && <Button onClick={() => setDialog("answer")}>Give the file</Button>}
            {request.can_answer && request.wants === "list" && list && <Link href={list} className={buttonClass()}>Open the list</Link>}
            {request.can_manage && !request.closed_at && <Button variant="secondary" onClick={() => setDialog("reassign")}>Ask someone else</Button>}
            {request.can_manage && !request.closed_at && <Button variant="secondary" onClick={() => setDialog("cancel")}>Not needed any more</Button>}
          </div>
        )}
      />
      <Card className="p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          {request.reason ? <p className="min-w-0 flex-1 basis-56 wrap-break-word"><em>“{request.reason}”</em></p> : <span />}
          <StatusBadge request={request} />
        </div>
        {request.wants === "list" && !request.closed_at && <p className="mt-2 text-sm">This needs no file. It is done as soon as the list has entries of this period.</p>}
        {request.waits && !request.closed_at && <p className="mt-2 text-sm">{request.agent_name} waits for this and goes on once it is verified.</p>}
        <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 text-sm md:grid-cols-4">
          {facts.map(([name, value]) => <div key={name} className="min-w-0"><dt className="text-muted">{name}</dt><dd className="font-medium wrap-break-word">{value}</dd></div>)}
        </dl>
      </Card>
      {request.record_change === "proposed" && (
        <Notice tone="warn">
          <p className="font-semibold">The entry can be brought up to date</p>
          <p>The file is verified. {request.agent_name} may not change “{request.record_label}” by itself. It would write: <strong>{request.record_change_text}</strong></p>
          {confirm.error && <p className="mt-1">{confirm.error.message}</p>}
          {request.can_manage && open && <Button className="mt-3" busy={confirm.isPending} onClick={() => confirm.mutate()}>Change the entry</Button>}
        </Notice>
      )}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Given request={request} onDecide={setDialog} />
        <Card className="min-w-0 p-5">
          <h2 className="text-lg font-bold">History</h2>
          <ol className="mt-3 space-y-3 text-sm">
            {request.events.map((event) => (
              <li key={event.id} className="border-line border-l-2 pl-4">
                <p className="font-medium wrap-break-word">{EVENTS[event.kind] ?? event.kind}{who(event)}</p>
                {event.text && <p className="wrap-break-word">{event.text}</p>}
                {event.document_name && <p className="text-muted wrap-break-word">{event.document_name}</p>}
                <p className="text-muted italic">{formatDateTime(event.created_at, workspace.timezone)}</p>
              </li>
            ))}
          </ol>
        </Card>
      </div>
      {dialog === "answer" && <AnswerDialog request={request} onClose={close} />}
      {dialog === "cancel" && <CancelDialog request={request} onClose={close} />}
      {dialog === "reassign" && <ReassignDialog request={request} onClose={close} />}
      {(dialog === "verify" || dialog === "incomplete" || dialog === "reject") && <ReviewDialog request={request} decision={dialog} onClose={close} />}
    </div>
  );
}

function who(event: RequestDetail["events"][number]) {
  if (event.kind === "requested") return ` ${event.person_name ?? ""}${event.agent_name ? `, by ${event.agent_name} (AI)` : ""}`;
  if (["escalated", "given", "not_available", "reassigned", "reminded", "reopened"].includes(event.kind)) return ` ${event.person_name ?? ""}`;
  const by = event.person_name ?? (event.agent_name && `${event.agent_name} (AI)`);
  return by ? `, by ${by}` : "";
}

/** The file, and what came of looking at it. */
function Given({ request, onDecide }: { request: RequestDetail; onDecide: (decision: Decision) => void }) {
  const { workspace, open } = useWorkspace();
  const download = useDownload(workspace.id);
  const result = request.result;
  return (
    <Card className="min-w-0 p-5">
      <h2 className="text-lg font-bold">What was given</h2>
      {!request.document_id && !result && <p className="text-muted mt-2 text-sm">{request.note || "Nothing yet."}</p>}
      {request.document_id && (
        <div className="mt-2 text-sm">
          <p className="font-medium wrap-break-word">{request.document_name ?? "A file that you may not see"}</p>
          <p className="text-muted">{request.answered_by_name ? `From ${request.answered_by_name}` : "Found in the library"}{request.answered_at && `, ${formatDateTime(request.answered_at, workspace.timezone)}`}</p>
          {request.note && <p className="wrap-break-word"><em>“{request.note}”</em></p>}
          {request.document_name && <Button variant="quiet" className="-ml-4" busy={download.isPending} onClick={() => download.mutate({ id: request.document_id!, name: request.document_name! })}><Download aria-hidden className="size-4" /> Download</Button>}
          {download.error && <Notice tone="error">{download.error.message}</Notice>}
        </div>
      )}
      {request.status === "received" && <p className="mt-2 text-sm">{request.reading ? "It is being read." : "It is being checked."} Until then it doesn&apos;t count as verified.</p>}
      {result && (
        <div className="border-line mt-4 border-t pt-4 text-sm">
          <h3 className="flex flex-wrap items-center gap-2 font-semibold">Check by {result.by === "ai" ? `${result.by_name} (AI)` : result.by_name}{result.simulated && <Badge tone="warn">Simulated</Badge>}</h3>
          {result.reason && <p className="mt-1 wrap-break-word">{result.reason}</p>}
          {(result.checks ?? []).length > 0 && (
            <ul className="mt-3 space-y-2">
              {result.checks?.map((check) => (
                <li key={check.name} className="flex items-start gap-2">
                  {check.passed ? <CircleCheck aria-hidden className="text-good mt-0.5 size-4 shrink-0" /> : <CircleX aria-hidden className="text-bad mt-0.5 size-4 shrink-0" />}
                  <span className="min-w-0 wrap-break-word"><span className="sr-only">{check.passed ? "Yes: " : "No: "}</span>{check.name}{check.detail && <em className="text-muted"> ({check.detail})</em>}</span>
                </li>
              ))}
            </ul>
          )}
          {(result.quotes ?? []).length > 0 && (
            <>
              <p className="mt-3 font-medium">In the file it says</p>
              <ul className="mt-1 space-y-1">{result.quotes?.map((quote) => <li key={quote} className="wrap-break-word"><q className="italic">{quote}</q></li>)}</ul>
            </>
          )}
          <p className="text-muted mt-3">{formatDateTime(result.checked_at, workspace.timezone)}</p>
        </div>
      )}
      {request.can_review && open && (
        <div className="mt-4 flex flex-wrap gap-2">
          {request.status !== "verified" && <Button onClick={() => onDecide("verify")}><Check aria-hidden className="size-4" /> Confirm it</Button>}
          <Button variant="secondary" onClick={() => onDecide("incomplete")}>Something is missing</Button>
          <Button variant="secondary" onClick={() => onDecide("reject")}>Turn it down</Button>
        </div>
      )}
    </Card>
  );
}

const DECISIONS = {
  verify: { title: "Confirm this file?", submit: "Confirm", message: "File verified", label: "Note (optional)" },
  incomplete: { title: "What is missing?", submit: "Ask again", message: "Asked again", label: "What is missing" },
  reject: { title: "Turn this file down?", submit: "Turn down", message: "File turned down", label: "What is wrong" },
} as const;

function ReviewDialog({ request, decision, onClose }: { request: RequestDetail; decision: Decision; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const words = DECISIONS[decision];
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/information-requests/{request_id}/review", {
      params: { path: { workspace_id: workspace.id, request_id: request.id } }, body: { decision, note: values.text("note"), valid_until: values.id("valid_until") },
    })),
    message: words.message, refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title={words.title} submit={words.submit} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      {decision === "verify" && <p className="text-sm">You confirm that “{request.document_name}” is what was asked for. Your name is kept with it.</p>}
      {decision === "verify" && <TextField label="Valid until (optional)" name="valid_until" type="date" defaultValue={request.result?.valid_until ?? ""} hint="It is asked for again after this day." />}
      <TextArea label={words.label} name="note" rows={3} maxLength={1000} required={decision !== "verify"} />
    </FormDialog>
  );
}

function CancelDialog({ request, onClose }: { request: RequestDetail; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/information-requests/{request_id}/cancel", { params: { path: { workspace_id: workspace.id, request_id: request.id } }, body: { note: values.text("note") } })),
    message: "Request cancelled", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Cancel this request?" submit="Cancel the request" tone="danger" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextArea label="Why it isn't needed" name="note" rows={3} minLength={2} maxLength={1000} required hint="It isn't asked for again." />
    </FormDialog>
  );
}

function ReassignDialog({ request, onClose }: { request: RequestDetail; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const people = usePeopleOptions();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/information-requests/{request_id}/reassign", {
      params: { path: { workspace_id: workspace.id, request_id: request.id } }, body: { member_id: values.text("member_id"), due_on: values.text("due_on") },
    })),
    message: "Handed over", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Ask someone else" submit="Hand over" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <SelectField label="Who can give it" name="member_id" placeholder="Choose" required options={people.options} />
      <TextField label="Due" name="due_on" type="date" defaultValue={request.due_on} required />
    </FormDialog>
  );
}
