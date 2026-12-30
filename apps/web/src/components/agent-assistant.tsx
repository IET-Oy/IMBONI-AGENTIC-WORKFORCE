"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useState } from "react";
import { AVAILABILITY, useCatalogue } from "@/components/agent-fields";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, Notice } from "@ui/feedback";
import { Checkbox, SelectField, TextArea } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { useSave } from "@ui/use-save";
import { changedParts, cleanProfile, pick, toProfile } from "@/lib/agent-profile";
import { RULES } from "@/lib/ai";
import { api, unwrap, type Agent, type AgentProfile, type AgentProposal, type AgentTemplate } from "@/lib/api/client";
import { agentPermissionsQuery, agentQuery, documentsQuery, workspaceKey } from "@/lib/api/queries";
import { describeValue } from "@/lib/labels";
import { useAgentOptions, useDepartmentOptions, usePeopleOptions } from "@/lib/options";

type Request = { brief: string; base?: AgentProfile; agent_id?: string };

export function usePropose(onDone?: (proposal: AgentProposal) => void) {
  const { workspace } = useWorkspace();
  return useMutation({
    mutationFn: (body: Request) => unwrap(api.POST("/v1/workspaces/{workspace_id}/agent-studio/proposals", { params: { path: { workspace_id: workspace.id } }, body })),
    onSuccess: onDone,
  });
}

/** Whether the assistant can write. If not, says so and why. */
export function useAssistant() {
  const status = useCatalogue()?.writing_help;
  const ready = status === "implemented" || status === "simulated";
  const notice = status && !ready && <Notice>The assistant is {AVAILABILITY[status].toLowerCase()}. An administrator can connect an AI provider under AI settings. Until then, start from a template or write the profile yourself.</Notice>;
  return { ready, notice };
}

const writtenBy = (p: AgentProposal) => (p.simulated ? "Simulated: a test stand-in wrote this, not a real AI service." : `Written by ${p.model}.`);

/** The first step: say in plain words who is needed. */
export function DescribeCard({ templates, like, onProposal }: { templates: AgentTemplate[]; like?: Agent; onProposal: (proposal: AgentProposal) => void }) {
  const [brief, setBrief] = useState("");
  const [from, setFrom] = useState("");
  const { ready, notice } = useAssistant();
  const propose = usePropose(onProposal);
  const keyOf = (t: AgentTemplate) => t.id ?? t.code ?? "";
  const base = like ? toProfile(like) : templates.find((t) => keyOf(t) === from)?.profile;
  return (
    <Card className="space-y-4 p-4 sm:p-6">
      <div>
        <h3 className="flex items-center gap-2 text-lg font-semibold"><Sparkles aria-hidden className="text-brand size-5" /> {like ? `Create a variation of ${like.display_name}` : "Describe who you need"}</h3>
        <p className="text-muted text-sm">The assistant fills in every part of the profile. You check and change it before anything is saved.</p>
      </div>
      {propose.error && <Notice tone="error">{propose.error.message}</Notice>}
      {notice || (
        <form className="space-y-4" onSubmit={(event) => { event.preventDefault(); propose.mutate({ brief, base }); }}>
          <TextArea
            label={like ? "What should be different?" : "What should this AI employee do?"} rows={4} value={brief} onChange={(e) => setBrief(e.target.value)} minLength={10} maxLength={4000} required
            hint="For example: analyse customer feedback, find recurring complaints, prepare satisfaction reports and recommend improvements."
          />
          {!like && templates.length > 0 && (
            <SelectField label="Start from (optional)" placeholder="Nothing" value={from} onChange={(e) => setFrom(e.target.value)} options={templates.map((t) => ({ value: keyOf(t), label: `${t.name}, ${t.profile.job_title}` }))} />
          )}
          <Button type="submit" busy={propose.isPending} disabled={!ready}>Write a proposal</Button>
          {propose.isPending && <p role="status" className="text-muted text-sm">Writing the profile. This can take a minute.</p>}
        </form>
      )}
    </Card>
  );
}

const REASONS = { 1: ["department"], 5: ["model", "tools"], 6: ["permissions"], 7: ["manager"] } as const;

/** Next to the fields the assistant chose: why it chose them. */
export function ProposalNote({ proposal, step }: { proposal: AgentProposal; step: number }) {
  const reasons = (REASONS[step as keyof typeof REASONS] ?? []).map((key) => proposal.reasons[key]).filter(Boolean);
  if (step !== 1 && reasons.length === 0) return null;
  return (
    <Notice>
      {step === 1 && <p><strong>This is a proposal.</strong> {writtenBy(proposal)} Check every step and change what you like.</p>}
      {reasons.length > 0 && <p><em>Why:</em> {reasons.join(" ")}</p>}
      {step === 1 && proposal.notes.length > 0 && <ul className="mt-2 list-disc space-y-1 pl-5">{proposal.notes.map((note) => <li key={note}>{note}</li>)}</ul>}
    </Notice>
  );
}

/** Ask for a change in words, and get the whole profile back. */
export function AskForChanges({ profile, onProposal }: { profile: AgentProfile; onProposal: (proposal: AgentProposal) => void }) {
  const [brief, setBrief] = useState("");
  const { ready } = useAssistant();
  const propose = usePropose((proposal) => { setBrief(""); onProposal(proposal); });
  if (!ready) return null;
  return (
    <Card className="space-y-3 p-4 sm:p-5">
      <div>
        <h2 className="flex items-center gap-2 font-semibold"><Sparkles aria-hidden className="text-brand size-4" /> Change it in your own words</h2>
        <p className="text-muted text-sm">The assistant writes a new proposal from what you have now.</p>
      </div>
      {propose.error && <Notice tone="error">{propose.error.message}</Notice>}
      <form className="space-y-3" onSubmit={(event) => { event.preventDefault(); propose.mutate({ brief, base: profile }); }}>
        <TextArea label="What should change?" rows={2} value={brief} onChange={(e) => setBrief(e.target.value)} minLength={10} maxLength={4000} required />
        <Button type="submit" variant="secondary" busy={propose.isPending}>Propose changes</Button>
      </form>
    </Card>
  );
}

const TONES = { allowed: "good", needs_approval: "warn", not_allowed: "neutral", unavailable: "neutral" } as const;

/** The backend's own answer for every chosen tool, not the assistant's. */
export function PermissionList({ profile }: { profile: AgentProfile }) {
  const { workspace } = useWorkspace();
  const checks = useQuery(agentPermissionsQuery(workspace.id, profile));
  return (
    <QueryState query={checks}>
      {(data) => data.length === 0 ? <p className="text-muted text-sm">It has no tools, so it can only answer questions.</p> : (
        <ul aria-label="What it may do" className="divide-line divide-y text-sm">
          {data.map((check) => (
            <li key={check.code} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1 py-3">
              <div className="min-w-0 flex-1 basis-48"><p className="font-medium">{check.name}</p><p className="text-muted">{check.why}.</p></div>
              <Badge tone={TONES[check.rule]}>{check.rule === "unavailable" ? "Unavailable" : RULES[check.rule]}</Badge>
            </li>
          ))}
        </ul>
      )}
    </QueryState>
  );
}

/** What someone looks at before a profile that the assistant wrote may start working. */
export function ReviewBox({ profile, checked, onChange }: { profile: AgentProfile; checked: boolean; onChange: (checked: boolean) => void }) {
  const catalogue = useCatalogue();
  const level = catalogue?.autonomy.find((a) => a.code === profile.autonomy);
  return (
    <section aria-label="Review" className="bg-sunken space-y-3 rounded-xl p-4">
      <h3 className="font-semibold">Review before it starts working</h3>
      <p className="text-sm">The assistant wrote part of this profile. Your name is recorded with this review.</p>
      {level && <p className="text-sm"><strong>{level.name}.</strong> {level.description}</p>}
      <PermissionList profile={profile} />
      <Checkbox label="I've reviewed the profile, its tools and its permissions" checked={checked} onChange={(e) => onChange(e.target.checked)} required />
    </section>
  );
}

function useNames() {
  const { workspace, can } = useWorkspace();
  const documents = useQuery({ ...documentsQuery(workspace.id, { page_size: 100 }), enabled: can("documents.read") });
  const options = [...useDepartmentOptions(), ...usePeopleOptions().options, ...useAgentOptions({})];
  const names = new Map([...options.map((o) => [o.value, o.label] as const), ...(documents.data?.items ?? []).map((d) => [d.id, d.name] as const)]);
  return (value: unknown): unknown => Array.isArray(value) ? value.map((v) => (typeof v === "string" ? names.get(v) ?? v : v)) : typeof value === "string" ? names.get(value) ?? value : value;
}

/** Describe a change, then choose which parts of the answer to use. */
export function ImproveDialog({ agent, onClose }: { agent: Agent; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const client = useQueryClient();
  const named = useNames();
  // What the proposal was made from. A newer version arriving meanwhile must not be overwritten.
  const [before] = useState(agent);
  const [brief, setBrief] = useState("");
  const [left, setLeft] = useState<string[]>([]);
  const [reviewed, setReviewed] = useState(false);
  const { ready, notice } = useAssistant();
  const propose = usePropose(() => { setLeft([]); setReviewed(false); });
  const proposal = propose.data;
  const now = toProfile(before);
  const parts = proposal ? changedParts(now, proposal.profile) : [];
  const chosen = parts.filter((part) => !left.includes(part.label));
  const next = proposal ? { ...now, ...pick(proposal.profile, chosen.flatMap((part) => part.keys)) } : now;
  const save = useSave({
    save: () => unwrap(api.PUT("/v1/workspaces/{workspace_id}/agents/{agent_id}", {
      params: { path: { workspace_id: workspace.id, agent_id: agent.id } }, body: { ...cleanProfile(next), version: before.version, proposal_id: proposal?.id, reviewed },
    })),
    message: (saved) => `${saved.display_name} was saved`,
    refresh: workspaceKey(workspace.id),
    onDone: (saved) => { client.setQueryData(agentQuery(workspace.id, saved.id).queryKey, saved); onClose(); },
  });
  const text = (profile: AgentProfile, keys: (keyof AgentProfile)[]) => keys.map((key) => describeValue(named(profile[key]))).filter((value) => value !== "none").join("\n") || "None";
  if (!proposal) {
    return (
      <FormDialog title={`Improve ${agent.display_name}`} submit={ready ? "Propose changes" : undefined} saving={propose} onSubmit={() => propose.mutate({ brief, agent_id: agent.id })} onClose={onClose}>
        {notice || (
          <>
            <p className="text-sm">Say what should change. The assistant proposes it, and you choose which parts to use.</p>
            <TextArea label="What should change?" rows={4} value={brief} onChange={(e) => setBrief(e.target.value)} minLength={10} maxLength={4000} required />
          </>
        )}
      </FormDialog>
    );
  }
  return (
    <FormDialog title={`Proposed changes to ${agent.display_name}`} submit={chosen.length > 0 ? "Use these changes" : undefined} saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm">{writtenBy(proposal)} {parts.length === 0 ? "It proposes no changes." : "Turn off what you don't want. You can edit everything afterwards."}</p>
      {proposal.notes.map((note) => <Notice key={note}>{note}</Notice>)}
      <ul className="divide-line divide-y">
        {parts.map((part) => (
          <li key={part.label} className="py-3">
            <Checkbox label={part.label} checked={!left.includes(part.label)} onChange={(e) => { setReviewed(false); setLeft(e.target.checked ? left.filter((l) => l !== part.label) : [...left, part.label]); }} />
            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              <div className="min-w-0"><dt className="text-muted">Now</dt><dd className="wrap-break-word whitespace-pre-line">{text(now, part.keys)}</dd></div>
              <div className="min-w-0"><dt className="text-muted">Proposed</dt><dd className="wrap-break-word whitespace-pre-line">{text(proposal.profile, part.keys)}</dd></div>
            </dl>
          </li>
        ))}
      </ul>
      {chosen.length > 0 && (before.status === "active"
        ? <ReviewBox profile={cleanProfile(next)} checked={reviewed} onChange={setReviewed} />
        : <p className="text-muted text-sm">Someone has to review the profile before {agent.display_name} can be activated.</p>)}
    </FormDialog>
  );
}
