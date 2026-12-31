import type { Agent, AgentProfile, Kpi } from "./api/client";
import { fieldName } from "./labels";

export const EMPTY_PROFILE: AgentProfile = {
  display_name: "", hashtag: "", job_title: "", department_id: null, biography: "", job_description: "",
  responsibilities: [], skills: [], document_ids: [], knowledge_needs: [], knowledge_notes: "", system_instructions: "",
  tone: "professional", detail: "balanced", language: "", model_provider: null, model: "", temperature: null, effort: null,
  tools: [], autonomy: "advisory", approval_categories: [], kpis: [], manager_agent_id: null, manager_member_id: null, collaborator_ids: [],
  reports_due: [], escalate_when: [], notice: "",
};

/** Only the editable profile, without the id, status and other things the server decides. */
export function toProfile(agent: Agent): AgentProfile {
  const keys = Object.keys(EMPTY_PROFILE) as (keyof AgentProfile)[];
  return Object.fromEntries(keys.map((key) => [key, agent[key]])) as AgentProfile;
}

const filled = (lines: string[]) => lines.map((line) => line.trim()).filter(Boolean);
const filledKpis = (kpis: Kpi[]) => kpis.filter((kpi) => kpi.name.trim() || kpi.target?.trim() || kpi.measure);

/** Lists are edited as text, one item per line. Empty lines go just before saving. */
export const cleanProfile = (profile: AgentProfile): AgentProfile => ({
  ...profile,
  hashtag: profile.hashtag.trim().replace(/^#/, ""),
  responsibilities: filled(profile.responsibilities),
  skills: filled(profile.skills),
  knowledge_needs: filled(profile.knowledge_needs),
  reports_due: filled(profile.reports_due),
  escalate_when: filled(profile.escalate_when),
  kpis: filledKpis(profile.kpis),
});
export const cleanLines = filled;

type Key = keyof AgentProfile;
export const pick = (profile: AgentProfile, keys: Key[]) => Object.fromEntries(keys.map((key) => [key, profile[key]])) as Partial<AgentProfile>;

/** Fields that only make sense when they change together. */
const TOGETHER: { label: string; keys: Key[] }[] = [
  { label: "Department", keys: ["department_id"] },
  { label: "Reports to", keys: ["manager_agent_id", "manager_member_id"] },
  { label: "Model", keys: ["model_provider", "model", "effort", "temperature"] },
  { label: "Documents", keys: ["document_ids"] },
  { label: "Works closely with", keys: ["collaborator_ids"] },
  { label: "Always ask a person first", keys: ["approval_categories"] },
];

/** The parts of a profile that differ, in the order of the profile. */
export function changedParts(before: AgentProfile, after: AgentProfile): { label: string; keys: Key[] }[] {
  const parts: { label: string; keys: Key[] }[] = [];
  for (const key of Object.keys(EMPTY_PROFILE) as Key[]) {
    if (JSON.stringify(before[key] ?? null) === JSON.stringify(after[key] ?? null)) continue;
    const part = TOGETHER.find((group) => group.keys.includes(key)) ?? { label: fieldName(key), keys: [key] };
    if (!parts.includes(part)) parts.push(part);
  }
  return parts;
}

/** "Money & Tax Bot" becomes "money_tax_bot". */
export function suggestHashtag(name: string): string {
  const plain = name.normalize("NFKD").replaceAll(/\p{M}/gu, "").toLowerCase();
  return plain.replaceAll(/[^a-z0-9]+/g, "_").replace(/^[^a-z]+/, "").slice(0, 30).replace(/_+$/, "");
}

export type Crop = { left: number; top: number; width: number };

/** The square to keep. x and y say where it sits in the room that is left, from 0 to 1. */
export function cropOf(size: { width: number; height: number }, zoom: number, x: number, y: number): Crop {
  const side = Math.min(size.width, size.height) / zoom;
  return {
    left: (x * (size.width - side)) / size.width,
    top: (y * (size.height - side)) / size.height,
    width: side / size.width,
  };
}

/** Splits a message around the hashtags that the server recognised. */
export function splitMentions<M extends { hashtag: string }>(body: string, mentions: M[]): (string | { text: string; mention: M })[] {
  if (mentions.length === 0) return [body];
  const known = new Map(mentions.map((mention) => [mention.hashtag, mention]));
  return body.split(/((?<![\w#/&])#[a-z][a-z0-9_]{1,29}\b)/gi).filter(Boolean).map((part) => {
    const mention = part.startsWith("#") ? known.get(part.slice(1).toLowerCase()) : undefined;
    return mention ? { text: part, mention } : part;
  });
}
