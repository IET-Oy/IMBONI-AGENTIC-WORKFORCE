import type { components, operations, paths } from "@imboni/contracts/platform";
import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { createApi, unwrap } from "@ui/api";

export { ApiError, unwrap } from "@ui/api";
export const api = createApi<paths>();

type Schemas = components["schemas"];
export type Company = Schemas["CompanyDetail"];
export type Account = Schemas["Account"];
export type Plan = Schemas["Plan"];
export type CompanyBilling = Schemas["CompanyBilling"];
export type BillingSettings = Schemas["BillingSetup"];
export type Money = Schemas["Money"];
export type UsageReport = Schemas["Report"];
export type StaffMember = Schemas["StaffMember"];
export type Operations = Schemas["Operations"];
type QueryOf<K extends keyof operations> = NonNullable<operations[K]["parameters"]["query"]>;

/** Everything under this key is refreshed together after a change. */
export const PLATFORM = ["platform"] as const;
const list = <T>(name: string, query: object, queryFn: () => Promise<T>) =>
  queryOptions({ queryKey: [...PLATFORM, name, query], placeholderData: keepPreviousData, queryFn });

export const sessionQuery = () => list("session", {}, () => unwrap(api.GET("/v1/session")));
export const overviewQuery = () => list("overview", {}, () => unwrap(api.GET("/v1/overview")));
export const companiesQuery = (query: QueryOf<"listCompanies">) =>
  list("companies", query, () => unwrap(api.GET("/v1/companies", { params: { query } })));
export const companyQuery = (id: string) =>
  queryOptions({
    queryKey: [...PLATFORM, "company", id],
    queryFn: () => unwrap(api.GET("/v1/companies/{company_id}", { params: { path: { company_id: id } } })),
  });
export const accountsQuery = (query: QueryOf<"listAccounts">) =>
  list("accounts", query, () => unwrap(api.GET("/v1/accounts", { params: { query } })));
export const plansQuery = () => list("plans", {}, () => unwrap(api.GET("/v1/plans")));
export const settingsQuery = () => list("settings", {}, () => unwrap(api.GET("/v1/settings")));
export const staffQuery = () => list("staff", {}, () => unwrap(api.GET("/v1/staff")));
export const auditQuery = (query: QueryOf<"listPlatformAudit">) =>
  list("audit", query, () => unwrap(api.GET("/v1/audit", { params: { query } })));

export const companyBillingQuery = (id: string) =>
  list("company-billing", { id }, () => unwrap(api.GET("/v1/companies/{company_id}/billing", { params: { path: { company_id: id } } })));
export const invoicesQuery = (query: QueryOf<"listPlatformInvoices">) =>
  list("invoices", query, () => unwrap(api.GET("/v1/invoices", { params: { query } })));
export const invoiceQuery = (id: string) =>
  queryOptions({ queryKey: [...PLATFORM, "invoice", id], queryFn: () => unwrap(api.GET("/v1/invoices/{invoice_id}", { params: { path: { invoice_id: id } } })) });
export const unmatchedQuery = () => list("unmatched", {}, () => unwrap(api.GET("/v1/unmatched-payments")));
export const billingSettingsQuery = () => list("billing-settings", {}, () => unwrap(api.GET("/v1/billing-settings")));
export const revenueQuery = (days: number) => list("revenue", { days }, () => unwrap(api.GET("/v1/reports/revenue", { params: { query: { days } } })));
export const usageQuery = (days: number) => list("usage", { days }, () => unwrap(api.GET("/v1/reports/usage", { params: { query: { days } } })));
export const operationsQuery = (hours: number) => list("operations", { hours }, () => unwrap(api.GET("/v1/reports/operations", { params: { query: { hours } } })));
export const healthQuery = () => list("health", {}, () => unwrap(api.GET("/v1/reports/health")));
