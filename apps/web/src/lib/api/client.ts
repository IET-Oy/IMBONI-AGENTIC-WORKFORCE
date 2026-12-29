import type { components, paths } from "@imboni/contracts/company";
import { createApi } from "@ui/api";

export { ApiError, unwrap } from "@ui/api";
export const api = createApi<paths>();

type Schemas = components["schemas"];
export type Me = Schemas["Me"];
export type Workspace = Schemas["WorkspaceDetail"];
export type Member = Schemas["Member"];
export type Invitation = Schemas["Invitation"];
export type CreatedInvitation = Schemas["CreatedInvitation"];
export type AuditEntry = Schemas["AuditEntry"];
export type Role = Schemas["Role"];
export type Permission = Schemas["Permission"];
export type Department = Schemas["Department"];
export type Agent = Schemas["Agent"];
export type Task = Schemas["Task"];
export type Channel = Schemas["Channel"];
export type Document = Schemas["Document"];
export type Approval = Schemas["Approval"];
export type Dashboard = Schemas["Dashboard"];
