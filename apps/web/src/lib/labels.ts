import type { AuditEntry } from "./api/client";

export const ACTIONS: Record<string, string> = {
  "workspace.created": "created the workspace",
  "workspace.updated": "changed company settings",
  "workspace.deactivated": "deactivated the company",
  "workspace.suspended": "suspended the company",
  "workspace.reactivated": "reactivated the company",
  "subscription.changed": "changed the subscription",
  "invitation.created": "invited",
  "invitation.revoked": "withdrew the invitation for",
  "member.joined": "joined the workspace",
  "member.left": "left the workspace",
  "member.account_deactivated": "closed their account",
  "member.removed": "removed",
  "member.role_changed": "changed the role of",
  "member.department_changed": "changed the department of",
  "member.suspended": "suspended",
  "member.reactivated": "reactivated",
  "role.created": "created the role",
  "role.updated": "changed the role",
  "role.deleted": "deleted the role",
  "department.created": "created the department",
  "department.updated": "changed the department",
  "agent.created": "created the AI employee",
  "agent.updated": "changed the AI employee",
  "task.created": "created the task",
  "task.updated": "changed the task",
  "task.status_changed": "changed the status of the task",
  "channel.created": "created the channel",
  "channel.updated": "changed the channel",
  "document.uploaded": "uploaded",
  "document.deleted": "deleted the document",
  "approval.requested": "asked for approval of",
  "approval.approved": "approved",
  "approval.rejected": "rejected",
  "approval.withdrawn": "withdrew the request",
  "report.created": "created the report",
};

// These already say everything without naming the record.
const COMPLETE = new Set([
  "workspace.created", "workspace.updated", "workspace.deactivated", "workspace.suspended",
  "workspace.reactivated", "subscription.changed", "member.joined", "member.left", "member.account_deactivated",
]);

export function describe(entry: AuditEntry): string {
  const action = ACTIONS[entry.action] ?? entry.action;
  return COMPLETE.has(entry.action) || !entry.target_label ? action : `${action} ${entry.target_label}`;
}

const FIELDS: Record<string, string> = {
  work_start: "Day starts", work_end: "Day ends", manager_name: "Manager", department_name: "Department",
  assignee_name: "Assigned to", due_on: "Due", is_archived: "Archived", trial_ends_at: "Trial ends",
};
export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const words = (key: string) => {
  const text = key.replaceAll(/[._]/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};

function show(field: string, value: unknown): string {
  if (value === null || value === "") return "none";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (field === "working_days" && Array.isArray(value)) {
    return value.map((day) => WEEKDAYS[Number(day) - 1]).join(", ");
  }
  if (Array.isArray(value)) return value.map((item) => String(item)).join(", ");
  if (field === "work_start" || field === "work_end") return String(value).slice(0, 5);
  if (field === "status") return words(String(value));
  return String(value);
}

const isChange = (value: unknown): value is { from: unknown; to: unknown } =>
  typeof value === "object" && value !== null && "from" in value && "to" in value;

/** What changed, in words. */
export function changes(entry: AuditEntry): string[] {
  const details = entry.details as Record<string, unknown>;
  if (isChange(details)) {
    const field = entry.action === "task.status_changed" ? "status" : "";
    return [`${show(field, details.from)} → ${show(field, details.to)}`];
  }
  return Object.entries(details)
    .filter(([, value]) => !(Array.isArray(value) && value.length === 0))
    .map(([field, value]) => {
      const label = FIELDS[field] ?? words(field);
      return isChange(value)
        ? `${label}: ${show(field, value.from)} → ${show(field, value.to)}`
        : `${label}: ${show(field, value)}`;
    });
}
