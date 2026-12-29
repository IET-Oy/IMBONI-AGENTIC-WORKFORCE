"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { AVAILABILITY } from "@/components/agent-fields";
import { Requests, Usage } from "@/components/ai-usage";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { formValues, useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { FALLBACKS, money, RULES, seconds, TIERS, toMicros } from "@/lib/ai";
import { api, unwrap, type AIPolicy, type AIProvider, type RegisteredTool } from "@/lib/api/client";
import { aiBudgetsQuery, aiPolicyQuery, aiProvidersQuery, toolsQuery, workspaceKey } from "@/lib/api/queries";
import { words } from "@/lib/labels";
import { useAgentOptions, useDepartmentOptions } from "@/lib/options";

const VIEWS = [["usage", "Usage"], ["providers", "Providers"], ["limits", "Limits"], ["tools", "Tools"], ["requests", "Requests"]] as const;

export function AiSettings() {
  const { can } = useWorkspace();
  const url = useUrlState();
  const view = VIEWS.find(([key]) => key === url.get("view"))?.[0] ?? "usage";
  if (!can("ai.manage")) return <><PageHeader title="AI settings" /><Card><EmptyState title="Your role can't manage AI settings" /></Card></>;
  return (
    <>
      <PageHeader title="AI settings" description="Which AI services your company uses, what they may cost and what they may do." />
      <Paused />
      <Segmented label="View" value={view} options={VIEWS} onChange={(next) => url.set({ view: next === "usage" ? "" : next, status: "", days: "" })} />
      {view === "usage" && <Usage />}
      {view === "providers" && <Providers />}
      {view === "limits" && <Limits />}
      {view === "tools" && <Tools />}
      {view === "requests" && <Requests />}
    </>
  );
}

function Paused() {
  const policy = useQuery(aiPolicyQuery(useWorkspace().workspace.id)).data;
  if (!policy?.paused && !policy?.platform_paused) return null;
  return <div className="mb-4"><Notice tone="warn">{policy.platform_paused ? "The platform has paused AI for every company. Work waits and goes on afterwards." : "AI is paused for your company. Work waits and goes on when you switch it back on under Limits."}</Notice></div>;
}

function Providers() {
  const providers = useQuery(aiProvidersQuery(useWorkspace().workspace.id));
  return <QueryState query={providers}>{(data) => <div className="grid gap-4">{data.map((provider) => <Provider key={provider.code} provider={provider} />)}</div>}</QueryState>;
}

function Provider({ provider }: { provider: AIProvider }) {
  const { workspace, open } = useWorkspace();
  const [dialog, setDialog] = useState<"key" | "remove">();
  // What was just ticked, until the server has answered.
  const [wanted, setWanted] = useState<boolean>();
  const path = { params: { path: { workspace_id: workspace.id, provider: provider.code } } };
  const refresh = workspaceKey(workspace.id);
  const allow = useSave({
    save: (enabled: boolean) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/ai/providers/{provider}", { ...path, body: { enabled } })),
    message: (saved) => `${saved.name} is ${saved.enabled ? "allowed" : "not allowed"}`, refresh,
  });
  const check = useMutation({ mutationFn: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/ai/providers/{provider}/check", path)) });
  const saveKey = useSave({
    save: (key: string) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/ai/providers/{provider}/key", { ...path, body: { key } })),
    message: "Key saved", refresh, onDone: () => { setDialog(undefined); check.reset(); },
  });
  const removeKey = useSave({
    save: () => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/ai/providers/{provider}/key", path)),
    message: "Key removed", refresh, onDone: () => { setDialog(undefined); check.reset(); },
  });
  const { health } = provider;
  const hasKey = provider.platform_key || provider.company_key_hint !== null;
  return (
    <Card className="space-y-4 p-4 text-sm sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold">{provider.name}</h2>
        <Badge tone={provider.status === "awaiting_credentials" || !provider.enabled ? "neutral" : provider.status === "simulated" ? "warn" : "good"}>{provider.enabled || provider.status === "awaiting_credentials" ? AVAILABILITY[provider.status] : "Not allowed"}</Badge>
      </div>
      <Checkbox label={`Allow ${provider.name}`} checked={wanted ?? provider.enabled} disabled={!open || allow.isPending} onChange={(e) => { setWanted(e.target.checked); allow.mutate(e.target.checked, { onSettled: () => setWanted(undefined) }); }} hint="Your company's text goes to this service when an AI employee uses it." />
      <p>
        {provider.company_key_hint ? <>Uses your own key ending in <strong>{provider.company_key_hint}</strong>{provider.company_key_set_at && `, saved ${formatDateTime(provider.company_key_set_at, workspace.timezone)}`}.</>
          : provider.platform_key ? "Uses the platform's key, paid from your plan's credit." : "No key yet, so it can't be used."}
      </p>
      <p className="text-muted">
        {health.requests === 0 ? "No requests in the last hour." : `Last hour: ${health.requests} ${health.requests === 1 ? "request" : "requests"}, ${health.failures} failed, typically ${seconds(health.typical_latency_ms)}.`}
        {health.last_error && ` Last problem: ${words(health.last_error).toLowerCase()}.`}
      </p>
      {(allow.error ?? check.error) && <Notice tone="error">{(allow.error ?? check.error)!.message}</Notice>}
      <div role="status">{check.data && <Notice tone={check.data.working ? "info" : "error"}>{check.data.message}{check.data.simulated && " This was a test stand-in, not the real service."}</Notice>}</div>
      {open && (
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => setDialog("key")}>{provider.company_key_hint ? "Replace your key" : "Add your own key"}</Button>
          {hasKey && <Button variant="secondary" busy={check.isPending} onClick={() => check.mutate()}>Check the key</Button>}
          {provider.company_key_hint && <Button variant="danger" onClick={() => setDialog("remove")}>Remove your key</Button>}
        </div>
      )}
      <details>
        <summary className="text-brand flex min-h-8 items-center font-semibold">Models and prices</summary>
        <ul className="divide-line divide-y">
          {provider.models.map((model) => (
            <li key={model.code} className="flex flex-wrap justify-between gap-x-4 py-2"><span>{model.name} <span className="text-muted">{TIERS[model.tier]}</span></span><span className="text-muted tabular-nums">${model.input_price} in, ${model.output_price} out</span></li>
          ))}
        </ul>
        <p className="text-muted mt-2">US dollars per million tokens, from published list prices.</p>
      </details>
      {dialog === "key" && (
        <FormDialog title={`Your ${provider.name} key`} submit="Save key" saving={saveKey} onSubmit={(values) => saveKey.mutate(values.text("key"))} onClose={() => setDialog(undefined)}>
          <TextField label="API key" name="key" type="password" autoComplete="off" minLength={8} maxLength={500} required hint="Stored encrypted. Nobody can read it again here, only its last characters." />
        </FormDialog>
      )}
      {dialog === "remove" && (
        <FormDialog title={`Remove your ${provider.name} key?`} submit="Remove key" tone="danger" saving={removeKey} onSubmit={() => removeKey.mutate()} onClose={() => setDialog(undefined)}>
          <p className="text-sm">{provider.platform_key ? "AI employees then use the platform's key and your plan's credit." : "AI employees can't use this provider until there is a key again."}</p>
        </FormDialog>
      )}
    </Card>
  );
}

function Limits() {
  const policy = useQuery(aiPolicyQuery(useWorkspace().workspace.id));
  return <div className="grid items-start gap-4 lg:grid-cols-2"><QueryState query={policy}>{(data) => <PolicyForm key={JSON.stringify(data)} policy={data} />}</QueryState><Budgets /></div>;
}

function PolicyForm({ policy }: { policy: AIPolicy }) {
  const { workspace, open } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/ai/policy", {
      params: { path: { workspace_id: workspace.id } },
      body: {
        paused: values.checked("paused"), fallback: values.text("fallback") as AIPolicy["fallback"],
        monthly_budget_micros: toMicros(values.number("monthly")), run_budget_micros: toMicros(values.number("run")),
        max_steps: values.number("steps"), max_minutes: values.number("minutes"),
      },
    })),
    message: "AI limits saved", refresh: workspaceKey(workspace.id),
  });
  return (
    <Card className="p-4 sm:p-5">
      <h2 className="mb-3 font-semibold">For the whole company</h2>
      <form onSubmit={(event) => { event.preventDefault(); save.mutate(formValues(new FormData(event.currentTarget))); }}>
        <fieldset disabled={!open} className="min-w-0 space-y-4">
          <legend className="sr-only">AI limits</legend>
          {save.error && <Notice tone="error">{save.error.message}</Notice>}
          <Checkbox label="Pause all AI" name="paused" defaultChecked={policy.paused} hint="No new AI request starts. Unfinished work waits." />
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField label="Monthly budget (USD)" name="monthly" type="number" min={0} max={1_000_000} step="0.01" defaultValue={policy.monthly_budget_micros / 1e6} required />
            <TextField label="Most for one piece of work (USD)" name="run" type="number" min={0.01} max={1000} step="0.01" defaultValue={policy.run_budget_micros / 1e6} required />
            <TextField label="Most steps for one piece" name="steps" type="number" min={2} max={60} defaultValue={policy.max_steps} required />
            <TextField label="Most working minutes" name="minutes" type="number" min={1} max={60} defaultValue={policy.max_minutes} required />
          </div>
          <SelectField label="If a model isn't available" name="fallback" options={Object.entries(FALLBACKS).map(([value, label]) => ({ value, label }))} defaultValue={policy.fallback} />
          {open && <Button type="submit" busy={save.isPending}>Save limits</Button>}
        </fieldset>
      </form>
    </Card>
  );
}

function Budgets() {
  const { workspace, open } = useWorkspace();
  const budgets = useQuery(aiBudgetsQuery(workspace.id));
  const [adding, setAdding] = useState(false);
  const departments = useDepartmentOptions().map((o) => ({ value: `department:${o.value}`, label: o.label }));
  const agents = useAgentOptions().map((o) => ({ value: `agent:${o.value}`, label: `AI: ${o.label}` }));
  const save = useSave({
    save: ({ owner, micros }: { owner: string; micros: number | null }) => {
      const [kind, id = ""] = owner.split(":");
      const body = { monthly_micros: micros };
      return unwrap(kind === "department"
        ? api.PUT("/v1/workspaces/{workspace_id}/ai/budgets/departments/{department_id}", { params: { path: { workspace_id: workspace.id, department_id: id } }, body })
        : api.PUT("/v1/workspaces/{workspace_id}/ai/budgets/agents/{agent_id}", { params: { path: { workspace_id: workspace.id, agent_id: id } }, body }));
    },
    message: (_, { micros }) => (micros === null ? "Budget removed" : "Budget saved"), refresh: workspaceKey(workspace.id), onDone: () => setAdding(false),
  });
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-2 p-4 sm:px-5">
        <div><h2 className="font-semibold">Smaller budgets</h2><p className="text-muted text-sm">Monthly limits for one department or AI employee.</p></div>
        {open && <Button variant="secondary" onClick={() => setAdding(true)}>Set a budget</Button>}
      </div>
      {save.error && !adding && <div className="px-4 pb-3"><Notice tone="error">{save.error.message}</Notice></div>}
      <QueryState query={budgets}>
        {(data) => data.length === 0 ? <EmptyState title="None set" /> : (
          <ul className="divide-line border-line divide-y border-t text-sm">
            {data.map((budget) => {
              const owner = budget.department_id ? `department:${budget.department_id}` : `agent:${budget.agent_id}`;
              return (
                <li key={owner} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 sm:px-5">
                  <div className="min-w-0"><p className="font-medium wrap-break-word">{budget.name}</p><p className="text-muted">{money(budget.spent_micros)} of {money(budget.monthly_micros)} this month</p></div>
                  {open && <Button variant="quiet" aria-label={`Remove the budget of ${budget.name}`} onClick={() => save.mutate({ owner, micros: null })}>Remove</Button>}
                </li>
              );
            })}
          </ul>
        )}
      </QueryState>
      {adding && (
        <FormDialog title="Set a budget" submit="Save budget" saving={save} onSubmit={(values) => save.mutate({ owner: values.text("owner"), micros: toMicros(values.number("amount")) })} onClose={() => setAdding(false)}>
          <SelectField label="For" name="owner" placeholder="Choose" options={[...departments, ...agents]} required />
          <TextField label="Monthly limit (USD)" name="amount" type="number" min={0} max={1_000_000} step="0.01" required />
        </FormDialog>
      )}
    </Card>
  );
}

const LEVELS = [["advisory", "Advisory"], ["assisted", "Assisted"], ["approved_autonomous", "Approved autonomous"], ["controlled_autonomous", "Controlled autonomous"]] as const;

function Tools() {
  const tools = useQuery(toolsQuery(useWorkspace().workspace.id));
  return (
    <>
      <p className="text-muted mb-4 text-sm">Everything an AI employee could do. The rules are checked by Imboni at the moment of each action, whatever the AI says.</p>
      <QueryState query={tools}>{(data) => <div className="grid gap-4">{data.map((tool) => <Tool key={tool.code} tool={tool} />)}</div>}</QueryState>
    </>
  );
}

function Tool({ tool }: { tool: RegisteredTool }) {
  const ready = tool.status === "implemented";
  return (
    <Card className="p-4 text-sm sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold">{tool.name}</h2>
        <div className="flex gap-2">{tool.risk && <Badge tone={tool.risk === "low" ? "neutral" : "warn"}>{words(tool.risk)} risk</Badge>}<Badge tone={ready ? "good" : "neutral"}>{ready ? "Ready" : "Unavailable"}</Badge></div>
      </div>
      <p className="mt-1">{tool.description}</p>
      {ready && (
        <details className="mt-1">
          <summary className="text-brand flex min-h-8 items-center font-semibold">Rules<span className="sr-only"> for {tool.name}</span></summary>
          <div className="grid gap-4 pt-2 md:grid-cols-2">
            <dl className="space-y-1">
              {LEVELS.map(([key, label]) => tool.rules[key] && <div key={key} className="flex justify-between gap-3"><dt className="text-muted">{label}</dt><dd className="text-right">{RULES[tool.rules[key]]}</dd></div>)}
            </dl>
            <dl className="space-y-1">
              <div className="flex justify-between gap-3"><dt className="text-muted">Permission needed</dt><dd className="text-right">{tool.permission ? words(tool.permission) : "None"}</dd></div>
              <div className="flex justify-between gap-3"><dt className="text-muted">Time limit</dt><dd>{tool.timeout_seconds} s</dd></div>
              <div className="flex justify-between gap-3"><dt className="text-muted">Tries</dt><dd>{tool.attempts}</dd></div>
              <div className="flex justify-between gap-3"><dt className="text-muted">Recorded</dt><dd>Every use</dd></div>
              <div className="flex justify-between gap-3"><dt className="text-muted">AI employees</dt><dd className="text-right wrap-break-word">{tool.built_in ? "All" : tool.agents.map((a) => a.name).join(", ") || "None"}</dd></div>
            </dl>
          </div>
          <details>
            <summary className="flex min-h-8 items-center">What goes in and comes out</summary>
            <pre className="bg-sunken max-h-72 overflow-auto rounded-lg p-3 text-xs" tabIndex={0}>{JSON.stringify({ input: tool.input_schema, output: tool.output_schema }, null, 2)}</pre>
          </details>
        </details>
      )}
    </Card>
  );
}
