"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { cents, CURRENCIES } from "@ui/billing";
import { Button } from "@ui/button";
import { BillingSetupCard } from "@/components/billing";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatBytes } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { formatDate, formatDateTime } from "@ui/time";
import { TwoStepCard } from "@ui/two-step";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, auditQuery, PLATFORM, plansQuery, sessionQuery, settingsQuery, staffQuery, unwrap, type Plan, type StaffMember } from "@/lib/api";
import { words, ZONE } from "@/lib/labels";

export function Plans() {
  const plans = useQuery(plansQuery());
  const [editing, setEditing] = useState<Plan | "new">();
  return (
    <>
      <PageHeader title="Plans" description="What a company gets, and what it pays. A company sees only the plans that are for sale." action={<Button onClick={() => setEditing("new")}><Plus aria-hidden className="size-4" /> Add a plan</Button>} />
      <Card>
        <QueryState query={plans}>
          {(data) => (
            <ul className="divide-line divide-y">
              {data.map((plan) => (
                <li key={plan.code} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-4 text-sm">
                  <div className="min-w-0 flex-1 basis-60">
                    <h2 className="flex flex-wrap items-center gap-2 text-base font-semibold">{plan.name} {!plan.is_active ? <Badge>Retired</Badge> : plan.is_public ? <Badge tone="good">For sale</Badge> : <Badge>Not for sale</Badge>}</h2>
                    <p className="font-semibold">{[plan.price_month_cents && `${cents(plan.price_month_cents, plan.currency)} a month`, plan.price_year_cents && `${cents(plan.price_year_cents, plan.currency)} a year`].filter(Boolean).join(" · ") || "No price"}</p>
                    {plan.description && <p className="italic wrap-break-word">{plan.description}</p>}
                    <p>{plan.max_users} people · {plan.max_agents} AI employees · {formatBytes(plan.max_storage_mb * 1024 * 1024)} · {plan.trial_days ? `${plan.trial_days}-day trial` : "no trial"}</p>
                    <p>{plan.max_ai_runs_per_day} pieces of AI work a day · ${plan.monthly_ai_credit_usd} AI credit a month · models up to {plan.max_model_tier}</p>
                    <p>{plan.max_workflows} active workflows · {plan.max_workflow_runs_per_day} workflow runs a day · {plan.max_integrations} connected services</p>
                    <p>{plan.max_files_per_month.toLocaleString("en")} files read a month · {plan.max_api_requests_per_day.toLocaleString("en")} requests a day</p>
                    <p className="text-muted">Used by {plan.company_count} {plan.company_count === 1 ? "company" : "companies"} · code {plan.code}</p>
                  </div>
                  <Button variant="quiet" aria-label={`Edit ${plan.name}`} onClick={() => setEditing(plan)}>Edit</Button>
                </li>
              ))}
            </ul>
          )}
        </QueryState>
      </Card>
      {editing && <PlanDialog plan={editing === "new" ? undefined : editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}

const toCents = (text: string) => (text ? Math.round(Number(text) * 100) : null);
const fromCents = (amount?: number | null) => (amount ? (amount / 100).toFixed(2) : undefined);

function PlanDialog({ plan, onClose }: { plan?: Plan; onClose: () => void }) {
  const save = useSave({
    save: (values: FormValues) => {
      const body = {
        name: values.text("name"), max_users: values.number("max_users"), max_agents: values.number("max_agents"),
        max_storage_mb: values.number("max_storage_mb"), trial_days: values.number("trial_days"),
        max_ai_runs_per_day: values.number("max_ai_runs_per_day"), monthly_ai_credit_usd: values.number("monthly_ai_credit_usd"),
        max_workflows: values.number("max_workflows"), max_workflow_runs_per_day: values.number("max_workflow_runs_per_day"),
        max_integrations: values.number("max_integrations"), max_files_per_month: values.number("max_files_per_month"), max_api_requests_per_day: values.number("max_api_requests_per_day"),
        description: values.text("description"), currency: values.text("currency") as Plan["currency"], is_public: values.checked("is_public"),
        price_month_cents: toCents(values.text("price_month")), price_year_cents: toCents(values.text("price_year")),
        max_model_tier: values.text("max_model_tier") as Plan["max_model_tier"], is_active: plan ? !values.checked("retired") : true,
      };
      return unwrap(plan
        ? api.PUT("/v1/plans/{code}", { params: { path: { code: plan.code } }, body })
        : api.POST("/v1/plans", { body: { ...body, code: values.text("code") } }));
    },
    message: (saved) => `${saved.name} was saved`,
    refresh: PLATFORM,
    onDone: onClose,
  });
  return (
    <FormDialog title={plan ? `${plan.name} plan` : "Add a plan"} submit="Save plan" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      {plan && plan.company_count > 0 && <Notice tone="warn">New limits apply immediately to {plan.company_count} {plan.company_count === 1 ? "company" : "companies"}.</Notice>}
      <TextField label="Name" name="name" defaultValue={plan?.name} minLength={2} maxLength={60} required />
      {!plan && <TextField label="Code" name="code" pattern="[a-z][a-z0-9_]{1,39}" maxLength={40} title="Lowercase letters, numbers and underscores, starting with a letter" hint="Lowercase letters, numbers and underscores. It can't be changed later." required />}
      <TextArea label="Description" name="description" defaultValue={plan?.description} maxLength={300} hint="One or two sentences. Companies see it when they choose." />
      <div className="grid grid-cols-2 gap-4">
        <TextField label="Price a month" name="price_month" type="number" min={0.01} step={0.01} defaultValue={fromCents(plan?.price_month_cents)} hint="Without tax. Empty: not sold monthly" />
        <TextField label="Price a year" name="price_year" type="number" min={0.01} step={0.01} defaultValue={fromCents(plan?.price_year_cents)} hint="Without tax. Empty: not sold yearly" />
      </div>
      <SelectField label="Currency" name="currency" options={CURRENCIES.map((value) => ({ value, label: value }))} defaultValue={plan?.currency ?? "EUR"} hint="Who has a subscription keeps the price they agreed to." />
      <Checkbox label="For sale" name="is_public" defaultChecked={plan?.is_public} hint="Companies can choose it themselves. It needs a price." />
      <div className="grid grid-cols-2 gap-4">
        <TextField label="People" name="max_users" type="number" min={1} defaultValue={plan?.max_users} required />
        <TextField label="AI employees" name="max_agents" type="number" min={0} defaultValue={plan?.max_agents} required />
        <TextField label="Storage (MB)" name="max_storage_mb" type="number" min={0} defaultValue={plan?.max_storage_mb} required />
        <TextField label="Trial days" name="trial_days" type="number" min={0} defaultValue={plan?.trial_days ?? 0} required />
        <TextField label="AI work a day" name="max_ai_runs_per_day" type="number" min={0} defaultValue={plan?.max_ai_runs_per_day ?? 50} required />
        <TextField label="Monthly AI credit (USD)" name="monthly_ai_credit_usd" type="number" min={0} defaultValue={plan?.monthly_ai_credit_usd ?? 20} required />
        <TextField label="Active workflows" name="max_workflows" type="number" min={0} defaultValue={plan?.max_workflows ?? 10} required />
        <TextField label="Workflow runs a day" name="max_workflow_runs_per_day" type="number" min={0} defaultValue={plan?.max_workflow_runs_per_day ?? 100} required />
        <TextField label="Connected services" name="max_integrations" type="number" min={0} defaultValue={plan?.max_integrations ?? 10} required />
        <TextField label="Files read a month" name="max_files_per_month" type="number" min={0} defaultValue={plan?.max_files_per_month ?? 500} required />
        <TextField label="Requests a day" name="max_api_requests_per_day" type="number" min={1000} defaultValue={plan?.max_api_requests_per_day ?? 100000} required />
      </div>
      <SelectField label="Strongest models allowed" name="max_model_tier" options={["economy", "standard", "advanced"].map((value) => ({ value, label: words(value) }))} defaultValue={plan?.max_model_tier ?? "advanced"} />
      {plan && <Checkbox label="Retired" name="retired" defaultChecked={!plan.is_active} hint="Companies on it keep it, but it can't be given to others." />}
    </FormDialog>
  );
}

type Settings = { registrations_open: boolean; ai_paused: boolean };

/** Each switch says what it does, and asks before it changes something for every company. */
const SWITCHES = [
  {
    title: "New companies", on: (s: Settings) => s.registrations_open, flip: (s: Settings) => ({ ...s, registrations_open: !s.registrations_open }),
    states: ["Open", "Closed"], verbs: ["Close registration", "Open registration"],
    texts: ["Anyone with an account can register a company.", "Nobody can register a new company. Existing companies aren't affected, and people can still join by invitation."],
    done: (s: Settings) => `New companies ${s.registrations_open ? "can register" : "can't register"}`,
  },
  {
    title: "AI for all companies", on: (s: Settings) => !s.ai_paused, flip: (s: Settings) => ({ ...s, ai_paused: !s.ai_paused }),
    states: ["On", "Paused"], verbs: ["Pause all AI", "Resume AI"],
    texts: ["AI employees can work wherever a company allows it.", "No AI request starts in any company. Unfinished work waits and goes on afterwards."],
    done: (s: Settings) => (s.ai_paused ? "AI is paused for every company" : "AI is on again"),
  },
] as const;

export function ServiceSettings() {
  const settings = useQuery(settingsQuery());
  return (
    <>
      <PageHeader title="Settings" />
      <QueryState query={settings}>
        {(data) => <div className="grid max-w-2xl gap-4">{SWITCHES.map((item) => <Switch key={item.title} item={item} settings={data} />)}</div>}
      </QueryState>
      <div className="mt-4 max-w-2xl"><BillingSetupCard /></div>
      <div className="mt-4 max-w-2xl"><TwoStepCard required="Administrators always need it, so you will have to set it up again." /></div>
    </>
  );
}

function Switch({ item, settings }: { item: (typeof SWITCHES)[number]; settings: Settings }) {
  const [confirming, setConfirming] = useState(false);
  const save = useSave({
    save: () => unwrap(api.PUT("/v1/settings", { body: item.flip(settings) })),
    message: (saved) => item.done(saved), refresh: PLATFORM, onDone: () => setConfirming(false),
  });
  const on = item.on(settings);
  const verb = item.verbs[on ? 0 : 1];
  return (
    <Card className="space-y-3 p-5 text-sm">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-base font-semibold">{item.title}</h2>
        <Badge tone={on ? "good" : "warn"}>{item.states[on ? 0 : 1]}</Badge>
      </div>
      <p className="text-muted">{item.texts[on ? 0 : 1]}</p>
      <Button variant={on ? "danger" : "primary"} onClick={() => setConfirming(true)}>{verb}…</Button>
      {confirming && (
        <FormDialog title={`${verb}?`} submit={verb} tone={on ? "danger" : undefined} saving={save} onSubmit={() => save.mutate()} onClose={() => setConfirming(false)}>
          <p>This applies to everyone immediately.</p>
        </FormDialog>
      )}
    </Card>
  );
}

export function Staff() {
  const staff = useQuery(staffQuery());
  const me = useQuery(sessionQuery()).data;
  const [adding, setAdding] = useState(false);
  const [changing, setChanging] = useState<StaffMember>();
  return (
    <>
      <PageHeader title="Administrators" description="People who can use this site. Being one gives no access to any company's workspace." action={<Button onClick={() => setAdding(true)}><Plus aria-hidden className="size-4" /> Add an administrator</Button>} />
      <Card>
        <QueryState query={staff}>
          {(data) => (
            <ul className="divide-line divide-y">
              {data.map((person) => (
                <li key={person.user_id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
                  <div className="min-w-0 flex-1 basis-60">
                    <p className="font-medium wrap-break-word">{person.full_name || person.email} {person.user_id === me?.id && <span className="text-muted font-normal">(you)</span>}</p>
                    <p className="text-muted wrap-break-word">{person.full_name && `${person.email} · `}added {formatDate(person.created_at, ZONE)}</p>
                  </div>
                  <Badge tone={person.is_active ? "good" : "neutral"}>{person.is_active ? "Active" : "Removed"}</Badge>
                  {person.user_id !== me?.id && (
                    <Button variant="quiet" aria-label={`${person.is_active ? "Remove" : "Restore"} ${person.email}`} onClick={() => setChanging(person)}>{person.is_active ? "Remove" : "Restore"}</Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </QueryState>
      </Card>
      {adding && <AddStaff onClose={() => setAdding(false)} />}
      {changing && <ChangeStaff person={changing} onClose={() => setChanging(undefined)} />}
    </>
  );
}

function AddStaff({ onClose }: { onClose: () => void }) {
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/staff", { body: { email: values.text("email") } })),
    message: (saved) => `${saved.email} is now an administrator`,
    refresh: PLATFORM,
    onDone: onClose,
  });
  return (
    <FormDialog title="Add an administrator" submit="Add administrator" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="Email" name="email" type="email" maxLength={254} autoComplete="off" hint="They need an Imboni account first." required />
      <Notice tone="warn">Administrators can suspend any company or account, and add other administrators.</Notice>
    </FormDialog>
  );
}

function ChangeStaff({ person, onClose }: { person: StaffMember; onClose: () => void }) {
  const verb = person.is_active ? "Remove" : "Restore";
  const save = useSave({
    save: () => unwrap(api.PUT("/v1/staff/{user_id}", { params: { path: { user_id: person.user_id } }, body: { is_active: !person.is_active } })),
    message: `${person.email} was ${verb.toLowerCase()}d`,
    refresh: PLATFORM,
    onDone: onClose,
  });
  return (
    <FormDialog title={`${verb} this administrator?`} submit={verb} tone={person.is_active ? "danger" : undefined} saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm wrap-break-word">{person.email} {person.is_active ? "will lose access to platform administration immediately. Their company access doesn't change." : "will be able to use platform administration again."}</p>
    </FormDialog>
  );
}

const show = (value: unknown): string => {
  if (value === null || value === "") return "none";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "object" && "from" in value && "to" in value) return `${show(value.from)} → ${show(value.to)}`;
  return typeof value === "object" ? JSON.stringify(value) : String(value);
};

export function PlatformAudit() {
  const url = useUrlState();
  const log = useQuery(auditQuery({ q: url.get("q") || undefined, page: url.page, page_size: 25 }));
  return (
    <>
      <PageHeader title="Audit log" description="Every change made by administrators. Times are UTC." />
      <div className="glass-plate mb-4 rounded-xl p-4 max-w-md"><SearchField label="Search by administrator or target" value={url.get("q")} onSearch={(q) => url.set({ q })} /></div>
      <Card>
        <QueryState query={log}>
          {(data) => data.items.length === 0 ? <EmptyState title="Nothing here" /> : (
            <>
              <ol className="divide-line divide-y">
                {data.items.map((entry) => (
                  <li key={entry.id} className="grid gap-1 px-4 py-3 text-sm md:grid-cols-[1fr_auto] md:gap-6">
                    <div className="min-w-0">
                      <p className="wrap-break-word"><strong className="font-semibold">{words(entry.action)}</strong>: {entry.target_label}</p>
                      <p className="text-muted wrap-break-word">by {entry.actor_label}</p>
                      {Object.entries(entry.details).map(([key, value]) => <p key={key} className="text-muted wrap-break-word">{words(key)}: {show(value)}</p>)}
                    </div>
                    <time dateTime={entry.created_at} className="text-muted tabular-nums">{formatDateTime(entry.created_at, ZONE)}</time>
                  </li>
                ))}
              </ol>
              <Pagination page={url.page} pageSize={25} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
    </>
  );
}
