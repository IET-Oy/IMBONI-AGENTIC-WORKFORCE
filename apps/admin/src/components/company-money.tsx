"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { cents, historyLines, INVOICE_KIND, InvoiceBadge, METRICS, showMetric, trend, type Metric } from "@ui/billing";
import { Button } from "@ui/button";
import { DayChart } from "@ui/day-chart";
import { Dialog } from "@ui/dialog";
import { Badge, Card, EmptyState, Notice } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { today } from "@ui/format";
import { QueryState } from "@ui/query-state";
import { formatDate, formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { api, companyBillingQuery, PLATFORM, plansQuery, unwrap, type Company, type CompanyBilling } from "@/lib/api";
import { SUPPORT_STATUS, toOptions, ZONE } from "@/lib/labels";

/** The money and size of one company. Nothing here shows what it does. */
export function CompanyMoney({ company }: { company: Company }) {
  const billing = useQuery(companyBillingQuery(company.id));
  return (
    <div className="lg:col-span-2">
      <QueryState query={billing}>
        {(data) => (
          <div className="grid gap-6 lg:grid-cols-2 lg:items-start">
            <Invoices company={company} billing={data} />
            <History billing={data} />
            <div className="lg:col-span-2"><Trend billing={data} /></div>
          </div>
        )}
      </QueryState>
    </div>
  );
}

function Invoices({ company, billing }: { company: Company; billing: CompanyBilling }) {
  const [taxing, setTaxing] = useState(false);
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/companies/{company_id}/tax", {
      params: { path: { company_id: company.id } }, body: { percent: values.text("percent") === "" ? null : values.number("percent"), note: values.text("note") },
    })),
    message: "Tax saved", refresh: PLATFORM, onDone: () => setTaxing(false),
  });
  return (
    <Card className="p-5 text-sm">
      <h2 className="text-base">Invoices</h2>
      {billing.invoices.length === 0 ? <p className="text-muted mt-2">None yet.</p> : (
        <ul className="divide-line mt-1 divide-y">
          {billing.invoices.map((invoice) => (
            <li key={invoice.id}>
              <Link href={`/billing/${invoice.id}`} className="hover:bg-sunken flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg py-3">
                <span className="min-w-0 flex-1 basis-36"><span className="font-semibold">{invoice.number}</span><em className="text-muted block">{INVOICE_KIND[invoice.kind]}, {formatDate(invoice.issued_at, ZONE)}</em></span>
                <span className="tabular-nums">{cents(invoice.total_cents, invoice.currency)}</span><InvoiceBadge invoice={invoice} />
              </Link>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3">Tax: {billing.tax.percent === null ? "the usual rate" : `${billing.tax.percent}%`}{billing.tax.note && <em className="text-muted"> ({billing.tax.note})</em>}</p>
      <Button variant="quiet" className="-ml-4" onClick={() => setTaxing(true)}>Change tax</Button>
      {taxing && (
        <FormDialog title="Tax for this company" submit="Save tax" saving={save} onSubmit={(values) => save.mutate(values)} onClose={() => setTaxing(false)}>
          <TextField label="Percent" name="percent" type="number" min={0} max={50} step={0.01} defaultValue={billing.tax.percent ?? undefined} hint="Empty: the usual rate. New invoices only." />
          <TextArea label="Note on the invoice" name="note" defaultValue={billing.tax.note} maxLength={300} hint="Such as why no tax is charged" />
        </FormDialog>
      )}
    </Card>
  );
}

const History = ({ billing }: { billing: CompanyBilling }) => (
  <Card className="p-5 text-sm">
    <h2 className="text-base">Subscription history</h2>
    {billing.history.length === 0 ? <p className="text-muted mt-2">Nothing has changed yet.</p> : (
      <ol className="divide-line mt-1 max-h-96 divide-y overflow-y-auto" tabIndex={0} aria-label="Subscription history">
        {billing.history.map((event) => (
          <li key={event.id} className="py-3 wrap-break-word">
            <p className="font-semibold">{event.actor_label} <em className="text-muted font-normal">{formatDateTime(event.created_at, ZONE)}</em></p>
            {historyLines(event.changes).map((line) => <p key={line} className="text-muted">{line}</p>)}
          </li>
        ))}
      </ol>
    )}
  </Card>
);

function Trend({ billing }: { billing: CompanyBilling }) {
  const [metric, setMetric] = useState<Metric>("agent_runs");
  const line = trend(billing.usage, metric, 30, today("UTC"));
  const { label } = METRICS[metric];
  return (
    <Card className="p-5">
      <h2 className="text-base">Use in the last <em>30 days</em></h2>
      <div className="my-3 max-w-xs"><SelectField label="What" options={toOptions(METRICS)} value={metric} onChange={(e) => setMetric(e.target.value as Metric)} /></div>
      {line.some((day) => day.quantity > 0)
        ? <DayChart days={line} caption={`${label} by day`} format={(value) => showMetric(metric, value)} series={[{ label, fill: "bg-series-1", value: (day) => day.quantity }]} />
        : <EmptyState title="Nothing recorded in this period" />}
    </Card>
  );
}

export function OrderDialog({ company, onClose }: { company: Company; onClose: () => void }) {
  const plans = useQuery(plansQuery());
  const save = useSave({
    save: (values: FormValues) => {
      const [plan_code, interval] = values.text("offer").split(":") as [string, "month" | "year"];
      return unwrap(api.POST("/v1/companies/{company_id}/orders", { params: { path: { company_id: company.id } }, body: { plan_code, interval } }));
    },
    message: "Ordered", refresh: PLATFORM, onDone: onClose,
  });
  const offers = (plans.data ?? []).filter((plan) => plan.is_active).flatMap((plan) => ([["month", plan.price_month_cents], ["year", plan.price_year_cents]] as const)
    .filter(([, price]) => price !== null)
    .map(([interval, price]) => ({ value: `${plan.code}:${interval}`, label: `${plan.name}, ${cents(price!, plan.currency)} a ${interval}` })));
  return (
    <FormDialog title={`Order for ${company.name}`} submit={offers.length && company.has_billing_details ? "Order" : undefined} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      {!company.has_billing_details && <Notice tone="warn">The company has to add its billing details first.</Notice>}
      {plans.data && offers.length === 0 ? <Notice tone="warn">No plan has a price yet. Set one under Plans.</Notice> : <SelectField label="Plan" name="offer" options={offers} />}
      <p className="text-sm">The company gets an invoice, and the plan starts when it is paid. A cheaper plan starts with the next period.</p>
    </FormDialog>
  );
}

export function SupportCard({ company }: { company: Company }) {
  const billing = useQuery(companyBillingQuery(company.id));
  const [dialog, setDialog] = useState<"status" | "ask">();
  const path = { params: { path: { company_id: company.id } } };
  const status = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/companies/{company_id}/support", { ...path, body: { status: values.text("status") as keyof typeof SUPPORT_STATUS, note: values.text("note") } })),
    message: "Support status saved", refresh: PLATFORM, onDone: () => setDialog(undefined),
  });
  const ask = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/companies/{company_id}/support-access", { ...path, body: { reason: values.text("reason") } })),
    message: "The owners were asked", refresh: PLATFORM, onDone: () => setDialog(undefined),
  });
  const end = useSave({ save: () => unwrap(api.DELETE("/v1/companies/{company_id}/support-access", path)), message: "Access ended", refresh: PLATFORM });
  const look = useSave({ save: () => unwrap(api.POST("/v1/companies/{company_id}/failures", path)), message: "Recorded in both audit logs", refresh: [...PLATFORM, "audit"] });
  const mine = billing.data?.access.find((access) => access.is_mine && (access.is_open || access.status === "requested"));
  const now = SUPPORT_STATUS[company.support_status];
  return (
    <Card className="space-y-3 p-5 text-sm lg:col-span-2">
      <div className="flex items-center justify-between gap-3"><h2 className="text-base">Support</h2><Badge tone={now.tone}>{now.label}</Badge></div>
      {company.support_note && <p className="wrap-break-word whitespace-pre-line">{company.support_note}</p>}
      <Button variant="secondary" onClick={() => setDialog("status")}>Change status or note</Button>
      <div className="border-line space-y-3 border-t pt-3">
        <h3 className="font-semibold">Looking at failed work</h3>
        <p className="text-muted">You can&apos;t see a company&apos;s content. An owner can let you see the names of failed work and what went wrong, for a limited time. Each look is in both audit logs.</p>
        {(end.error ?? look.error) && <Notice tone="error">{(end.error ?? look.error)!.message}</Notice>}
        {mine?.is_open ? (
          <div className="flex flex-wrap items-center gap-2">
            <Button busy={look.isPending} onClick={() => look.mutate()}>Look at failed work</Button>
            <Button variant="danger" busy={end.isPending} onClick={() => end.mutate()}>End my access</Button>
            <em className="text-muted">Until {formatDateTime(mine.expires_at!, ZONE)}</em>
          </div>
        ) : mine ? (
          <div className="flex flex-wrap items-center gap-2"><Badge tone="warn">Waiting for an owner</Badge><Button variant="quiet" busy={end.isPending} onClick={() => end.mutate()}>Take the request back</Button></div>
        ) : <Button variant="secondary" disabled={company.status !== "active" || !billing.data} onClick={() => setDialog("ask")}>Ask the owners…</Button>}
      </div>
      {dialog === "status" && (
        <FormDialog title="Support status" submit="Save status" saving={status} onSubmit={(values) => status.mutate(values)} onClose={() => setDialog(undefined)}>
          <SelectField label="Status" name="status" options={toOptions(SUPPORT_STATUS)} defaultValue={company.support_status} />
          <TextArea label="Note" name="note" defaultValue={company.support_note} maxLength={2000} hint="Only administrators see this." />
        </FormDialog>
      )}
      {dialog === "ask" && (
        <FormDialog title="Ask to see failed work" submit="Ask the owners" saving={ask} onSubmit={(values) => ask.mutate(values)} onClose={() => setDialog(undefined)}>
          <TextArea label="Why you need it" name="reason" minLength={5} maxLength={500} hint="The owners read this. They choose for how long." required />
        </FormDialog>
      )}
      {look.data && (
        <Dialog title="Failed work" onClose={look.reset}>
          {look.data.length === 0 ? <EmptyState title="Nothing has failed lately" /> : (
            <ul className="divide-line divide-y text-sm">
              {look.data.map((failure, index) => (
                <li key={index} className="py-3 wrap-break-word"><p className="font-semibold">{failure.title}</p><p>{failure.problem}</p><p className="text-muted italic">{failure.kind === "ai_work" ? "AI work" : "Workflow"}{failure.failed_at && `, ${formatDateTime(failure.failed_at, ZONE)}`}</p></li>
              ))}
            </ul>
          )}
        </Dialog>
      )}
    </Card>
  );
}
