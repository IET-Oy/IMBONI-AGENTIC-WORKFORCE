"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { api, unwrap, type Connection } from "@/lib/api/client";
import { connectionsQuery, integrationsQuery, workspaceKey } from "@/lib/api/queries";

const STATUS = {
  unavailable: { label: "Not available yet", tone: "neutral" },
  disconnected: { label: "Not connected", tone: "neutral" },
  connected: { label: "Connected", tone: "good" },
  error: { label: "Connection problem", tone: "bad" },
} as const;

export function Integrations() {
  const { workspace, can } = useWorkspace();
  const integrations = useQuery(integrationsQuery(workspace.id));
  return (
    <>
      <PageHeader title="Integrations" description="Outside services Imboni works with, or is planned to." />
      <div className="mb-6"><Notice>Two kinds work so far: AI services{can("ai.manage") && <>, under <Link href={`/w/${workspace.id}/ai?view=providers`} className="font-semibold underline underline-offset-4">AI settings</Link></>}, and outgoing connections, below. The others haven&apos;t been built yet.</Notice></div>
      {can("integrations.manage") && <Connections />}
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

function Connections() {
  const { workspace, open } = useWorkspace();
  const connections = useQuery(connectionsQuery(workspace.id));
  const [editing, setEditing] = useState<Connection | "new">();
  const [removing, setRemoving] = useState<Connection>();
  const [key, setKey] = useState<string>();
  const remove = useSave({
    save: (connection_id: string) => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/connections/{connection_id}", { params: { path: { workspace_id: workspace.id, connection_id } } })),
    message: "Connection deleted", refresh: workspaceKey(workspace.id), onDone: () => setRemoving(undefined),
  });
  return (
    <Card className="mb-6">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 pt-4">
        <div className="min-w-0 flex-1 basis-60"><h2 className="font-semibold">Outgoing connections</h2><p className="text-muted text-sm">Addresses your workflows can send values to, such as a webhook of n8n.</p></div>
        {open && <Button variant="secondary" onClick={() => setEditing("new")}><Plus aria-hidden className="size-4" /> Add connection</Button>}
      </div>
      <QueryState query={connections}>
        {(data) => data.length === 0 ? <EmptyState title="No connections yet">Add one to use it in a workflow.</EmptyState> : (
          <ul className="divide-line mt-2 divide-y">
            {data.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
                <div className="min-w-0 flex-1 basis-60">
                  <h3 className="font-medium wrap-break-word">{item.name}</h3>
                  <p className="text-muted wrap-break-word">{[item.host, item.requires_approval ? "a person approves each sending" : "sends without asking", item.last_used_at && `last used ${formatDateTime(item.last_used_at, workspace.timezone)}`].filter(Boolean).join(" · ")}</p>
                  {item.last_error && <p className="text-bad wrap-break-word">Last problem: {item.last_error}</p>}
                </div>
                <Badge tone={item.enabled ? "good" : "neutral"}>{item.enabled ? "On" : "Off"}</Badge>
                {open && <div className="flex"><Button variant="quiet" aria-label={`Edit ${item.name}`} onClick={() => setEditing(item)}>Edit</Button><Button variant="quiet" aria-label={`Delete ${item.name}`} onClick={() => setRemoving(item)}>Delete</Button></div>}
              </li>
            ))}
          </ul>
        )}
      </QueryState>
      {editing && <ConnectionDialog connection={editing === "new" ? undefined : editing} onKey={setKey} onClose={() => setEditing(undefined)} />}
      {removing && (
        <FormDialog title={`Delete ${removing.name}?`} submit="Delete connection" tone="danger" saving={remove} onSubmit={() => remove.mutate(removing.id)} onClose={() => setRemoving(undefined)}>
          <p className="text-sm">Workflows that use it will fail at that step.</p>
        </FormDialog>
      )}
      {key && (
        <FormDialog title="Keep the signing key" submit="I have saved it" saving={{ isPending: false, error: null }} onSubmit={() => setKey(undefined)} onClose={() => setKey(undefined)}>
          <p className="text-sm">With this key the receiver can check that a message really comes from Imboni. It is shown only now.</p>
          <p className="bg-sunken rounded-lg p-3 font-mono text-sm break-all select-all">{key}</p>
        </FormDialog>
      )}
    </Card>
  );
}

function ConnectionDialog({ connection, onKey, onClose }: { connection?: Connection; onKey: (key: string) => void; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: async (values: FormValues) => {
      const body = { name: values.text("name"), url: values.text("url") || null, enabled: connection ? values.checked("enabled") : true, requires_approval: values.checked("requires_approval") };
      if (connection) {
        await unwrap(api.PUT("/v1/workspaces/{workspace_id}/connections/{connection_id}", { params: { path: { workspace_id: workspace.id, connection_id: connection.id } }, body }));
        return undefined;
      }
      return (await unwrap(api.POST("/v1/workspaces/{workspace_id}/connections", { params: { path: { workspace_id: workspace.id } }, body }))).signing_key;
    },
    message: "Connection saved", refresh: workspaceKey(workspace.id), onDone: (key) => { onClose(); if (key) onKey(key); },
  });
  return (
    <FormDialog title={connection ? "Edit connection" : "Add a connection"} submit="Save connection" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="Name" name="name" defaultValue={connection?.name} minLength={2} maxLength={80} required />
      <TextField label="Address" name="url" type="url" placeholder="https://" required={!connection} maxLength={2000} hint={connection ? `Now at ${connection.host}. Leave empty to keep the address.` : "It has to start with https. The full address is stored encrypted and not shown again."} />
      <Checkbox label="A person approves each sending" name="requires_approval" defaultChecked={connection?.requires_approval ?? true} />
      {connection && <Checkbox label="Switched on" name="enabled" defaultChecked={connection.enabled} />}
    </FormDialog>
  );
}
