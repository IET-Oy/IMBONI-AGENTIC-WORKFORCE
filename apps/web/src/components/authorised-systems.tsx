"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { GovernanceSection } from "@/components/governance-section";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDay, today } from "@ui/format";
import { QueryState } from "@ui/query-state";
import { useSave, type FormValues } from "@ui/use-save";
import { api, unwrap, type AuthorisedSystem } from "@/lib/api/client";
import { authorisedSystemsQuery, workspaceKey } from "@/lib/api/queries";

const KINDS: Record<AuthorisedSystem["kind"], string> = {
  website: "Website", application: "Application", server: "Server", network: "Network", cloud: "Cloud service", devices: "Computers and phones", other: "Something else",
};
const STATUS = { valid: { label: "Authorised", tone: "good" }, expired: { label: "Time is over", tone: "warn" }, withdrawn: { label: "Withdrawn", tone: "neutral" } } as const;

export function AuthorisedSystems() {
  const { workspace, can, open } = useWorkspace();
  const systems = useQuery(authorisedSystemsQuery(workspace.id));
  const [adding, setAdding] = useState(false);
  const [ending, setEnding] = useState<AuthorisedSystem>();
  const manage = can("governance.manage") && open;
  return (
    <GovernanceSection
      title="Systems for security work" about="AI employees may look only at systems listed here, and propose security changes only for these. Any change still needs a person's approval."
      action={manage && <Button onClick={() => setAdding(true)}><Plus aria-hidden className="size-4" /> Authorise a system</Button>}
    >
      <QueryState query={systems}>
        {(data) => data.length === 0 ? <p className="text-muted p-4 text-sm sm:p-5">No system is authorised, so no security work is possible.</p> : (
          <ul className="divide-line divide-y text-sm">
            {data.map((system) => (
              <li key={system.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-5">
                <div className="min-w-0 flex-1 basis-60">
                  <p className="font-medium wrap-break-word">{system.name}</p>
                  <p className="wrap-break-word">{system.scope}</p>
                  <p className="text-muted wrap-break-word">{[KINDS[system.kind], system.address, `until ${formatDay(system.valid_until)}`, system.authorised_by_name].filter(Boolean).join(" · ")}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={STATUS[system.status].tone}>{STATUS[system.status].label}</Badge>
                  {manage && system.status === "valid" && <Button variant="quiet" aria-label={`Withdraw ${system.name}`} onClick={() => setEnding(system)}>Withdraw</Button>}
                </div>
              </li>
            ))}
          </ul>
        )}
      </QueryState>
      {adding && <AuthoriseDialog onClose={() => setAdding(false)} />}
      {ending && <WithdrawDialog system={ending} onClose={() => setEnding(undefined)} />}
    </GovernanceSection>
  );
}

function AuthoriseDialog({ onClose }: { onClose: () => void }) {
  const { workspace } = useWorkspace();
  const [kind, setKind] = useState<AuthorisedSystem["kind"]>("website");
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/workspaces/{workspace_id}/governance/systems", {
      params: { path: { workspace_id: workspace.id } },
      body: { name: values.text("name"), kind, address: values.text("address"), scope: values.text("scope"), valid_until: values.text("valid_until"), confirmed: true as const },
    })),
    message: "System authorised", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Authorise a system" submit="Authorise" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="Name" name="name" minLength={2} maxLength={120} required />
      <SelectField label="Kind" options={Object.entries(KINDS).map(([value, label]) => ({ value, label }))} value={kind} onChange={(e) => setKind(e.target.value as AuthorisedSystem["kind"])} hint={kind === "website" ? "Imboni opens its first page like any visitor. It never attacks or changes anything." : "Imboni can't look at this by itself. It works from the reports and files you provide."} />
      <TextField label={kind === "website" ? "Address" : "Address (optional)"} name="address" type={kind === "website" ? "url" : "text"} placeholder={kind === "website" ? "https://" : undefined} maxLength={500} required={kind === "website"} />
      <TextArea label="What may be done" name="scope" minLength={3} maxLength={1000} rows={2} required />
      <TextField label="Until" name="valid_until" type="date" defaultValue={today(workspace.timezone, 90)} min={today(workspace.timezone)} max={today(workspace.timezone, 365)} required hint="At most a year. Then someone has to decide again." />
      <Checkbox label="The company owns this system, or its owner agreed" name="confirmed" required />
    </FormDialog>
  );
}

function WithdrawDialog({ system, onClose }: { system: AuthorisedSystem; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/governance/systems/{system_id}/withdraw", { params: { path: { workspace_id: workspace.id, system_id: system.id } } })),
    message: "Authorisation withdrawn", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Withdraw the authorisation?" submit="Withdraw" tone="danger" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm wrap-break-word">AI employees may not look at “{system.name}” from now on. Approved security changes for it that haven&apos;t been carried out are refused.</p>
    </FormDialog>
  );
}
