"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Dialog } from "@ui/dialog";
import { Badge, Card, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useToast } from "@ui/toast";
import { TwoStepCard } from "@ui/two-step";
import { useSave } from "@ui/use-save";
import { Holidays } from "@/components/holidays";
import WorkspaceFields from "@/components/workspace-fields";
import { supabase } from "@ui/supabase";
import { api, unwrap } from "@/lib/api/client";
import { supportQuery, workspaceKey } from "@/lib/api/queries";
import { WEEKDAYS } from "@/lib/labels";

export function SettingsPage() {
  return (
    <>
      <PageHeader title="Settings" />
      <div className="max-w-2xl space-y-6">
        <CompanySettings />
        <Holidays />
        <Profile />
        <SignIn />
        <SupportRequests />
        <Leave />
        <CloseAccount />
        <DeactivateCompany />
      </div>
    </>
  );
}

/** Everyone decides for themselves, unless an owner asks it of the whole company. */
function SignIn() {
  const { workspace, can, open } = useWorkspace();
  const owner = can("workspace.deactivate"); // Only owners have it.
  const asked = workspace.require_two_step;
  const save = useSave({
    save: (require_two_step: boolean) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/sign-in-rules", { params: { path: { workspace_id: workspace.id } }, body: { require_two_step } })),
    message: (saved) => (saved.require_two_step ? "Everyone now needs a second step" : "The second step is now each person's choice"),
    refresh: workspaceKey(workspace.id),
  });
  return (
    <>
      <TwoStepCard onAdded={() => save.reset()} required={asked ? `${workspace.name} asks everyone for it, so you will have to set it up again to open it.` : undefined} />
      {(owner || asked) && (
        <Card className="p-5">
          <h2 className="text-lg font-semibold">How people sign in</h2>
          {save.error && <div className="mt-3"><Notice tone="error">{save.error.message}</Notice></div>}
          {owner ? (
            <Checkbox label="Everyone needs two-step sign-in" checked={save.isPending ? save.variables : asked} disabled={!open || save.isPending} onChange={(event) => save.mutate(event.target.checked)}
              hint={`Who doesn't have it yet sets it up the next time they open ${workspace.name}.`} />
          ) : <p className="mt-1 text-sm">{workspace.name} asks everyone to sign in with a second step.</p>}
        </Card>
      )}
    </>
  );
}

/** Imboni's support sees nothing until an owner allows it. */
function SupportRequests() {
  const { workspace, can, open } = useWorkspace();
  const allowed = can("billing.manage");
  const requests = useQuery({ ...supportQuery(workspace.id), enabled: allowed });
  const owner = can("workspace.deactivate"); // Only owners have it.
  const [answering, setAnswering] = useState<string>();
  const decide = useSave({
    save: ({ id, ...body }: { id: string; decision: "approve" | "decline" | "end"; hours?: 1 | 8 | 24 | 72 }) =>
      unwrap(api.PUT("/v1/workspaces/{workspace_id}/support-access/{access_id}", { params: { path: { workspace_id: workspace.id, access_id: id } }, body: { hours: 24, ...body } })),
    message: (_, { decision }) => ({ approve: "Access given", decline: "Request refused", end: "Access ended" })[decision],
    refresh: workspaceKey(workspace.id), onDone: () => setAnswering(undefined),
  });
  if (!allowed) return null;
  return (
    <Card className="p-5">
      <h2 className="text-lg font-semibold">Help from Imboni</h2>
      <p className="text-muted mt-1 text-sm">Imboni can&apos;t see your content. If something fails, its support can ask to see <em>the names of failed work and what went wrong</em>, for a limited time. Each look is in your audit log.</p>
      <QueryState query={requests}>
        {(data) => data.length === 0 ? <p className="mt-4 text-sm">Nobody has asked.</p> : (
          <ul className="divide-line mt-3 divide-y text-sm">
            {data.map((item) => (
              <li key={item.id} className="space-y-2 py-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="font-semibold wrap-break-word">{item.staff_label}</p>
                  <Badge tone={item.is_open ? "good" : item.status === "requested" ? "warn" : "neutral"}>{item.is_open ? "Can look now" : item.status === "requested" ? "Waiting for an owner" : item.status === "declined" ? "Refused" : "Over"}</Badge>
                </div>
                <p className="wrap-break-word">{item.reason}</p>
                <p className="text-muted italic">{item.is_open ? `Until ${formatDateTime(item.expires_at!, workspace.timezone)}` : `Asked ${formatDateTime(item.created_at, workspace.timezone)}`}</p>
                {owner && open && item.status === "requested" && <Button variant="secondary" onClick={() => setAnswering(item.id)}>Answer…</Button>}
                {owner && item.is_open && <Button variant="danger" busy={decide.isPending} onClick={() => decide.mutate({ id: item.id, decision: "end" })}>End access</Button>}
              </li>
            ))}
          </ul>
        )}
      </QueryState>
      {answering && (
        <FormDialog title="Let Imboni support look?" submit="Allow" saving={decide} onClose={() => setAnswering(undefined)}
          onSubmit={(values) => decide.mutate({ id: answering, decision: "approve", hours: values.number("hours") as 1 | 8 | 24 | 72 })}>
          <SelectField label="For how long" name="hours" defaultValue="24" options={[["1", "1 hour"], ["8", "8 hours"], ["24", "1 day"], ["72", "3 days"]].map(([value, label]) => ({ value: value!, label: label! }))} />
          <Button variant="danger" onClick={() => decide.mutate({ id: answering, decision: "decline" })}>Refuse</Button>
        </FormDialog>
      )}
    </Card>
  );
}

function CompanySettings() {
  const { workspace, can, open } = useWorkspace();
  const queryClient = useQueryClient();
  const toast = useToast();
  const editable = can("workspace.update") && open;
  const [error, setError] = useState("");
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const text = (key: string) => String(form.get(key));
      return unwrap(api.PUT("/v1/workspaces/{workspace_id}", {
        params: { path: { workspace_id: workspace.id } },
        body: {
          name: text("name"), country: text("country"), currency: text("currency"), timezone: text("timezone"),
          working_days: form.getAll("working_days").map(Number), work_start: text("work_start"), work_end: text("work_end"),
          escalate_after_days: Number(text("escalate_after_days")),
          legal_name: text("legal_name"), registration_number: text("registration_number"), industry: text("industry"),
          website: text("website"), about: text("about"),
        },
      }));
    },
    onSuccess: async () => {
      toast("Company settings saved");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: workspaceKey(workspace.id) }),
        queryClient.invalidateQueries({ queryKey: ["me"] }),
      ]);
    },
  });
  return (
    <Card className="p-5">
      <h2 className="text-lg font-semibold">Company</h2>
      {!editable && <p className="text-muted mt-1 text-sm">You can see these, but not change them.</p>}
      <form
        className="mt-5"
        onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          const problem = !form.getAll("working_days").length ? "Choose at least one working day." : "";
          setError(problem);
          if (!problem) save.mutate(form);
        }}
      >
        <fieldset disabled={!editable} className="space-y-5">
          <legend className="sr-only">Company settings</legend>
          {(error || save.error) && <Notice tone="error">{error || save.error?.message}</Notice>}
          <WorkspaceFields values={workspace} />
          <TextField label="Legal name" name="legal_name" defaultValue={workspace.legal_name} maxLength={200} />
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField label="Registration number" name="registration_number" defaultValue={workspace.registration_number} maxLength={60} />
            <TextField label="Industry" name="industry" defaultValue={workspace.industry} maxLength={100} />
          </div>
          <TextField label="Website" name="website" type="url" placeholder="https://" defaultValue={workspace.website} maxLength={200} />
          <TextArea label="About the company" name="about" defaultValue={workspace.about} maxLength={2000} />
          <fieldset>
            <legend className="mb-1.5 text-sm font-medium">Working days</legend>
            <div className="flex flex-wrap gap-2">
              {WEEKDAYS.map((day, index) => (
                <label key={day} className="border-control has-checked:border-brand has-checked:bg-brand-soft has-checked:text-brand has-focus-visible:outline-brand flex min-h-11 min-w-14 items-center justify-center rounded-lg border px-3 text-sm font-medium has-focus-visible:outline-2 has-focus-visible:outline-offset-2">
                  <input type="checkbox" name="working_days" value={index + 1} defaultChecked={workspace.working_days.includes(index + 1)} className="sr-only" />
                  {day}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="grid grid-cols-2 gap-4">
            <TextField label="Day starts" name="work_start" type="time" defaultValue={workspace.work_start.slice(0, 5)} required />
            <TextField label="Day ends" name="work_end" type="time" defaultValue={workspace.work_end.slice(0, 5)} required />
          </div>
          <TextField
            label="Pass on overdue tasks after (days)" name="escalate_after_days" type="number" min={0} max={60} defaultValue={workspace.escalate_after_days} required
            hint="When a task is this many days late, the department's manager is told, or the owners. 0 means never."
          />
          {editable && <Button type="submit" busy={save.isPending}>Save company settings</Button>}
        </fieldset>
      </form>
    </Card>
  );
}

function Profile() {
  const { me } = useWorkspace();
  const queryClient = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: (full_name: string) => unwrap(api.PATCH("/v1/me", { body: { full_name } })),
    onSuccess: async () => {
      toast("Your name was saved");
      await queryClient.invalidateQueries();
    },
  });
  return (
    <Card className="p-5">
      <h2 className="text-lg font-semibold">Your profile</h2>
      <p className="text-muted mt-1 text-sm wrap-break-word">{me.email}</p>
      <form className="mt-5 space-y-5" onSubmit={(event) => {
        event.preventDefault();
        save.mutate(String(new FormData(event.currentTarget).get("full_name")));
      }}>
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <TextField label="Full name" name="full_name" autoComplete="name" defaultValue={me.full_name} maxLength={120} required />
        <Button type="submit" busy={save.isPending}>Save your name</Button>
      </form>
    </Card>
  );
}

function Leave() {
  const { workspace, open } = useWorkspace();
  const [confirming, setConfirming] = useState(false);
  const memberId = workspace.my_member_id;
  const leave = useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE("/v1/workspaces/{workspace_id}/members/{member_id}", {
        params: { path: { workspace_id: workspace.id, member_id: id } },
      })),
    onSuccess: () => window.location.assign("/"),
  });
  return (
    <Card className="p-5">
      <h2 className="text-lg font-semibold">Leave this workspace</h2>
      <p className="text-muted mt-1 text-sm">You&apos;ll need a new invitation to come back.</p>
      <Button variant="danger" className="mt-4" disabled={!open} onClick={() => setConfirming(true)}>Leave…</Button>
      {confirming && (
        <Dialog title={`Leave ${workspace.name}?`} onClose={() => setConfirming(false)}>
          <div className="space-y-5">
            {leave.error && <Notice tone="error">{leave.error.message}</Notice>}
            <p className="text-sm">You lose access immediately.</p>
            <div className="flex flex-wrap justify-end gap-3">
              <Button variant="secondary" onClick={() => setConfirming(false)}>Stay</Button>
              <Button variant="danger" busy={leave.isPending} onClick={() => leave.mutate(memberId)}>Leave</Button>
            </div>
          </div>
        </Dialog>
      )}
    </Card>
  );
}

function CloseAccount() {
  const [confirming, setConfirming] = useState(false);
  const close = useMutation({
    mutationFn: () => unwrap(api.POST("/v1/me/deactivate")),
    onSuccess: async () => {
      await supabase().auth.signOut({ scope: "local" });
      window.location.assign("/login");
    },
  });
  return (
    <Card className="p-5">
      <h2 className="text-lg font-semibold">Close your account</h2>
      <p className="text-muted mt-1 text-sm">You lose access to every company you belong to. What you did stays in their records.</p>
      <Button variant="danger" className="mt-4" onClick={() => setConfirming(true)}>Close account…</Button>
      {confirming && (
        <FormDialog title="Close your account?" submit="Close account" tone="danger" saving={close} onSubmit={() => close.mutate()} onClose={() => setConfirming(false)}>
          <p className="text-sm">You&apos;ll be signed out now. Only Imboni can reopen the account.</p>
        </FormDialog>
      )}
    </Card>
  );
}

function DeactivateCompany() {
  const { workspace, can, open } = useWorkspace();
  const [confirming, setConfirming] = useState(false);
  const deactivate = useMutation({
    mutationFn: (company_name: string) =>
      unwrap(api.POST("/v1/workspaces/{workspace_id}/deactivate", { params: { path: { workspace_id: workspace.id } }, body: { company_name } })),
    onSuccess: () => window.location.assign(`/w/${workspace.id}`),
  });
  if (!can("workspace.deactivate") || !open) return null;
  return (
    <Card className="p-5">
      <h2 className="text-lg font-semibold">Deactivate this company</h2>
      <p className="text-muted mt-1 text-sm">Everything becomes read-only for everyone. Nothing is deleted.</p>
      <Button variant="danger" className="mt-4" onClick={() => setConfirming(true)}>Deactivate company…</Button>
      {confirming && (
        <FormDialog title={`Deactivate ${workspace.name}?`} submit="Deactivate" tone="danger" saving={deactivate} onSubmit={(values) => deactivate.mutate(values.text("company_name"))} onClose={() => setConfirming(false)}>
          <p className="text-sm">Only Imboni can reopen it.</p>
          <TextField label={`Type “${workspace.name}” to confirm`} name="company_name" autoComplete="off" required />
        </FormDialog>
      )}
    </Card>
  );
}
