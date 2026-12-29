"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type Agent } from "@/lib/api/client";
import { agentsQuery, workspaceKey } from "@/lib/api/queries";
import { useDepartmentOptions } from "@/lib/options";

const PAGE_SIZE = 24;

export function Agents() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [editing, setEditing] = useState<Agent | "new">();
  const departments = useDepartmentOptions();
  const archived = url.get("status") === "archived";
  const manage = can("agents.manage") && open;
  const agents = useQuery(agentsQuery(workspace.id, {
    q: url.get("q") || undefined, department_id: url.get("department") || undefined,
    status: archived ? "archived" : "inactive", page: url.page, page_size: PAGE_SIZE,
  }));
  return (
    <>
      <PageHeader
        title="AI employees" description="Who they are and which department they belong to."
        action={manage && <Button onClick={() => setEditing("new")}><Plus aria-hidden className="size-4" /> Add an AI employee</Button>}
      />
      <div className="mb-6">
        <Notice>You can prepare profiles now. AI employees can&apos;t do any work until the AI engine is built.</Notice>
      </div>
      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-[2fr_1fr_1fr]">
        <div className="max-sm:col-span-2"><SearchField label="Search by name, #hashtag or title" value={url.get("q")} onSearch={(q) => url.set({ q })} /></div>
        <SelectField label="Department" placeholder="All departments" options={departments} value={url.get("department")} onChange={(e) => url.set({ department: e.target.value })} />
        <SelectField label="Status" value={archived ? "archived" : ""} options={[{ value: "", label: "Not archived" }, { value: "archived", label: "Archived" }]} onChange={(e) => url.set({ status: e.target.value })} />
      </div>
      <QueryState query={agents}>
        {(data) => data.items.length === 0 ? (
          <Card><EmptyState title="No AI employees here">Names, hashtags and titles can all be changed later.</EmptyState></Card>
        ) : (
          <>
            <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {data.items.map((agent) => (
                <li key={agent.id} className="border-line bg-surface flex flex-col rounded-xl border p-5 text-sm">
                  <div className="flex items-start gap-3">
                    <span aria-hidden className="bg-brand-soft text-brand grid size-11 shrink-0 place-items-center rounded-full text-base font-semibold">
                      {agent.display_name.slice(0, 1).toUpperCase()}
                    </span>
                    <div className="min-w-0 flex-1">
                      <h2 className="text-base font-semibold wrap-break-word">{agent.display_name}</h2>
                      <p className="text-muted wrap-break-word">#{agent.hashtag}</p>
                    </div>
                    <Badge>{agent.status === "archived" ? "Archived" : "Not active"}</Badge>
                  </div>
                  <p className="mt-3 font-medium wrap-break-word">{agent.job_title}</p>
                  <p className="text-muted wrap-break-word">{agent.department_name ?? "No department"}</p>
                  {agent.biography && <p className="mt-2 line-clamp-3 wrap-break-word">{agent.biography}</p>}
                  <Button variant="secondary" className="mt-4 self-start" aria-label={`${manage ? "Edit" : "View"} ${agent.display_name}`} onClick={() => setEditing(agent)}>
                    {manage ? "Edit" : "View"}
                  </Button>
                </li>
              ))}
            </ul>
            {data.total > PAGE_SIZE && <Card className="mt-4"><Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} /></Card>}
          </>
        )}
      </QueryState>
      {editing && <AgentDialog agent={editing === "new" ? undefined : editing} editable={manage} onClose={() => setEditing(undefined)} />}
    </>
  );
}

function AgentDialog({ agent, editable, onClose }: { agent?: Agent; editable: boolean; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const departments = useDepartmentOptions(agent && { id: agent.department_id ?? null, name: agent.department_name });
  const save = useSave({
    save: (values: FormValues) => {
      const body = {
        display_name: values.text("display_name"), hashtag: values.text("hashtag").replace(/^#/, ""), job_title: values.text("job_title"),
        biography: values.text("biography"), department_id: values.id("department_id"),
        status: values.checked("archived") ? ("archived" as const) : ("inactive" as const),
      };
      return unwrap(agent
        ? api.PUT("/v1/workspaces/{workspace_id}/agents/{agent_id}", { params: { path: { workspace_id: workspace.id, agent_id: agent.id } }, body })
        : api.POST("/v1/workspaces/{workspace_id}/agents", { params: { path: { workspace_id: workspace.id } }, body }));
    },
    message: (saved) => `${saved.display_name} was ${agent ? "saved" : "added"}`,
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog
      title={agent?.display_name ?? "Add an AI employee"} submit={editable ? (agent ? "Save changes" : "Add AI employee") : undefined}
      saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}
    >
      <TextField label="Name" name="display_name" defaultValue={agent?.display_name} maxLength={80} required />
      <TextField
        label="Hashtag" name="hashtag" defaultValue={agent?.hashtag} pattern="#?[A-Za-z][A-Za-z0-9_]{1,29}" maxLength={31} required
        title="2 to 30 letters, numbers or underscores, starting with a letter" hint="Unique in your company. Letters, numbers and underscores."
      />
      <TextField label="Job title" name="job_title" defaultValue={agent?.job_title} minLength={2} maxLength={120} required />
      <SelectField key={departments.length} label="Department" name="department_id" placeholder="No department" options={departments} defaultValue={agent?.department_id ?? ""} />
      <TextArea label="Biography" name="biography" defaultValue={agent?.biography} maxLength={2000} />
      {agent && <Checkbox label="Archived" hint="Hidden from the directory and doesn't count towards your plan." name="archived" defaultChecked={agent.status === "archived"} />}
    </FormDialog>
  );
}
