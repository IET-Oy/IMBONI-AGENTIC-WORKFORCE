import type { operations } from "@imboni/contracts/company";
import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api, unwrap } from "./client";

export type QueryOf<K extends keyof operations> = NonNullable<operations[K]["parameters"]["query"]>;

export const meQuery = () =>
  queryOptions({ queryKey: ["me"], queryFn: () => unwrap(api.GET("/v1/me")) });

/** Everything under ["workspace", id] is refreshed together after a change. */
export const workspaceKey = (id: string) => ["workspace", id] as const;
const at = (id: string) => ({ workspace_id: id });

export const workspaceQuery = (id: string) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "detail"],
    queryFn: () => unwrap(api.GET("/v1/workspaces/{workspace_id}", { params: { path: at(id) } })),
  });

/** A filtered list: while the next page loads, the previous one stays on screen, marked busy. */
const list = <T>(id: string, name: string, query: object, queryFn: () => Promise<T>) =>
  queryOptions({ queryKey: [...workspaceKey(id), name, query], placeholderData: keepPreviousData, queryFn });

export const membersQuery = (id: string, query: QueryOf<"listMembers">) =>
  list(id, "members", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/members", { params: { path: at(id), query } })));

export const invitationsQuery = (id: string, query: QueryOf<"listInvitations">) =>
  list(id, "invitations", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/invitations", { params: { path: at(id), query } })));

export const auditQuery = (id: string, query: QueryOf<"listAuditLog">) =>
  list(id, "audit", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/audit-log", { params: { path: at(id), query } })));

export const agentsQuery = (id: string, query: QueryOf<"listAgents">) =>
  list(id, "agents", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/agents", { params: { path: at(id), query } })));

export const tasksQuery = (id: string, query: QueryOf<"listTasks">) =>
  list(id, "tasks", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/tasks", { params: { path: at(id), query } })));

export const documentsQuery = (id: string, query: QueryOf<"listDocuments">) =>
  list(id, "documents", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/documents", { params: { path: at(id), query } })));

export const approvalsQuery = (id: string, query: QueryOf<"listApprovals">) =>
  list(id, "approvals", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/approvals", { params: { path: at(id), query } })));

export const reportsQuery = (id: string, query: QueryOf<"listReports">) =>
  list(id, "reports", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/reports", { params: { path: at(id), query } })));

export const rolesQuery = (id: string) =>
  list(id, "roles", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/roles", { params: { path: at(id) } })));

export const permissionsQuery = (id: string) =>
  list(id, "permissions", {}, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/permissions", { params: { path: at(id) } })));

export const departmentsQuery = (id: string) =>
  list(id, "departments", {}, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/departments", { params: { path: at(id) } })));

export const channelsQuery = (id: string) =>
  list(id, "channels", {}, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/channels", { params: { path: at(id) } })));

export const integrationsQuery = (id: string) =>
  list(id, "integrations", {}, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/integrations", { params: { path: at(id) } })));

export const dashboardQuery = (id: string) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "dashboard"],
    queryFn: () => unwrap(api.GET("/v1/workspaces/{workspace_id}/dashboard", { params: { path: at(id) } })),
  });

export const reportQuery = (id: string, reportId: string) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "report", reportId],
    queryFn: () =>
      unwrap(api.GET("/v1/workspaces/{workspace_id}/reports/{report_id}", { params: { path: { ...at(id), report_id: reportId } } })),
  });
