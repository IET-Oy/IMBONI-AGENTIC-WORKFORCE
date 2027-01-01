import type { NewsPreferences, ScheduleRun, Schedule } from "./api/client";

export const SCHEDULE_LOOK = {
  active: { label: "Active", tone: "good" }, paused: { label: "Paused", tone: "warn" }, inactive: { label: "Switched off", tone: "neutral" },
} as const satisfies Record<Schedule["status"], object>;

export const SCHEDULE_RUN_LOOK = {
  waiting: { label: "Waiting to start", tone: "neutral" }, running: { label: "Going on", tone: "warn" }, retrying: { label: "Trying again", tone: "warn" },
  succeeded: { label: "Done", tone: "good" }, failed: { label: "Failed", tone: "bad" }, skipped: { label: "Left out", tone: "neutral" },
  missed: { label: "Missed", tone: "bad" }, cancelled: { label: "Cancelled", tone: "neutral" },
} as const satisfies Record<ScheduleRun["status"], object>;

export const SCHEDULE_STARTED = { schedule: "by schedule", event: "by something that happened", person: "by hand" } as const;

/** Where a built-in schedule is set up. A custom one is set up on its own page. */
export const setUpAt = (schedule: Pick<Schedule, "kind" | "workflow_id">) =>
  schedule.kind === "workflow" ? `workflows/${schedule.workflow_id}`
    : { daily_reports: "daily", weekly_reports: "weekly", information: "requests", custom: undefined }[schedule.kind];

/** What came of an execution, as a page. */
export function resultOf(run: Omit<ScheduleRun, "log">): { path: string; label: string } | undefined {
  if (run.workflow_run_id) return { path: `workflows/runs/${run.workflow_run_id}`, label: "See the run" };
  if (run.report_id) return { path: `reports/${run.report_id}`, label: "Open the report" };
  if (run.report_period === "day") return { path: `daily?day=${run.report_date}`, label: "Open that day" };
  if (run.report_period === "week") return { path: "weekly", label: "Open weekly reports" };
  if (run.execution_id) return { path: `work/${run.execution_id}`, label: "See the work" };
  if (run.task_id) return { path: `tasks/${run.task_id}`, label: "Open the task" };
  return undefined;
}

/** "3 people told, 2 by email". */
export function told({ told: people, emails_sent: sent, emails_waiting: waiting, emails_failed: failed }: ScheduleRun["delivery"]): string {
  if (!people) return "Nobody had to be told";
  const emails = [sent && `${sent} sent`, waiting && `${waiting} waiting`, failed && `${failed} not delivered`].filter(Boolean);
  return `${people} ${people === 1 ? "notification" : "notifications"}${emails.length ? `. Emails: ${emails.join(", ")}` : ""}`;
}

export type Category = NewsPreferences["choices"][number]["category"];
export const CATEGORIES: Record<Category, { label: string; help: string }> = {
  messages: { label: "Messages", help: "An AI employee or the Chief of Staff writes to you" },
  decisions: { label: "Decisions", help: "Approvals that wait for you, and what was decided" },
  tasks: { label: "Tasks", help: "Tasks given to you, comments and reviews" },
  documents: { label: "Documents", help: "Information you are asked for, and reminders" },
  reports: { label: "Reports", help: "Daily, weekly and other reports that are ready" },
  failures: { label: "Failures", help: "AI work, workflows or schedules that failed" },
  escalations: { label: "Escalations", help: "Overdue tasks and requests passed on to you" },
  account: { label: "Account", help: "Billing, support and harmful files" },
};
export const EMAIL_WHEN = [{ value: "off", label: "No email" }, { value: "now", label: "At once" }, { value: "daily", label: "In a daily summary" }];
