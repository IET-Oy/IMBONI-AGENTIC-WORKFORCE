import type { AuditEntry, Role } from "./api/client";

export const ROLES: Record<Role, { label: string; description: string }> = {
  owner: { label: "Owner", description: "Full control, including other owners" },
  admin: { label: "Admin", description: "Manages people and settings, but not owners" },
  manager: { label: "Manager", description: "Works in the workspace and sees who belongs to it" },
  member: { label: "Member", description: "Works in the workspace and sees who belongs to it" },
  viewer: { label: "Viewer", description: "Read-only access" },
};
export const ROLE_ORDER: Role[] = ["owner", "admin", "manager", "member", "viewer"];
export const INVITABLE_ROLES = ["admin", "manager", "member", "viewer"] as const;

export const ACTIONS: Record<string, string> = {
  "workspace.created": "created the workspace",
  "workspace.updated": "changed workspace settings",
  "invitation.created": "invited",
  "invitation.revoked": "withdrew the invitation for",
  "member.joined": "joined the workspace",
  "member.left": "left the workspace",
  "member.removed": "removed",
  "member.role_changed": "changed the role of",
  "member.suspended": "suspended",
  "member.reactivated": "reactivated",
};

const NAMES_ITS_TARGET = new Set([
  "invitation.created", "invitation.revoked", "member.removed",
  "member.role_changed", "member.suspended", "member.reactivated",
]);

export function describe(entry: AuditEntry): string {
  const action = ACTIONS[entry.action] ?? entry.action;
  return NAMES_ITS_TARGET.has(entry.action) ? `${action} ${entry.target_label}` : action;
}

const FIELDS: Record<string, string> = {
  name: "Name", country: "Country", currency: "Currency", timezone: "Timezone",
  working_days: "Working days", work_start: "Day starts", work_end: "Day ends",
};
export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function show(field: string, value: unknown): string {
  if (field === "working_days" && Array.isArray(value)) {
    return value.map((day) => WEEKDAYS[Number(day) - 1]).join(", ");
  }
  if (field.startsWith("work_")) return String(value).slice(0, 5);
  return String(value);
}

/** What changed, in words. */
export function changes(entry: AuditEntry): string[] {
  const details = entry.details as Record<string, unknown>;
  if (entry.action === "member.role_changed") {
    return [`${ROLES[details.from as Role].label} → ${ROLES[details.to as Role].label}`];
  }
  if (entry.action === "workspace.updated") {
    return Object.entries(details).map(([field, change]) => {
      const { from, to } = change as { from: unknown; to: unknown };
      return `${FIELDS[field] ?? field}: ${show(field, from)} → ${show(field, to)}`;
    });
  }
  return typeof details.role === "string" ? [`Role: ${ROLES[details.role as Role].label}`] : [];
}
