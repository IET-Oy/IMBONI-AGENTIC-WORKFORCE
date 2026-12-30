"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useCatalogue } from "@/components/agent-fields";
import { useToolName } from "@/components/ai-bits";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { formatDate } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { api, unwrap, type ApprovalPolicy, type AutonomyRule, type Governance as Data, type StandingApproval } from "@/lib/api/client";
import { governanceQuery, workspaceKey } from "@/lib/api/queries";
import { ACTION_TYPE_OPTIONS, DECIDERS, duration, ruleAbout } from "@/lib/governance";
import { words } from "@/lib/labels";
import { useAgentOptions, useDepartmentOptions } from "@/lib/options";

export function Governance() {
  const { workspace, can } = useWorkspace();
  const allowed = can("agents.read");
  const governance = useQuery({ ...governanceQuery(workspace.id), enabled: allowed });
  if (!allowed) return <Notice tone="warn">Your role can&apos;t see AI employees or their rules.</Notice>;
  return (
    <>
      <PageHeader title="Governance" description="How independent AI employees may be, and who approves what they ask for." />
      <QueryState query={governance}>
        {(data) => <div className="space-y-6"><Rules rules={data.rules} /><Policies policies={data.policies} /><Standing data={data} /></div>}
      </QueryState>
    </>
  );
}

function Section({ title, about, action, children }: { title: string; about: string; action?: React.ReactNode; children: React.ReactNode }) {
  return (
    <Card>
      <div className="border-line flex flex-wrap items-start justify-between gap-3 border-b p-4 sm:p-5">
        <div className="max-w-2xl min-w-0"><h2 className="font-semibold">{title}</h2><p className="text-muted mt-1 text-sm">{about}</p></div>
        {action}
      </div>
      {children}
    </Card>
  );
}

const useLevels = () => useCatalogue()?.autonomy ?? [];
const placeOf = (rule: AutonomyRule) => rule.agent_name ?? rule.department_name ?? "Whole company";

function Rules({ rules }: { rules: AutonomyRule[] }) {
  const { can, open } = useWorkspace();
  const toolName = useToolName();
  const levels = useLevels();
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<AutonomyRule>();
  const manage = can("governance.manage") && open;
  return (
    <Section
      title="Most independence allowed" about="A rule can only lower what a profile or department allows. If several apply, the strictest wins. They also count for work that is already running."
      action={manage && <Button onClick={() => setAdding(true)}><Plus aria-hidden className="size-4" /> Add a rule</Button>}
    >
      {rules.length === 0 ? <p className="text-muted p-4 text-sm sm:p-5">No extra rules. Each AI employee&apos;s profile and department decide.</p> : (
        <ul className="divide-line divide-y text-sm">
          {rules.map((rule) => {
            const about = `${placeOf(rule)}: ${ruleAbout(rule, toolName)}`;
            return (
              <li key={rule.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-5">
                <div className="min-w-0 flex-1 basis-60">
                  <p className="font-medium wrap-break-word">{about}</p>
                  <p className="text-muted wrap-break-word">{rule.note ? `${rule.note} · ` : ""}{rule.created_by_name}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge>{levels.find((l) => l.code === rule.max_autonomy)?.name ?? words(rule.max_autonomy)}</Badge>
                  {manage && <Button variant="quiet" aria-label={`Remove the rule ${about}`} onClick={() => setRemoving(rule)}>Remove</Button>}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {adding && <RuleDialog onClose={() => setAdding(false)} />}
      {removing && <RemoveDialog rule={removing} about={`${placeOf(removing)}: ${ruleAbout(removing, toolName)}`} onClose={() => setRemoving(undefined)} />}
    </Section>
  );
}

function RuleDialog({ onClose }: { onClose: () => void }) {
  const { workspace } = useWorkspace();
  const catalogue = useCatalogue();
  const departments = useDepartmentOptions();
  const agents = useAgentOptions();
  const levels = useLevels();
  const [level, setLevel] = useState("advisory");
  const save = useSave({
    save: (values: FormValues) => {
      const [place, placeId = null] = values.text("place").split(":");
      const [kind, code = null] = values.text("about").split(":");
      return unwrap(api.PUT("/v1/workspaces/{workspace_id}/governance/autonomy-rules", {
        params: { path: { workspace_id: workspace.id } },
        body: {
          department_id: place === "department" ? placeId : null, agent_id: place === "agent" ? placeId : null,
          tool: (kind === "tool" ? code : null) as AutonomyRule["tool"], action_type: (kind === "type" ? code : null) as AutonomyRule["action_type"],
          max_autonomy: level as AutonomyRule["max_autonomy"], note: values.text("note"),
        },
      }));
    },
    message: "Rule saved",
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title="Add a rule" submit="Save rule" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <SelectField
        label="For whom" name="place" placeholder="Whole company"
        options={[...departments.map((o) => ({ value: `department:${o.value}`, label: `Department: ${o.label}` })), ...agents.map((o) => ({ value: `agent:${o.value}`, label: `AI employee: ${o.label}` }))]}
      />
      <SelectField
        label="For what" name="about" placeholder="Everything they do"
        options={[...ACTION_TYPE_OPTIONS.map((o) => ({ value: `type:${o.value}`, label: `Kind: ${o.label}` })), ...(catalogue?.tools ?? []).map((t) => ({ value: `tool:${t.code}`, label: `Tool: ${t.name}${t.status === "implemented" ? "" : " (not available yet)"}` }))]}
      />
      <SelectField label="At most" value={level} options={levels.map((l) => ({ value: l.code, label: l.name }))} onChange={(e) => setLevel(e.target.value)} hint={levels.find((l) => l.code === level)?.description} />
      <TextField label="Why (optional)" name="note" maxLength={300} />
      <p className="text-muted text-sm">A rule for the same place and action is replaced.</p>
    </FormDialog>
  );
}

function RemoveDialog({ rule, about, onClose }: { rule: AutonomyRule; about: string; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: () => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/governance/autonomy-rules/{rule_id}", { params: { path: { workspace_id: workspace.id, rule_id: rule.id } } })),
    message: "Rule removed",
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title="Remove this rule?" submit="Remove" tone="danger" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="wrap-break-word">{about}</p>
      <p className="text-muted text-sm">AI employees may then be as independent as their profile, their department and the other rules allow.</p>
    </FormDialog>
  );
}

function Policies({ policies }: { policies: ApprovalPolicy[] }) {
  const { can, open } = useWorkspace();
  const [editing, setEditing] = useState<ApprovalPolicy>();
  const manage = can("governance.manage") && open;
  return (
    <Section title="Who approves what" about="Kinds marked “Always asks” need a person each time, however independent the AI employee is. A change counts at once, also for approvals that haven't been used.">
      <ul className="divide-line divide-y text-sm">
        {policies.map((policy) => (
          <li key={policy.action_type} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3 sm:px-5">
            <div className="min-w-0 flex-1 basis-60">
              <p className="flex flex-wrap items-center gap-2"><span className="font-medium">{policy.name}</span>{policy.always_asks && <Badge tone="warn">Always asks</Badge>}</p>
              <p className="text-muted">{DECIDERS[policy.decider]}{policy.approvals_needed > 1 && `, ${policy.approvals_needed} people have to agree`}. An AI employee&apos;s request ends after {duration(policy.expires_hours)}.</p>
              {policy.people < policy.approvals_needed && <p className="text-warn">{policy.people === 0 ? "Nobody can approve this at the moment." : "Too few people can approve this at the moment."}</p>}
            </div>
            {manage && <Button variant="quiet" aria-label={`Change who approves: ${policy.name}`} onClick={() => setEditing(policy)}>Change</Button>}
          </li>
        ))}
      </ul>
      {editing && <PolicyDialog policy={editing} onClose={() => setEditing(undefined)} />}
    </Section>
  );
}

function PolicyDialog({ policy, onClose }: { policy: ApprovalPolicy; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/governance/approval-policies/{action_type}", {
      params: { path: { workspace_id: workspace.id, action_type: policy.action_type } },
      body: { decider: values.text("decider") as ApprovalPolicy["decider"], approvals_needed: values.number("approvals_needed"), expires_hours: values.number("expires_hours") },
    })),
    message: "Approval rule saved",
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title={`Who approves: ${policy.name}`} submit="Save changes" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <SelectField label="Who may decide" name="decider" defaultValue={policy.decider} options={Object.entries(DECIDERS).map(([value, label]) => ({ value, label }))} />
      <SelectField label="How many have to agree" name="approvals_needed" defaultValue={String(policy.approvals_needed)} options={[{ value: "1", label: "One person" }, { value: "2", label: "Two different people" }]} />
      <TextField label="Hours an AI employee's request stays open" name="expires_hours" type="number" min={1} max={720} defaultValue={policy.expires_hours} required hint="After that it has to ask again" />
    </FormDialog>
  );
}

function Standing({ data }: { data: Data }) {
  const { can, open } = useWorkspace();
  const toolName = useToolName();
  const { workspace } = useWorkspace();
  const [adding, setAdding] = useState(false);
  const [ending, setEnding] = useState<StandingApproval>();
  return (
    <Section
      title="Approved beforehand" about="Routine actions inside Imboni that an AI employee with approved autonomy may do without asking each time. Payments, contracts, personnel, security, accounts and live systems can't be approved this way."
      action={can("approvals.decide") && open && <Button onClick={() => setAdding(true)}><Plus aria-hidden className="size-4" /> Approve beforehand</Button>}
    >
      {data.standing_approvals.length === 0 ? <p className="text-muted p-4 text-sm sm:p-5">Nothing is approved beforehand.</p> : (
        <ul className="divide-line divide-y text-sm">
          {data.standing_approvals.map((item) => (
            <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-5">
              <div className="min-w-0 flex-1 basis-60">
                <p className="font-medium wrap-break-word">{item.agent_name}: {toolName(item.tool)}</p>
                <p className="text-muted wrap-break-word">{item.used_today} of {item.max_per_day} used today · until {formatDate(item.expires_at, workspace.timezone)} · approved by {item.granted_by_name}: {item.note}</p>
                {item.problem && <p className="text-warn wrap-break-word">Has no effect now. {item.problem}</p>}
              </div>
              {item.can_end && open && <Button variant="secondary" aria-label={`End ${item.agent_name}: ${toolName(item.tool)}`} onClick={() => setEnding(item)}>End</Button>}
            </li>
          ))}
        </ul>
      )}
      {adding && <GrantDialog tools={data.routine_tools} onClose={() => setAdding(false)} />}
      {ending && <EndDialog item={ending} onClose={() => setEnding(undefined)} />}
    </Section>
  );
}

function GrantDialog({ tools, onClose }: { tools: Data["routine_tools"]; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const toolName = useToolName();
  const agents = useAgentOptions({ activeOnly: true });
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/governance/standing-approvals", {
      params: { path: { workspace_id: workspace.id } },
      body: { agent_id: values.text("agent_id"), tool: values.text("tool") as StandingApproval["tool"], max_per_day: values.number("max_per_day"), days: values.number("days"), note: values.text("note") },
    })),
    message: "Approved beforehand",
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title="Approve beforehand" submit="Approve" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <SelectField label="AI employee" name="agent_id" placeholder="Choose an AI employee" options={agents} required />
      <SelectField label="Action" name="tool" options={tools.map((value) => ({ value, label: toolName(value) }))} required />
      <div className="grid grid-cols-2 gap-4">
        <TextField label="Most per day" name="max_per_day" type="number" min={1} max={500} defaultValue={10} required />
        <TextField label="Days it counts" name="days" type="number" min={1} max={90} defaultValue={30} required />
      </div>
      <TextArea label="Why this is routine" name="note" minLength={2} maxLength={500} required />
      <p className="text-muted text-sm">It stops counting if you lose the right to approve this.</p>
    </FormDialog>
  );
}

function EndDialog({ item, onClose }: { item: StandingApproval; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/governance/standing-approvals/{standing_id}/end", { params: { path: { workspace_id: workspace.id, standing_id: item.id } } })),
    message: "It has to ask again from now on",
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title="End this approval?" submit="End" tone="danger" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p>{item.agent_name} has to ask a person each time from now on.</p>
    </FormDialog>
  );
}
