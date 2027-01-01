import type { Fact, Proposed, ReportLine } from "@/lib/api/client";

/** How sure a line or a fact is. Only "verified" was proven by Imboni's own records. */
export const LABELS = {
  verified: { text: "Verified", tone: "good" }, estimated: { text: "Estimated", tone: "neutral" }, missing: { text: "Missing", tone: "bad" },
  incomplete: { text: "Incomplete", tone: "warn" }, unverified: { text: "Unverified", tone: "warn" }, outdated: { text: "Outdated", tone: "warn" },
} as const satisfies Record<Fact["status"], { text: string; tone: string }>;

export const FLAGS = { "": "", overdue: "Overdue", off_target: "Off target", failed: "Failed", serious: "Serious" } as const satisfies Record<Fact["flag"], string>;

export function stateOf(report: Pick<ReportLine, "status" | "late">) {
  if (report.status === "missing") return { text: "Missing", tone: "bad" } as const;
  if (report.status === "submitted") return report.late ? ({ text: "Late", tone: "warn" } as const) : ({ text: "Submitted", tone: "good" } as const);
  return { text: report.status === "writing" ? "Being written" : "Waiting", tone: "neutral" } as const;
}

/** Where a fact's record is. Nothing for those without a page of their own. */
export function placeOf(fact: Pick<Fact, "type" | "id">): string | undefined {
  const pages: Record<string, string> = {
    task: "tasks", approval: "approvals", run: "work", workflow: "workflows/runs", document: "documents", record: "records",
    department: "departments", agent: "agents", daily_report: "daily", request: "requests",
  };
  if (fact.type === "system") return "governance";
  if (fact.type === "objective") return "chief";
  if (fact.type === "recommendation") return `weekly/decisions?show=all#decision-${fact.id}`;
  return pages[fact.type] && `${pages[fact.type]}/${fact.id}`;
}

/** How far a decision is. Imboni works it out from the task or the project, never from what an AI employee says. */
export const PROGRESS = {
  waiting: { text: "Waiting for you", tone: "warn" }, analysis: { text: "Being analysed", tone: "neutral" }, agreed: { text: "Approved, no work yet", tone: "neutral" },
  working: { text: "Being carried out", tone: "good" }, overdue: { text: "Overdue", tone: "bad" }, done: { text: "Done", tone: "good" },
  stopped: { text: "Stopped", tone: "neutral" }, rejected: { text: "Rejected", tone: "neutral" },
} as const satisfies Record<Proposed["state"], { text: string; tone: string }>;
export const PRIORITIES = { high: { text: "High priority", tone: "bad" }, medium: { text: "Medium priority", tone: "warn" }, low: { text: "Low priority", tone: "neutral" } } as const;

export const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
