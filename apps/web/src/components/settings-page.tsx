"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Card, Notice, PageHeader } from "@/components/ui/feedback";
import { TextField } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import WorkspaceFields from "@/components/workspace-fields";
import { api, unwrap } from "@/lib/api/client";
import { membersQuery, workspaceKey } from "@/lib/api/queries";
import { WEEKDAYS } from "@/lib/labels";

export function SettingsPage() {
  return (
    <>
      <PageHeader title="Settings" />
      <div className="max-w-2xl space-y-6">
        <CompanySettings />
        <Profile />
        <Leave />
      </div>
    </>
  );
}

function CompanySettings() {
  const { workspace, can } = useWorkspace();
  const queryClient = useQueryClient();
  const toast = useToast();
  const editable = can("workspace.update");
  const [error, setError] = useState("");
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const text = (key: string) => String(form.get(key));
      return unwrap(api.PUT("/v1/workspaces/{workspace_id}", {
        params: { path: { workspace_id: workspace.id } },
        body: {
          name: text("name"), country: text("country"), currency: text("currency"), timezone: text("timezone"),
          working_days: form.getAll("working_days").map(Number), work_start: text("work_start"), work_end: text("work_end"),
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
      {!editable && <p className="text-muted mt-1 text-sm">Only owners and admins can change these.</p>}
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
  const { workspace, me } = useWorkspace();
  const [confirming, setConfirming] = useState(false);
  const own = useQuery(membersQuery(workspace.id, { q: me.email, page_size: 100 }));
  const memberId = own.data?.items.find((member) => member.user_id === me.id)?.id;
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
      <Button variant="danger" className="mt-4" disabled={!memberId} onClick={() => setConfirming(true)}>Leave…</Button>
      {confirming && memberId && (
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
