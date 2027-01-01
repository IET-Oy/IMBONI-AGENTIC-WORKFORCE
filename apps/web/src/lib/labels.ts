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
  "agent.status_changed": "changed the status of the AI employee",
  "agent.proposed": "asked the assistant for a proposal for",
  "agent.reviewed": "reviewed what the assistant wrote for",
  "agent.default_team_added": "added",
  "agent_template.created": "saved the template",
  "agent_template.deleted": "deleted the template",
  "department.defaults_added": "added",
  "task.created": "created the task",
  "task.updated": "changed the task",
  "task.status_changed": "changed the status of the task",
  "task.attachment_added": "added a file to the task",
  "task.deliverable_added": "added a result to the task",
  "task.document_removed": "removed a file from the task",
  "project.created": "created the project",
  "project.updated": "changed the project",
  "workflow.created": "created the workflow",
  "workflow.updated": "changed the workflow",
  "workflow.version_saved": "saved a version of the workflow",
  "workflow.activated": "activated the workflow",
  "workflow.deactivated": "switched off the workflow",
  "workflow.archived": "archived the workflow",
  "workflow.started": "started the workflow",
  "workflow.paused": "paused a run of",
  "workflow.resumed": "resumed a run of",
  "workflow.stopped": "stopped a run of",
  "workflow.finished": "finished a run of",
  "workflow.failed": "failed a run of",
  "workflow.retried": "tried again a run of",
  "schedule.created": "created the schedule",
  "schedule.updated": "changed the schedule",
  "schedule.paused": "paused the schedule",
  "schedule.resumed": "resumed the schedule",
  "schedule.deactivated": "switched off the schedule",
  "schedule.started": "started by hand the schedule",
  "holiday.added": "added to the",
  "holiday.removed": "removed from the",
  "notifications.updated": "changed the settings of the",
  "connection.created": "added the connection",
  "connection.updated": "changed the connection",
  "connection.deleted": "deleted the connection",
  "channel.created": "created the channel",
  "channel.updated": "changed the channel",
  "document.uploaded": "uploaded",
  "document.deleted": "deleted the document",
  "document.updated": "changed the document",
  "document.version_added": "added a version of",
  "document.version_restored": "went back to an older version of",
  "document.added_to_library": "added to the library",
  "document.access_changed": "changed which AI employees may read",
  "document.virus_refused": "tried to upload a file with a virus, which was refused:",
  "document.virus_found": "found a virus in",
  "document.expired": "deleted, because its time was over,",
  "knowledge_settings.updated": "changed the",
  "billing_details.changed": "changed the billing details of",
  "invoice.issued": "wrote the invoice",
  "invoice.paid": "recorded the payment of invoice",
  "invoice.voided": "cancelled the invoice",
  "support.requested": "asked to see failed work",
  "support.approved": "let Imboni support see failed work",
  "support.declined": "refused to let Imboni support see failed work",
  "support.ended": "ended the access of Imboni support",
  "support.viewed": "looked at failed work",
  "integration.connected": "connected the service",
  "integration.updated": "changed the connected service",
  "integration.disconnected": "disconnected the service",
  "approval.requested": "asked for approval of",
  "approval.approved": "approved",
  "approval.rejected": "rejected",
  "approval.withdrawn": "withdrew the request",
  "approval.first_yes": "gave the first of two approvals for",
  "approval.changes_requested": "asked for changes to",
  "approval.carried_out": "carried out",
  "approval_policy.updated": "changed who approves",
  "autonomy_rule.saved": "saved the independence rule",
  "autonomy_rule.removed": "removed the independence rule",
  "standing_approval.granted": "approved beforehand",
  "standing_approval.ended": "ended the approval beforehand of",
  "kpi_result.recorded": "recorded a KPI result for",
  "message.sent": "sent a message in",
  "collaboration.sent": "wrote to a colleague about",
  "task.commented": "commented on the task",
  "tool.used": "used the tool",
  "tool.refused": "was refused the tool",
  "tool.failed": "failed with the tool",
  "report.created": "created the report",
  "daily_settings.updated": "changed the settings of the",
  "daily_reports.asked": "asked now for the",
  "daily_report.asked_again": "asked again for the",
  "daily_report.submitted": "submitted the",
  "daily_report.missing": "noted as missing: the",
  "daily_report.reviewed": "marked as read: the",
  "recommendation.approved": "approved a recommendation in the",
  "recommendation.rejected": "rejected a recommendation in the",
  "proposal.approved": "approved the recommendation",
  "proposal.rejected": "rejected the recommendation",
  "proposal.analysis": "asked for more analysis of the recommendation",
  "proposal.assigned": "changed who does, and by when, the recommendation",
  "proposal.finished": "closed the recommendation",
  "agent.memory_added": "added a note to",
  "agent.memory_accepted": "accepted a note of",
  "agent.memory_kept": "changed how long to keep a note of",
  "agent.memory_removed": "deleted a note of",
  "run.started": "asked for AI work on",
  "run.retried": "asked again for AI work on",
  "run.stopped": "stopped AI work on",
  "run.planned": "planned the work on",
  "run.finished": "finished the work on",
  "run.failed": "failed the work on",
  "ai_policy.updated": "changed",
  "ai_budget.updated": "changed the AI budget of",
  "ai_provider.updated": "changed the AI provider",
  "ai_provider.key_saved": "saved a key for",
  "ai_provider.key_removed": "removed the key for",
  "document.sharing_changed": "changed AI access to",
  "initiative.started": "asked the Chief of Staff for",
  "initiative.plan_started": "started the plan for",
  "initiative.limits_changed": "changed the limits of",
  "initiative.issue_resolved": "resolved an issue in",
  "initiative.changes_requested": "asked for changes to the report on",
  "initiative.report_accepted": "accepted the report on",
  "initiative.closed": "closed",
  "initiative.stopped": "stopped",
  "chief_settings.updated": "changed the settings of the",
  "register.created": "created the list of records",
  "register.updated": "changed the list of records",
  "register.deleted": "deleted the list of records",
  "register.defaults_added": "added",
  "record.created": "added the record",
  "record.updated": "changed the record",
  "record.deleted": "deleted the record",
  "document_request.answered": "answered the request for",
  "information_request.created": "asked for",
  "information_request.answered": "answered the request for",
  "information_request.reviewed": "checked what was given for",
  "information_request.cancelled": "cancelled the request for",
  "information_request.reassigned": "handed over the request for",
  "information_request.record_confirmed": "confirmed the change that follows from",
  "requirement.created": "added to what is needed:",
  "requirement.updated": "changed what is needed:",
  "requirement.defaults_added": "added",
  "information_settings.updated": "changed the settings of",
  "system.authorised": "authorised security work on",
  "system.withdrawn": "withdrew security work on",
  "objective.created": "added the objective",
  "objective.updated": "changed the objective",
};

// These already say everything without naming the record.
const COMPLETE = new Set([
  "workspace.created", "workspace.updated", "workspace.deactivated", "workspace.suspended",
  "workspace.reactivated", "subscription.changed", "member.joined", "member.left", "member.account_deactivated",
  "support.requested", "support.approved", "support.declined", "support.ended", "support.viewed",
]);

export function describe(entry: AuditEntry): string {
  const action = ACTIONS[entry.action] ?? entry.action;
  return COMPLETE.has(entry.action) || !entry.target_label ? action : `${action} ${entry.target_label}`;
}

const FIELDS: Record<string, string> = {
  work_start: "Day starts", work_end: "Day ends", manager_name: "Manager", department_name: "Department",
  assignee_name: "Assigned to", due_on: "Due", is_archived: "Archived", parent_name: "Part of", also_changed: "Also changed", max_autonomy: "Most independence allowed",
  handed_over_to: "Handed over to", tasks_moved: "Open tasks handed over", tasks_unassigned: "Open tasks left without anyone",
  max_items: "Pieces of work", max_rounds: "Plans", item_hours: "Hours for one piece", budget_micros: "Limit, in millionths of a dollar",
  escalate_after_days: "Days until an overdue task is passed on", require_two_step: "Second step for everyone", run_hours: "Hours a run may take", project_name: "Project", parent_title: "Part of",
  delete_on: "Delete on", ai_shared: "Every AI employee", agents: "AI employees", audience: "For whose work", ocr_languages: "Languages in scans",
  meaning_provider: "Search by meaning", conversation_file_days: "Days to keep files of conversations", task_file_days: "Days to keep files of tasks",
  task_note_days: "Days to keep notes for one task", agent_note_days: "Days to keep notes for all work",
  decider: "Who may decide", approvals_needed: "People who have to agree", expires_hours: "Hours it stays open", measured_on: "Date", standing_approval_id: "Approved beforehand, ID",
  action_type: "Kind", approval_id: "Approval ID", max_per_day: "Most per day",
  requires_approval: "Needs approval", depends_on: "Waits for",
  plan_code: "Plan", next_plan_code: "Next plan", billing_interval: "Paid", next_interval: "Next period paid", price_cents: "Price", total_cents: "Total",
  cancel_at_period_end: "Ends with the period", paid_by: "Paid by", vat_id: "VAT number",
  written_by: "Written by", proposal: "Proposal ID", changed_by_people: "Changed by people", knowledge_needs: "Needs to know", system_instructions: "Instructions",
  job_title: "Job title", portrait: "Picture", kpis: "KPIs", trial_ends_at: "Trial ends",
  rules: "Rules for the company", email_enabled: "Sent by email", daily_at: "Daily summary at", connection_id: "Email connection",
  reports_due: "Reports it delivers", escalate_when: "Turns to a person when", notice: "Note under its work", valid_until: "Until",
};
export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const words = (key: string) => {
  const text = key.replaceAll(/[._]/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};

export const fieldName = (key: string) => FIELDS[key] ?? words(key);

function show(field: string, value: unknown): string {
  if (value === null || value === "") return "none";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (field === "working_days" && Array.isArray(value)) {
    return value.map((day) => WEEKDAYS[Number(day) - 1]).join(", ");
  }
  if ((field === "also_changed" || field === "changed_by_people") && Array.isArray(value)) return value.map((key) => fieldName(String(key)).toLowerCase()).join(", ");
  if (Array.isArray(value)) return value.map((item) => String(item)).join(", ");
  if (field === "work_start" || field === "work_end") return String(value).slice(0, 5);
  if (field.endsWith("_cents")) return (Number(value) / 100).toFixed(2);
  if (field === "status" || field.endsWith("autonomy")) return words(String(value));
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
      const label = fieldName(field);
      return isChange(value)
        ? `${label}: ${show(field, value.from)} → ${show(field, value.to)}`
        : `${label}: ${show(field, value)}`;
    });
}

/** A value from a profile's history, in full. */
export function describeValue(value: unknown): string {
  if (value === null || value === "" || (Array.isArray(value) && value.length === 0)) return "none";
  if (Array.isArray(value)) return value.map(describeValue).join("\n");
  if (typeof value === "object") {
    const { name, target, period } = value as Record<string, unknown>;
    return `${String(name)}: ${String(target)} (${String(period)})`;
  }
  return String(value);
}
