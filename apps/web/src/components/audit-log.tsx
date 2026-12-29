"use client";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@/components/ui/button";
import { Card, EmptyState, ErrorState, Loading, Notice, PageHeader } from "@/components/ui/feedback";
import { SelectField, TextField } from "@/components/ui/field";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { auditQuery } from "@/lib/api/queries";
import { ACTIONS, changes, describe } from "@/lib/labels";
import { formatDateTime, startOfDay } from "@/lib/time";
import { useUrlState } from "@/lib/use-url-state";

const PAGE_SIZE = 25;
const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export function AuditLog() {
  const { workspace, can } = useWorkspace();
  const url = useUrlState();
  const [cleared, setCleared] = useState(0); // remounts the search box, which holds its own text
  const allowed = can("audit.read");
  const from = url.get("from");
  const to = url.get("to");
  const filtered = ["q", "action", "from", "to"].some((key) => url.get(key));
  const log = useQuery({
    ...auditQuery(workspace.id, {
      q: url.get("q") || undefined,
      action: url.get("action") || undefined,
      since: from ? startOfDay(from, workspace.timezone) : undefined,
      until: to ? startOfDay(to, workspace.timezone, 1) : undefined,
      page: url.page,
      page_size: PAGE_SIZE,
    }),
    enabled: allowed,
  });
  if (!allowed) return <Notice tone="warn">Only owners and admins can see the audit log.</Notice>;
  return (
    <>
      <PageHeader title="Audit log" description={`Every change to this workspace. Dates use ${workspace.timezone.replaceAll("_", " ")} time.`} />
      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <SearchField key={cleared} label="Search by person" value={url.get("q")} onSearch={(q) => url.set({ q })} />
        <SelectField
          label="Action" placeholder="All actions" value={url.get("action")} onChange={(e) => url.set({ action: e.target.value })}
          options={Object.entries(ACTIONS).map(([value, label]) => ({ value, label: sentence(label) }))}
        />
        <TextField label="From" type="date" value={from} max={to || undefined} onChange={(e) => url.set({ from: e.target.value })} />
        <TextField label="To" type="date" value={to} min={from || undefined} onChange={(e) => url.set({ to: e.target.value })} />
      </div>
      <Card>
        {log.error ? (
          <ErrorState error={log.error} retry={() => log.refetch()} />
        ) : !log.data ? (
          <Loading />
        ) : log.data.items.length === 0 ? (
          <EmptyState title="Nothing matches">
            {filtered && <Button variant="quiet" onClick={() => { setCleared(cleared + 1); url.set({ q: "", action: "", from: "", to: "" }); }}>Clear filters</Button>}
          </EmptyState>
        ) : (
          <>
            <ol className="divide-line divide-y" aria-busy={log.isPlaceholderData}>
              {log.data.items.map((entry) => (
                <li key={entry.id} className="grid gap-1 px-4 py-3 text-sm md:grid-cols-[1fr_auto] md:gap-6">
                  <div className="min-w-0">
                    <p className="wrap-break-word"><strong className="font-semibold">{entry.actor_label}</strong> {describe(entry)}</p>
                    {changes(entry).map((line) => <p key={line} className="text-muted wrap-break-word">{line}</p>)}
                  </div>
                  <time dateTime={entry.created_at} className="text-muted tabular-nums">{formatDateTime(entry.created_at, workspace.timezone)}</time>
                </li>
              ))}
            </ol>
            <Pagination page={url.page} pageSize={PAGE_SIZE} total={log.data.total} onChange={(page) => url.set({ page })} />
          </>
        )}
      </Card>
    </>
  );
}
