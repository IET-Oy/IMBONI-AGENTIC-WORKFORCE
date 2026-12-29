"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Button, buttonClass } from "@ui/button";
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
import { COMPANY_STATUS, country, known, SUBSCRIPTION_STATUS, toOptions, words, ZONE } from "@/lib/labels";

const PAGE_SIZE = 25;

export function Companies() {
  const url = useUrlState();
  const status = known(url.get("status"), COMPANY_STATUS);
  const companies = useQuery(companiesQuery({ q: url.get("q") || undefined, status, page: url.page, page_size: PAGE_SIZE }));
  return (
    <>
      <PageHeader title="Companies" description="Registration, plan and size only. What a company does inside its workspace isn't visible here." />
      <div className="mb-4 grid gap-3 sm:grid-cols-[2fr_1fr]">
        <SearchField label="Search by company name" value={url.get("q")} onSearch={(q) => url.set({ q })} />
        <SelectField label="Status" placeholder="Any status" options={toOptions(COMPANY_STATUS)} value={status ?? ""} onChange={(e) => url.set({ status: e.target.value })} />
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
                      </span>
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
  const [dialog, setDialog] = useState<"status" | "subscription">();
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
                  <p>{data.plan_name} plan{data.trial_ends_at && `. Trial ends ${formatDate(data.trial_ends_at, ZONE)}`}</p>
                  <p className="text-muted">Changing this sets the limits. It doesn&apos;t charge anyone.</p>
                  <Button variant="secondary" onClick={() => setDialog("subscription")}>Change subscription</Button>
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
                  <p className="text-muted">{active ? "Suspending makes the workspace read-only for everyone in it." : "The workspace is read-only for everyone in it."}</p>
                  <Button variant={active ? "danger" : "primary"} onClick={() => setDialog("status")}>{active ? "Suspend company…" : "Reactivate company…"}</Button>
                </Card>
              </div>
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

function SubscriptionDialog({ company, onClose }: { company: Company; onClose: () => void }) {
  const plans = useQuery(plansQuery());
  const [status, setStatus] = useState(company.subscription_status);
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
    <FormDialog title="Change subscription" submit={plans.data ? "Save" : undefined} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <SelectField key={options.length} label="Plan" name="plan_code" options={options} defaultValue={company.plan_code} />
      <SelectField label="Status" options={toOptions(SUBSCRIPTION_STATUS)} value={status} onChange={(e) => setStatus(e.target.value as typeof status)} />
      {status === "trialing" && <TextField label="Trial ends on" name="trial_ends_on" type="date" defaultValue={company.trial_ends_at?.slice(0, 10)} hint="At the end of that day, UTC" required />}
    </FormDialog>
  );
}
