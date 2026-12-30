"use client";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState, type ComponentType } from "react";
import {
  GoalFields, IdentityFields, KnowledgeFields, LimitFields, ModelFields, ReportingFields, RoleFields, ToolFields, type FieldsProps,
} from "@/components/agent-fields";
import { ReviewBox } from "@/components/agent-assistant";
import { useWorkspace } from "@/components/workspace-context";
import { Notice } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { useSave } from "@ui/use-save";
import { cleanProfile, toProfile } from "@/lib/agent-profile";
import { api, unwrap, type Agent, type AgentProfile } from "@/lib/api/client";
import { agentQuery, workspaceKey } from "@/lib/api/queries";
import { useAgentOptions } from "@/lib/options";

const pathOf = (workspaceId: string, agentId: string) => ({ params: { path: { workspace_id: workspaceId, agent_id: agentId } } });

export const SECTIONS = {
  identity: ["Identity", IdentityFields],
  role: ["Role", RoleFields],
  knowledge: ["Knowledge and instructions", KnowledgeFields],
  model: ["Model", ModelFields],
  tools: ["Tools", ToolFields],
  limits: ["Permissions and approvals", LimitFields],
  goals: ["KPIs and targets", GoalFields],
  reporting: ["Reporting", ReportingFields],
} satisfies Record<string, [string, ComponentType<FieldsProps>]>;
export type Section = keyof typeof SECTIONS;

/** Edits one part of a profile. The version stops two people from overwriting each other. */
export function SectionDialog({ agent, section, onClose }: { agent: Agent; section: Section; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const client = useQueryClient();
  const [draft, setDraft] = useState<AgentProfile>(() => toProfile(agent));
  // The version the draft came from. A newer one arriving meanwhile must not be overwritten.
  const [version] = useState(agent.version);
  const [title, Fields] = SECTIONS[section];
  const save = useSave({
    save: () => unwrap(api.PUT("/v1/workspaces/{workspace_id}/agents/{agent_id}", {
      ...pathOf(workspace.id, agent.id), body: { ...cleanProfile(draft), version, reviewed: false },
    })),
    message: (saved) => `${saved.display_name} was saved`,
    refresh: workspaceKey(workspace.id),
    onDone: (saved) => { client.setQueryData(agentQuery(workspace.id, saved.id).queryKey, saved); onClose(); },
  });
  return (
    <FormDialog title={`${title} of ${agent.display_name}`} submit="Save changes" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <Fields value={draft} agent={agent} onChange={(change) => setDraft((current) => ({ ...current, ...change }))} />
    </FormDialog>
  );
}

export type AgentAction = "active" | "inactive" | "archived" | "duplicate" | "template" | "restore";

export function ActionDialog({ agent, action, onClose }: { agent: Agent; action: AgentAction; onClose: () => void }) {
  if (action === "duplicate") return <DuplicateDialog agent={agent} onClose={onClose} />;
  if (action === "template") return <TemplateDialog agent={agent} onClose={onClose} />;
  if (action === "restore") return <RestoreDialog agent={agent} onClose={onClose} />;
  return <StatusDialog agent={agent} status={action} onClose={onClose} />;
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

function StatusDialog({ agent, status, onClose }: { agent: Agent; status: "active" | "inactive" | "archived"; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const successors = useAgentOptions({ activeOnly: true, except: agent.id });
  // The review counts only for the version that this dialog shows.
  const [{ version, needs_review: needsReview, ...shown }] = useState(agent);
  const [reviewed, setReviewed] = useState(false);
  const verb = status === "active" ? "Activate" : agent.status === "archived" ? "Bring back" : status === "inactive" ? "Deactivate" : "Archive";
  const handsOver = status !== "active" && agent.status !== "archived" && (agent.open_task_count > 0 || agent.reports.length > 0);
  const work = [
    agent.open_task_count > 0 && count(agent.open_task_count, "open task", "open tasks"),
    agent.reports.length > 0 && count(agent.reports.length, "AI employee reporting to it", "AI employees reporting to it"),
  ].filter(Boolean).join(" and ");
  const save = useSave({
    save: (successor: string | null) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/agents/{agent_id}/status", {
      ...pathOf(workspace.id, agent.id), body: { status, hand_over_to: successor, reviewed_version: reviewed ? version : null },
    })),
    message: (saved) => `${saved.display_name} is now ${saved.status}`,
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  const blocked = status === "active" && agent.missing.length > 0;
  return (
    <FormDialog title={`${verb} ${agent.display_name}?`} submit={blocked ? undefined : verb} tone={status === "archived" ? "danger" : undefined} saving={save} onSubmit={(values) => save.mutate(values.id("successor"))} onClose={onClose}>
      {blocked ? (
        <Notice tone="warn">Before activating, add {agent.missing.join(", ")}.</Notice>
      ) : status === "active" ? (
        <>
          <p className="text-sm">You can then give it tasks and ask it to start.</p>
          {needsReview && <ReviewBox profile={toProfile(shown as Agent)} checked={reviewed} onChange={setReviewed} />}
        </>
      ) : status === "inactive" ? (
        <p className="text-sm">Nobody can give it new tasks. Its profile, history and finished work stay.</p>
      ) : (
        <p className="text-sm">It leaves the directory and frees a place on your plan. Its history stays, and you can bring it back.</p>
      )}
      {handsOver && (
        <SelectField
          label="Hand over to" name="successor" options={successors} placeholder={status === "archived" ? "Nobody" : "Keep them here"}
          hint={`It has ${work}.${status === "archived" ? " Without a successor, tasks are left without anyone, and those AI employees report to its own manager." : ""}`}
        />
      )}
    </FormDialog>
  );
}

function DuplicateDialog({ agent, onClose }: { agent: Agent; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const router = useRouter();
  const client = useQueryClient();
  const save = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/agents/{agent_id}/duplicate", pathOf(workspace.id, agent.id))),
    message: (copy) => `${copy.display_name} was created as a draft`,
    refresh: workspaceKey(workspace.id),
    onDone: (copy) => {
      client.setQueryData(agentQuery(workspace.id, copy.id).queryKey, copy);
      onClose();
      router.push(`/w/${workspace.id}/agents/${copy.id}`);
    },
  });
  return (
    <FormDialog title={`Duplicate ${agent.display_name}?`} submit="Duplicate" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm">The copy is a separate draft with the same profile and picture. Tasks, messages and history aren&apos;t copied.</p>
    </FormDialog>
  );
}

function TemplateDialog({ agent, onClose }: { agent: Agent; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (body: { name: string; description: string }) => unwrap(api.POST("/v1/workspaces/{workspace_id}/agent-templates", {
      params: { path: { workspace_id: workspace.id } }, body: { ...body, agent_id: agent.id },
    })),
    message: (saved) => `The template “${saved.name}” was saved`,
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title="Save as a template" submit="Save template" saving={save} onSubmit={(values) => save.mutate({ name: values.text("name"), description: values.text("description") })} onClose={onClose}>
      <p className="text-sm">Only your company can see it. Later changes to {agent.display_name} don&apos;t change the template.</p>
      <TextField label="Template name" name="name" defaultValue={agent.job_title.slice(0, 80)} minLength={2} maxLength={80} required />
      <TextArea label="Description" name="description" maxLength={500} />
    </FormDialog>
  );
}

function RestoreDialog({ agent, onClose }: { agent: Agent; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/agents/{agent_id}/restore-default", pathOf(workspace.id, agent.id))),
    message: (saved) => `${saved.display_name} is back to its default configuration`,
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title="Restore the default configuration?" submit="Restore default" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm">This replaces the job title, role, instructions, tools, permissions and KPIs. The name, hashtag, picture, department, manager, knowledge and model stay. You can undo it from the history.</p>
    </FormDialog>
  );
}
