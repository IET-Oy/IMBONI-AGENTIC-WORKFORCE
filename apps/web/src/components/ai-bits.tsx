"use client";
import { useCatalogue } from "@/components/agent-fields";
import { Badge } from "@ui/feedback";
import { RUN_STATUS } from "@/lib/ai";
import type { Run } from "@/lib/api/client";
import { words } from "@/lib/labels";

export const RunStatus = ({ run }: { run: Pick<Run, "status" | "outcome"> }) =>
  run.outcome === "needs_person" ? <Badge tone="warn">Needs a person</Badge> : <Badge tone={RUN_STATUS[run.status].tone}>{RUN_STATUS[run.status].label}</Badge>;

/** Shown wherever a stand-in answered instead of a real AI service. */
export const Simulated = () => <Badge tone="warn">Simulated</Badge>;

const BUILT_IN: Record<string, string> = {
  "memory.save": "Save a note", "team.ask": "Ask a teammate", "chief.plan": "Propose a plan", "chief.raise_issue": "Raise an issue",
  "chief.report": "Write the executive report", "chief.progress": "Read company progress",
};
export function useToolName() {
  const tools = useCatalogue()?.tools;
  return (code: string) => tools?.find((t) => t.code === code)?.name ?? BUILT_IN[code] ?? words(code);
}

function Value({ of }: { of: unknown }) {
  if (Array.isArray(of)) return of.length === 0 ? "None" : <ul className="space-y-2">{of.map((item, index) => <li key={index}><Value of={item} /></li>)}</ul>;
  if (typeof of === "object" && of !== null) return <div className="border-line border-l-2 pl-3"><Values of={of as Record<string, unknown>} /></div>;
  return typeof of === "boolean" ? (of ? "Yes" : "No") : String(of);
}

/** The exact values of an action, as recorded. */
export function Values({ of }: { of: Record<string, unknown> }) {
  const entries = Object.entries(of).filter(([, value]) => value !== null && value !== "");
  if (entries.length === 0) return <p className="text-muted">Nothing</p>;
  return (
    <dl className="space-y-2">
      {entries.map(([key, value]) => (
        <div key={key} className="min-w-0">
          <dt className="text-muted">{words(key)}</dt>
          <dd className="wrap-break-word whitespace-pre-wrap"><Value of={value} /></dd>
        </div>
      ))}
    </dl>
  );
}
