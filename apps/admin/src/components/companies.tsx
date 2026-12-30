"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { cents, PER, showMetric } from "@ui/billing";
import { Button, buttonClass } from "@ui/button";
import { CompanyMoney, OrderDialog, SupportCard } from "@/components/company-money";
import { Badge, Card, EmptyState, PageHeader } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatBytes, formatDay } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { formatDate } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, companiesQuery, companyQuery, PLATFORM, plansQuery, unwrap, type Company } from "@/lib/api";
import { COMPANY_STATUS, country, known, SUBSCRIPTION_STATUS, SUPPORT_STATUS, toOptions, words, ZONE } from "@/lib/labels";

const PAGE_SIZE = 25;
const ORDERS = { newest: { label: "Newest first" }, name: { label: "Name" }, ai_cost: { label: "Highest AI cost" }, storage: { label: "Most storage" }, users: { label: "Most people" } } as const;

export function Companies() {
  const url = useUrlState();
  const status = known(url.get("status"), COMPANY_STATUS);
  const subscription = known(url.get("subscription"), SUBSCRIPTION_STATUS);
  const support = known(url.get("support"), SUPPORT_STATUS);
  const order = known(url.get("order"), ORDERS);
  const plans = useQuery(plansQuery()).data ?? [];
  const companies = useQuery(companiesQuery({ q: url.get("q") || undefined, status, subscription, support, order, plan: url.get("plan") || undefined, page: url.page, page_size: PAGE_SIZE }));
  return (
    <>
      <PageHeader title="Companies" description="Registration, plan and size only. What a company does inside its workspace isn't visible here." />
      <div className="glass-plate mb-4 rounded-xl p-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <SearchField label="Search by company name" value={url.get("q")} onSearch={(q) => url.set({ q })} />
        <SelectField label="Status" placeholder="Any status" options={toOptions(COMPANY_STATUS)} value={status ?? ""} onChange={(e) => url.set({ status: e.target.value })} />
        <SelectField label="Subscription" placeholder="Any subscription" options={toOptions(SUBSCRIPTION_STATUS)} value={subscription ?? ""} onChange={(e) => url.set({ subscription: e.target.value })} />
        <SelectField label="Plan" placeholder="Any plan" options={plans.map((p) => ({ value: p.code, label: p.name }))} value={url.get("plan")} onChange={(e) => url.set({ plan: e.target.value })} />
        <SelectField label="Support" placeholder="Any support status" options={toOptions(SUPPORT_STATUS)} value={support ?? ""} onChange={(e) => url.set({ support: e.target.value })} />
        <SelectField label="Order" options={toOptions(ORDERS)} value={order ?? "newest"} onChange={(e) => url.set({ order: e.target.value })} />
      </div>
      <Card>
        <QueryState query={companies}>
          {(data) => data.items.length === 0 ? <EmptyState title="No companies match" /> : (
            <>
              <ul className="divide-line divide-y">
                {data.items.map((company) => (
                  <li key={company.id}>
                    <Link href={`/companies/${company.id}`} className="hover:bg-sunken flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 text-sm">
                      <span className="min-w-0 flex-1 basis-60">
                        <span className="block font-medium wrap-break-word">{company.name}</span>
                        <span className="text-muted">
                          {country(company.country)} · {company.active_users} {company.active_users === 1 ? "person" : "people"} · {company.plan_name} plan · since {formatDate(company.created_at, ZONE)}
                        </span>
                        <span className="text-muted block italic">{showMetric("ai_cost_micros", company.ai_cost_micros)} AI cost in 30 days · {formatBytes(company.storage_bytes)} stored</span>
                      </span>
                      {(company.support_status === "open" || company.support_status === "waiting") && <Badge tone={SUPPORT_STATUS[company.support_status].tone}>{SUPPORT_STATUS[company.support_status].label}</Badge>}
                      {company.subscription_status !== "active" && <Badge tone={SUBSCRIPTION_STATUS[company.subscription_status].tone}>{SUBSCRIPTION_STATUS[company.subscription_status].label}</Badge>}
                      <Badge tone={COMPANY_STATUS[company.status].tone}>{COMPANY_STATUS[company.status].label}</Badge>
                    </Link>
                  </li>
                ))}
              </ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
    </>
  );
}

export function CompanyView({ id }: { id: string }) {
  const company = useQuery(companyQuery(id));
  const [dialog, setDialog] = useState<"status" | "subscription" | "order">();
  return (
    <>
      <Link href="/companies" className={`${buttonClass("quiet")} mb-2 -ml-4`}>All companies</Link>
      <QueryState query={company}>
        {(data) => {
          const status = COMPANY_STATUS[data.status];
          const subscription = SUBSCRIPTION_STATUS[data.subscription_status];
          const active = data.status === "active";
          return (
            <>
              <PageHeader
                title={data.name}
                description={`${country(data.country)} · registered ${formatDate(data.created_at, ZONE)}`}
                action={<Badge tone={status.tone}>{status.label}</Badge>}
              />
              <div className="grid gap-6 lg:grid-cols-2 lg:items-start">
                <Card className="space-y-3 p-5 text-sm">
                  <div className="flex items-center justify-between gap-3"><h2 className="text-base font-semibold">Subscription</h2><Badge tone={subscription.tone}>{subscription.label}</Badge></div>
                  <p>{data.plan_name} plan{data.price_cents !== null && data.currency && data.billing_interval && `, ${cents(data.price_cents, data.currency)} ${PER[data.billing_interval]} without tax`}</p>
                  {data.subscription_status === "trialing" && data.trial_ends_at && <p>Trial ends {formatDate(data.trial_ends_at, ZONE)}</p>}
                  {data.period_end ? <p>{data.cancel_at_period_end ? "Ends" : data.next_plan_name ? `Changes to ${data.next_plan_name}` : "Renews"} {formatDate(data.period_end, ZONE)}</p>
                    : data.subscription_status === "active" && <p className="italic">Managed by hand, without invoices</p>}
                  {data.grace_ends_at && <p>Time to pay ends {formatDate(data.grace_ends_at, ZONE)}</p>}
                  <div className="flex flex-wrap gap-2">
                    <Button variant="secondary" onClick={() => setDialog("order")}>Order a plan…</Button>
                    <Button variant="quiet" onClick={() => setDialog("subscription")}>Set by hand…</Button>
                  </div>
                </Card>
                <Card className="space-y-3 p-5 text-sm">
                  <h2 className="text-base font-semibold">Owners</h2>
                  <ul className="space-y-2">
                    {data.owners.map((owner) => <li key={owner.email} className="wrap-break-word">{owner.full_name || owner.email}{owner.full_name && <span className="text-muted block">{owner.email}</span>}</li>)}
                  </ul>
                  <p className="text-muted">{data.active_users} active {data.active_users === 1 ? "person" : "people"} in total</p>
                </Card>
                <Card className="p-5 text-sm">
                  <h2 className="text-base font-semibold">Latest usage</h2>
                  {data.latest_usage.length === 0 ? <p className="text-muted mt-2">Nothing recorded yet. The background worker records it daily.</p> : (
                    <dl className="mt-3 space-y-2">
                      {data.latest_usage.map((usage) => (
                        <div key={usage.metric} className="flex justify-between gap-3">
                          <dt>{words(usage.metric)} <span className="text-muted">({formatDay(usage.day)})</span></dt>
                          <dd className="font-semibold tabular-nums">{usage.metric.endsWith("bytes") ? formatBytes(usage.quantity) : usage.quantity.toLocaleString("en")}</dd>
                        </div>
                      ))}
                    </dl>
                  )}
                </Card>
                <Card className="space-y-3 p-5 text-sm">
                  <h2 className="text-base font-semibold">Access</h2>
                  <p className="text-muted">{active ? "Suspending makes the workspace read-only for everyone in it." : data.suspended_for_billing ? "Read-only until the subscription is paid. Its owners can still open billing." : "The workspace is read-only for everyone in it."}</p>
                  <Button variant={active ? "danger" : "primary"} onClick={() => setDialog("status")}>{active ? "Suspend company…" : "Reactivate company…"}</Button>
                </Card>
                <SupportCard company={data} />
                <CompanyMoney company={data} />
              </div>
              {dialog === "order" && <OrderDialog company={data} onClose={() => setDialog(undefined)} />}
              {dialog === "status" && <StatusDialog company={data} onClose={() => setDialog(undefined)} />}
              {dialog === "subscription" && <SubscriptionDialog company={data} onClose={() => setDialog(undefined)} />}
            </>
          );
        }}
      </QueryState>
    </>
  );
}

function StatusDialog({ company, onClose }: { company: Company; onClose: () => void }) {
  const suspend = company.status === "active";
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/companies/{company_id}/status", {
      params: { path: { company_id: company.id } }, body: { status: suspend ? "suspended" : "active", reason: values.text("reason") },
    })),
    message: `${company.name} was ${suspend ? "suspended" : "reactivated"}`,
    refresh: PLATFORM,
    onDone: onClose,
  });
  return (
    <FormDialog title={`${suspend ? "Suspend" : "Reactivate"} ${company.name}?`} submit={suspend ? "Suspend" : "Reactivate"} tone={suspend ? "danger" : undefined} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextArea label="Reason" name="reason" minLength={3} maxLength={500} hint="Kept in the audit log. The company can see it too." required />
    </FormDialog>
  );
}

const { trialing, active, past_due, cancelled } = SUBSCRIPTION_STATUS;
const BY_HAND = { trialing, active, past_due, cancelled };

function SubscriptionDialog({ company, onClose }: { company: Company; onClose: () => void }) {
  const plans = useQuery(plansQuery());
  const [status, setStatus] = useState<keyof typeof BY_HAND>(company.subscription_status === "suspended" ? "active" : company.subscription_status);
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/companies/{company_id}/subscription", {
      params: { path: { company_id: company.id } },
      body: {
        plan_code: values.text("plan_code"), status,
        trial_ends_at: status === "trialing" ? `${values.text("trial_ends_on")}T23:59:59Z` : null,
      },
    })),
    message: "Subscription changed",
    refresh: PLATFORM,
    onDone: onClose,
  });
  const options = (plans.data ?? []).filter((p) => p.is_active || p.code === company.plan_code).map((p) => ({ value: p.code, label: p.name }));
  return (
    <FormDialog title="Set the subscription by hand" submit={plans.data ? "Save" : undefined} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="text-sm">Sets the plan and its limits now. It writes no invoices, and it stops automatic renewal.</p>
      <SelectField key={options.length} label="Plan" name="plan_code" options={options} defaultValue={company.plan_code} />
      <SelectField label="Status" options={toOptions(BY_HAND)} value={status} onChange={(e) => setStatus(e.target.value as typeof status)} />
      {status === "trialing" && <TextField label="Trial ends on" name="trial_ends_on" type="date" defaultValue={company.trial_ends_at?.slice(0, 10)} hint="At the end of that day, UTC" required />}
    </FormDialog>
  );
}
