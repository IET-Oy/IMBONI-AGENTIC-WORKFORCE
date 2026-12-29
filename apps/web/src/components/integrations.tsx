"use client";
import { useQuery } from "@tanstack/react-query";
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
  const integrations = useQuery(integrationsQuery(useWorkspace().workspace.id));
  return (
    <>
      <PageHeader title="Integrations" description="Outside services Imboni is planned to work with." />
      <div className="mb-6"><Notice>None of these connections has been built yet, so there is nothing to connect.</Notice></div>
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
