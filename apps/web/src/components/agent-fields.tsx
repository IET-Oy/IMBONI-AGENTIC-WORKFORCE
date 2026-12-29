"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Plus, Sparkles, Trash2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Notice } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { suggestHashtag } from "@/lib/agent-profile";
import { api, unwrap, type Agent, type AgentProfile, type Kpi } from "@/lib/api/client";
import { catalogueQuery, documentsQuery } from "@/lib/api/queries";
import { words } from "@/lib/labels";
import { useAgentOptions, useDepartmentOptions, usePeopleOptions } from "@/lib/options";

/** The same fields serve the wizard and the profile page. `agent` is set when it already exists. */
export type FieldsProps = { value: AgentProfile; onChange: (change: Partial<AgentProfile>) => void; agent?: Agent };

const choices = (values: readonly string[]) => values.map((value) => ({ value, label: words(value) }));
const TONES = ["professional", "friendly", "formal", "empathetic", "direct"] as const;
const DETAILS = ["brief", "balanced", "thorough"] as const;
const EFFORTS = ["low", "medium", "high"] as const;
const PERIODS = ["daily", "weekly", "monthly", "quarterly", "yearly"] as const;
export const AVAILABILITY = {
  implemented: "Ready", simulated: "Simulated", awaiting_credentials: "Awaiting credentials", unavailable: "Unavailable",
} as const;

export function useCatalogue() {
  const { workspace } = useWorkspace();
  return useQuery(catalogueQuery(workspace.id)).data;
}

export function Group({ legend, hint, children }: { legend: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <fieldset className="min-w-0">
      <legend className="mb-1 text-sm font-medium">{legend}</legend>
      {hint && <p className="text-muted mb-2 text-sm">{hint}</p>}
      {children}
    </fieldset>
  );
}

/** One item per line. */
export function Lines({ label, value, onChange, hint }: { label: string; value: string[]; onChange: (value: string[]) => void; hint?: string }) {
  return <TextArea label={label} rows={5} value={value.join("\n")} onChange={(e) => onChange(e.target.value ? e.target.value.split("\n") : [])} hint={hint ?? "One per line."} />;
}

export function Choices({ legend, hint, empty, options, value, onChange }: {
  legend: string; hint?: string; empty: string; options: { value: string; label: string }[]; value: string[]; onChange: (value: string[]) => void;
}) {
  return (
    <Group legend={legend} hint={hint}>
      {options.length === 0 ? <p className="text-muted text-sm">{empty}</p> : (
        <div className="border-line max-h-56 overflow-y-auto rounded-lg border px-3" tabIndex={0} role="group" aria-label={legend}>
          {options.map((option) => (
            <Checkbox
              key={option.value} label={option.label} checked={value.includes(option.value)}
              onChange={(e) => onChange(e.target.checked ? [...value, option.value] : value.filter((v) => v !== option.value))}
            />
          ))}
        </div>
      )}
    </Group>
  );
}

export function DocumentChoices({ value, onChange, current }: { value: string[]; onChange: (value: string[]) => void; current?: { id: string; name: string }[] }) {
  const { workspace, can } = useWorkspace();
  const allowed = can("documents.read");
  const { data } = useQuery({ ...documentsQuery(workspace.id, { page_size: 100 }), enabled: allowed });
  if (!allowed) return <p className="text-muted text-sm">Your role can&apos;t see documents, so you can&apos;t link them.</p>;
  const options = (data?.items ?? []).map((d) => ({ value: d.id, label: d.name }));
  for (const { id, name } of current ?? []) if (!options.some((o) => o.value === id)) options.unshift({ value: id, label: name });
  return (
    <Choices
      legend="Documents" empty="No documents yet. Upload them under Documents first." options={options} value={value} onChange={onChange}
      hint={`Linked now, read later: AI employees can't open documents yet.${(data?.total ?? 0) > 100 ? " Shows the newest 100." : ""}`}
    />
  );
}

export function KpiFields({ value, onChange }: { value: Kpi[]; onChange: (value: Kpi[]) => void }) {
  const set = (index: number, change: Partial<Kpi>) => onChange(value.map((kpi, i) => (i === index ? { ...kpi, ...change } : kpi)));
  return (
    <Group legend="KPIs and targets" hint="Targets you set. Progress isn't measured automatically yet.">
      <ul className="space-y-3">
        {value.map((kpi, index) => (
          <li key={index} className="border-line grid gap-3 rounded-lg border p-3 sm:grid-cols-2">
            <div className="sm:col-span-2"><TextField label={`KPI ${index + 1}`} value={kpi.name} onChange={(e) => set(index, { name: e.target.value })} minLength={2} maxLength={120} required /></div>
            <TextField label="Target" value={kpi.target} onChange={(e) => set(index, { target: e.target.value })} maxLength={120} required />
            <SelectField label="Measured" options={choices(PERIODS)} value={kpi.period} onChange={(e) => set(index, { period: e.target.value as Kpi["period"] })} />
            <Button variant="quiet" className="justify-self-start sm:col-span-2" aria-label={`Remove KPI ${index + 1}`} onClick={() => onChange(value.filter((_, i) => i !== index))}><Trash2 aria-hidden className="size-4" /> Remove</Button>
          </li>
        ))}
      </ul>
      {value.length < 15 && <Button variant="secondary" className="mt-3" onClick={() => onChange([...value, { name: "", target: "", period: "monthly" }])}><Plus aria-hidden className="size-4" /> Add a KPI</Button>}
    </Group>
  );
}

export function IdentityFields({ value, onChange, agent }: FieldsProps) {
  const departments = useDepartmentOptions(agent && { id: agent.department_id ?? null, name: agent.department_name });
  return (
    <>
      <TextField
        label="Name" value={value.display_name} maxLength={80} required
        onChange={(e) => {
          // Follow the name until someone writes their own hashtag. A template's may end in a number.
          const follow = !agent && value.hashtag.replace(/_\d+$/, "") === suggestHashtag(value.display_name);
          onChange({ display_name: e.target.value, ...(follow && { hashtag: suggestHashtag(e.target.value) }) });
        }}
      />
      <TextField
        label="Hashtag" value={value.hashtag} onChange={(e) => onChange({ hashtag: e.target.value })} pattern="#?[A-Za-z][A-Za-z0-9_]{1,29}" maxLength={31} required
        title="2 to 30 letters, numbers or underscores, starting with a letter"
        hint={agent ? "Old hashtags keep pointing here, so changing it is safe." : "Unique in your company. Letters, numbers and underscores."}
      />
      <TextField label="Job title" value={value.job_title} onChange={(e) => onChange({ job_title: e.target.value })} minLength={2} maxLength={120} required />
      <SelectField label="Department" placeholder="No department" options={departments} value={value.department_id ?? ""} onChange={(e) => onChange({ department_id: e.target.value || null })} />
    </>
  );
}

export function RoleFields({ value, onChange }: FieldsProps) {
  return (
    <>
      <WritingHelp value={value} onChange={onChange} />
      <TextArea label="Biography" value={value.biography} onChange={(e) => onChange({ biography: e.target.value })} maxLength={2000} hint="A short introduction for your colleagues." />
      <TextArea label="Job description" value={value.job_description} onChange={(e) => onChange({ job_description: e.target.value })} maxLength={5000} />
      <Lines label="Responsibilities" value={value.responsibilities} onChange={(responsibilities) => onChange({ responsibilities })} />
      <Lines label="Skills" value={value.skills} onChange={(skills) => onChange({ skills })} />
    </>
  );
}

function WritingHelp({ value, onChange }: Pick<FieldsProps, "value" | "onChange">) {
  const { workspace } = useWorkspace();
  const status = useCatalogue()?.writing_help;
  const [brief, setBrief] = useState("");
  const help = useMutation({
    mutationFn: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/agent-studio/draft", {
      params: { path: { workspace_id: workspace.id } }, body: { job_title: value.job_title, department_id: value.department_id, brief },
    })),
  });
  if (!status) return null;
  if (status !== "implemented") {
    return <Notice>AI writing help is {AVAILABILITY[status].toLowerCase()}. You can write everything yourself, or start from a template.</Notice>;
  }
  return (
    <div className="bg-sunken space-y-3 rounded-xl p-4">
      <h3 className="flex items-center gap-2 font-semibold"><Sparkles aria-hidden className="size-4" /> Writing help</h3>
      {help.error && <Notice tone="error">{help.error.message}</Notice>}
      {help.data ? (
        <>
          <p className="text-sm">Suggestions from AI. Check them before you use them.</p>
          <dl className="max-h-72 space-y-3 overflow-y-auto text-sm" tabIndex={0}>
            {Object.entries(help.data).map(([key, text]) => (
              <div key={key}><dt className="font-semibold">{words(key)}</dt><dd className="wrap-break-word whitespace-pre-line">{Array.isArray(text) ? text.join("\n") : text}</dd></div>
            ))}
          </dl>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => { onChange(help.data); help.reset(); }}>Replace my text with this</Button>
            <Button variant="quiet" onClick={() => help.reset()}>Discard</Button>
          </div>
        </>
      ) : (
        <>
          <TextArea label="What should this AI employee do for you?" rows={2} value={brief} onChange={(e) => setBrief(e.target.value)} maxLength={2000} />
          <Button variant="secondary" busy={help.isPending} disabled={value.job_title.trim().length < 2} onClick={() => help.mutate()}>Suggest texts</Button>
        </>
      )}
    </div>
  );
}

export function KnowledgeFields({ value, onChange, agent }: FieldsProps) {
  return (
    <>
      <TextArea label="Instructions" rows={7} value={value.system_instructions} onChange={(e) => onChange({ system_instructions: e.target.value })} maxLength={10000} hint="How to work, what to check and what to avoid." />
      <TextArea label="Knowledge notes" value={value.knowledge_notes} onChange={(e) => onChange({ knowledge_notes: e.target.value })} maxLength={8000} hint="Facts it should always know, such as opening hours or product names." />
      <DocumentChoices value={value.document_ids} onChange={(document_ids) => onChange({ document_ids })} current={agent?.documents} />
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField label="Tone" options={choices(TONES)} value={value.tone} onChange={(e) => onChange({ tone: e.target.value as AgentProfile["tone"] })} />
        <SelectField label="Length of answers" options={choices(DETAILS)} value={value.detail} onChange={(e) => onChange({ detail: e.target.value as AgentProfile["detail"] })} />
      </div>
      <TextField label="Language" value={value.language} onChange={(e) => onChange({ language: e.target.value })} maxLength={60} placeholder="Same as the question" />
    </>
  );
}

export function ModelFields({ value, onChange }: FieldsProps) {
  const catalogue = useCatalogue();
  const provider = catalogue?.providers.find((p) => p.code === value.model_provider);
  return (
    <>
      <SelectField
        label="Model provider" placeholder="Not chosen" value={value.model_provider ?? ""}
        options={(catalogue?.providers ?? []).map((p) => ({ value: p.code, label: `${p.name} (${AVAILABILITY[p.status].toLowerCase()})` }))}
        onChange={(e) => {
          const next = catalogue?.providers.find((p) => p.code === e.target.value);
          onChange({
            model_provider: next?.code ?? null, model: next?.models[0]?.code ?? "", temperature: null,
            effort: next?.models[0]?.supports_effort ? "medium" : null,
          });
        }}
      />
      {provider?.status === "unavailable" && <Notice>You can save this choice, but this product can&apos;t use {provider.name} yet.</Notice>}
      {provider && (provider.models.length > 0 ? (
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField label="Model" value={value.model} options={provider.models.map((m) => ({ value: m.code, label: m.name }))} onChange={(e) => onChange({ model: e.target.value })} />
          <SelectField label="Effort" hint="Higher is more careful, slower and costs more." value={value.effort ?? "medium"} options={choices(EFFORTS)} onChange={(e) => onChange({ effort: e.target.value as AgentProfile["effort"] })} />
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="Model" hint="The provider's own name for the model." value={value.model} onChange={(e) => onChange({ model: e.target.value })} pattern="[\w.:\/\-]{1,100}" maxLength={100} required />
          <TextField label="Temperature" hint="0 to 2. Leave empty for the default." type="number" min={0} max={2} step={0.1} value={value.temperature ?? ""} onChange={(e) => onChange({ temperature: e.target.value === "" ? null : Number(e.target.value) })} />
        </div>
      ))}
    </>
  );
}

export function ToolFields({ value, onChange }: FieldsProps) {
  const tools = useCatalogue()?.tools ?? [];
  return (
    <Group legend="Tools" hint="What it may use later. No tool works yet: the part that runs them safely isn't built.">
      <div className="grid gap-x-6 sm:grid-cols-2">
        {tools.map((tool) => (
          <Checkbox
            key={tool.code} label={tool.name} hint={`${tool.description}.${tool.leaves_company ? " Reaches outside Imboni." : ""}`} checked={value.tools.includes(tool.code)}
            onChange={(e) => onChange({ tools: e.target.checked ? [...value.tools, tool.code] : value.tools.filter((t) => t !== tool.code) })}
          />
        ))}
      </div>
    </Group>
  );
}

export function LimitFields({ value, onChange }: FieldsProps) {
  const catalogue = useCatalogue();
  return (
    <>
      <Group legend="How independently may it work?">
        {(catalogue?.autonomy ?? []).map((level) => (
          <label key={level.code} className="flex min-h-11 items-start gap-3 py-2 text-sm">
            <input type="radio" name="autonomy" value={level.code} checked={value.autonomy === level.code} onChange={() => onChange({ autonomy: level.code as AgentProfile["autonomy"] })} className="accent-brand mt-0.5 size-5 shrink-0" />
            <span><span className="font-medium">{level.name}</span><span className="text-muted block">{level.description}</span></span>
          </label>
        ))}
      </Group>
      <Group legend="Always ask a person first" hint="The first five protect your company and can't be switched off.">
        {(catalogue?.approval_categories ?? []).map((category) => {
          const code = category.code as AgentProfile["approval_categories"][number];
          return (
            <Checkbox
              key={code} label={category.name} disabled={category.always_on} checked={category.always_on || value.approval_categories.includes(code)}
              onChange={(e) => onChange({ approval_categories: e.target.checked ? [...value.approval_categories, code] : value.approval_categories.filter((c) => c !== code) })}
            />
          );
        })}
      </Group>
    </>
  );
}

export function GoalFields({ value, onChange }: FieldsProps) {
  return <KpiFields value={value.kpis} onChange={(kpis) => onChange({ kpis })} />;
}

export function ReportingFields({ value, onChange, agent }: FieldsProps) {
  const agents = useAgentOptions({
    except: agent?.id,
    current: [...(agent?.collaborators ?? []), ...(agent?.manager_agent_id ? [{ id: agent.manager_agent_id, name: agent.manager_name ?? "Current manager" }] : [])],
  });
  const people = usePeopleOptions(agent && { id: agent.manager_member_id ?? null, name: agent.manager_name });
  const manager = value.manager_agent_id ? `agent:${value.manager_agent_id}` : value.manager_member_id ? `member:${value.manager_member_id}` : "";
  return (
    <>
      <SelectField
        label="Reports to" placeholder="Nobody" value={manager}
        options={[...people.options.map((o) => ({ ...o, value: `member:${o.value}` })), ...agents.map((o) => ({ ...o, value: `agent:${o.value}` }))]}
        onChange={(e) => {
          const [kind, id = null] = e.target.value.split(":");
          onChange({ manager_agent_id: kind === "agent" ? id : null, manager_member_id: kind === "member" ? id : null });
        }}
      />
      <Choices legend="Works closely with" empty="No other AI employees yet." options={agents} value={value.collaborator_ids} onChange={(collaborator_ids) => onChange({ collaborator_ids })} />
    </>
  );
}

export function StatusBadge({ status }: { status: Agent["status"] }) {
  const tone = { draft: "warn", active: "good", inactive: "neutral", archived: "neutral" } as const;
  return <Badge tone={tone[status]}>{words(status)}</Badge>;
}
