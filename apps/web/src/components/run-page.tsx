"use client";
import { useQuery } from "@tanstack/react-query";
import { Bot, Cog, UserRound } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Fact, Facts } from "@/components/agent-page";
import { RunStatus, Simulated, useToolName, Values } from "@/components/ai-bits";
import { RequestList } from "@/components/document-requests";
import { RunRow } from "@/components/runs";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave } from "@ui/use-save";
import { money, PURPOSES, RULES, seconds } from "@/lib/ai";
import { api, unwrap, type RunDetail, type ToolCall } from "@/lib/api/client";
import { runQuery, workspaceKey } from "@/lib/api/queries";
import { words } from "@/lib/labels";

export function RunPage({ runId }: { runId: string }) {
  const { workspace } = useWorkspace();
  const run = useQuery(runQuery(workspace.id, runId));
  return (
    <>
      <Link href={`/w/${workspace.id}/work`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All AI work</Link>
      <QueryState query={run}>{(data) => <RunView run={data} />}</QueryState>
    </>
  );
}

function RunView({ run }: { run: RunDetail }) {
  const { workspace, open } = useWorkspace();
  const [stopping, setStopping] = useState(false);
  const path = { params: { path: { workspace_id: workspace.id, execution_id: run.id } } };
  const retry = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/executions/{execution_id}/retry", path)),
    message: "It will try again", refresh: workspaceKey(workspace.id),
  });
  const stop = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/executions/{execution_id}/cancel", path)),
    message: (saved) => (saved.status === "cancelled" ? "The work was stopped" : "It will stop in a moment"),
    refresh: workspaceKey(workspace.id), onDone: () => setStopping(false),
  });
  const waiting = run.tool_calls.find((call) => call.status === "waiting_approval" && call.approval_id);
  return (
    <>
      <PageHeader
        title={run.task_title}
        description={<>{run.agent_name} for {run.requested_by_name}</>}
        action={open && (run.can_cancel || run.can_retry) && (
          <div className="flex gap-2">
            {run.can_retry && <Button busy={retry.isPending} onClick={() => retry.mutate()}>Try again</Button>}
            {run.can_cancel && <Button variant="danger" disabled={run.cancel_requested} onClick={() => setStopping(true)}>{run.cancel_requested ? "Stopping" : "Stop"}</Button>}
          </div>
        )}
      />
      <div className="mb-6 space-y-3">
        <div role="status" className="flex flex-wrap gap-2"><RunStatus run={run} />{run.simulated && <Simulated />}</div>
        {run.simulated && <Notice tone="warn">A test stand-in answered here, not a real AI service. The recorded actions are real, but the text and costs aren&apos;t.</Notice>}
        {run.initiative_id && <p className="text-sm"><Link href={`/w/${workspace.id}/chief/${run.initiative_id}`} className="text-brand inline-block min-h-6 font-semibold underline underline-offset-4">Part of a Chief of Staff request</Link></p>}
        {run.error_message && <Notice tone="error">{run.error_message}</Notice>}
        {retry.error && <Notice tone="error">{retry.error.message}</Notice>}
        {waiting && (
          <Notice tone="warn">
            It asked for approval and does nothing more until someone decides.{" "}
            <Link href={`/w/${workspace.id}/approvals/${waiting.approval_id}`} className="font-semibold underline underline-offset-4">Open the approval</Link>
          </Notice>
        )}
      </div>
      <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
        <div className="grid min-w-0 gap-4">
          {run.document_requests.length > 0 && (
            <Card className="p-4 sm:p-5"><h2 className="font-semibold">Documents that were asked for</h2><RequestList items={run.document_requests} /></Card>
          )}
          {run.result && <Result result={run.result} />}
          <Section title="Recorded actions" note="Written down by Imboni as each one happened, not by the AI.">
            {run.tool_calls.length === 0 ? <p className="text-muted text-sm">None{run.finished_at ? "." : " yet."}</p> : (
              <ul className="divide-line divide-y">{run.tool_calls.map((call) => <Action key={call.id} call={call} />)}</ul>
            )}
          </Section>
          {run.drafts.length > 0 && (
            <Section title="Drafts" note="Written by AI. Nothing here has been sent or published.">
              {run.drafts.map((draft) => (
                <details key={draft.id} className="text-sm">
                  <summary className="flex min-h-11 items-center gap-2 font-medium"><span className="min-w-0 wrap-break-word">{draft.title}</span> <Badge>{words(draft.kind)}</Badge></summary>
                  {draft.recipient && <p className="text-muted">To {draft.recipient}</p>}
                  <p className="bg-sunken mt-2 rounded-lg p-3 wrap-break-word whitespace-pre-wrap">{draft.body}</p>
                </details>
              ))}
            </Section>
          )}
          {run.colleagues.length > 0 && (
            <Section title="Passed to colleagues"><ul className="divide-line -mx-4 divide-y">{run.colleagues.map((child) => <RunRow key={child.id} run={child} />)}</ul></Section>
          )}
          <Timeline run={run} />
        </div>
        <div className="grid min-w-0 gap-4">
          <Section title="Details">
            <Facts>
              <Fact label="Asked">{run.instruction || "Nothing beyond the task itself"}</Fact>
              <Fact label="Kind and difficulty">{`${words(run.category)}, ${run.complexity}`}</Fact>
              <Fact label="Started">{run.started_at ? formatDateTime(run.started_at, workspace.timezone) : "Not yet"}</Fact>
              <Fact label="Ended">{run.finished_at ? formatDateTime(run.finished_at, workspace.timezone) : "Not yet"}</Fact>
              <Fact label="Attempts">{String(run.attempt)}</Fact>
              <Fact label="Estimated cost">{money(run.cost_micros)}{run.colleagues.length > 0 && ", colleagues included"}</Fact>
            </Facts>
          </Section>
          {run.plan && (
            <Section title="Plan" note="Suggested by AI. A plan gives no permission: every action is checked again.">
              <ol className="list-decimal space-y-2 pl-5 text-sm">
                {run.plan.steps.map((step, i) => (
                  <li key={i} className="wrap-break-word">{step.what}{step.rule && <span className="text-muted block">{RULES[step.rule]}</span>}</li>
                ))}
              </ol>
              {run.plan.missing.length > 0 && <div className="mt-3 text-sm"><p className="font-medium">It said it lacks</p><ul className="list-disc pl-5">{run.plan.missing.map((m) => <li key={m}>{m}</li>)}</ul></div>}
            </Section>
          )}
          <ModelCalls run={run} />
        </div>
      </div>
      {stopping && (
        <FormDialog title="Stop this work?" submit="Stop work" tone="danger" saving={stop} onSubmit={() => stop.mutate()} onClose={() => setStopping(false)}>
          <p className="text-sm">Actions it already took stay. It can&apos;t continue afterwards, but you can start again.</p>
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

function Result({ result }: { result: NonNullable<RunDetail["result"]> }) {
  return (
    <>
      <Section title="Answer" note="Written by AI. Check it before you rely on it.">
        <div className="space-y-3 text-sm wrap-break-word whitespace-pre-wrap">
          <p className="font-medium">{result.summary}</p>
          {result.answer && <p>{result.answer}</p>}
          {result.notice && <p className="border-line border-t pt-3 italic">{result.notice}</p>}
        </div>
        {result.open_questions.length > 0 && (
          <div className="mt-4 text-sm"><h3 className="font-medium">Open questions</h3><ul className="list-disc pl-5">{result.open_questions.map((q) => <li key={q}>{q}</li>)}</ul></div>
        )}
      </Section>
      <Section title="What backs it up" note="Checked by Imboni against its own records.">
        <Facts>
          <Fact label="Sources it named">{result.sources.length > 0 ? <ul className="list-disc pl-5">{result.sources.map((s) => <li key={s.ref}>{[s.document, s.place, s.version && `version ${s.version}`].filter(Boolean).join(", ")}</li>)}</ul> : "None"}</Fact>
          <Fact label="What it used or made">{result.evidence.length > 0 ? <ul className="list-disc pl-5">{result.evidence.map((e) => <li key={`${e.type}${e.id}${e.did}`}>{words(e.did)} {e.type}: {e.label}</li>)}</ul> : "None"}</Fact>
        </Facts>
      </Section>
    </>
  );
}

const CALL = {
  waiting_approval: { label: "Waiting for a person", tone: "warn" }, waiting_colleague: { label: "Waiting for a colleague", tone: "neutral" },
  succeeded: { label: "Done", tone: "good" }, failed: { label: "Failed", tone: "bad" }, refused: { label: "Refused", tone: "bad" },
} as const;

function Action({ call }: { call: ToolCall }) {
  const { workspace } = useWorkspace();
  const name = useToolName()(call.tool);
  const problem = ["failed", "refused"].includes(call.status) && typeof call.output?.message === "string" ? call.output.message : undefined;
  return (
    <li className="py-2 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="min-w-0 font-medium wrap-break-word">{name}</span>
        <Badge tone={CALL[call.status].tone}>{CALL[call.status].label}</Badge>
      </div>
      <p className="text-muted">{formatDateTime(call.finished_at ?? call.created_at, workspace.timezone)} · {call.risk} risk</p>
      {problem && <p className="wrap-break-word">{problem}</p>}
      <details>
        <summary className="text-brand flex min-h-8 items-center font-semibold">Show exactly what<span className="sr-only"> {name} did</span></summary>
        <div className="mt-1 grid gap-3 md:grid-cols-2">
          <div className="bg-sunken min-w-0 rounded-lg p-3"><p className="mb-2 font-medium">Asked by AI</p><Values of={call.arguments} /></div>
          <div className="bg-sunken min-w-0 rounded-lg p-3">
            <p className="mb-2 font-medium">Recorded result</p>
            {call.output_hidden ? <p className="text-muted">You can&apos;t see this: it comes from files or services that you may not read.</p> : call.output ? <Values of={call.output} /> : <p className="text-muted">Nothing yet</p>}
          </div>
        </div>
      </details>
    </li>
  );
}

const ORIGIN = { system: { label: "Imboni", icon: Cog }, model: { label: "AI, in its own words", icon: Bot }, person: { label: "A person", icon: UserRound } } as const;

function Timeline({ run }: { run: RunDetail }) {
  const { workspace } = useWorkspace();
  return (
    <Section title="Step by step">
      <ol className="space-y-3 text-sm">
        {run.events.map((event) => {
          const { label, icon: Icon } = ORIGIN[event.origin];
          return (
            <li key={event.id} className="flex gap-3">
              <Icon aria-hidden className="text-muted mt-0.5 size-4 shrink-0" />
              <div className="min-w-0">
                <p className={`wrap-break-word whitespace-pre-wrap ${event.origin === "model" ? "italic" : ""}`}>{event.message}</p>
                <p className="text-muted">{label} · {formatDateTime(event.created_at, workspace.timezone)}</p>
              </div>
            </li>
          );
        })}
      </ol>
    </Section>
  );
}

function ModelCalls({ run }: { run: RunDetail }) {
  return (
    <Section title="AI requests" note="Costs are estimates from the providers' list prices.">
      {run.model_calls.length === 0 ? <p className="text-muted text-sm">None yet.</p> : (
        <ul className="divide-line divide-y text-sm">
          {run.model_calls.map((call) => (
            <li key={call.id} className="py-2">
              <div className="flex flex-wrap justify-between gap-2">
                <span className="min-w-0 font-medium wrap-break-word">{call.served_model ?? call.model}</span>
                {call.status === "failed" ? <Badge tone="bad">Failed</Badge> : <span className="tabular-nums">{call.cost_micros === null ? "Cost unknown" : money(call.cost_micros)}</span>}
              </div>
              <p className="text-muted wrap-break-word">
                {PURPOSES[call.purpose] ?? words(call.purpose)} · {call.provider} · {seconds(call.latency_ms)}
                {call.input_tokens !== null && ` · ${call.input_tokens.toLocaleString("en")} tokens in, ${(call.output_tokens ?? 0).toLocaleString("en")} out`}
                {call.error_code && ` · ${words(call.error_code)}`}
              </p>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}
