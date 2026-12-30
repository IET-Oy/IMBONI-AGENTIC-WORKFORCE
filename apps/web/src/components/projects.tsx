"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, EmptyState, PageHeader } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { Segmented } from "@ui/segmented";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type Project } from "@/lib/api/client";
import { projectsQuery, workspaceKey } from "@/lib/api/queries";
import { words } from "@/lib/labels";
import { useDepartmentOptions } from "@/lib/options";

const PAGE_SIZE = 20;
const VIEWS = [["active", "Active"], ["completed", "Completed"], ["archived", "Archived"]] as const;

/** Progress as a bar with its number, so it never depends on colour or shape alone. */
export const Progress = ({ value, label }: { value: number; label: string }) => (
  <div className="flex items-center gap-3">
    <div role="progressbar" aria-label={label} aria-valuenow={value} aria-valuemin={0} aria-valuemax={100} className="bg-(--well) h-4 min-w-20 flex-1 overflow-hidden rounded-full">
      <div className="bg-brand h-full rounded-full" style={{ width: `${value}%` }} />
    </div>
    <span className="text-muted text-sm tabular-nums">{value}%</span>
  </div>
);

export function Projects() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [editing, setEditing] = useState<Project | "new">();
  const view = VIEWS.find(([key]) => key === url.get("view"))?.[0] ?? "active";
  const projects = useQuery(projectsQuery(workspace.id, { status: view, q: url.get("q") || undefined, page: url.page, page_size: PAGE_SIZE }));
  return (
    <>
      <Link href={`/w/${workspace.id}/tasks`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All tasks</Link>
      <PageHeader
        title="Projects" description="Tasks that belong together, with a date to finish them by."
        action={can("tasks.manage") && open && <Button onClick={() => setEditing("new")}><Plus aria-hidden className="size-4" /> New project</Button>}
      />
      <Segmented label="View" value={view} options={VIEWS} onChange={(next) => url.set({ view: next === "active" ? "" : next })} />
      <div className="glass-plate mb-4 rounded-xl p-4 max-w-md"><SearchField label="Search projects" value={url.get("q")} onSearch={(q) => url.set({ q })} /></div>
      <Card>
        <QueryState query={projects}>
          {(data) => data.items.length === 0 ? <EmptyState title="No projects here">A project groups tasks and counts how many are done.</EmptyState> : (
            <>
              <ul className="divide-line divide-y">
                {data.items.map((project) => (
                  <li key={project.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
                    <div className="min-w-0 flex-1 basis-60">
                      <Link href={`/w/${workspace.id}/tasks?view=all&project=${project.id}`} className="inline-block min-h-8 font-medium wrap-break-word underline-offset-4 hover:underline">{project.name}</Link>
                      <p className="text-muted wrap-break-word">
                        {[project.department_name ?? "Whole company", project.due_on && `due ${formatDay(project.due_on)}`, `${project.tasks_done} of ${project.tasks} tasks done`].filter(Boolean).join(" · ")}
                      </p>
                    </div>
                    {project.tasks_overdue > 0 && <Badge tone="bad">{project.tasks_overdue} overdue</Badge>}
                    <div className="w-40"><Progress label={`Progress of ${project.name}`} value={project.tasks ? Math.floor((100 * project.tasks_done) / project.tasks) : 0} /></div>
                    {project.can_edit && open && <Button variant="quiet" aria-label={`Edit ${project.name}`} onClick={() => setEditing(project)}>Edit</Button>}
                  </li>
                ))}
              </ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
      {editing && <ProjectDialog project={editing === "new" ? undefined : editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}

function ProjectDialog({ project, onClose }: { project?: Project; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const departments = useDepartmentOptions(project && { id: project.department_id ?? null, name: project.department_name });
  const [department, setDepartment] = useState(project?.department_id ?? "");
  const save = useSave({
    save: (values: FormValues) => {
      const body = {
        name: values.text("name"), description: values.text("description"), department_id: values.id("department_id"), due_on: values.id("due_on"),
        status: (project ? values.text("status") : "active") as Project["status"],
      };
      return unwrap(project
        ? api.PUT("/v1/workspaces/{workspace_id}/projects/{project_id}", { params: { path: { workspace_id: workspace.id, project_id: project.id } }, body })
        : api.POST("/v1/workspaces/{workspace_id}/projects", { params: { path: { workspace_id: workspace.id } }, body }));
    },
    message: "Project saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title={project ? "Edit project" : "New project"} submit="Save project" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="Name" name="name" defaultValue={project?.name} minLength={2} maxLength={120} required />
      <TextArea label="Description" name="description" defaultValue={project?.description} maxLength={2000} />
      <SelectField label="Department" name="department_id" placeholder="Whole company" options={departments} value={department} onChange={(e) => setDepartment(e.target.value)} />
      <TextField label="Due date" name="due_on" type="date" defaultValue={project?.due_on ?? ""} />
      {project && <SelectField label="Status" name="status" options={VIEWS.map(([value]) => ({ value, label: words(value) }))} defaultValue={project.status} hint="A completed or archived project takes no new tasks" />}
    </FormDialog>
  );
}
