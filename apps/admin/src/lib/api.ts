import type { components, operations, paths } from "@imboni/contracts/platform";
import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { createApi, unwrap } from "@ui/api";

export { ApiError, unwrap } from "@ui/api";
export const api = createApi<paths>();

type Schemas = components["schemas"];
export type Company = Schemas["CompanyDetail"];
export type Account = Schemas["Account"];
export type Plan = Schemas["Plan"];
export type StaffMember = Schemas["StaffMember"];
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
