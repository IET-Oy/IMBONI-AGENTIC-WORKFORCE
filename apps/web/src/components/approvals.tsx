"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useToolName, Values } from "@/components/ai-bits";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type Approval } from "@/lib/api/client";
import { approvalsQuery, workspaceKey, type QueryOf } from "@/lib/api/queries";
import { ACTION_TYPE_OPTIONS, ACTION_TYPES, amountOf, APPROVAL_STATUS, RISKS } from "@/lib/governance";
import { useAgentOptions, useDepartmentOptions } from "@/lib/options";

const PAGE_SIZE = 20;
const VIEWS = [["waiting", "Waiting"], ["for_me", "For me to decide"], ["history", "History"]] as const;
const RISK_OPTIONS = Object.entries(RISKS).map(([value, { label }]) => ({ value, label }));
type Decision = "approved" | "rejected" | "changes_requested";
type Filters = QueryOf<"listApprovals">;

export function Approvals() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [asking, setAsking] = useState(false);
  const agents = useAgentOptions();
  const view = VIEWS.find(([key]) => key === url.get("view"))?.[0] ?? "waiting";
  const action_type = ACTION_TYPE_OPTIONS.find((o) => o.value === url.get("type"))?.value as Filters["action_type"];
  const risk = RISK_OPTIONS.find((o) => o.value === url.get("risk"))?.value as Filters["risk"];
  const agent_id = url.get("agent") || undefined;
  const q = url.get("q") || undefined;
  const filtered = Boolean(action_type || risk || agent_id || q);
  const approvals = useQuery({
    ...approvalsQuery(workspace.id, {
      view: view === "for_me" ? undefined : view, for_me: view === "for_me", action_type, risk, agent_id, q, page: url.page, page_size: PAGE_SIZE,
    }),
    refetchInterval: 30_000,
  });
  return (
    <>
      <PageHeader
        title="Approvals" description="Decide what AI employees, workflows and colleagues ask for."
        action={can("approvals.request") && open && <Button onClick={() => setAsking(true)}><Plus aria-hidden className="size-4" /> Ask for approval</Button>}
      />
      <Segmented
        label="View" value={view} options={can("approvals.decide") ? VIEWS : VIEWS.filter(([key]) => key !== "for_me")}
        onChange={(next) => url.set({ view: next === "waiting" ? "" : next })}
      />
      <div className="glass-plate mb-4 rounded-xl p-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <SearchField label="Search requests" value={url.get("q")} onSearch={(next) => url.set({ q: next })} />
        <SelectField label="Kind" placeholder="All kinds" options={ACTION_TYPE_OPTIONS} value={action_type ?? ""} onChange={(e) => url.set({ type: e.target.value })} />
        <SelectField label="Risk" placeholder="Every risk" options={RISK_OPTIONS} value={risk ?? ""} onChange={(e) => url.set({ risk: e.target.value })} />
        <SelectField label="Asked by" placeholder="Everyone" options={agents} value={agent_id ?? ""} onChange={(e) => url.set({ agent: e.target.value })} />
      </div>
      <Card>
        <QueryState query={approvals}>
          {(data) => data.items.length === 0 ? (
            <EmptyState title={filtered ? "Nothing matches" : view === "history" ? "No decisions yet" : "Nothing is waiting"} />
          ) : (
            <>
              <ul className="divide-line divide-y">
                {data.items.map((approval) => <ApprovalRow key={approval.id} approval={approval} />)}
              </ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
      {asking && <AskDialog onClose={() => setAsking(false)} />}
    </>
  );
}

function ApprovalRow({ approval }: { approval: Approval }) {
  const { workspace } = useWorkspace();
  const status = APPROVAL_STATUS[approval.status];
  const risk = RISKS[approval.risk];
  const amount = amountOf(approval);
  const when = (iso: string) => formatDateTime(iso, workspace.timezone);
  return (
    <li className="space-y-2 px-4 py-4 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 className="min-w-0 font-medium wrap-break-word"><Link href={`/w/${workspace.id}/approvals/${approval.id}`} className="underline-offset-4 hover:underline">{approval.title}</Link></h2>
        <span className="flex flex-wrap gap-2"><Badge tone={risk.tone}>{risk.label}</Badge><Badge tone={status.tone}>{status.label}</Badge></span>
      </div>
      <p className="text-muted wrap-break-word">
        {[ACTION_TYPES[approval.action_type], amount, approval.agent_name ? `${approval.agent_name} (AI) for ${approval.requested_by_name}` : approval.requested_by_name, approval.department_name ?? "Whole company", when(approval.created_at)].filter(Boolean).join(" · ")}
      </p>
      {approval.details && <p className="line-clamp-3 wrap-break-word whitespace-pre-line">{approval.details}</p>}
      <ExactAction approval={approval} />
      {approval.reason && <p className="wrap-break-word"><span className="text-muted">Its reason, not checked: </span>{approval.reason}</p>}
      {approval.status === "pending" && approval.approvals_needed > 1 && <p className="text-muted">{approval.approvals_given} of {approval.approvals_needed} people have agreed.</p>}
      {approval.decided_by_name && approval.decided_at && (
        <p className="text-muted wrap-break-word">
          {status.label} by {approval.decided_by_name}, {when(approval.decided_at)}{approval.decision_note && `: ${approval.decision_note}`}
        </p>
      )}
      {approval.status === "approved" && approval.needs_person && <p>{approval.carried_out_at ? `Carried out by ${approval.carried_out_by_name}, ${when(approval.carried_out_at)}` : "A person still has to carry this out."}</p>}
      <DecisionButtons approval={approval} />
    </li>
  );
}

export function DecisionButtons({ approval }: { approval: Approval }) {
  const { workspace, open } = useWorkspace();
  const [deciding, setDeciding] = useState<Decision>();
  const withdraw = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/approvals/{approval_id}/withdraw", {
      params: { path: { workspace_id: workspace.id, approval_id: approval.id } },
    })),
    message: "Request withdrawn",
    refresh: workspaceKey(workspace.id),
  });
  if (!open || !(approval.can_decide || approval.can_withdraw)) return null;
  return (
    <>
      {withdraw.error && <Notice tone="error">{withdraw.error.message}</Notice>}
      <div className="flex flex-wrap gap-2 pt-1">
        {approval.can_decide && (
          <>
            <Button aria-label={`Approve ${approval.title}`} onClick={() => setDeciding("approved")}>Approve</Button>
            <Button variant="secondary" aria-label={`Reject ${approval.title}`} onClick={() => setDeciding("rejected")}>Reject</Button>
            {approval.can_request_changes && <Button variant="secondary" aria-label={`Ask for changes to ${approval.title}`} onClick={() => setDeciding("changes_requested")}>Ask for changes</Button>}
          </>
        )}
        {approval.can_withdraw && (
          <Button variant="secondary" aria-label={`Withdraw ${approval.title}`} busy={withdraw.isPending} onClick={() => withdraw.mutate()}>Withdraw</Button>
        )}
      </div>
      {deciding && <DecideDialog approval={approval} decision={deciding} onClose={() => setDeciding(undefined)} />}
    </>
  );
}

/** What an approval allows, word for word. Anything else needs a new request. */
/** An AI employee's own idea of the risk must not look like the risk that Imboni worked out. */
function ownWords(approval: Approval) {
  const { risk, ...rest } = approval.arguments ?? {};
  return approval.tool === "actions.propose" && risk ? { ...rest, "Risk in its own opinion": risk } : approval.arguments ?? {};
}

export function ExactAction({ approval }: { approval: Approval }) {
  const { workspace } = useWorkspace();
  const toolName = useToolName();
  const [path, label] = approval.workflow_run_id ? [`workflows/runs/${approval.workflow_run_id}`, "See the workflow run"]
    : approval.task_id ? [`tasks/${approval.task_id}`, "See the task"] : [`work/${approval.execution_id}`, "See the work"];
  if (!approval.workflow_run_id && !approval.task_id && !approval.execution_id) return null;
  return (
    <div className="bg-sunken space-y-2 rounded-lg p-3">
      {approval.tool && <p className="font-medium">{toolName(approval.tool)}</p>}
      {approval.arguments && <Values of={ownWords(approval)} />}
      <p className="text-muted">
        {approval.used_at && !approval.needs_person ? `Used ${formatDateTime(approval.used_at, workspace.timezone)}. ` : approval.status === "pending" && approval.expires_at ? `Expires ${formatDateTime(approval.expires_at, workspace.timezone)}. ` : ""}
        <Link href={`/w/${workspace.id}/${path}`} className="text-brand font-semibold underline underline-offset-4">{label}</Link>
      </p>
    </div>
  );
}

/** A new request, or a better version of one that someone asked to change. */
export function AskDialog({ earlier, onClose }: { earlier?: Approval; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/approvals", {
      params: { path: { workspace_id: workspace.id } },
      body: {
        title: values.text("title"), details: values.text("details"), department_id: values.id("department_id"), impact: values.text("impact"),
        action_type: values.text("action_type") as Approval["action_type"], revises_id: earlier?.id ?? null,
        amount: values.text("amount") || null, currency: values.text("amount") ? values.text("currency") : null,
      },
    })),
    message: "Request sent",
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title={earlier ? "Write a new version" : "Ask for approval"} submit="Send request" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      {earlier?.decision_note && <Notice>What has to change: {earlier.decision_note}</Notice>}
      <TextField label="What needs approval?" name="title" defaultValue={earlier?.title} minLength={2} maxLength={200} required />
      <SelectField label="Kind" name="action_type" options={ACTION_TYPE_OPTIONS} defaultValue={earlier?.action_type ?? "other"} hint="Your company's rules for this kind say who may decide" />
      <TextArea label="Details" name="details" defaultValue={earlier?.details} maxLength={5000} />
      <TextArea label="Impact (optional)" name="impact" rows={2} defaultValue={earlier?.impact} maxLength={2000} hint="What it changes for the company's money or its work" />
      <div className="grid grid-cols-2 gap-4">
        <TextField label="Amount (optional)" name="amount" type="number" min={0} step="0.01" defaultValue={earlier?.amount ?? undefined} />
        <TextField label="Currency" name="currency" defaultValue={earlier?.currency ?? workspace.currency} pattern="[A-Za-z]{3}" title="Three letters, such as EUR" maxLength={3} required />
      </div>
      <SelectField
        label="Department" name="department_id" placeholder="Whole company" defaultValue={earlier?.department_id ?? ""}
        options={useDepartmentOptions(earlier && { id: earlier.department_id ?? null, name: earlier.department_name })}
        hint="That department's manager can decide, as well as company-wide approvers"
      />
    </FormDialog>
  );
}

const VERBS = {
  approved: { title: "Approve this request?", submit: "Approve", done: "Request approved" },
  rejected: { title: "Reject this request?", submit: "Reject", done: "Request rejected" },
  changes_requested: { title: "Ask for changes?", submit: "Ask for changes", done: "Changes asked for" },
} as const;

function DecideDialog({ approval, decision, onClose }: { approval: Approval; decision: Decision; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const verb = VERBS[decision];
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/approvals/{approval_id}/decision", {
      params: { path: { workspace_id: workspace.id, approval_id: approval.id } }, body: { decision, note: values.text("note") },
    })),
    message: (saved: Approval) => (decision === "approved" && saved.status === "pending" ? "Your yes counts. One more person has to agree" : verb.done),
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  const changes = decision === "changes_requested";
  const effect = approval.needs_person ? "This only records the decision. A person still has to carry it out." : "Your decision takes effect at once, for exactly what is shown.";
  return (
    <FormDialog title={verb.title} submit={verb.submit} tone={decision === "rejected" ? "danger" : undefined} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="wrap-break-word">{approval.title}</p>
      <ExactAction approval={approval} />
      {decision === "approved" && <p className="text-muted text-sm">{effect}</p>}
      <TextArea
        label={changes ? "What has to change" : "Note (optional)"} name="note" required={changes} maxLength={1000}
        hint={`${changes ? "This request ends. A new one can take its place. " : ""}Everyone who can see approvals can read this. It can't be changed later.`}
      />
    </FormDialog>
  );
}
