"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { useSave, type FormValues } from "@ui/use-save";
import { api, unwrap, type Department } from "@/lib/api/client";
import { departmentsQuery, workspaceKey } from "@/lib/api/queries";
import { usePeopleOptions } from "@/lib/options";

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function Departments() {
  const { workspace, can, open } = useWorkspace();
  const [editing, setEditing] = useState<Department | "new">();
  const departments = useQuery(departmentsQuery(workspace.id));
  const manage = can("departments.manage") && open;
  return (
    <>
      <PageHeader
        title="Departments" description="How your company is organised."
        action={manage && <Button onClick={() => setEditing("new")}><Plus aria-hidden className="size-4" /> Add a department</Button>}
      />
      <Card>
        <QueryState query={departments}>
          {(data) => data.length === 0 ? (
            <EmptyState title="No departments yet">{manage && "Add the first one to group people, AI employees and work."}</EmptyState>
          ) : (
            <ul className="divide-line divide-y">
              {data.map((department) => (
                <li key={department.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-4 text-sm">
                  <div className="min-w-0 flex-1 basis-60">
                    <h2 className="flex flex-wrap items-center gap-2 text-base font-semibold wrap-break-word">
                      {department.name} {department.is_archived && <Badge>Archived</Badge>}
                    </h2>
                    {department.description && <p className="wrap-break-word">{department.description}</p>}
                    <p className="text-muted mt-1">
                      {department.manager_name ? `Led by ${department.manager_name}` : "No lead yet"} · {count(department.member_count, "person", "people")} · {count(department.agent_count, "AI employee", "AI employees")} · {count(department.open_task_count, "open task", "open tasks")}
                    </p>
                  </div>
                  {manage && <Button variant="quiet" aria-label={`Edit ${department.name}`} onClick={() => setEditing(department)}>Edit</Button>}
                </li>
              ))}
            </ul>
          )}
        </QueryState>
      </Card>
      {editing && <DepartmentDialog department={editing === "new" ? undefined : editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}

function DepartmentDialog({ department, onClose }: { department?: Department; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const people = usePeopleOptions(department && { id: department.manager_member_id ?? null, name: department.manager_name });
  const save = useSave({
    save: (values: FormValues) => {
      const body = {
        name: values.text("name"), description: values.text("description"),
        manager_member_id: values.id("manager_member_id"), is_archived: values.checked("is_archived"),
      };
      return unwrap(department
        ? api.PUT("/v1/workspaces/{workspace_id}/departments/{department_id}", { params: { path: { workspace_id: workspace.id, department_id: department.id } }, body })
        : api.POST("/v1/workspaces/{workspace_id}/departments", { params: { path: { workspace_id: workspace.id } }, body }));
    },
    message: (saved) => `${saved.name} was ${department ? "saved" : "added"}`,
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title={department?.name ?? "Add a department"} submit={department ? "Save changes" : "Add department"} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="Name" name="name" defaultValue={department?.name} minLength={2} maxLength={80} required />
      <TextArea label="Description" name="description" defaultValue={department?.description} maxLength={500} />
      <SelectField
        key={people.options.length} label="Lead" name="manager_member_id" placeholder="No lead yet" options={people.options} defaultValue={department?.manager_member_id ?? ""}
        hint={`Shown as the lead. What they can do comes from their role, which you set under People.${people.truncated ? " Shows the first 100 people." : ""}`}
      />
      {department && <Checkbox label="Archived" hint="Existing records stay, but nothing new can be added to it." name="is_archived" defaultChecked={department.is_archived} />}
    </FormDialog>
  );
}
