"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Fact, Facts } from "@/components/agent-page";
import { useToolName } from "@/components/ai-bits";
import { AskDialog, DecisionButtons, ExactAction } from "@/components/approvals";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { TextArea } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { api, unwrap, type ApprovalDetail } from "@/lib/api/client";
import { approvalQuery, workspaceKey } from "@/lib/api/queries";
import { ACTION_TYPES, amountOf, APPROVAL_STATUS, DECIDERS, RISKS } from "@/lib/governance";
import { ACTIONS, words } from "@/lib/labels";

const link = "text-brand font-semibold underline underline-offset-4";
/** Records that have a page of their own. */
const PLACES: Record<string, string> = { document: "documents", task: "tasks", workflow_run: "workflows/runs", work: "work" };

export function ApprovalPage({ approvalId }: { approvalId: string }) {
  const { workspace } = useWorkspace();
  const approval = useQuery(approvalQuery(workspace.id, approvalId));
  return (
    <>
      <Link href={`/w/${workspace.id}/approvals`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All approvals</Link>
      <QueryState query={approval}>{(data) => <ApprovalView approval={data} />}</QueryState>
    </>
  );
}

const Panel = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <Card className="p-4 sm:p-5"><h2 className="mb-3 font-semibold">{title}</h2>{children}</Card>
);

function ApprovalView({ approval }: { approval: ApprovalDetail }) {
  const { workspace, open } = useWorkspace();
  const toolName = useToolName();
  const [dialog, setDialog] = useState<"carried" | "revise">();
  const status = APPROVAL_STATUS[approval.status];
  const risk = RISKS[approval.risk];
  const when = (iso: string) => formatDateTime(iso, workspace.timezone);
  const exact = approval.arguments !== null || approval.task_id || approval.workflow_run_id || approval.execution_id;
  return (
    <>
      <PageHeader title={approval.title} description={`${ACTION_TYPES[approval.action_type]} · asked ${when(approval.created_at)}`} action={<Badge tone={status.tone}>{status.label}</Badge>} />
      <div className="mb-6 space-y-3">
        {approval.problem && <Notice tone="warn">{approval.problem}</Notice>}
        {approval.can_carry_out && (
          <Notice>
            <p>This is approved, but Imboni can&apos;t do it for you. Carry it out yourself, then record it here.</p>
            <Button className="mt-3" onClick={() => setDialog("carried")}>Record it as carried out</Button>
          </Notice>
        )}
        {approval.revised_by_id && <Notice>There is a newer version of this request. <Link href={`/w/${workspace.id}/approvals/${approval.revised_by_id}`} className={link}>Open the newer version</Link></Notice>}
        {approval.can_revise && open && <Button onClick={() => setDialog("revise")}>Write a new version</Button>}
        <DecisionButtons approval={approval} />
      </div>
      <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
        <div className="grid min-w-0 gap-4">
          <Panel title="What is asked">
            <div className="space-y-3 text-sm">
              {approval.details && <p className="wrap-break-word whitespace-pre-line">{approval.details}</p>}
              {exact ? <ExactAction approval={approval} /> : !approval.details && <p className="text-muted">No more details were given.</p>}
            </div>
          </Panel>
          {approval.agent_name && (
            <Panel title="Reason">
              <p className="text-sm wrap-break-word whitespace-pre-line">{approval.reason || "It gave no reason."}</p>
              {approval.reason && <p className="text-muted mt-2 text-sm">Written by {approval.agent_name}. Imboni hasn&apos;t checked it.</p>}
            </Panel>
          )}
          {approval.agent_name && (
            <Panel title="Evidence">
              {approval.evidence.length === 0 ? <p className="text-muted text-sm">It hadn&apos;t read or made anything before it asked.</p> : (
                <>
                  <ul className="space-y-1.5 text-sm">
                    {approval.evidence.map((item, index) => (
                      <li key={index} className="wrap-break-word">
                        {words(item.did)} {words(item.type).toLowerCase()}: {item.id && PLACES[item.type] ? <Link href={`/w/${workspace.id}/${PLACES[item.type]}/${item.id}`} className={link}>{item.label}</Link> : item.label}
                      </li>
                    ))}
                  </ul>
                  <p className="text-muted mt-2 text-sm">Recorded by Imboni: what this work read or made before it asked.</p>
                </>
              )}
            </Panel>
          )}
          <Panel title="History">
            <ol className="space-y-3 text-sm">
              {approval.history.map((step, index) => (
                <li key={index}><p className="wrap-break-word"><strong className="font-medium">{step.actor_label}</strong> {ACTIONS[step.action] ?? step.action} this</p><p className="text-muted">{when(step.created_at)}</p></li>
              ))}
            </ol>
          </Panel>
        </div>
        <div className="grid min-w-0 gap-4">
          <Panel title="Before you decide">
            <Facts>
              <Fact label="Risk"><Badge tone={risk.tone}>{risk.label}</Badge></Fact>
              <Fact label="Amount">{amountOf(approval)}</Fact>
              <Fact label="Impact">{approval.impact}</Fact>
              <Fact label="Asked by">
                {approval.agent_name && approval.agent_id ? <><Link href={`/w/${workspace.id}/agents/${approval.agent_id}`} className={link}>{approval.agent_name}</Link>{` (AI) for ${approval.requested_by_name}`}</> : approval.requested_by_name}
              </Fact>
              <Fact label="Department">{approval.department_name ?? "Whole company"}</Fact>
              {approval.tool && <Fact label="Tool">{toolName(approval.tool)}</Fact>}
              {approval.revises_id && <Fact label="Earlier version"><Link href={`/w/${workspace.id}/approvals/${approval.revises_id}`} className={link}>Open the earlier version</Link></Fact>}
            </Facts>
          </Panel>
          <Panel title="Answers">
            <Facts>
              <Fact label="Who may decide">{`${DECIDERS[approval.decider]}${approval.approvals_needed > 1 ? `. ${approval.approvals_needed} people have to agree.` : ""}`}</Fact>
              {approval.expires_at && <Fact label={approval.status === "pending" ? "Answer before" : "Counts until"}>{when(approval.expires_at)}</Fact>}
              {approval.used_at && !approval.needs_person && <Fact label="Done by Imboni">{when(approval.used_at)}</Fact>}
              {approval.carried_out_at && <Fact label="Carried out by a person">{`${approval.carried_out_by_name}, ${when(approval.carried_out_at)}\n${approval.carried_out_note}`}</Fact>}
            </Facts>
            {approval.votes.length === 0 ? <p className="text-muted mt-4 text-sm">Nobody has answered yet.</p> : (
              <ul className="mt-4 space-y-3 text-sm">
                {approval.votes.map((vote, index) => (
                  <li key={index}>
                    <p className="flex flex-wrap items-center gap-2"><strong className="font-medium wrap-break-word">{vote.name}</strong> <Badge tone={APPROVAL_STATUS[vote.decision].tone}>{APPROVAL_STATUS[vote.decision].label}</Badge></p>
                    {vote.note && <p className="wrap-break-word whitespace-pre-line">{vote.note}</p>}
                    <p className="text-muted">{when(vote.created_at)}</p>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
      {dialog === "carried" && <CarriedOutDialog approval={approval} onClose={() => setDialog(undefined)} />}
      {dialog === "revise" && <AskDialog earlier={approval} onClose={() => setDialog(undefined)} />}
    </>
  );
}

function CarriedOutDialog({ approval, onClose }: { approval: ApprovalDetail; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/approvals/{approval_id}/carried-out", {
      params: { path: { workspace_id: workspace.id, approval_id: approval.id } }, body: { note: values.text("note") },
    })),
    message: "Recorded as carried out",
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title="Record it as carried out" submit="Record it" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="wrap-break-word">{approval.title}</p>
      <TextArea label="What was done" name="note" minLength={2} maxLength={1000} required hint="For example when, where and under which reference. This can't be changed later." />
    </FormDialog>
  );
}
