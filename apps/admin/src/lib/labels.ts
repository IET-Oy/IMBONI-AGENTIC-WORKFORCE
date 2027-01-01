/** Staff may be anywhere, so the platform shows every time in UTC. */
export const ZONE = "UTC";

export const COMPANY_STATUS = {
  active: { label: "Active", tone: "good" },
  suspended: { label: "Suspended", tone: "bad" },
  cancelled: { label: "Deactivated", tone: "neutral" },
} as const;
export { SUBSCRIPTION_STATUS } from "@ui/billing";
export const SUPPORT_STATUS = {
  none: { label: "No request", tone: "neutral" },
  open: { label: "Needs help", tone: "bad" },
  waiting: { label: "Waiting for the company", tone: "warn" },
  resolved: { label: "Solved", tone: "good" },
} as const;
export const SERVICES = {
  database: "Database", sign_in: "Sign-in", file_storage: "File storage", company_api: "Company API", platform_api: "Platform API",
  worker: "Background jobs", engine: "AI engine", ai_work: "AI work in line", files: "Files in line", workflows: "Workflow runs in line",
  starts: "Workflow starts in line", schedules: "Scheduled work in line", emails: "Notification emails in line", removals: "Files to delete", virus_scanner: "Virus scanner",
} as const;
export const SERVICE_STATE = {
  ok: { label: "Working", tone: "good" }, late: { label: "Slow or failing", tone: "warn" },
  down: { label: "Not working", tone: "bad" }, unknown: { label: "Not known", tone: "neutral" },
} as const;
export const ACCOUNT_STATUS = {
  active: { label: "Active", tone: "good" },
  suspended: { label: "Suspended", tone: "bad" },
  deactivated: { label: "Closed", tone: "neutral" },
} as const;

type Labels = Record<string, { label: string }>;
export const toOptions = (labels: Labels) => Object.entries(labels).map(([value, { label }]) => ({ value, label }));
/** Accepts a value from the address only if it is one we know. */
export const known = <K extends string>(value: string, labels: Record<K, unknown>): K | undefined =>
  Object.hasOwn(labels, value) ? (value as K) : undefined;

export const words = (key: string) => {
  const text = key.replaceAll(/[._]/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};
export const country = (code: string) => {
  try {
    return new Intl.DisplayNames("en", { type: "region" }).of(code) ?? code;
  } catch {
    return code;
  }
};
