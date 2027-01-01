"use client";
import { useQuery } from "@tanstack/react-query";
import { CalendarX2, FileQuestion, Inbox, Pencil, Plus, SearchCheck, Settings } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { RequestList } from "@/components/document-requests";
import { ChaseFields, RequirementDialog } from "@/components/requirement-dialog";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { Tile } from "@ui/meter";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { Segmented } from "@ui/segmented";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type InformationSettings, type Requirement } from "@/lib/api/client";
import { departmentsQuery, informationSettingsQuery, requestCountsQuery, requestsQuery, requirementsQuery, workspaceKey, type QueryOf } from "@/lib/api/queries";
import { chaseOf, often } from "@/lib/information";

const PAGE_SIZE = 20;
type Show = NonNullable<QueryOf<"listInformationRequests">["show"]>;
const SHOW: { value: Show; label: string }[] = [
  { value: "open", label: "Open" }, { value: "waiting", label: "Waiting for a person" }, { value: "overdue", label: "Overdue" },
  { value: "to_check", label: "To check" }, { value: "closed", label: "Closed" }, { value: "all", label: "All" },
];

export function InformationRequests() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [settling, setSettling] = useState(false);
  const counts = useQuery(requestCountsQuery(workspace.id));
  const knows = can("agents.read");
  const settings = useQuery({ ...informationSettingsQuery(workspace.id), enabled: knows });
  const look = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/information-settings/look", { params: { path: { workspace_id: workspace.id } } })),
    message: "The AI employees are looking for what is missing", refresh: workspaceKey(workspace.id),
  });
  const view = url.get("view") === "needs" && knows ? "needs" : url.get("view") === "all" ? "all" : "mine";
  const plan = settings.data;
  const n = counts.data;
  return (
    <>
      <PageHeader
        title="Requests" description="What AI employees noticed is missing, and who can give it to them."
        action={
          <div className="flex flex-wrap gap-2">
            {can("ai.manage") && plan && <Button variant="secondary" onClick={() => setSettling(true)}><Settings aria-hidden className="size-4" /> Settings</Button>}
            {can("agents.manage") && plan?.enabled && open && <Button busy={look.isPending || plan.looking} onClick={() => look.mutate()}>Look now</Button>}
          </div>
        }
      />
      {look.error && <div className="mb-4"><Notice tone="error">{look.error.message}</Notice></div>}
      {n && (
        <ul aria-label="Requests in numbers" className="mb-4 grid grid-cols-2 gap-3 xl:grid-cols-4">
          {[
            <Tile key="mine" label="For you" value={n.mine} icon={Inbox} color="var(--color-series-1)" />,
            <Tile key="open" label="Open" note="in all" value={n.open} icon={FileQuestion} color="var(--color-series-1)" />,
            <Tile key="overdue" label="Overdue" value={n.overdue} icon={CalendarX2} color="var(--color-series-2)" urgent={n.overdue > 0} />,
            <Tile key="check" label="To check" note="by a person" value={n.to_check} icon={SearchCheck} color="var(--color-series-2)" />,
          ].map((tile) => <li key={tile.key} className="glass-card rounded-xl border p-4">{tile}</li>)}
        </ul>
      )}
      <Segmented
        label="Which requests" value={view} onChange={(next) => url.set({ view: next === "mine" ? undefined : next, show: undefined, q: undefined, department: undefined })}
        options={[["mine", "For you"], ["all", "All"], ...(knows ? [["needs", "What is needed"] as const] : [])]}
      />
      {view === "needs" ? <Needs settings={plan} /> : <Requests key={view} mine={view === "mine"} />}
      {settling && plan && <SettingsDialog settings={plan} onClose={() => setSettling(false)} />}
    </>
  );
}

function Requests({ mine }: { mine: boolean }) {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const show = (SHOW.find((s) => s.value === url.get("show"))?.value ?? "open");
  const departments = useQuery(departmentsQuery(workspace.id));
  const requests = useQuery(requestsQuery(workspace.id, { mine, show, department_id: url.get("department") || undefined, q: url.get("q") || undefined, page: url.page, page_size: PAGE_SIZE }));
  return (
    <>
      <div className={`glass-plate mb-4 grid gap-3 rounded-xl p-4 ${mine ? "sm:grid-cols-[2fr_1fr]" : "sm:grid-cols-[2fr_1fr_1fr]"}`}>
        <SearchField label="Search requests" value={url.get("q")} onSearch={(q) => url.set({ q })} />
        <SelectField label="Status" value={show} onChange={(e) => url.set({ show: e.target.value === "open" ? undefined : e.target.value })} options={SHOW} />
        {!mine && <SelectField label="Department" placeholder="All departments" value={url.get("department")} onChange={(e) => url.set({ department: e.target.value })} options={(departments.data ?? []).map((d) => ({ value: d.id, label: d.name }))} />}
      </div>
      <Card className="px-4 py-2 sm:px-5">
        <QueryState query={requests}>
          {(data) => data.items.length === 0 ? (
            <EmptyState title={url.get("q") ? "Nothing found" : mine ? "Nobody needs anything from you" : "No requests here"}>{!url.get("q") && "AI employees ask by themselves when something they need is missing, late or out of date."}</EmptyState>
          ) : (
            <>
              <RequestList items={data.items} />
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
    </>
  );
}

function byDepartment(needs: Requirement[]) {
  const groups = new Map<string, Requirement[]>();
  for (const need of needs) groups.set(need.department_name, [...(groups.get(need.department_name) ?? []), need]);
  return [...groups];
}

/** Everything the departments need to have. The company decides about all of it. */
function Needs({ settings }: { settings?: InformationSettings }) {
  const { workspace, can, open } = useWorkspace();
  const [editing, setEditing] = useState<Requirement | "new">();
  const needs = useQuery(requirementsQuery(workspace.id));
  const manage = can("agents.manage") && open;
  const defaults = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/requirements/defaults", { params: { path: { workspace_id: workspace.id } } })),
    message: ({ added }) => (added ? `${added} added` : "You already have all of them"), refresh: workspaceKey(workspace.id),
  });
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        {settings && <p className="glass-loose text-muted rounded-xl px-4 py-3 text-sm">{settings.enabled ? `Every working morning. Last done on ${formatDay(settings.looked_on)}. Nobody gets more than ${settings.most_per_day} new requests a day.` : "AI employees don't look for missing information: this is switched off."}</p>}
        {manage && (
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" busy={defaults.isPending} onClick={() => defaults.mutate()}>Add missing defaults</Button>
            <Button onClick={() => setEditing("new")}><Plus aria-hidden className="size-4" /> New requirement</Button>
          </div>
        )}
      </div>
      {defaults.error && <div className="mb-4"><Notice tone="error">{defaults.error.message}</Notice></div>}
      <QueryState query={needs}>
        {(data) => data.length === 0 ? <Card><EmptyState title="Nothing is needed yet">Add what your departments need to have, and how often.</EmptyState></Card> : (
          <div className="grid items-start gap-4 lg:grid-cols-2">
            {byDepartment(data).map(([department, items]) => (
              <Card key={department} className="min-w-0 p-4 sm:p-5">
                <h2 className="text-lg font-bold wrap-break-word">{department}</h2>
                <ul className="divide-line mt-2 divide-y text-sm">
                  {items.map((need) => (
                    <li key={need.id} className="flex items-start justify-between gap-3 py-2">
                      <div className="min-w-0 pt-2">
                        <p className="font-medium wrap-break-word">{need.title}</p>
                        <p className="text-muted wrap-break-word">
                          <em>{often(need)}</em>{need.register_name && <>, {need.register_name}</>}. {need.asks_name ? `${need.asks_name} asks ${need.responsible_name ?? "the department's manager"}.` : "Nobody asks: no AI employee here is active."}
                        </p>
                        <p className="mt-1 flex flex-wrap gap-2 empty:hidden">
                          {!need.enabled && <Badge>Off</Badge>}
                          {need.open_requests > 0 && <Badge tone="warn">{need.open_requests} open</Badge>}
                          {need.rules?.person && <Badge>A person confirms</Badge>}
                        </p>
                      </div>
                      {need.can_edit && open && <Button variant="quiet" aria-label={`Change ${need.title}`} onClick={() => setEditing(need)}><Pencil aria-hidden className="size-4" /></Button>}
                    </li>
                  ))}
                </ul>
              </Card>
            ))}
          </div>
        )}
      </QueryState>
      <p className="glass-loose text-muted mt-4 rounded-xl px-4 py-3 text-sm">
        AI employees look in your records and your library. Outside services are not searched for this. See also the <Link href={`/w/${workspace.id}/records`} className="text-brand font-medium underline underline-offset-4">lists of records</Link>.
      </p>
      {editing && <RequirementDialog need={editing === "new" ? undefined : editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}

function SettingsDialog({ settings, onClose }: { settings: InformationSettings; onClose: () => void }) {
  const { workspace, open } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/information-settings", {
      params: { path: { workspace_id: workspace.id } }, body: { ...chaseOf(values), enabled: values.checked("enabled"), most_per_day: values.number("most_per_day") },
    })),
    message: "Settings saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Settings of the requests" submit={open ? "Save settings" : undefined} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <Checkbox label="AI employees look for missing information by themselves" name="enabled" defaultChecked={settings.enabled} hint="Every working morning, and when a list changes." />
      <TextField label="Most new requests for one person a day" name="most_per_day" type="number" min={1} max={100} defaultValue={settings.most_per_day} required hint="The rest follows on the next days." />
      <p className="text-muted text-sm">For what an AI employee asks for during its own work. Each requirement has its own reminders.</p>
      <ChaseFields chase={settings} />
    </FormDialog>
  );
}
