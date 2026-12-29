"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useWorkspace } from "@/components/workspace-context";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { QueryState } from "@ui/query-state";
import { integrationsQuery } from "@/lib/api/queries";

const STATUS = {
  unavailable: { label: "Not available yet", tone: "neutral" },
  disconnected: { label: "Not connected", tone: "neutral" },
  connected: { label: "Connected", tone: "good" },
  error: { label: "Connection problem", tone: "bad" },
} as const;

export function Integrations() {
  const { workspace, can } = useWorkspace();
  const integrations = useQuery(integrationsQuery(workspace.id));
  return (
    <>
      <PageHeader title="Integrations" description="Outside services Imboni works with, or is planned to." />
      <div className="mb-6"><Notice>Only the AI services can be connected so far{can("ai.manage") && <>, under <Link href={`/w/${workspace.id}/ai?view=providers`} className="font-semibold underline underline-offset-4">AI settings</Link></>}. The others haven&apos;t been built yet.</Notice></div>
      <Card>
        <QueryState query={integrations}>
          {(data) => (
            <ul className="divide-line divide-y">
              {data.map((item) => (
                <li key={item.provider} className="flex flex-wrap items-center justify-between gap-2 px-4 py-4 text-sm">
                  <div><h2 className="text-base font-semibold">{item.name}</h2><p className="text-muted">{item.description}</p></div>
                  <Badge tone={STATUS[item.status].tone}>{STATUS[item.status].label}</Badge>
                </li>
              ))}
            </ul>
          )}
        </QueryState>
      </Card>
    </>
  );
}
