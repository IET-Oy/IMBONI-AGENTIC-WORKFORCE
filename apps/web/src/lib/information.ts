import type { InformationRequest, Requirement, SaveRequirement } from "./api/client";

export const STATUS = {
  requested: { label: "Requested", tone: "warn" }, overdue: { label: "Overdue", tone: "bad" }, received: { label: "Received", tone: "neutral" },
  incomplete: { label: "Incomplete", tone: "warn" }, outdated: { label: "Outdated", tone: "warn" }, rejected: { label: "Rejected", tone: "bad" },
  requires_verification: { label: "Requires verification", tone: "warn" }, verified: { label: "Verified", tone: "good" },
  never_provided: { label: "Never provided", tone: "neutral" }, cancelled: { label: "Cancelled", tone: "neutral" },
} as const satisfies Record<InformationRequest["status"], { label: string; tone: string }>;

/** What happened, as the history of a request tells it. */
export const EVENTS: Record<string, string> = {
  requested: "Asked", found: "Found in the library, so nobody was asked", reminded: "Reminded", overdue: "Became overdue", escalated: "Passed on to",
  given: "File given by", not_available: "Doesn't exist, said", checked: "Checked", verified: "Verified", outdated: "Out of date", record_updated: "Entry brought up to date",
  record_proposed: "Change of the entry waits for a person", cancelled: "Cancelled", reopened: "Asked again", reassigned: "Handed over to",
};

export const KINDS: Record<Requirement["kind"], string> = {
  record: "A file for each entry of a list", standing: "A document that always has to be there", period: "Something for each period",
};
export const FREQUENCIES: Record<Requirement["frequency"], string> = {
  event: "When it happens", daily: "Every day", weekly: "Every week", monthly: "Every month", quarterly: "Every quarter", yearly: "Every year", custom: "After a number of days",
};
export const USES = { file: "A file", activity: "A file, only if the list got new entries", entries: "The list itself, kept up to date" } as const;

export const often = (need: Pick<Requirement, "frequency" | "every_days">) => (need.frequency === "custom" ? `Every ${need.every_days} days` : FREQUENCIES[need.frequency]);

type Values = { text: (key: string) => string; id: (key: string) => string | null; number: (key: string) => number; checked: (key: string) => boolean };
const days = (text: string) => (text === "" ? null : Number(text));

/** How people are reminded. An empty number means never. */
export const chaseOf = (values: Values) => ({
  due_days: values.number("due_days"), remind_every_days: days(values.text("remind_every_days")),
  escalate_after_days: days(values.text("escalate_after_days")), escalate_to: values.text("escalate_to") || "supervisor",
});

/** Only what fits the chosen kind is sent, so a hidden field never decides anything. */
export function toRequirement(values: Values, chosen: { kind: Requirement["kind"]; register: string; frequency: Requirement["frequency"]; only: string; update: string }, matches: string[]): SaveRequirement {
  const { kind, only, update } = chosen;
  const record = kind === "record";
  const use = values.text("use");
  const listed = record || (kind === "period" && use !== "file");
  const frequency = record ? "event" : chosen.frequency;
  return {
    ...chaseOf(values), department_id: values.text("department_id"), agent_id: values.id("agent_id"), title: values.text("title"), reason: values.text("reason"), kind,
    register_id: listed ? chosen.register || null : null, register_use: kind === "period" && listed ? (use as "entries" | "activity") : null,
    only_field: record && only ? only : null, only_value: record && only ? values.text("only_value") : null,
    frequency, every_days: frequency === "custom" ? values.number("every_days") : null, responsible_member_id: values.id("responsible_member_id"),
    rules: { words: values.text("words").split("\n").map((word) => word.trim()).filter(Boolean), matches: record ? matches.filter((key) => values.checked(`match.${key}`)) : [], person: values.checked("person") },
    update_field: record && update ? update : null, update_value: record && update ? values.text("update_value") : null, enabled: values.checked("enabled"),
  };
}
