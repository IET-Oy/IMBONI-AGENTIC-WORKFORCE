"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  GoalFields, IdentityFields, KnowledgeFields, LimitFields, ModelFields, ReportingFields, RoleFields, ToolFields, StatusBadge,
} from "@/components/agent-fields";
import { AskForChanges, DescribeCard, ProposalNote, ReviewBox } from "@/components/agent-assistant";
import { AgentStudio } from "@/components/agent-studio";
import { PicturePicker, Portrait, uploadPicture, type Picture } from "@/components/portrait";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { useSave } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { cleanProfile, EMPTY_PROFILE } from "@/lib/agent-profile";
import { api, ApiError, unwrap, type Agent, type AgentProfile, type AgentProposal, type AgentTemplate } from "@/lib/api/client";
import { agentQuery, previewQuery, templatesQuery, workspaceKey } from "@/lib/api/queries";

const STEPS = [
  "Start", "Identity", "Picture", "Role", "Knowledge and instructions", "Model and tools", "Permissions", "Goals and reporting", "Preview and test", "Save",
] as const;

/** Everything stays on this page until the last step. Leaving early creates nothing. */
export function AgentWizard() {
  const { workspace, can, open } = useWorkspace();
  const [step, setStep] = useState(0);
  const [reached, setReached] = useState(0);
  const [template, setTemplate] = useState<AgentTemplate>();
  const [profile, setProfile] = useState<AgentProfile>(EMPTY_PROFILE);
  const [picture, setPicture] = useState<Picture>();
  const [proposal, setProposal] = useState<AgentProposal>();
  const heading = useRef<HTMLHeadingElement>(null);
  const started = reached > 0;
  useEffect(() => {
    if (!started) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [started]);
  useEffect(() => { if (step > 0) heading.current?.focus(); }, [step]);

  if (!can("agents.manage") || !open) return <Card><EmptyState title="Your role can't add AI employees" /></Card>;
  const go = (next: number) => { setStep(next); setReached((r) => Math.max(r, next)); };
  const start = (chosen?: AgentTemplate) => {
    setTemplate(chosen);
    setProfile(chosen?.profile ?? EMPTY_PROFILE);
    setProposal(undefined);
    go(1);
  };
  const propose = (written: AgentProposal) => {
    setTemplate(undefined);
    setProfile(written.profile);
    setProposal(written);
    // Everything is filled in, so any step can be opened.
    setReached(9);
    setStep(1);
  };
  const fields = { value: profile, onChange: (change: Partial<AgentProfile>) => setProfile((current) => ({ ...current, ...change })) };
  const back = <Button variant="secondary" onClick={() => setStep(step - 1)}>Back</Button>;
  return (
    <>
      <Link href={`/w/${workspace.id}/agents`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All AI employees</Link>
      <PageHeader title="Add an AI employee" description="Nothing is saved until the last step. You can change everything later." />
      <div className="grid items-start gap-6 lg:grid-cols-[15rem_1fr]">
        <nav aria-label="Steps" className="glass-plate self-start rounded-xl p-3">
          <p className="text-muted mb-2 text-sm lg:hidden">Step {step + 1} of {STEPS.length}</p>
          <progress className="bg-sunken [&::-moz-progress-bar]:bg-brand [&::-webkit-progress-bar]:bg-sunken [&::-webkit-progress-value]:bg-brand mb-2 h-2 w-full appearance-none lg:hidden" aria-label="Progress" value={step + 1} max={STEPS.length} />
          <ol className="hidden space-y-1 lg:block">
            {STEPS.map((name, index) => (
              <li key={name}>
                <button
                  type="button" disabled={index > reached} aria-current={index === step ? "step" : undefined} onClick={() => setStep(index)}
                  className="hover:bg-sunken disabled:text-muted aria-[current=step]:bg-brand-soft aria-[current=step]:text-brand flex min-h-11 w-full items-center gap-3 rounded-lg px-3 text-left text-sm font-medium disabled:cursor-not-allowed disabled:hover:bg-transparent"
                >
                  <span className="w-5 text-right tabular-nums">{index + 1}</span> {name}
                </button>
              </li>
            ))}
          </ol>
        </nav>
        <div className="min-w-0">
          <h2 ref={heading} tabIndex={-1} className="mb-4 text-xl font-semibold outline-none">{STEPS[step]}</h2>
          {step === 0 ? <TemplateStep onChoose={start} onProposal={propose} /> : step === 9 ? (
            <SaveStep profile={cleanProfile(profile)} template={template} proposal={proposal} picture={picture} onBack={() => go(8)} />
          ) : step === 8 ? (
            // Not a form: trying the AI employee has a form of its own.
            <div className="space-y-6">
              <AgentStudio profile={cleanProfile(profile)} />
              <AskForChanges profile={cleanProfile(profile)} onProposal={propose} />
              <div className="flex justify-between gap-3">{back}<Button onClick={() => go(9)}>Continue</Button></div>
            </div>
          ) : (
            <form className="space-y-6" onSubmit={(event) => { event.preventDefault(); go(step + 1); }}>
              {proposal && <ProposalNote proposal={proposal} step={step} />}
              <Card className="space-y-5 p-4 sm:p-6">
                {step === 1 && <IdentityFields {...fields} />}
                {step === 2 && <PictureStep jobTitle={profile.job_title} picture={picture} onChange={setPicture} template={template} />}
                {step === 3 && <RoleFields {...fields} />}
                {step === 4 && <KnowledgeFields {...fields} />}
                {step === 5 && <><ModelFields {...fields} /><ToolFields {...fields} /></>}
                {step === 6 && <LimitFields {...fields} />}
                {step === 7 && <><GoalFields {...fields} /><ReportingFields {...fields} /></>}
              </Card>
              <div className="flex justify-between gap-3">{back}<Button type="submit">Continue</Button></div>
            </form>
          )}
        </div>
      </div>
    </>
  );
}

function TemplateStep({ onChoose, onProposal }: { onChoose: (template?: AgentTemplate) => void; onProposal: (proposal: AgentProposal) => void }) {
  const { workspace } = useWorkspace();
  const likeId = useUrlState().get("like");
  const like = useQuery({ ...agentQuery(workspace.id, likeId), enabled: Boolean(likeId) });
  const templates = useQuery(templatesQuery(workspace.id));
  const [deleting, setDeleting] = useState<AgentTemplate>();
  return (
    <div className="space-y-6">
      {(!likeId || like.data) && <DescribeCard templates={templates.data ?? []} like={like.data} onProposal={onProposal} />}
      {like.error && <Notice tone="error">{like.error.message}</Notice>}
      <Card className="flex flex-wrap items-center justify-between gap-4 p-4 sm:p-5">
        <div><h3 className="font-semibold">Start from nothing</h3><p className="text-muted text-sm">Write every part of the profile yourself.</p></div>
        <Button variant="secondary" onClick={() => onChoose()}>Start empty</Button>
      </Card>
      <QueryState query={templates}>
        {(data) => (["private", "default"] as const).map((kind) => {
          const items = data.filter((t) => t.kind === kind);
          return items.length > 0 && (
            <section key={kind} className="mb-6">
              <h3 className="mb-3 font-semibold">{kind === "private" ? "Your company's templates" : "Default templates"}</h3>
              <ul className="grid gap-3 sm:grid-cols-2">
                {items.map((template) => (
                  <li key={template.id ?? template.code} className="glass-card flex flex-col rounded-xl border p-4 text-sm">
                    <div className="flex items-start gap-3">
                      <Portrait id={template.portrait_id} name={template.name} />
                      <div className="min-w-0"><h4 className="text-base font-semibold wrap-break-word">{template.name}</h4><p className="text-muted wrap-break-word">{template.profile.job_title}</p></div>
                    </div>
                    {template.description && <p className="mt-2 wrap-break-word">{template.description}</p>}
                    <div className="mt-auto flex gap-2 pt-3">
                      <Button variant="secondary" aria-label={`Use ${template.name}`} onClick={() => onChoose(template)}>Use</Button>
                      {kind === "private" && <Button variant="quiet" aria-label={`Delete the template ${template.name}`} onClick={() => setDeleting(template)}>Delete</Button>}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
      </QueryState>
      {deleting && <DeleteTemplate template={deleting} onClose={() => setDeleting(undefined)} />}
    </div>
  );
}

function DeleteTemplate({ template, onClose }: { template: AgentTemplate; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: () => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/agent-templates/{template_id}", { params: { path: { workspace_id: workspace.id, template_id: template.id! } } })),
    message: "Template deleted", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title={`Delete “${template.name}”?`} submit="Delete" tone="danger" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm">AI employees made from it aren&apos;t affected. This can&apos;t be undone.</p>
    </FormDialog>
  );
}

function PictureStep({ jobTitle, picture, onChange, template }: { jobTitle: string; picture?: Picture; onChange: (picture?: Picture) => void; template?: AgentTemplate }) {
  return (
    <>
      {picture ? <Notice>{picture.file.name} is ready to upload when you save. Choose another file to replace it.</Notice>
        : template?.portrait_id ? <Notice>It starts with the template&apos;s picture. Choose a file to use another one.</Notice>
        : <p className="text-muted text-sm">Optional. Without a picture, people see the first letter of the name.</p>}
      <PicturePicker jobTitle={jobTitle} onChange={onChange} />
    </>
  );
}

function SaveStep({ profile, template, proposal, picture, onBack }: { profile: AgentProfile; template?: AgentTemplate; proposal?: AgentProposal; picture?: Picture; onBack: () => void }) {
  const { workspace } = useWorkspace();
  const router = useRouter();
  const client = useQueryClient();
  const preview = useQuery(previewQuery(workspace.id, profile));
  const [unpictured, setUnpictured] = useState<{ agent: Agent; reason: string }>();
  const missing = preview.data?.missing ?? [];
  // A template can hold what the assistant wrote too. Then the server asks for the review.
  const [asked, setAsked] = useState(false);
  const [reviewed, setReviewed] = useState(false);
  const needsReview = Boolean(proposal) || asked;
  const finish = (agent: Agent) => {
    client.setQueryData(agentQuery(workspace.id, agent.id).queryKey, agent);
    router.push(`/w/${workspace.id}/agents/${agent.id}`);
  };
  const save = useSave({
    save: async (activate: boolean) => {
      const agent = await unwrap(api.POST("/v1/workspaces/{workspace_id}/agents", {
        params: { path: { workspace_id: workspace.id } },
        body: { ...profile, activate, template_code: template?.code, template_id: template?.id, proposal_id: proposal?.id, reviewed },
      }));
      if (!picture) return { agent };
      // The AI employee exists from here on, so a failed picture must not look like a failed save.
      try {
        return { agent: await uploadPicture(workspace.id, agent.id, picture) };
      } catch (error) {
        return { agent, reason: error instanceof Error ? error.message : "Unknown error" };
      }
    },
    message: ({ agent }) => `${agent.display_name} was ${agent.status === "active" ? "activated" : "saved as a draft"}`,
    refresh: workspaceKey(workspace.id),
    onError: (error) => setAsked((was) => was || (error instanceof ApiError && error.code === "review_needed")),
    onDone: ({ agent, reason }) => (reason ? setUnpictured({ agent, reason }) : finish(agent)),
  });
  if (unpictured) {
    return (
      <Card className="space-y-4 p-4 sm:p-6">
        <Notice tone="warn">{unpictured.agent.display_name} was saved, but the picture wasn&apos;t: {unpictured.reason}</Notice>
        <Button onClick={() => finish(unpictured.agent)}>Open the profile</Button>
      </Card>
    );
  }
  return (
    <Card className="space-y-5 p-4 sm:p-6">
      {save.error && <Notice tone="error">{save.error.message}</Notice>}
      <div className="text-sm">
        <p className="text-lg font-semibold wrap-break-word">{profile.display_name}</p>
        <p className="wrap-break-word">{profile.job_title}</p>
        <p className="text-muted">#{profile.hashtag}</p>
      </div>
      <QueryState query={preview}>
        {() => missing.length > 0
          ? <Notice tone="warn">You can save a draft now. Before activating, add {missing.join(", ")}.</Notice>
          : <Notice>The profile is complete. An active AI employee can be given tasks and asked to start.</Notice>}
      </QueryState>
      {needsReview && missing.length === 0 && <ReviewBox profile={profile} checked={reviewed} onChange={setReviewed} />}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Button variant="secondary" onClick={onBack}>Back</Button>
        <div className="flex flex-wrap gap-3">
          <Button variant="secondary" busy={save.isPending && !save.variables} disabled={save.isPending} onClick={() => save.mutate(false)}>Save as draft</Button>
          <Button busy={save.isPending && save.variables} disabled={save.isPending || !preview.data || missing.length > 0 || (needsReview && !reviewed)} onClick={() => save.mutate(true)}>Save and activate</Button>
        </div>
      </div>
      <p className="text-muted text-sm">Reviewed everything? A draft shows as <StatusBadge status="draft" /> until someone activates it.</p>
    </Card>
  );
}
