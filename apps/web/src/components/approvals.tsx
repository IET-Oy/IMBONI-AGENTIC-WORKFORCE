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
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type Approval } from "@/lib/api/client";
import { approvalsQuery, workspaceKey } from "@/lib/api/queries";
import { words } from "@/lib/labels";
import { useDepartmentOptions } from "@/lib/options";

const PAGE_SIZE = 20;
const VIEWS = [["pending", "Pending"], ["for_me", "For me to decide"], ["all", "All"]] as const;
const TONE = { pending: "warn", approved: "good", rejected: "bad", withdrawn: "neutral", expired: "neutral" } as const;
type Decision = "approved" | "rejected";

export function Approvals() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [asking, setAsking] = useState(false);
  const [deciding, setDeciding] = useState<{ approval: Approval; decision: Decision }>();
  const view = VIEWS.find(([key]) => key === url.get("view"))?.[0] ?? "pending";
  const approvals = useQuery(approvalsQuery(workspace.id, {
    status: view === "pending" ? "pending" : undefined, for_me: view === "for_me", page: url.page, page_size: PAGE_SIZE,
  }));
  return (
    <>
      <PageHeader
        title="Approvals" description="Ask for a decision, and keep a record of who made it."
        action={can("approvals.request") && open && <Button onClick={() => setAsking(true)}><Plus aria-hidden className="size-4" /> Ask for approval</Button>}
      />
      <div className="mb-6">
        <Notice>If an AI employee, a workflow or a finished task is waiting, your decision takes effect at once, for exactly what is shown. Requests that people write are only recorded, so someone still has to act on them.</Notice>
      </div>
      <Segmented
        label="View" value={view} options={can("approvals.decide") ? VIEWS : VIEWS.filter(([key]) => key !== "for_me")}
        onChange={(next) => url.set({ view: next === "pending" ? "" : next })}
      />
      <Card>
        <QueryState query={approvals}>
          {(data) => data.items.length === 0 ? (
            <EmptyState title={view === "all" ? "No requests yet" : "Nothing is waiting"} />
          ) : (
            <>
              <ul className="divide-line divide-y">
                {data.items.map((approval) => (
                  <ApprovalRow key={approval.id} approval={approval} onDecide={(decision) => setDeciding({ approval, decision })} />
                ))}
              </ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
      {asking && <AskDialog onClose={() => setAsking(false)} />}
      {deciding && <DecideDialog {...deciding} onClose={() => setDeciding(undefined)} />}
    </>
  );
}

function ApprovalRow({ approval, onDecide }: { approval: Approval; onDecide: (decision: Decision) => void }) {
  const { workspace, open } = useWorkspace();
  const withdraw = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/approvals/{approval_id}/withdraw", {
      params: { path: { workspace_id: workspace.id, approval_id: approval.id } },
    })),
    message: "Request withdrawn",
    refresh: workspaceKey(workspace.id),
  });
  return (
    <li className="space-y-2 px-4 py-4 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 className="min-w-0 font-medium wrap-break-word">{approval.title}</h2>
        <Badge tone={TONE[approval.status]}>{words(approval.status)}</Badge>
      </div>
      {approval.details && <p className="wrap-break-word whitespace-pre-line">{approval.details}</p>}
      <ExactAction approval={approval} />
      <p className="text-muted">
        {approval.agent_name ? `${approval.agent_name} (AI) for ${approval.requested_by_name}` : approval.requested_by_name} · {approval.department_name ?? "Whole company"} · {formatDateTime(approval.created_at, workspace.timezone)}
      </p>
      {approval.decided_by_name && approval.decided_at && (
        <p className="text-muted wrap-break-word">
          {words(approval.status)} by {approval.decided_by_name}, {formatDateTime(approval.decided_at, workspace.timezone)}
          {approval.decision_note && `: ${approval.decision_note}`}
        </p>
      )}
      {withdraw.error && <Notice tone="error">{withdraw.error.message}</Notice>}
      {open && (approval.can_decide || approval.can_withdraw) && (
        <div className="flex flex-wrap gap-2 pt-1">
          {approval.can_decide && (
            <>
              <Button aria-label={`Approve ${approval.title}`} onClick={() => onDecide("approved")}>Approve</Button>
              <Button variant="secondary" aria-label={`Reject ${approval.title}`} onClick={() => onDecide("rejected")}>Reject</Button>
            </>
          )}
          {approval.can_withdraw && (
            <Button variant="secondary" aria-label={`Withdraw ${approval.title}`} busy={withdraw.isPending} onClick={() => withdraw.mutate()}>Withdraw</Button>
          )}
        </div>
      )}
    </li>
  );
}

/** What an approval allows, word for word. Anything else needs a new request. */
function ExactAction({ approval }: { approval: Approval }) {
  const { workspace } = useWorkspace();
  const toolName = useToolName();
  const [path, label] = approval.workflow_run_id ? [`workflows/runs/${approval.workflow_run_id}`, "See the workflow run"]
    : approval.task_id ? [`tasks/${approval.task_id}`, "See the task"] : [`work/${approval.execution_id}`, "See the work"];
  if (!approval.workflow_run_id && !approval.task_id && !approval.execution_id) return null;
  return (
    <div className="bg-sunken space-y-2 rounded-lg p-3">
      {approval.tool && <p className="font-medium">{toolName(approval.tool)}</p>}
      {approval.arguments && <Values of={approval.arguments} />}
      <p className="text-muted">
        {approval.used_at ? `Used ${formatDateTime(approval.used_at, workspace.timezone)}. ` : approval.status === "pending" && approval.expires_at ? `Expires ${formatDateTime(approval.expires_at, workspace.timezone)}. ` : ""}
        <Link href={`/w/${workspace.id}/${path}`} className="text-brand font-semibold underline underline-offset-4">{label}</Link>
      </p>
    </div>
  );
}

function AskDialog({ onClose }: { onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/approvals", {
      params: { path: { workspace_id: workspace.id } },
      body: { title: values.text("title"), details: values.text("details"), department_id: values.id("department_id") },
    })),
    message: "Request sent",
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title="Ask for approval" submit="Send request" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="What needs approval?" name="title" minLength={2} maxLength={200} required />
      <TextArea label="Details" name="details" maxLength={5000} />
      <SelectField
        label="Department" name="department_id" placeholder="Whole company" options={useDepartmentOptions()}
        hint="That department's manager can decide, as well as company-wide approvers"
      />
    </FormDialog>
  );
}

function DecideDialog({ approval, decision, onClose }: { approval: Approval; decision: Decision; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/approvals/{approval_id}/decision", {
      params: { path: { workspace_id: workspace.id, approval_id: approval.id } }, body: { decision, note: values.text("note") },
    })),
    message: decision === "approved" ? "Request approved" : "Request rejected",
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  const verb = decision === "approved" ? "Approve" : "Reject";
  return (
    <FormDialog title={`${verb} this request?`} submit={verb} tone={decision === "rejected" ? "danger" : undefined} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="wrap-break-word">{approval.title}</p>
      <ExactAction approval={approval} />
      <TextArea label="Note (optional)" name="note" maxLength={1000} hint="Everyone who can see approvals can read this. A decision can't be changed later." />
    </FormDialog>
  );
}
