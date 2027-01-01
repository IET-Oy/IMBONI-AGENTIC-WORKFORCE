import type { AIPolicy, Run } from "./api/client";

const usd = (digits: number) => new Intl.NumberFormat("en", { style: "currency", currency: "USD", minimumFractionDigits: digits, maximumFractionDigits: digits });

/** Millionths of a US dollar. Small amounts keep enough digits to not read as free. */
export function money(micros: number): string {
  const dollars = micros / 1_000_000;
  if (micros > 0 && micros < 100) return "under $0.0001";
  return usd(dollars !== 0 && dollars < 0.1 ? 4 : 2).format(dollars);
}
export const toMicros = (dollars: number) => Math.round(dollars * 1_000_000);

export const RUN_STATUS: Record<Run["status"], { label: string; tone: "neutral" | "good" | "warn" | "bad" }> = {
  queued: { label: "Waiting to start", tone: "neutral" },
  running: { label: "Working", tone: "good" },
  waiting_approval: { label: "Waiting for a person", tone: "warn" },
  waiting_colleague: { label: "Waiting for a colleague", tone: "neutral" },
  succeeded: { label: "Finished", tone: "good" },
  failed: { label: "Failed", tone: "bad" },
  cancelled: { label: "Stopped", tone: "neutral" },
};

export const RULES = { allowed: "Does it alone", needs_approval: "Asks a person first", not_allowed: "Not allowed" } as const;
export const FALLBACKS: Record<AIPolicy["fallback"], string> = {
  none: "Never use another model",
  same_provider: "Use another model from the same provider",
  any_provider: "Use another model from any allowed provider",
};
export const TIERS = { economy: "Economy", standard: "Standard", advanced: "Advanced" } as const;
export const PURPOSES: Record<string, string> = { plan: "Planning", work: "Working", profile_draft: "Assistant and writing help", profile_test: "Test", portrait: "Drawing a portrait", index: "Preparing files for search", search: "Searching files", check: "Checking files that were asked for" };

export const seconds = (ms: number | null) => (ms === null ? "–" : `${(ms / 1000).toFixed(1)} s`);
