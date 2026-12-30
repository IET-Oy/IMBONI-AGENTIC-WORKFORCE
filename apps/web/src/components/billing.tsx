"use client";
import { useQuery } from "@tanstack/react-query";
import { Bot, FileText, HardDrive, Plug, Printer, Send, Sparkles, UsersRound, Wallet, Workflow, Zap, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { cents, historyLines, InvoiceBadge, InvoicePaper, INVOICE_KIND, METRICS, PER, perMonth, showMetric, SUBSCRIPTION_STATUS, trend, yearlySaving, type Metric } from "@ui/billing";
import { Button, buttonClass } from "@ui/button";
import { DayChart } from "@ui/day-chart";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatBytes, today } from "@ui/format";
import { Meter } from "@ui/meter";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { Segmented } from "@ui/segmented";
import { formatDate, formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { money, TIERS } from "@/lib/ai";
import { api, unwrap, type Billing, type PlanOption } from "@/lib/api/client";
import { billingHistoryQuery, billingQuery, companyUsageQuery, invoiceQuery, invoicesQuery, quoteQuery, workspaceKey } from "@/lib/api/queries";

type Interval = "month" | "year";

/** Billing stays usable while a company is suspended because it hasn't paid. */
function useBillable(billing?: Billing) {
  const { open } = useWorkspace();
  return open || Boolean(billing?.suspended_for_billing);
}

export function BillingPage() {
  const { workspace, can } = useWorkspace();
  const billing = useQuery({ ...billingQuery(workspace.id), refetchInterval: 60_000, enabled: can("billing.manage") });
  if (!can("billing.manage")) return <Notice tone="warn">Your role doesn&apos;t include billing.</Notice>;
  return (
    <>
      <PageHeader title="Billing" description="Your plan, what you use and what you pay." />
      <QueryState query={billing}>{(data) => <View billing={data} />}</QueryState>
    </>
  );
}

function View({ billing }: { billing: Billing }) {
  return (
    <div className="space-y-6">
      {billing.open_invoices.length > 0 && <ToPay billing={billing} />}
      <div className="grid gap-6 lg:grid-cols-2 lg:items-start">
        <Subscription billing={billing} />
        <Details billing={billing} />
      </div>
      <Limits billing={billing} />
      <Plans billing={billing} />
      <Trend />
      <Invoices />
      <History />
    </div>
  );
}

function ToPay({ billing }: { billing: Billing }) {
  const { workspace } = useWorkspace();
  return (
    <Card className="p-5">
      <h2 className="text-lg">To pay</h2>
      <ul className="divide-line mt-2 divide-y text-sm">
        {billing.open_invoices.map((invoice) => (
          <li key={invoice.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
            <div className="min-w-0 flex-1 basis-48">
              <p className="font-semibold">{invoice.number} <InvoiceBadge invoice={invoice} /></p>
              <p className="text-muted italic">{INVOICE_KIND[invoice.kind]}, by {formatDate(invoice.due_at, workspace.timezone)}</p>
            </div>
            <span className="figure text-2xl">{cents(invoice.total_cents, invoice.currency)}</span>
            <Link href={`/w/${workspace.id}/billing/${invoice.id}`} className={buttonClass()}>See and pay</Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Subscription({ billing }: { billing: Billing }) {
  const { workspace } = useWorkspace();
  const usable = useBillable(billing);
  const [ending, setEnding] = useState(false);
  const plan = billing.subscription;
  const status = SUBSCRIPTION_STATUS[plan.status];
  const day = (iso: string) => formatDate(iso, workspace.timezone);
  const running = plan.period_end !== null && (plan.status === "active" || plan.status === "past_due");
  const cancel = useSave({
    save: (wish: boolean) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/billing/cancellation", { params: { path: { workspace_id: workspace.id } }, body: { cancel: wish } })),
    message: (_, wish) => (wish ? "Your subscription ends with this period" : "Your subscription goes on"),
    refresh: workspaceKey(workspace.id), onDone: () => setEnding(false),
  });
  return (
    <Card className="space-y-3 p-5 text-sm">
      <div className="flex items-center justify-between gap-3"><h2 className="text-lg">{plan.plan_name} plan</h2><Badge tone={status.tone}>{status.label}</Badge></div>
      {plan.price_cents !== null && plan.currency && plan.billing_interval && (
        <p><span className="figure text-4xl">{cents(plan.price_cents, plan.currency)}</span> <em className="text-muted">{PER[plan.billing_interval]}, without tax</em></p>
      )}
      {plan.status === "trialing" && plan.trial_ends_at && <p>Your trial {Date.parse(plan.trial_ends_at) > Date.parse(billing.as_of) ? "ends" : "ended"} <strong>{day(plan.trial_ends_at)}</strong>.</p>}
      {running && !plan.cancel_at_period_end && !plan.next_plan_name && <p>Renews <strong>{day(plan.period_end!)}</strong>.</p>}
      {running && plan.next_plan_name && <p>From <strong>{day(plan.period_end!)}</strong> you have the {plan.next_plan_name} plan, paid {plan.next_interval === "year" ? "yearly" : "monthly"}.</p>}
      {running && plan.cancel_at_period_end && <p>Ends <strong>{day(plan.period_end!)}</strong>. After that you can still see everything, but not change it.</p>}
      {plan.status === "active" && !plan.period_end && <p>Imboni manages this subscription for you. You get no invoices for it.</p>}
      {plan.status === "past_due" && plan.grace_ends_at && <p>Please pay by <strong>{day(plan.grace_ends_at)}</strong> to keep working without a break.</p>}
      {cancel.error && !ending && <Notice tone="error">{cancel.error.message}</Notice>}
      {running && usable && (plan.cancel_at_period_end || plan.next_plan_name
        ? <Button variant="secondary" busy={cancel.isPending} onClick={() => cancel.mutate(false)}>Keep the {plan.plan_name} plan</Button>
        : <Button variant="danger" onClick={() => setEnding(true)}>End subscription…</Button>)}
      {ending && (
        <FormDialog title="End your subscription?" submit="End subscription" tone="danger" saving={cancel} onSubmit={() => cancel.mutate(true)} onClose={() => setEnding(false)}>
          <p className="text-sm">It stays until {day(plan.period_end!)}, which you have paid for. Then your company becomes read-only. Nothing is deleted, and you can come back at any time.</p>
        </FormDialog>
      )}
    </Card>
  );
}

const LIMITS: Record<Billing["limits"][number]["code"], { label: string; icon: LucideIcon; show?: (value: number) => string }> = {
  users: { label: "People and invitations", icon: UsersRound },
  agents: { label: "AI employees", icon: Bot },
  storage_bytes: { label: "Storage", icon: HardDrive, show: formatBytes },
  ai_runs: { label: "AI work", icon: Sparkles },
  ai_credit_micros: { label: "AI credit", icon: Wallet, show: money },
  workflows: { label: "Active workflows", icon: Workflow },
  workflow_runs: { label: "Workflow runs", icon: Zap },
  files: { label: "Files read", icon: FileText },
  integrations: { label: "Connected services", icon: Plug },
  api_requests: { label: "Requests to Imboni", icon: Send },
};
const PERIOD = { now: "", day: " today", month: " this month" } as const;

function Limits({ billing }: { billing: Billing }) {
  return (
    <Card className="p-5">
      <h2 className="text-lg">What you use</h2>
      <div className="mt-3 grid gap-2.5 lg:grid-cols-2">
        {billing.limits.map(({ code, used, limit, period }) => {
          const { label, icon, show = (value: number) => value.toLocaleString("en") } = LIMITS[code];
          return <Meter key={code} icon={icon} label={`${label}${PERIOD[period]}`} used={used} limit={limit} text={`${show(used)} of ${show(limit)}`} />;
        })}
      </div>
      <p className="text-muted mt-3 text-sm italic">Days and months follow UTC. When something is used up, new additions stop and everything you have stays.</p>
    </Card>
  );
}

const count = (value: number) => value.toLocaleString("en");
const included = (plan: PlanOption) => [
  `${count(plan.max_users)} people`, `${count(plan.max_agents)} AI employees`, `${count(plan.max_ai_runs_per_day)} pieces of AI work a day`,
  `$${count(plan.monthly_ai_credit_usd)} AI credit a month`, `Models up to the ${TIERS[plan.max_model_tier].toLowerCase()} level`,
  `${count(plan.max_workflows)} active workflows`, `${count(plan.max_integrations)} connected services`, `${formatBytes(plan.max_storage_mb * 1024 * 1024)} of storage`,
  `${count(plan.max_files_per_month)} files read a month`,
];

function Plans({ billing }: { billing: Billing }) {
  const usable = useBillable(billing);
  const [interval, setInterval] = useState<Interval>(billing.subscription.billing_interval ?? "month");
  const [chosen, setChosen] = useState<PlanOption>();
  const price = (plan: PlanOption) => (interval === "year" ? plan.price_year_cents : plan.price_month_cents);
  const offered = billing.options.filter((plan) => price(plan) !== null);
  const both = billing.options.some((plan) => plan.price_year_cents !== null) && billing.options.some((plan) => plan.price_month_cents !== null);
  const now = billing.subscription;
  return (
    <section aria-labelledby="plans">
      <h2 id="plans" className="mb-3 text-xl">Plans</h2>
      {both && <Segmented label="How often you pay" value={interval} options={[["month", "Monthly"], ["year", "Yearly"]] as const} onChange={setInterval} />}
      {offered.length === 0 ? <Card><EmptyState title={billing.options.length ? "No plan is paid this way" : "No plans are for sale yet"}>{billing.options.length === 0 && "Imboni sets the plans and their prices."}</EmptyState></Card> : (
        <>
          {!billing.can_order && <div className="mb-3"><Notice>Plans can&apos;t be ordered yet, because Imboni is still setting up its invoices.</Notice></div>}
          <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {offered.map((plan) => {
              const amount = price(plan)!;
              const current = now.plan_code === plan.code && now.billing_interval === interval && now.status !== "cancelled" && now.status !== "suspended";
              const saving = interval === "year" ? yearlySaving(plan.price_month_cents, plan.price_year_cents) : 0;
              return (
                <li key={plan.code} className="glass-card flex flex-col gap-3 rounded-xl border p-5 text-sm">
                  <div className="flex items-start justify-between gap-2"><h3 className="text-lg font-bold wrap-break-word">{plan.name}</h3>{current ? <Badge tone="good">Your plan</Badge> : saving > 0 && <Badge>Save {saving}%</Badge>}</div>
                  <p><span className="figure text-4xl">{cents(amount, plan.currency)}</span> <em className="text-muted">{PER[interval]}, without tax</em></p>
                  {interval === "year" && <p className="text-muted">That is {cents(perMonth(amount, "year"), plan.currency)} a month.</p>}
                  {plan.description && <p className="wrap-break-word italic">{plan.description}</p>}
                  <ul className="flex-1 space-y-1">{included(plan).map((line) => <li key={line}>{line}</li>)}</ul>
                  <Button disabled={!billing.can_order || !usable || current} aria-label={`Choose ${plan.name}`} onClick={() => setChosen(plan)}>{current ? "Your plan" : "Choose"}</Button>
                </li>
              );
            })}
          </ul>
        </>
      )}
      {chosen && (billing.profile
        ? <OrderDialog plan={chosen} interval={interval} onClose={() => setChosen(undefined)} />
        : <DetailsDialog billing={billing} why="Your invoices need these first." onClose={() => setChosen(undefined)} keepOpen />)}
    </section>
  );
}

function OrderDialog({ plan, interval, onClose }: { plan: PlanOption; interval: Interval; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const router = useRouter();
  const body = { plan_code: plan.code, interval };
  const quote = useQuery(quoteQuery(workspace.id, body));
  const offer = quote.data;
  const place = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/billing/orders", {
      params: { path: { workspace_id: workspace.id } }, body: { ...body, price_cents: offer!.price_cents, starts: offer!.starts },
    })),
    message: ({ invoice }) => (invoice ? `Invoice ${invoice.number} is ready` : `You change to ${plan.name} with the next period`),
    refresh: workspaceKey(workspace.id),
    onDone: ({ invoice }) => { onClose(); if (invoice) router.push(`/w/${workspace.id}/billing/${invoice.id}`); },
  });
  const shown = (amount: number) => cents(amount, offer!.currency);
  const day = offer && formatDate(offer.period_end, workspace.timezone);
  return (
    <FormDialog title={`Choose ${plan.name}`} submit={offer && (offer.starts === "now" ? "Order and get the invoice" : "Change with the next period")} saving={place} onSubmit={() => place.mutate()} onClose={onClose}>
      <QueryState query={quote}>
        {(data) => data.starts === "period_end" ? (
          <p className="text-sm">You keep what you have paid for until <strong>{day}</strong>. From then on you pay <strong>{shown(data.price_cents)}</strong> {PER[interval]}, without tax. Nothing is due now.</p>
        ) : (
          <div className="space-y-4 text-sm">
            <dl className="divide-line divide-y">
              {([
                [data.kind === "change" ? "The rest of this period" : `${plan.name}, ${interval === "year" ? "one year" : "one month"}`, data.net_cents + data.credit_cents],
                data.credit_cents > 0 && ["Less what you don't use of your plan now", -data.credit_cents],
                [`Tax, ${data.tax_percent}%`, data.tax_cents],
              ] as const).filter((line): line is [string, number] => Array.isArray(line)).map(([label, amount]) => (
                <div key={label} className="flex justify-between gap-4 py-2"><dt>{label}</dt><dd className="tabular-nums">{shown(amount)}</dd></div>
              ))}
              <div className="flex items-baseline justify-between gap-4 py-2 font-bold"><dt>To pay now</dt><dd className="figure text-2xl">{shown(data.total_cents)}</dd></div>
            </dl>
            {data.tax_note && <p className="text-muted italic">{data.tax_note}</p>}
            <p>The plan starts <em>when your payment arrives</em>. It renews at {shown(data.price_cents)} {PER[interval]} without tax until you end it.</p>
          </div>
        )}
      </QueryState>
    </FormDialog>
  );
}

function Details({ billing }: { billing: Billing }) {
  const [editing, setEditing] = useState(false);
  const usable = useBillable(billing);
  const { profile } = billing;
  return (
    <Card className="space-y-3 p-5 text-sm">
      <h2 className="text-lg">Billing details</h2>
      {profile ? (
        <div className="wrap-break-word"><p className="font-semibold">{profile.name}</p><p className="whitespace-pre-line">{profile.address}</p>{profile.vat_id && <p>VAT number {profile.vat_id}</p>}{profile.email && <p>{profile.email}</p>}</div>
      ) : <p className="text-muted">Who the invoices are for. You need this before you order.</p>}
      {usable && <Button variant="secondary" onClick={() => setEditing(true)}>{profile ? "Change details" : "Add details"}</Button>}
      {editing && <DetailsDialog billing={billing} onClose={() => setEditing(false)} />}
    </Card>
  );
}

function DetailsDialog({ billing: { profile }, why, keepOpen, onClose }: { billing: Billing; why?: string; keepOpen?: boolean; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/billing/profile", {
      params: { path: { workspace_id: workspace.id } },
      body: { name: values.text("name"), address: values.text("address"), vat_id: values.text("vat_id"), email: values.text("email") },
    })),
    // When it stays open, the order follows in its place.
    message: "Billing details saved", refresh: workspaceKey(workspace.id), onDone: keepOpen ? undefined : onClose,
  });
  return (
    <FormDialog title="Billing details" submit="Save details" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      {why && <p className="text-sm">{why}</p>}
      <TextField label="Company name on invoices" name="name" defaultValue={profile?.name ?? (workspace.legal_name || workspace.name)} minLength={2} maxLength={200} required />
      <TextArea label="Address" name="address" defaultValue={profile?.address} minLength={5} maxLength={500} autoComplete="street-address" required />
      <TextField label="VAT number" name="vat_id" defaultValue={profile?.vat_id} maxLength={60} hint="If you have one" />
      <TextField label="Email for invoices" name="email" type="email" defaultValue={profile?.email} maxLength={254} hint="Shown on the invoice. Imboni doesn't send invoices by email yet." />
    </FormDialog>
  );
}

const SHOWN = (Object.keys(METRICS) as Metric[]).filter((metric) => !metric.includes("fail"));

function Trend() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const metric = SHOWN.find((key) => key === url.get("usage")) ?? "agent_runs";
  const days = url.get("days") === "90" ? 90 : 30;
  const usage = useQuery(companyUsageQuery(workspace.id, { days }));
  const { label, level } = METRICS[metric];
  return (
    <Card className="p-5">
      <h2 className="text-lg">Over time</h2>
      <div className="my-3 grid gap-3 sm:grid-cols-2">
        <SelectField label="What" options={SHOWN.map((value) => ({ value, label: METRICS[value].label }))} value={metric} onChange={(e) => url.set({ usage: e.target.value })} />
        <SelectField label="Period" options={[{ value: "30", label: "Last 30 days" }, { value: "90", label: "Last 90 days" }]} value={String(days)} onChange={(e) => url.set({ days: e.target.value })} />
      </div>
      <QueryState query={usage}>
        {(rows) => {
          const line = trend(rows, metric, days, today("UTC"));
          return line.some((day) => day.quantity > 0)
            ? <DayChart days={line} caption={`${label} by day`} format={(value) => showMetric(metric, value)} series={[{ label, fill: "bg-series-1", value: (day) => day.quantity }]} />
            : <EmptyState title="Nothing recorded in this period">Usage is written down every few minutes.</EmptyState>;
        }}
      </QueryState>
      {level && <p className="text-muted mt-2 text-sm italic">How much there was on each day that was measured.</p>}
    </Card>
  );
}

function Invoices() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const invoices = useQuery(invoicesQuery(workspace.id, { page: url.page, page_size: 10 }));
  return (
    <Card>
      <h2 className="px-5 pt-4 text-lg">Invoices and receipts</h2>
      <QueryState query={invoices}>
        {(data) => data.items.length === 0 ? <EmptyState title="No invoices yet" /> : (
          <>
            <ul className="divide-line mt-2 divide-y text-sm">
              {data.items.map((invoice) => (
                <li key={invoice.id}>
                  <Link href={`/w/${workspace.id}/billing/${invoice.id}`} className="hover:bg-sunken flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3">
                    <span className="min-w-0 flex-1 basis-40"><span className="block font-semibold">{invoice.number}</span><em className="text-muted">{INVOICE_KIND[invoice.kind]}, {formatDate(invoice.issued_at, workspace.timezone)}</em></span>
                    <span className="tabular-nums">{cents(invoice.total_cents, invoice.currency)}</span><InvoiceBadge invoice={invoice} />
                  </Link>
                </li>
              ))}
            </ul>
            <Pagination page={url.page} pageSize={10} total={data.total} onChange={(page) => url.set({ page })} />
          </>
        )}
      </QueryState>
    </Card>
  );
}

function History() {
  const { workspace } = useWorkspace();
  const history = useQuery(billingHistoryQuery(workspace.id));
  return (
    <Card>
      <h2 className="px-5 pt-4 text-lg">History of your subscription</h2>
      <QueryState query={history}>
        {(data) => data.length === 0 ? <EmptyState title="Nothing has changed yet" /> : (
          <ol className="divide-line mt-2 divide-y text-sm">
            {data.map((event) => (
              <li key={event.id} className="flex flex-wrap justify-between gap-x-6 gap-y-1 px-5 py-3">
                <div className="min-w-0 wrap-break-word"><p className="font-semibold">{event.actor_label}</p>{historyLines(event.changes).map((line) => <p key={line} className="text-muted">{line}</p>)}</div>
                <time dateTime={event.created_at} className="text-muted italic">{formatDateTime(event.created_at, workspace.timezone)}</time>
              </li>
            ))}
          </ol>
        )}
      </QueryState>
    </Card>
  );
}

export function InvoicePage({ id }: { id: string }) {
  const { workspace, can } = useWorkspace();
  // Flutterwave adds these to the address when someone comes back from paying.
  const url = useUrlState();
  const cameBack = url.get("tx_ref") !== "" && url.get("status") !== "cancelled";
  const allowed = can("billing.manage");
  // After paying online, the message from the payment service can take a moment.
  const invoice = useQuery({ ...invoiceQuery(workspace.id, id), enabled: allowed, refetchInterval: (query) => (cameBack && query.state.data?.status === "open" ? 2_000 : false) });
  // It can also get lost, so the payment service is asked too.
  useQuery({
    queryKey: [...workspaceKey(workspace.id), "payment-check", id], enabled: allowed && cameBack && invoice.data?.status === "open", refetchInterval: 15_000, retry: false,
    queryFn: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/billing/invoices/{invoice_id}/check", { params: { path: { workspace_id: workspace.id, invoice_id: id } } })),
  });
  const billing = useQuery({ ...billingQuery(workspace.id), enabled: allowed });
  const usable = useBillable(billing.data);
  const pay = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/billing/invoices/{invoice_id}/pay", { params: { path: { workspace_id: workspace.id, invoice_id: id } } })),
    message: "Opening the payment page", refresh: ["nothing"], onDone: ({ url }) => window.location.assign(url),
  });
  const withdraw = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/billing/invoices/{invoice_id}/withdraw", { params: { path: { workspace_id: workspace.id, invoice_id: id } } })),
    message: "Order cancelled", refresh: workspaceKey(workspace.id),
  });
  if (!allowed) return <Notice tone="warn">Your role doesn&apos;t include billing.</Notice>;
  const online = billing.data?.online_payment;
  return (
    <>
      <Link href={`/w/${workspace.id}/billing`} className={`${buttonClass("quiet")} mb-2 -ml-4 print:hidden`}>Billing</Link>
      <QueryState query={invoice}>
        {(data) => (
          <div className="max-w-3xl">
            <PageHeader title={data.status === "paid" ? `Receipt ${data.number}` : `Invoice ${data.number}`} action={<Button variant="secondary" className="print:hidden" onClick={() => window.print()}><Printer aria-hidden className="size-4" /> Print</Button>} />
            <div className="mb-4 space-y-3 print:hidden">
              {cameBack && data.status === "open" && !data.payment_problem && <Notice>Waiting for Flutterwave to confirm. This can take a while for some ways to pay.</Notice>}
              {cameBack && data.status === "paid" && <Notice>Thank you. Your payment has arrived.</Notice>}
              {data.status === "open" && data.payment_problem && <Notice tone="error">{data.payment_problem}</Notice>}
              {(pay.error ?? withdraw.error) && <Notice tone="error">{(pay.error ?? withdraw.error)!.message}</Notice>}
            </div>
            <Card><InvoicePaper invoice={data} zone={workspace.timezone} /></Card>
            {data.status === "open" && usable && (
              <div className="glass-plate mt-4 flex flex-wrap items-center gap-3 rounded-xl p-4 print:hidden">
                {online && <Button busy={pay.isPending} onClick={() => pay.mutate()}>Pay online</Button>}
                {online && <em className="text-muted text-sm">with Flutterwave</em>}
                {data.kind !== "renewal" && <Button variant="danger" busy={withdraw.isPending} onClick={() => withdraw.mutate()}>Cancel this order</Button>}
                {online && online !== "live" && <Badge tone="warn">{online === "test" ? "Test mode: no real money" : "Simulated: no real payment"}</Badge>}
                {billing.data && !online && <p className="text-muted text-sm italic">Paying online isn&apos;t set up yet. Your payment by transfer shows here once Imboni has recorded it.</p>}
              </div>
            )}
          </div>
        )}
      </QueryState>
    </>
  );
}
