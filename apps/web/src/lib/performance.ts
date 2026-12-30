import { money } from "./ai";
import type { Kpi, Measure } from "./api/client";

export const MEASURES: Record<Measure["code"], string> = {
  tasks_completed: "Tasks completed", on_time_rate: "Completed on time", first_time_rate: "Accepted first time", rework_rate: "Rework",
  response_hours: "Response time", approval_hours: "Approval delay", failure_rate: "Failed AI work", ai_cost: "AI cost", cost_per_task: "AI cost per completed task",
};

export const MEASURE_UNITS: Record<Measure["code"], string> = {
  tasks_completed: "", on_time_rate: "%", first_time_rate: "%", rework_rate: "%", response_hours: "hours", approval_hours: "hours", failure_rate: "%", ai_cost: "USD", cost_per_task: "USD",
};
export const LOWER_IS_BETTER = new Set<Measure["code"]>(["rework_rate", "response_hours", "approval_hours", "failure_rate", "ai_cost", "cost_per_task"]);

const number = (value: number, digits = 1) => new Intl.NumberFormat("en", { maximumFractionDigits: digits }).format(value);

/** A figure with its unit. No figure is a dash, never a zero. */
export function figure(value: number | null | undefined, unit: string): string {
  if (value === null || value === undefined) return "–";
  if (unit === "%") return `${number(value)}%`;
  if (unit === "USD") return money(value * 1_000_000);
  if (unit === "hours") {
    if (value > 0 && value < 1) return `${Math.max(1, Math.round(value * 60))} min`;
    return value >= 48 ? `${number(value / 24)} days` : `${number(value)} h`;
  }
  return unit ? `${number(value, 2)} ${unit}` : number(value, 2);
}

/** How a figure moved, in words. Spending more isn't good or bad by itself. */
export function movement(measure: Pick<Measure, "code" | "unit" | "better" | "value" | "before">): { text: string; tone: "good" | "bad" | "neutral" } | undefined {
  const { value, before, unit } = measure;
  if (before === null || before === undefined) return undefined;
  if (value === null) return { text: `Was ${figure(before, unit)}`, tone: "neutral" };
  if (figure(value, unit) === figure(before, unit)) return { text: "No change", tone: "neutral" };
  const up = value > before;
  const good = up === (measure.better === "higher");
  const text = `${up ? "Up" : "Down"} from ${figure(before, unit)}`;
  return measure.code === "ai_cost" ? { text, tone: "neutral" } : { text: `${text}, ${good ? "better" : "worse"}`, tone: good ? "good" : "bad" };
}

export function kpiTarget(kpi: Kpi): string {
  if (kpi.goal === null || kpi.goal === undefined) return kpi.target ?? "";
  const unit = kpi.measure ? MEASURE_UNITS[kpi.measure] : kpi.unit ?? "";
  return `${kpi.direction === "at_most" ? "At most" : "At least"} ${number(kpi.goal, 4)}${unit === "%" ? "%" : unit ? ` ${unit}` : ""}`;
}

/** In the order in which they need attention. */
export const KPI_STATES = {
  off_target: { label: "Off target", tone: "bad" }, running: { label: "Still running", tone: "neutral" }, on_target: { label: "On target", tone: "good" },
  not_comparable: { label: "Judge it yourself", tone: "neutral" }, no_data: { label: "No data", tone: "neutral" },
} as const;
