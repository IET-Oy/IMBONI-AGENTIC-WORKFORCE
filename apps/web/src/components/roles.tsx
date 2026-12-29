"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { useSave } from "@ui/use-save";
import { api, unwrap, type Permission, type Role } from "@/lib/api/client";
import { permissionsQuery, rolesQuery, workspaceKey } from "@/lib/api/queries";

export function Roles() {
  const { workspace, can, open } = useWorkspace();
  const [editing, setEditing] = useState<Role | "new">();
  const [deleting, setDeleting] = useState<Role>();
  const roles = useQuery(rolesQuery(workspace.id));
  const manage = can("roles.manage") && open;
  return (
    <>
      <PageHeader
        title="Roles" description="What each role is allowed to do."
        action={manage && <Button onClick={() => setEditing("new")}><Plus aria-hidden className="size-4" /> Add a role</Button>}
      />
      <Card>
        <QueryState query={roles}>
          {(data) => (
            <ul className="divide-line divide-y">
              {data.map((role) => {
                const editable = manage && role.can_assign && !role.is_owner;
                return (
                  <li key={role.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-4 text-sm">
                    <div className="min-w-0 flex-1 basis-60">
                      <h2 className="flex flex-wrap items-center gap-2 text-base font-semibold wrap-break-word">
                        {role.name} {!role.is_default && <Badge>Custom</Badge>} {role.department_scoped && <Badge>One department</Badge>}
                      </h2>
                      <p className="wrap-break-word">{role.description}</p>
                      <p className="text-muted mt-1">
                        {role.permissions.length} permissions · {role.member_count} {role.member_count === 1 ? "person" : "people"}
                      </p>
                    </div>
                    <div className="flex gap-1">
                      <Button variant="quiet" aria-label={`${editable ? "Edit" : "View"} ${role.name}`} onClick={() => setEditing(role)}>{editable ? "Edit" : "View"}</Button>
                      {editable && !role.is_default && <Button variant="quiet" aria-label={`Delete ${role.name}`} onClick={() => setDeleting(role)}>Delete</Button>}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </QueryState>
      </Card>
      {editing && <RoleDialog role={editing === "new" ? undefined : editing} manage={manage} onClose={() => setEditing(undefined)} />}
      {deleting && <DeleteRole role={deleting} onClose={() => setDeleting(undefined)} />}
    </>
  );
}

function RoleDialog({ role, manage, onClose }: { role?: Role; manage: boolean; onClose: () => void }) {
  const { workspace, can } = useWorkspace();
  const permissions = useQuery(permissionsQuery(workspace.id));
  const [scoped, setScoped] = useState(role?.department_scoped ?? false);
  const [chosen, setChosen] = useState(new Set<Permission>(role?.permissions));
  const editable = manage && (!role || (role.can_assign && !role.is_owner));
  const list = permissions.data ?? [];
  const blocked = (p: { code: Permission; company_wide: boolean }) => scoped && p.company_wide;
  const save = useSave({
    save: (form: FormData) => {
      const body = {
        name: String(form.get("name")), description: String(form.get("description")), department_scoped: scoped,
        permissions: list.filter((p) => chosen.has(p.code) && !blocked(p)).map((p) => p.code),
      };
      return unwrap(role
        ? api.PUT("/v1/workspaces/{workspace_id}/roles/{role_id}", { params: { path: { workspace_id: workspace.id, role_id: role.id } }, body })
        : api.POST("/v1/workspaces/{workspace_id}/roles", { params: { path: { workspace_id: workspace.id } }, body }));
    },
    message: (saved) => `${saved.name} was saved`,
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  const areas = [...new Set(list.map((p) => p.area))];
  return (
    // Saving waits for the permission list, so a slow load can't clear a role.
    <FormDialog title={role?.name ?? "Add a role"} submit={editable && permissions.data ? "Save role" : undefined} saving={save} onSubmit={(_, form) => save.mutate(form)} onClose={onClose}>
      {editable && role && role.member_count > 0 && <Notice tone="warn">Changes apply immediately to {role.member_count} {role.member_count === 1 ? "person" : "people"}.</Notice>}
      <TextField label="Name" name="name" defaultValue={role?.name} minLength={2} maxLength={60} required />
      <TextArea label="Description" name="description" rows={2} defaultValue={role?.description} maxLength={300} />
      <Checkbox
        label="Limit to one department" checked={scoped} onChange={(e) => setScoped(e.target.checked)}
        hint="They can see the whole company's work, but only change, delete or approve it in their own department."
      />
      <QueryState query={permissions}>
        {() => areas.map((area) => (
          <fieldset key={area} className="mt-5">
            <legend className="border-line mb-1 w-full border-t pt-4 text-sm font-semibold">{area}</legend>
            {list.filter((p) => p.area === area).map((p) => (
              <Checkbox
                key={p.code} label={p.description} checked={chosen.has(p.code) && !blocked(p)}
                disabled={!editable || blocked(p) || !can(p.code)}
                hint={!editable ? undefined : blocked(p) ? "Applies to the whole company" : !can(p.code) ? "You don't have this permission yourself" : undefined}
                onChange={(e) => {
                  const next = new Set(chosen);
                  if (e.target.checked) next.add(p.code);
                  else next.delete(p.code);
                  setChosen(next);
                }}
              />
            ))}
          </fieldset>
        ))}
      </QueryState>
    </FormDialog>
  );
}

function DeleteRole({ role, onClose }: { role: Role; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: () => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/roles/{role_id}", { params: { path: { workspace_id: workspace.id, role_id: role.id } } })),
    message: `${role.name} was deleted`,
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title={`Delete ${role.name}?`} submit="Delete" tone="danger" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm">A role can only be deleted if nobody has used it.</p>
    </FormDialog>
  );
}
