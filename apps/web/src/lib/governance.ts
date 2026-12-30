import type { Approval, ApprovalPolicy, AutonomyRule } from "./api/client";

export const ACTION_TYPES: Record<Approval["action_type"], string> = {
  payment: "Payment", financial_commitment: "Financial commitment", legal_agreement: "Legal agreement", hr_decision: "HR decision",
  security_remediation: "Security remediation", account_change: "Account change", production_operation: "Production operation",
  internal_work: "Work inside Imboni", internal_message: "Message inside the company", external_message: "Sent outside the company",
  data_deletion: "Deleting data", other: "Other",
};
export const ACTION_TYPE_OPTIONS = Object.entries(ACTION_TYPES).map(([value, label]) => ({ value, label }));
export const RISKS = {
  low: { label: "Low risk", tone: "neutral" }, medium: { label: "Medium risk", tone: "warn" },
  high: { label: "High risk", tone: "bad" }, critical: { label: "Critical risk", tone: "bad" },
} as const;
export const APPROVAL_STATUS = {
  pending: { label: "Pending", tone: "warn" }, approved: { label: "Approved", tone: "good" }, rejected: { label: "Rejected", tone: "bad" },
  changes_requested: { label: "Changes asked for", tone: "warn" }, withdrawn: { label: "Withdrawn", tone: "neutral" }, expired: { label: "Expired", tone: "neutral" },
} as const;
export const DECIDERS: Record<ApprovalPolicy["decider"], string> = {
  anyone: "Anyone who may decide for that department",
  company: "Only people who may decide for the whole company",
  owner: "Only an owner",
};

export function amountOf({ amount, currency }: Pick<Approval, "amount" | "currency">): string | undefined {
  if (amount === null || amount === undefined || !currency) return undefined;
  return new Intl.NumberFormat("en", { style: "currency", currency, currencyDisplay: "code" }).format(Number(amount));
}

export const ruleAbout = (rule: AutonomyRule, toolName: (code: string) => string) =>
  rule.tool ? toolName(rule.tool) : rule.action_type ? ACTION_TYPES[rule.action_type] : "Everything they do";

/** Whole days, or hours when there is a part of a day left over. */
export const duration = (hours: number) => {
  const [n, unit] = hours % 24 === 0 ? [hours / 24, "day"] : [hours, "hour"];
  return `${n} ${unit}${n === 1 ? "" : "s"}`;
};
