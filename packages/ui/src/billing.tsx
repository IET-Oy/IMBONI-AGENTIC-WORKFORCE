import type { ReactNode } from "react";
import { Badge } from "./feedback";
import { formatBytes } from "./format";
import { formatDate } from "./time";

/** What both apps show about money. Amounts are in cents, and different currencies are never added up. */
export const cents = (amount: number, currency: string) =>
  new Intl.NumberFormat("en", { style: "currency", currency }).format(amount / 100);

export const CURRENCIES = ["EUR", "USD", "GBP", "SEK", "NOK", "DKK", "CHF", "CAD", "AUD", "KES", "ZAR", "NGN", "INR"] as const;
export const SUBSCRIPTION_STATUS = {
  trialing: { label: "Trial", tone: "warn" },
  active: { label: "Active", tone: "good" },
  past_due: { label: "Payment overdue", tone: "bad" },
  suspended: { label: "Suspended", tone: "bad" },
  cancelled: { label: "Ended", tone: "neutral" },
} as const;
export const PER = { month: "a month", year: "a year" } as const;

type Interval = keyof typeof PER;
export const perMonth = (amount: number, interval: Interval) => (interval === "year" ? Math.round(amount / 12) : amount);
/** In percent, against twelve single months. */
export const yearlySaving = (month: number | null, year: number | null) =>
  month && year ? Math.max(0, Math.round((1 - year / (month * 12)) * 100)) : 0;

type State = { status: "open" | "paid" | "void"; is_overdue: boolean };
export function InvoiceBadge({ invoice: { status, is_overdue } }: { invoice: State }) {
  if (is_overdue) return <Badge tone="bad">Overdue</Badge>;
  return <Badge tone={status === "paid" ? "good" : status === "open" ? "warn" : "neutral"}>{{ open: "To pay", paid: "Paid", void: "Cancelled" }[status]}</Badge>;
}
export const INVOICE_KIND = { start: "New subscription", change: "Change of plan", renewal: "Renewal" } as const;

const FIELDS: Record<string, string> = {
  plan_code: "Plan", status: "Status", trial_ends_at: "Trial ends", billing_interval: "Paid", price_cents: "Price",
  cancel_at_period_end: "Ends with the period", next_plan_code: "Next plan", next_interval: "Next period paid",
};
type Value = string | number | boolean | null;
function show(field: string, value: Value): string {
  if (value === null) return "none";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (field === "price_cents") return (Number(value) / 100).toFixed(2);
  if (field === "status") return Object.hasOwn(SUBSCRIPTION_STATUS, value) ? SUBSCRIPTION_STATUS[value as keyof typeof SUBSCRIPTION_STATUS].label : String(value);
  if (field.endsWith("interval")) return value === "year" ? "yearly" : "monthly";
  return field === "trial_ends_at" ? formatDate(String(value), "UTC") : String(value);
}
export const historyLines = (changes: Record<string, Record<string, Value>>) =>
  Object.entries(changes).map(([field, { from = null, to = null }]) => `${FIELDS[field] ?? field}: ${show(field, from)} → ${show(field, to)}`);

/** What is measured, and whether a day counts something that happened or how much there was. */
export const METRICS = {
  agent_runs: { label: "AI work", level: false },
  workflow_runs: { label: "Workflow runs", level: false },
  ai_tokens: { label: "AI tokens", level: false },
  ai_cost_micros: { label: "AI costs (USD)", level: false },
  ai_requests: { label: "AI requests", level: false },
  storage_bytes: { label: "Storage", level: true },
  files_read: { label: "Files read", level: false },
  api_requests: { label: "Requests to Imboni", level: false },
  active_users: { label: "People", level: true },
  ai_employees: { label: "Active AI employees", level: true },
  integrations: { label: "Connected services", level: true },
  agent_runs_failed: { label: "Failed AI work", level: false },
  workflow_runs_failed: { label: "Failed workflow runs", level: false },
  files_failed: { label: "Files that couldn't be read", level: false },
  integration_failures: { label: "Failed calls to services", level: false },
} as const;
export type Metric = keyof typeof METRICS;
export function showMetric(metric: Metric, value: number): string {
  if (metric === "storage_bytes") return formatBytes(value);
  if (metric === "ai_cost_micros") return new Intl.NumberFormat("en", { style: "currency", currency: "USD", maximumFractionDigits: value > 0 && value < 100_000 ? 4 : 2 }).format(value / 1_000_000);
  return value.toLocaleString("en");
}

/** One metric by day. Nothing recorded means that nothing happened. For a level it means that nobody measured, so the day stays out. */
export function trend(rows: { metric: string; day: string; quantity: number }[], metric: Metric, days: number, last: string) {
  const known = new Map(rows.filter((row) => row.metric === metric).map((row) => [row.day, row.quantity]));
  return Array.from({ length: days }, (_, i) => new Date(Date.parse(`${last}T00:00:00Z`) - (days - 1 - i) * 86_400_000).toISOString().slice(0, 10))
    .filter((day) => !METRICS[metric].level || known.has(day))
    .map((day) => ({ day, quantity: known.get(day) ?? 0 }));
}

type Party = { name: string; address: string; vat_id: string; email: string };
export type PaperInvoice = State & {
  number: string; currency: string; plan_name: string; issued_at: string; due_at: string; paid_at: string | null; voided_at: string | null; void_reason: string;
  period_start: string | null; period_end: string | null; lines: { text: string; cents: number }[];
  net_cents: number; tax_percent: number; tax_cents: number; total_cents: number; tax_note: string;
  seller: Party & { number: string; bank_details: string }; buyer: Party; paid_by: "card" | "transfer" | "nothing_due" | null; payment_reference: string;
};

function PartyLines({ title, party, children }: { title: string; party: Party; children?: ReactNode }) {
  return (
    <div className="min-w-0 text-sm">
      <p className="text-muted italic">{title}</p>
      <p className="font-bold wrap-break-word">{party.name}</p>
      <p className="wrap-break-word whitespace-pre-line">{party.address}</p>
      {children}
      {party.vat_id && <p>VAT number {party.vat_id}</p>}
      {party.email && <p className="wrap-break-word">{party.email}</p>}
    </div>
  );
}

/** An invoice, and once it is paid its receipt. The same on the screen and on paper. */
export function InvoicePaper({ invoice, zone }: { invoice: PaperInvoice; zone: string }) {
  const money = (amount: number) => cents(amount, invoice.currency);
  const facts = [
    ["Date", formatDate(invoice.issued_at, zone)],
    invoice.status === "open" && ["To pay by", formatDate(invoice.due_at, zone)],
    invoice.paid_at && ["Paid", `${formatDate(invoice.paid_at, zone)}, ${{ card: "online", transfer: "by bank transfer", nothing_due: "nothing was due" }[invoice.paid_by ?? "transfer"]}`],
    invoice.payment_reference && ["Reference", invoice.payment_reference],
    invoice.voided_at && ["Cancelled", formatDate(invoice.voided_at, zone)],
    invoice.void_reason && ["Reason", invoice.void_reason],
    invoice.period_start && invoice.period_end && ["For", `${formatDate(invoice.period_start, zone)} – ${formatDate(invoice.period_end, zone)}`],
  ].filter((fact): fact is [string, string] => Array.isArray(fact));
  return (
    <article className="space-y-6 p-5 sm:p-7">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div><h2 className="text-2xl">{invoice.status === "paid" ? "Receipt" : "Invoice"}</h2><p className="text-muted">{invoice.number}</p></div>
        <InvoiceBadge invoice={invoice} />
      </header>
      <div className="grid gap-6 sm:grid-cols-2">
        <PartyLines title="From" party={invoice.seller}>{invoice.seller.number && <p>Company number {invoice.seller.number}</p>}</PartyLines>
        <PartyLines title="To" party={invoice.buyer} />
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-sm">
        {facts.map(([label, value]) => <div key={label} className="contents"><dt className="text-muted italic">{label}</dt><dd className="min-w-0 wrap-break-word">{value}</dd></div>)}
      </dl>
      <table className="w-full text-sm">
        <caption className="sr-only">What it is for</caption>
        <thead className="border-line border-b text-left"><tr><th scope="col" className="py-2">For</th><th scope="col" className="text-right">Amount</th></tr></thead>
        <tbody className="divide-line divide-y">
          {invoice.lines.map((line) => <tr key={line.text}><td className="py-2 pr-4 wrap-break-word">{line.text}</td><td className="text-right whitespace-nowrap tabular-nums">{money(line.cents)}</td></tr>)}
          <tr><td className="py-2">Without tax</td><td className="text-right tabular-nums">{money(invoice.net_cents)}</td></tr>
          <tr><td className="py-2">Tax, {invoice.tax_percent}%{invoice.tax_note && <em className="text-muted block">{invoice.tax_note}</em>}</td><td className="text-right tabular-nums">{money(invoice.tax_cents)}</td></tr>
        </tbody>
        <tfoot className="border-line border-t"><tr><th scope="row" className="py-3 text-left text-base">Total</th><td className="figure text-right text-2xl">{money(invoice.total_cents)}</td></tr></tfoot>
      </table>
      {invoice.status === "open" && invoice.seller.bank_details && (
        <div className="text-sm"><h3 className="font-bold">Pay by bank transfer</h3><p className="wrap-break-word whitespace-pre-line">{invoice.seller.bank_details}</p><p>Write <strong>{invoice.number}</strong> as the reference.</p></div>
      )}
    </article>
  );
}
