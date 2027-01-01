"use client";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice } from "@ui/feedback";
import { Checkbox, SelectField, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type Connector, type Integration, type IntegrationTest } from "@/lib/api/client";
import { integrationEventsQuery, integrationsQuery, workspaceKey } from "@/lib/api/queries";
import { useAgentOptions } from "@/lib/options";

const STATUS = {
  authenticated: { label: "Authenticated, not tested", tone: "warn" },
  operational: { label: "Operational", tone: "good" },
  error: { label: "Problem", tone: "bad" },
  disconnected: { label: "Disconnected", tone: "neutral" },
} as const;
const AVAILABLE = {
  available: { label: "Not connected", tone: "neutral" },
  needs_setup: { label: "Waiting for setup by Imboni", tone: "neutral" },
  planned: { label: "Planned", tone: "neutral" },
} as const;

/** The services this company has connected, and those it could connect. */
export function Services() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const overview = useQuery(integrationsQuery(workspace.id));
  const manage = can("integrations.manage") && open;
  const [adding, setAdding] = useState<{ connector: Connector; again?: Integration }>();
  return (
    <QueryState query={overview}>
      {({ connectors, connections, simulated }) => {
        const current = connections.filter((c) => c.status !== "disconnected");
        const past = connections.filter((c) => c.status === "disconnected");
        const of = (item: Integration) => connectors.find((c) => c.code === item.connector);
        const made = current.find((c) => c.id === url.get("connected"));
        return (
          <div className="space-y-6">
            {simulated && <Notice tone="warn">Simulated: a stand-in for testing answers here, not the real services.</Notice>}
            {made?.status === "authenticated" && <Notice>{of(made)?.name} accepted the sign-in for {made.account}. Test it now: nothing uses it before a test has worked.</Notice>}
            <Card>
              <h2 className="px-4 pt-4 font-semibold">Connected services</h2>
              {current.length === 0 ? <EmptyState title="Nothing connected yet">Choose a service below.</EmptyState> : (
                <ul className="divide-line mt-2 divide-y">
                  {current.map((item) => <Connected key={item.id} item={item} connector={of(item)} manage={manage} onAgain={(connector) => setAdding({ connector, again: item })} />)}
                </ul>
              )}
              {past.length > 0 && <p className="text-muted border-line border-t px-4 py-3 text-sm wrap-break-word">Disconnected earlier: {past.map((c) => c.name).join(", ")}</p>}
            </Card>
            <Card>
              <div className="px-4 pt-4"><h2 className="font-semibold">Services you can connect</h2><p className="text-muted text-sm">Imboni only reads from them, and AI employees can&apos;t change or send anything there. Services for sending email deliver notifications, nothing else.</p></div>
              <ul className="divide-line mt-2 divide-y">
                {connectors.map((c) => (
                  <li key={c.code} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
                    <div className="min-w-0 flex-1 basis-60"><h3 className="font-medium">{c.name}</h3><p className="text-muted">{c.description}</p></div>
                    {c.status === "available" && manage
                      ? <Button variant="secondary" aria-label={`Connect ${c.name}`} onClick={() => setAdding({ connector: c })}>Connect</Button>
                      : <Badge tone={AVAILABLE[c.status].tone}>{AVAILABLE[c.status].label}</Badge>}
                  </li>
                ))}
              </ul>
            </Card>
            {adding && <Connect connector={adding.connector} again={adding.again} onClose={() => setAdding(undefined)} />}
          </div>
        );
      }}
    </QueryState>
  );
}

function Connected({ item, connector, manage, onAgain }: { item: Integration; connector?: Connector; manage: boolean; onAgain: (connector: Connector) => void }) {
  const { workspace } = useWorkspace();
  const [dialog, setDialog] = useState<"edit" | "log" | "disconnect">();
  const [tested, setTested] = useState<IntegrationTest>();
  const path = { params: { path: { workspace_id: workspace.id, integration_id: item.id } } };
  const refresh = workspaceKey(workspace.id);
  const test = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/integrations/{integration_id}/test", path)),
    message: (done) => (done.working ? "The test worked" : "The test didn't work"), refresh, onDone: setTested,
  });
  const disconnect = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/integrations/{integration_id}/disconnect", path)),
    message: "Disconnected. The saved sign-in was deleted.", refresh, onDone: () => setDialog(undefined),
  });
  const when = (label: string, at: string | null) => at && `${label} ${formatDateTime(at, workspace.timezone)}`;
  const sends = connector?.sends_email;
  const readers = sends ? "Sends notifications by email, if chosen under Notifications" : item.agents.length > 0 ? `Used by ${item.agents.map((a) => a.name).join(", ")}` : "No AI employee uses it";
  return (
    <li className="space-y-2 px-4 py-4 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0"><h3 className="font-medium wrap-break-word">{item.name}</h3><p className="text-muted wrap-break-word">{connector?.name} · {item.account} · connected by {item.connected_by_name}</p></div>
        <div className="flex flex-wrap gap-2">
          {item.simulated && <Badge tone="warn">Simulated</Badge>}
          {!item.enabled && <Badge>Switched off</Badge>}
          <Badge tone={STATUS[item.status].tone}>{STATUS[item.status].label}</Badge>
        </div>
      </div>
      <p className="text-muted wrap-break-word">{[readers, sends ? "" : item.audience === "mine" ? "only in work for the person who connected it" : "in work for anyone in the company", when("tested", item.tested_at), when("last used", item.last_used_at)].filter(Boolean).join(" · ")}</p>
      {item.last_error && <Notice tone="error">{item.last_error}</Notice>}
      {test.error && <Notice tone="error">{test.error.message}</Notice>}
      {tested?.working && (
        <div role="status" className="bg-sunken rounded-lg p-3">
          <p className="font-medium">{tested.message}</p>
          <ul className="mt-1 space-y-1">{tested.sample.map((row, i) => <li key={i} className="wrap-break-word">{Object.values(row).filter(Boolean).join(" · ")}</li>)}</ul>
        </div>
      )}
      {manage && (
        <div className="-ml-4 flex flex-wrap">
          {(item.is_mine || item.audience === "company") && <Button variant="quiet" aria-label={`Test ${item.name}`} title={sends ? "Sends a real email to you" : undefined} busy={test.isPending} onClick={() => { setTested(undefined); test.mutate(); }}>Test</Button>}
          <Button variant="quiet" aria-label={`Change ${item.name}`} onClick={() => setDialog("edit")}>Change</Button>
          <Button variant="quiet" aria-label={`Log of ${item.name}`} onClick={() => setDialog("log")}>Log</Button>
          {item.status === "error" && connector?.sign_in === "oauth" && <Button variant="quiet" onClick={() => onAgain(connector)}>Sign in again</Button>}
          <Button variant="quiet" aria-label={`Disconnect ${item.name}`} onClick={() => setDialog("disconnect")}>Disconnect</Button>
        </div>
      )}
      {dialog === "edit" && <Change item={item} sends={sends} onClose={() => setDialog(undefined)} />}
      {dialog === "log" && <Log item={item} onClose={() => setDialog(undefined)} />}
      {dialog === "disconnect" && (
        <FormDialog title={`Disconnect ${item.name}?`} submit="Disconnect" tone="danger" saving={disconnect} onSubmit={() => disconnect.mutate()} onClose={() => setDialog(undefined)}>
          <p className="text-sm">Imboni deletes the saved sign-in, and AI employees can&apos;t use the service any more.</p>
        </FormDialog>
      )}
    </li>
  );
}

function Connect({ connector, again, onClose }: { connector: Connector; again?: Integration; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const path = { params: { path: { workspace_id: workspace.id, connector: connector.code } } };
  const save = useSave({
    save: async (values: FormValues) => {
      const name = values.text("name");
      if (connector.sign_in === "oauth") {
        const { url } = await unwrap(api.POST("/v1/workspaces/{workspace_id}/integrations/connectors/{connector}/sign-in", { ...path, body: { name, integration_id: again?.id } }));
        window.location.assign(url);
        return;
      }
      await unwrap(api.POST("/v1/workspaces/{workspace_id}/integrations/connectors/{connector}/key", {
        ...path, body: { name, values: Object.fromEntries(connector.fields.map((f) => [f.code, values.text(f.code)])) },
      }));
    },
    message: connector.sign_in === "oauth" ? `Going to ${connector.name}` : `${connector.name} accepted the key. Test it now.`,
    refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title={`Connect ${connector.name}`} submit={connector.sign_in === "oauth" ? `Sign in at ${connector.name}` : "Connect"} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <Notice>{connector.access}</Notice>
      <TextField label="Name in Imboni" name="name" defaultValue={again?.name ?? connector.name} minLength={2} maxLength={80} required />
      {connector.fields.map((f) => <TextField key={f.code} label={f.label} name={f.code} hint={f.help} type={f.secret ? "password" : "text"} autoComplete="off" maxLength={2000} required={f.required} />)}
      {connector.scopes.length > 0 && <p className="text-muted text-sm wrap-break-word">Asked for at {connector.name}: {connector.scopes.join(", ")}</p>}
    </FormDialog>
  );
}

function Change({ item, sends, onClose }: { item: Integration; sends?: boolean; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const agents = useAgentOptions({ current: item.agents });
  const save = useSave({
    save: (form: FormData) => unwrap(api.PATCH("/v1/workspaces/{workspace_id}/integrations/{integration_id}", {
      params: { path: { workspace_id: workspace.id, integration_id: item.id } },
      body: { name: String(form.get("name")).trim(), enabled: form.has("enabled"), audience: item.is_mine ? (form.get("audience") as Integration["audience"]) : item.audience, agent_ids: form.getAll("agent_ids").map(String) },
    })),
    message: "Connection saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  const chosen = new Set(item.agents.map((a) => a.id));
  return (
    <FormDialog title={`Change ${item.name}`} submit="Save connection" saving={save} onSubmit={(_, form) => save.mutate(form)} onClose={onClose}>
      <TextField label="Name in Imboni" name="name" defaultValue={item.name} minLength={2} maxLength={80} required />
      <Checkbox label="Switched on" name="enabled" defaultChecked={item.enabled} />
      <SelectField
        label={sends ? "Who may choose it?" : "For whose work?"} name="audience" defaultValue={item.audience} disabled={!item.is_mine}
        options={sends ? [{ value: "mine", label: "Only me" }, { value: "company", label: "Everyone who looks after integrations" }] : [{ value: "mine", label: "Only work I ask for" }, { value: "company", label: "Work anyone in the company asks for" }]}
        hint={item.is_mine ? sends ? "To send the company's notifications with it" : "Whoever asks for the work can see what is found" : "Only the person whose account it is can change this"}
      />
      {!sends && <fieldset className="max-h-72 overflow-y-auto">
        <legend className="text-sm font-medium">AI employees that may read from it</legend>
        <p className="text-muted text-sm">They also need the tool &ldquo;Read outside services&rdquo; in their profile.</p>
        {agents.map((a) => <Checkbox key={a.value} label={a.label} name="agent_ids" value={a.value} defaultChecked={chosen.has(a.value)} />)}
      </fieldset>}
    </FormDialog>
  );
}

function Log({ item, onClose }: { item: Integration; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const events = useQuery(integrationEventsQuery(workspace.id, item.id));
  return (
    <FormDialog title={`Log of ${item.name}`} saving={{ isPending: false, error: null }} onSubmit={() => {}} onClose={onClose}>
      <QueryState query={events}>
        {(data) => (
          <ul className="divide-line max-h-96 divide-y overflow-y-auto text-sm" tabIndex={0} aria-label="Latest events">
            {data.map((e) => (
              <li key={e.id} className="py-2">
                <p className="wrap-break-word">{e.message} {!e.succeeded && <Badge tone="bad">Failed</Badge>}</p>
                <p className="text-muted wrap-break-word">{e.actor}, {formatDateTime(e.created_at, workspace.timezone)}</p>
              </li>
            ))}
          </ul>
        )}
      </QueryState>
    </FormDialog>
  );
}
