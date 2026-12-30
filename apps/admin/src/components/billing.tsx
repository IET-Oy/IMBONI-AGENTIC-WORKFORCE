"use client";
import { useQuery } from "@tanstack/react-query";
import { Printer } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { cents, INVOICE_KIND, InvoiceBadge, InvoicePaper } from "@ui/billing";
import { Button, buttonClass } from "@ui/button";
import { DayChart } from "@ui/day-chart";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { Segmented } from "@ui/segmented";
import { formatDate, formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, billingSettingsQuery, invoiceQuery, invoicesQuery, PLATFORM, revenueQuery, unmatchedQuery, unwrap, type BillingSettings, type Money } from "@/lib/api";
import { known, toOptions, words, ZONE } from "@/lib/labels";

const STATUS = { open: { label: "To pay" }, overdue: { label: "Overdue" }, paid: { label: "Paid" }, void: { label: "Cancelled" } } as const;
export const PERIODS = [["30", "30 days"], ["90", "90 days"], ["365", "A year"]] as const;

export function BillingPage() {
  const url = useUrlState();
  const status = known(url.get("status"), STATUS);
  const invoices = useQuery(invoicesQuery({ q: url.get("q") || undefined, status, page: url.page, page_size: 25 }));
  const setup = useQuery(billingSettingsQuery());
  return (
    <>
      <PageHeader title="Billing" description="What companies pay. Different currencies are never added up." />
      <div className="space-y-6">
        {setup.data && !setup.data.is_ready && <Notice tone="warn">No company can order yet. Fill in who sells, and the tax rate, under <Link href="/settings" className="font-semibold underline underline-offset-4">Settings</Link>.</Notice>}
        <Unmatched />
        <Revenue />
        <section aria-labelledby="invoices">
          <h2 id="invoices" className="mb-3 text-xl">Invoices</h2>
          <div className="glass-plate mb-4 rounded-xl p-4 grid gap-3 sm:grid-cols-[2fr_1fr]">
            <SearchField label="Search by company or number" value={url.get("q")} onSearch={(q) => url.set({ q })} />
            <SelectField label="Status" placeholder="Any status" options={toOptions(STATUS)} value={status ?? ""} onChange={(e) => url.set({ status: e.target.value })} />
          </div>
          <Card>
            <QueryState query={invoices}>
              {(data) => data.items.length === 0 ? <EmptyState title="No invoices match" /> : (
                <>
                  <ul className="divide-line divide-y text-sm">
                    {data.items.map((invoice) => (
                      <li key={invoice.id}>
                        <Link href={`/billing/${invoice.id}`} className="hover:bg-sunken flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
                          <span className="min-w-0 flex-1 basis-56 wrap-break-word"><span className="block font-semibold">{invoice.company_name}</span><em className="text-muted">{invoice.number}, {INVOICE_KIND[invoice.kind].toLowerCase()}, {invoice.paid_at ? `paid ${formatDate(invoice.paid_at, ZONE)}` : `by ${formatDate(invoice.due_at, ZONE)}`}</em></span>
                          <span className="tabular-nums">{cents(invoice.total_cents, invoice.currency)}</span><InvoiceBadge invoice={invoice} />
                        </Link>
                      </li>
                    ))}
                  </ul>
                  <Pagination page={url.page} pageSize={25} total={data.total} onChange={(page) => url.set({ page })} />
                </>
              )}
            </QueryState>
          </Card>
        </section>
      </div>
    </>
  );
}

/** Money that a payment service reported, but that fits no open invoice. */
function Unmatched() {
  const payments = useQuery(unmatchedQuery()).data ?? [];
  if (payments.length === 0) return null;
  return (
    <Card className="p-5 text-sm">
      <h2 className="text-lg">Payments that fit <em>no invoice</em></h2>
      <p className="text-muted mt-1">Someone paid a wrong amount, twice, or after the order was cancelled. Look them up at the payment service and pay them back there.</p>
      <ul className="divide-line mt-2 divide-y">
        {payments.map((payment) => (
          <li key={payment.event_id} className="flex flex-wrap justify-between gap-2 py-2 wrap-break-word">
            <span className="min-w-0">{words(payment.provider)} {payment.reference}{payment.invoice_number && `, meant for ${payment.invoice_number}`}<em className="text-muted block">{formatDateTime(payment.created_at, ZONE)}</em></span>
            <strong className="tabular-nums">{cents(payment.amount_cents, payment.currency.toUpperCase())}</strong>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export const MoneyTiles = ({ money }: { money: Money }) => (
  <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
    {([
      ["Each month", money.monthly_cents, `${money.subscriptions} ${money.subscriptions === 1 ? "subscription" : "subscriptions"}, without tax`],
      ["Received", money.received_cents, "in this period, with tax"],
      ["To be paid", money.open_cents, `${money.open_invoices} open ${money.open_invoices === 1 ? "invoice" : "invoices"}`],
      ["Overdue", money.overdue_cents, `${money.overdue_invoices} of them late`],
    ] as const).map(([label, amount, note]) => (
      <div key={label} className="glass-card min-w-0 rounded-xl border p-4">
        <dt className="text-sm font-semibold">{label}</dt><dd className="figure mt-2 text-3xl wrap-break-word">{cents(amount, money.currency)}</dd><dd className="text-muted mt-1 text-sm italic">{note}</dd>
      </div>
    ))}
  </dl>
);

function Revenue() {
  const url = useUrlState();
  const days = PERIODS.find(([key]) => key === url.get("days"))?.[0] ?? "30";
  const revenue = useQuery(revenueQuery(Number(days)));
  return (
    <section aria-labelledby="revenue">
      <h2 id="revenue" className="mb-3 text-xl">Revenue</h2>
      <Segmented label="Period" value={days} options={PERIODS} onChange={(value) => url.set({ days: value })} />
      <QueryState query={revenue}>
        {(data) => (
          <div className="space-y-6">
            {data.currencies.length === 0 && <Card><EmptyState title="No revenue yet">It shows here when the first company orders a plan.</EmptyState></Card>}
            {data.currencies.map((money) => {
              const line = data.days.filter((day) => day.currency === money.currency);
              return (
                <div key={money.currency} className="space-y-3">
                  {data.currencies.length > 1 && <h3 className="font-semibold">{money.currency}</h3>}
                  <MoneyTiles money={money} />
                  {line.length > 0 && (
                    <Card className="p-5">
                      <h3 className="font-semibold">Recurring revenue <em>each month</em>, by day</h3>
                      <DayChart days={line} caption={`Recurring revenue in ${money.currency}`} format={(value) => cents(value, money.currency)} series={[{ label: "A month", fill: "bg-series-1", value: (day) => day.monthly_cents }]} />
                    </Card>
                  )}
                </div>
              );
            })}
            <Card className="overflow-x-auto p-5 text-sm">
              <h3 className="font-semibold">Companies by plan</h3>
              <table className="mt-2 w-full tabular-nums">
                <thead className="border-line border-b text-left"><tr>{["Plan", "Active", "Trial", "Late", "Ended"].map((label) => <th key={label} scope="col" className="py-2 pr-3">{label}</th>)}</tr></thead>
                <tbody className="divide-line divide-y">
                  {data.plans.map((plan) => (
                    <tr key={plan.code}><th scope="row" className="py-2 pr-3 text-left font-normal"><Link href={`/companies?plan=${plan.code}`} className="text-brand underline underline-offset-4">{plan.name}</Link></th><td>{plan.active}</td><td>{plan.trialing}</td><td>{plan.past_due + plan.suspended}</td><td>{plan.cancelled}</td></tr>
                  ))}
                </tbody>
              </table>
            </Card>
          </div>
        )}
      </QueryState>
    </section>
  );
}

export function InvoicePage({ id }: { id: string }) {
  const invoice = useQuery(invoiceQuery(id));
  const [dialog, setDialog] = useState<"pay" | "void">();
  const path = { params: { path: { invoice_id: id } } };
  const pay = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/invoices/{invoice_id}/payment", { ...path, body: { reference: values.text("reference") } })),
    message: "Payment recorded", refresh: PLATFORM, onDone: () => setDialog(undefined),
  });
  const cancel = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/invoices/{invoice_id}/void", { ...path, body: { reason: values.text("reason") } })),
    message: "Invoice cancelled", refresh: PLATFORM, onDone: () => setDialog(undefined),
  });
  return (
    <>
      <Link href="/billing" className={`${buttonClass("quiet")} mb-2 -ml-4 print:hidden`}>Billing</Link>
      <QueryState query={invoice}>
        {(data) => (
          <div className="max-w-3xl">
            <PageHeader title={`Invoice ${data.number}`} description={<Link href={`/companies/${data.company_id}`} className="underline underline-offset-4">{data.company_name}</Link>}
              action={<Button variant="secondary" className="print:hidden" onClick={() => window.print()}><Printer aria-hidden className="size-4" /> Print</Button>} />
            <Card><InvoicePaper invoice={data} zone={ZONE} /></Card>
            {data.status === "open" && (
              <div className="mt-4 flex flex-wrap gap-3 print:hidden"><Button onClick={() => setDialog("pay")}>Record a bank transfer…</Button><Button variant="danger" onClick={() => setDialog("void")}>Cancel invoice…</Button></div>
            )}
            {dialog === "pay" && (
              <FormDialog title={`Has ${cents(data.total_cents, data.currency)} arrived?`} submit="Record payment" saving={pay} onSubmit={(values) => pay.mutate(values)} onClose={() => setDialog(undefined)}>
                <TextField label="Reference from the bank" name="reference" minLength={2} maxLength={200} hint="So the payment can be found again. The company sees it on its receipt." required />
                <p className="text-sm">The subscription starts or goes on immediately. This can&apos;t be undone here.</p>
              </FormDialog>
            )}
            {dialog === "void" && (
              <FormDialog title="Cancel this invoice?" submit="Cancel invoice" tone="danger" saving={cancel} onSubmit={(values) => cancel.mutate(values)} onClose={() => setDialog(undefined)}>
                <TextArea label="Reason" name="reason" minLength={3} maxLength={300} hint="The company sees it on the invoice." required />
              </FormDialog>
            )}
          </div>
        )}
      </QueryState>
    </>
  );
}

export function BillingSetupCard() {
  const settings = useQuery(billingSettingsQuery());
  const [editing, setEditing] = useState(false);
  return (
    <Card className="space-y-3 p-5 text-sm">
      <QueryState query={settings}>
        {(data) => (
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-3"><h2 className="text-base">Invoices</h2><Badge tone={data.is_ready ? "good" : "warn"}>{data.is_ready ? "Ready" : "Not set up"}</Badge></div>
            {data.is_ready
              ? <p className="wrap-break-word">{data.seller_name} sells. Tax is {data.tax_percent}%, {data.payment_days} days to pay, then {data.grace_days} more. After that companies are {data.suspend_automatically ? "suspended automatically" : "shown as late, and you decide"}.</p>
              : <p className="text-muted">Say who sells and which tax applies. Until then nobody can order a plan.</p>}
            <Button variant="secondary" onClick={() => setEditing(true)}>{data.is_ready ? "Change invoice settings" : "Set up invoices"}</Button>
            {editing && <SetupDialog settings={data} onClose={() => setEditing(false)} />}
          </div>
        )}
      </QueryState>
    </Card>
  );
}

function SetupDialog({ settings, onClose }: { settings: BillingSettings; onClose: () => void }) {
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/billing-settings", {
      body: {
        seller_name: values.text("seller_name"), seller_number: values.text("seller_number"), seller_vat_id: values.text("seller_vat_id"),
        seller_address: values.text("seller_address"), seller_email: values.text("seller_email"), bank_details: values.text("bank_details"),
        tax_percent: values.text("tax_percent") === "" ? null : values.number("tax_percent"),
        payment_days: values.number("payment_days"), grace_days: values.number("grace_days"), suspend_automatically: values.checked("suspend_automatically"),
      },
    })),
    message: "Invoice settings saved", refresh: PLATFORM, onDone: onClose,
  });
  return (
    <FormDialog title="Invoice settings" submit="Save settings" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="text-sm">New invoices use this. Invoices that exist never change.</p>
      <TextField label="Company that sells" name="seller_name" defaultValue={settings.seller_name} maxLength={200} />
      <TextArea label="Address" name="seller_address" defaultValue={settings.seller_address} maxLength={500} />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label="Company number" name="seller_number" defaultValue={settings.seller_number} maxLength={60} />
        <TextField label="VAT number" name="seller_vat_id" defaultValue={settings.seller_vat_id} maxLength={60} />
      </div>
      <TextField label="Email" name="seller_email" type="email" defaultValue={settings.seller_email} maxLength={254} />
      <TextArea label="Bank details" name="bank_details" defaultValue={settings.bank_details} maxLength={500} hint="Shown on open invoices" />
      <TextField label="Tax in percent" name="tax_percent" type="number" min={0} max={50} step={0.01} defaultValue={settings.tax_percent ?? undefined} hint="Ask your accountant. 0 is a choice too. Single companies can have their own rate." />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label="Days to pay" name="payment_days" type="number" min={1} max={90} defaultValue={settings.payment_days} required />
        <TextField label="Extra days when late" name="grace_days" type="number" min={0} max={90} defaultValue={settings.grace_days} required />
      </div>
      <Checkbox label="Suspend automatically" name="suspend_automatically" defaultChecked={settings.suspend_automatically} hint="When the extra days are over, the company becomes read-only until it pays. Ended trials too." />
    </FormDialog>
  );
}
