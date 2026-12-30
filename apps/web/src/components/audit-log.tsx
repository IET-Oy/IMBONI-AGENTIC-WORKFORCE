"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Card, EmptyState, ErrorState, Loading, Notice, PageHeader } from "@ui/feedback";
import { SelectField, TextField } from "@ui/field";
import { Pagination } from "@ui/pagination";
import { SearchField } from "@ui/search-field";
import { api, unwrap } from "@/lib/api/client";
import { auditQuery } from "@/lib/api/queries";
import { ACTIONS, changes, describe } from "@/lib/labels";
import { formatDateTime, startOfDay } from "@ui/time";
import { useUrlState } from "@ui/use-url-state";

const PAGE_SIZE = 25;
const AREAS = [
  { value: "communication", label: "Messages" }, { value: "work", label: "AI work and workflows" }, { value: "approvals", label: "Approvals" },
  { value: "configuration", label: "Settings and profiles" }, { value: "people", label: "People and roles" }, { value: "data", label: "Tasks, files and other records" },
] as const;
const ACTORS = [{ value: "user", label: "People" }, { value: "agent", label: "AI employees" }, { value: "system", label: "Imboni" }] as const;
const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export function AuditLog() {
  const { workspace, can } = useWorkspace();
  const url = useUrlState();
  const [cleared, setCleared] = useState(0); // remounts the search box, which holds its own text
  const allowed = can("audit.read");
  const from = url.get("from");
  const to = url.get("to");
  const filtered = ["q", "action", "area", "by", "from", "to"].some((key) => url.get(key));
  const log = useQuery({
    ...auditQuery(workspace.id, {
      q: url.get("q") || undefined,
      action: url.get("action") || undefined,
      area: AREAS.find((a) => a.value === url.get("area"))?.value,
      actor_type: ACTORS.find((a) => a.value === url.get("by"))?.value,
      since: from ? startOfDay(from, workspace.timezone) : undefined,
      until: to ? startOfDay(to, workspace.timezone, 1) : undefined,
      page: url.page,
      page_size: PAGE_SIZE,
    }),
    enabled: allowed,
  });
  if (!allowed) return <Notice tone="warn">Your role doesn&apos;t include the audit log.</Notice>;
  return (
    <>
      <PageHeader title="Audit log" description={`Changes, messages, decisions and AI actions in this company. Entries can only be added. Dates use ${workspace.timezone.replaceAll("_", " ")} time.`} />
      <CheckCard />
      <div className="glass-plate mb-4 rounded-xl p-4 grid grid-cols-2 gap-3 lg:grid-cols-3">
        <SearchField key={cleared} label="Search names" value={url.get("q")} onSearch={(q) => url.set({ q })} />
        <SelectField label="Area" placeholder="Everything" value={url.get("area")} options={[...AREAS]} onChange={(e) => url.set({ area: e.target.value })} />
        <SelectField label="Done by" placeholder="Everyone" value={url.get("by")} options={[...ACTORS]} onChange={(e) => url.set({ by: e.target.value })} />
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
            {filtered && <Button variant="quiet" onClick={() => { setCleared(cleared + 1); url.set({ q: "", action: "", area: "", by: "", from: "", to: "" }); }}>Clear filters</Button>}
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

/** Works the chain of the log out again, and compares it with a code that someone noted earlier. */
function CheckCard() {
  const { workspace } = useWorkspace();
  const check = useMutation({
    mutationFn: (code: string) => unwrap(api.GET("/v1/workspaces/{workspace_id}/audit-log/check", { params: { path: { workspace_id: workspace.id }, query: { code: code || undefined } } })),
  });
  const result = check.data;
  const good = result?.intact && result.code_matches !== false;
  return (
    <Card className="mb-6 p-4 sm:p-5">
      <h2 className="font-semibold">Check that nobody changed the log</h2>
      <p className="text-muted mt-1 text-sm">Each entry is sealed together with the one before it. Keep the check code outside Imboni. Later it shows whether anything before it was rewritten.</p>
      <form className="mt-3 flex flex-wrap items-end gap-3" onSubmit={(event) => { event.preventDefault(); check.mutate(String(new FormData(event.currentTarget).get("code") ?? "").trim()); }}>
        <div className="min-w-0 flex-1 basis-60"><TextField label="Earlier check code (optional)" name="code" maxLength={100} autoComplete="off" /></div>
        <Button type="submit" variant="secondary" busy={check.isPending}>Check the log</Button>
      </form>
      <div aria-live="polite" className="mt-3 space-y-2 text-sm empty:hidden">
        {check.error && <Notice tone="error">{check.error.message}</Notice>}
        {result && (
          <>
            <Notice tone={good ? "info" : "error"}>
              {!result.intact ? `The log was changed. The first problem is at entry ${result.first_problem}.` : result.code_matches === false ? "The log doesn't match your code. What was there before it has changed." : `All ${result.entries.toLocaleString("en")} entries are unchanged${result.code_matches ? ", and they match your code" : ""}.`}
            </Notice>
            {result.code && result.intact && <p>Check code of {formatDateTime(result.checked_at, workspace.timezone)}: <code className="break-all">{result.code}</code></p>}
          </>
        )}
      </div>
    </Card>
  );
}
