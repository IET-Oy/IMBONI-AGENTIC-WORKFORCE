import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api, unwrap } from "./client";
import type { operations } from "./schema";

type QueryOf<K extends keyof operations> = NonNullable<operations[K]["parameters"]["query"]>;

export const meQuery = () =>
  queryOptions({ queryKey: ["me"], queryFn: () => unwrap(api.GET("/v1/me")) });

/** Everything under ["workspace", id] is refreshed together after a change. */
export const workspaceKey = (id: string) => ["workspace", id] as const;

export const workspaceQuery = (id: string) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "detail"],
    queryFn: () =>
      unwrap(api.GET("/v1/workspaces/{workspace_id}", { params: { path: { workspace_id: id } } })),
  });

export const membersQuery = (id: string, query: QueryOf<"listMembers">) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "members", query],
    placeholderData: keepPreviousData,
    queryFn: () =>
      unwrap(
        api.GET("/v1/workspaces/{workspace_id}/members", {
          params: { path: { workspace_id: id }, query },
        }),
      ),
  });

export const invitationsQuery = (id: string, query: QueryOf<"listInvitations">) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "invitations", query],
    placeholderData: keepPreviousData,
    queryFn: () =>
      unwrap(
        api.GET("/v1/workspaces/{workspace_id}/invitations", {
          params: { path: { workspace_id: id }, query },
        }),
      ),
  });

export const auditQuery = (id: string, query: QueryOf<"listAuditLog">) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "audit", query],
    placeholderData: keepPreviousData,
    queryFn: () =>
      unwrap(
        api.GET("/v1/workspaces/{workspace_id}/audit-log", {
          params: { path: { workspace_id: id }, query },
        }),
      ),
  });
