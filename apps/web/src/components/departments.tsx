"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type Department } from "@/lib/api/client";
import { departmentsQuery, workspaceKey } from "@/lib/api/queries";
import { words } from "@/lib/labels";
import { useDepartmentOptions, usePeopleOptions } from "@/lib/options";

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Each department followed by its parts. One whose parent isn't listed counts as a top one. */
export function inOrder(departments: Department[]): { department: Department; depth: number }[] {
  const ids = new Set(departments.map((d) => d.id));
  const below = (parent: string | null, depth: number): { department: Department; depth: number }[] =>
    departments
      .filter((d) => (d.parent_id && ids.has(d.parent_id) ? d.parent_id : null) === parent)
      .flatMap((department) => [{ department, depth }, ...below(department.id, depth + 1)]);
  return below(null, 0);
}

export function Departments() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [adding, setAdding] = useState(false);
  const departments = useQuery(departmentsQuery(workspace.id));
  const manage = can("departments.manage") && open;
  const archived = url.get("status") === "archived";
  const search = url.get("q").toLowerCase();
  const defaults = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/departments/defaults", { params: { path: { workspace_id: workspace.id } } })),
    message: ({ added }) => (added ? `${count(added, "department was", "departments were")} added` : "You already have every default department"),
    refresh: workspaceKey(workspace.id),
  });
  return (
    <>
      <PageHeader
        title="Departments" description="How your company is organised."
        action={manage && (
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" busy={defaults.isPending} onClick={() => defaults.mutate()}>Add missing defaults</Button>
            <Button onClick={() => setAdding(true)}><Plus aria-hidden className="size-4" /> Add a department</Button>
          </div>
        )}
      />
      {defaults.error && <div className="mb-4"><Notice tone="error">{defaults.error.message}</Notice></div>}
      <div className="glass-plate mb-4 rounded-xl p-4 grid gap-3 sm:grid-cols-[2fr_1fr]">
        <SearchField label="Search departments" value={url.get("q")} onSearch={(q) => url.set({ q })} />
        <SelectField label="Status" value={archived ? "archived" : ""} options={[{ value: "", label: "Not archived" }, { value: "archived", label: "Archived" }]} onChange={(e) => url.set({ status: e.target.value })} />
      </div>
      <Card>
        <QueryState query={departments}>
          {(data) => {
            const shown = inOrder(data.filter((d) => (d.status === "archived") === archived && `${d.name} ${d.description}`.toLowerCase().includes(search)));
            return shown.length === 0 ? <EmptyState title="No departments here" /> : (
              <ul className="divide-line divide-y">
                {shown.map(({ department, depth }) => (
                  <li key={department.id} className="px-4 py-4 text-sm" style={{ paddingLeft: `${1 + Math.min(depth, 3) * 1.5}rem` }}>
                    <h2 className="flex flex-wrap items-center gap-2 text-base font-semibold wrap-break-word">
                      <Link href={`/w/${workspace.id}/departments/${department.id}`} className="min-w-0 underline-offset-4 hover:underline">{department.name}</Link>
                      {department.status !== "active" && <Badge>{words(department.status)}</Badge>}
                    </h2>
                    {department.parent_name && <p className="text-muted">Part of {department.parent_name}</p>}
                    {department.description && <p className="wrap-break-word">{department.description}</p>}
                    <p className="text-muted mt-1">
                      {department.manager_name ? `Managed by ${department.manager_name}` : "No manager yet"} · {count(department.member_count, "person", "people")} · {count(department.agent_count, "AI employee", "AI employees")} · {count(department.open_task_count, "open task", "open tasks")}
                    </p>
                  </li>
                ))}
              </ul>
            );
          }}
        </QueryState>
      </Card>
      {adding && <AddDepartment onClose={() => setAdding(false)} />}
    </>
  );
}

function AddDepartment({ onClose }: { onClose: () => void }) {
  const { workspace } = useWorkspace();
  const people = usePeopleOptions();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/departments", {
      params: { path: { workspace_id: workspace.id } },
      body: { name: values.text("name"), description: values.text("description"), parent_id: values.id("parent_id"), manager_member_id: values.id("manager_member_id"),
        status: "active", document_ids: [], objectives: [], kpis: [], procedures: [], knowledge_notes: "", blocked_tools: [], max_autonomy: "controlled_autonomous",
      },
    })),
    message: (saved) => `${saved.name} was added`,
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title="Add a department" submit="Add department" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="Name" name="name" minLength={2} maxLength={80} required />
      <TextArea label="Description" name="description" maxLength={500} />
      <SelectField label="Part of" name="parent_id" placeholder="No other department" options={useDepartmentOptions()} />
      <SelectField label="Manager" name="manager_member_id" placeholder="No manager yet" options={people.options} />
      <p className="text-muted text-sm">Add objectives, KPIs and procedures on its own page afterwards.</p>
    </FormDialog>
  );
}
