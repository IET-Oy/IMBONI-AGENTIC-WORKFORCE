"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { SectionDialog } from "@/components/agent-actions";
import { StatusBadge } from "@/components/agent-fields";
import { Portrait } from "@/components/portrait";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Dialog } from "@ui/dialog";
import { Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { SelectField } from "@ui/field";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { useSave } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type AgentSummary } from "@/lib/api/client";
import { agentQuery, agentsQuery, workspaceKey } from "@/lib/api/queries";
import { words } from "@/lib/labels";
import { useDepartmentOptions } from "@/lib/options";

const PAGE_SIZE = 24;
const STATUSES = ["draft", "active", "inactive", "archived"] as const;
const ORDERS = { name: "Name", department: "Department", updated: "Last changed" } as const;

export function Agents() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [opened, setOpened] = useState<{ agent: AgentSummary; mode: "preview" | "edit" }>();
  const departments = useDepartmentOptions();
  const manage = can("agents.manage") && open;
  const status = STATUSES.find((s) => s === url.get("status"));
  const order = (Object.keys(ORDERS) as (keyof typeof ORDERS)[]).find((o) => o === url.get("order")) ?? "name";
  const filtered = Boolean(url.get("q") || url.get("department") || status);
  const agents = useQuery(agentsQuery(workspace.id, {
    q: url.get("q") || undefined, department_id: url.get("department") || undefined, status, order, page: url.page, page_size: PAGE_SIZE,
  }));
  const add = <Link href={`/w/${workspace.id}/agents/new`} className={buttonClass()}><Plus aria-hidden className="size-4" /> Add an AI employee</Link>;
  return (
    <>
      <PageHeader title="AI employees" description="Who they are, what they do and who they report to." action={manage && add} />
      <div className="mb-6">
        <Notice>You can prepare AI employees and give active ones tasks. They can&apos;t carry out any work until the AI engine is built.</Notice>
      </div>
      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-[2fr_1fr_1fr_1fr]">
        <div className="max-lg:col-span-2"><SearchField label="Search by name, #hashtag or title" value={url.get("q")} onSearch={(q) => url.set({ q })} /></div>
        <div className="max-sm:col-span-2"><SelectField label="Department" placeholder="All departments" options={departments} value={url.get("department")} onChange={(e) => url.set({ department: e.target.value })} /></div>
        <SelectField label="Status" placeholder="Not archived" value={status ?? ""} options={STATUSES.map((s) => ({ value: s, label: words(s) }))} onChange={(e) => url.set({ status: e.target.value })} />
        <SelectField label="Sort by" value={order} options={Object.entries(ORDERS).map(([value, label]) => ({ value, label }))} onChange={(e) => url.set({ order: e.target.value === "name" ? "" : e.target.value })} />
      </div>
      <QueryState query={agents}>
        {(data) => data.items.length === 0 ? (
          <Card>
            {filtered ? <EmptyState title="No AI employees match">Try another name, department or status.</EmptyState> : (
              <EmptyState title="No AI employees yet">
                {manage ? <DefaultTeam /> : "Ask an administrator to add the first one."}
              </EmptyState>
            )}
          </Card>
        ) : (
          <>
            <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {data.items.map((agent) => (
                <li key={agent.id} className="border-line bg-surface flex flex-col rounded-xl border p-5 text-sm">
                  <div className="flex items-start gap-3">
                    <Portrait id={agent.portrait_id} name={agent.display_name} />
                    <div className="min-w-0 flex-1">
                      <h2 className="text-base font-semibold wrap-break-word">
                        <Link href={`/w/${workspace.id}/agents/${agent.id}`} className="underline-offset-4 hover:underline">{agent.display_name}</Link>
                      </h2>
                      <p className="text-muted wrap-break-word">#{agent.hashtag}</p>
                    </div>
                    <StatusBadge status={agent.status} />
                  </div>
                  <p className="mt-3 font-medium wrap-break-word">{agent.job_title}</p>
                  <p className="text-muted wrap-break-word">{agent.department_name ?? "No department"}</p>
                  {agent.biography && <p className="mt-2 mb-4 line-clamp-3 wrap-break-word">{agent.biography}</p>}
                  <div className="mt-auto flex gap-2 pt-2">
                    <Button variant="secondary" aria-label={`Preview ${agent.display_name}`} onClick={() => setOpened({ agent, mode: "preview" })}>Preview</Button>
                    {manage && <Button variant="quiet" aria-label={`Edit ${agent.display_name}`} onClick={() => setOpened({ agent, mode: "edit" })}>Edit</Button>}
                  </div>
                </li>
              ))}
            </ul>
            {data.total > PAGE_SIZE && <Card className="mt-4"><Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} /></Card>}
          </>
        )}
      </QueryState>
      {opened?.mode === "preview" && <Preview agent={opened.agent} onClose={() => setOpened(undefined)} />}
      {opened?.mode === "edit" && <QuickEdit agent={opened.agent} onClose={() => setOpened(undefined)} />}
    </>
  );
}

function DefaultTeam() {
  const { workspace } = useWorkspace();
  const add = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/agents/default-team", { params: { path: { workspace_id: workspace.id } } })),
    message: ({ added }) => `${added} AI employees were added as drafts`,
    refresh: workspaceKey(workspace.id),
  });
  return (
    <div className="mx-auto max-w-md space-y-4">
      <p>Start with the default team: 17 specialists and a chief of staff. They arrive as drafts, and you can change everything about them.</p>
      {add.error && <Notice tone="error">{add.error.message}</Notice>}
      <Button busy={add.isPending} onClick={() => add.mutate()}>Add the default team</Button>
    </div>
  );
}

function Preview({ agent, onClose }: { agent: AgentSummary; onClose: () => void }) {
  const { workspace } = useWorkspace();
  return (
    <Dialog title={agent.display_name} onClose={onClose}>
      <div className="space-y-4 text-sm">
        <div className="flex items-center gap-4">
          <Portrait id={agent.portrait_id} name={agent.display_name} size="lg" />
          <div className="min-w-0">
            <p className="text-base font-medium wrap-break-word">{agent.job_title}</p>
            <p className="text-muted mb-1 wrap-break-word">#{agent.hashtag}</p>
            <StatusBadge status={agent.status} />
          </div>
        </div>
        {agent.biography && <p className="wrap-break-word whitespace-pre-line">{agent.biography}</p>}
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
          <dt className="text-muted">Department</dt><dd className="wrap-break-word">{agent.department_name ?? "None"}</dd>
          <dt className="text-muted">Reports to</dt><dd className="wrap-break-word">{agent.manager_name ?? "Nobody"}</dd>
          <dt className="text-muted">Open tasks</dt><dd>{agent.open_task_count}</dd>
          {agent.skills.length > 0 && <><dt className="text-muted">Skills</dt><dd className="wrap-break-word">{agent.skills.join(", ")}</dd></>}
        </dl>
        <Link href={`/w/${workspace.id}/agents/${agent.id}`} className={buttonClass()}>Open profile</Link>
      </div>
    </Dialog>
  );
}

/** The card has only a summary, and saving needs the whole current profile. */
function QuickEdit({ agent, onClose }: { agent: AgentSummary; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const full = useQuery({ ...agentQuery(workspace.id, agent.id), refetchOnMount: "always" });
  if (full.data && !full.isFetching) return <SectionDialog agent={full.data} section="identity" onClose={onClose} />;
  return <Dialog title={`Identity of ${agent.display_name}`} onClose={onClose}><QueryState query={full}>{() => <p role="status">Loading</p>}</QueryState></Dialog>;
}
