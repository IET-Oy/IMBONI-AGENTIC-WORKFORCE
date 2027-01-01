"use client";
import Link from "next/link";
import { useWorkspace } from "@/components/workspace-context";
import { Badge } from "@ui/feedback";
import type { DailyReport, Fact } from "@/lib/api/client";
import { FLAGS, LABELS, placeOf } from "@/lib/daily";

const link = "text-brand font-medium underline underline-offset-4";

/** What a line of a report rests on: opens to the records, as they were when the report was written. */
export function Evidence({ refs, known, sources }: { refs: string[]; known: Map<string, Fact>; sources: DailyReport["sources"] }) {
  const { workspace } = useWorkspace();
  const found = refs.flatMap((ref): { ref: string; fact?: Fact; text: string; place?: string }[] => {
    const fact = known.get(ref);
    if (fact) return [{ ref, fact, text: fact.label, place: placeOf(fact) }];
    const passage = sources.find((s) => s.ref === ref);
    return passage ? [{ ref, text: [passage.document, passage.place].filter(Boolean).join(", "), place: `documents/${passage.document_id}` }] : [];
  });
  if (found.length === 0) return <span className="text-muted">No evidence given</span>;
  return (
    <details className="evidence min-w-0 flex-1 basis-60">
      <summary className="text-brand min-h-6 cursor-pointer font-medium">Evidence: {found.length === 1 ? "1 record" : `${found.length} records`}</summary>
      <ul className="bg-(--well) mt-1 space-y-2 rounded-xl p-3">
        {found.map(({ ref, fact, text, place }) => (
          <li key={ref} className="wrap-break-word">
            <p className="flex flex-wrap items-center gap-2">
              {place ? <Link href={`/w/${workspace.id}/${place}`} className={link}>{text}</Link> : <span className="font-medium">{text}</span>}
              {fact?.flag && <Badge tone="bad">{FLAGS[fact.flag]}</Badge>}
              {fact && <Badge tone={LABELS[fact.status].tone}>{LABELS[fact.status].text}</Badge>}
            </p>
            {fact?.detail && <p className="text-muted whitespace-pre-line">{fact.detail}</p>}
          </li>
        ))}
      </ul>
    </details>
  );
}
