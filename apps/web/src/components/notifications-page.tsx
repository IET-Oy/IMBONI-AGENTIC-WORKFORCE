"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { NewsList, useReadAll } from "@/components/notifications";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextField } from "@ui/field";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { Segmented } from "@ui/segmented";
import { formatDateTime } from "@ui/time";
import { formValues, useSave } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type NewsPreferences, type NewsSettings } from "@/lib/api/client";
import { allNotificationsQuery, newsEmailsQuery, newsPreferencesQuery, newsSettingsQuery, workspaceKey } from "@/lib/api/queries";
import { CATEGORIES, EMAIL_WHEN } from "@/lib/schedules";

const TABS = [["news", "News"], ["mine", "My choices"], ["company", "Company"]] as const;
const EMAIL_LOOK = {
  waiting: { label: "Waiting", tone: "neutral" }, sending: { label: "Being sent", tone: "warn" }, sent: { label: "Sent", tone: "good" }, failed: { label: "Not sent", tone: "bad" },
  skipped: { label: "Not needed any more", tone: "neutral" }, unknown: { label: "Not known", tone: "warn" },
} as const;

export function NotificationsPage() {
  const { can } = useWorkspace();
  const url = useUrlState();
  const tabs = can("workspace.update") ? TABS : TABS.slice(0, 2);
  const tab = tabs.find(([key]) => key === url.get("tab"))?.[0] ?? "news";
  return (
    <>
      <PageHeader title="Notifications" description="What you hear about, and how." />
      <div><Segmented label="Part" value={tab} options={tabs} onChange={(next) => url.set({ tab: next === "news" ? "" : next })} /></div>
      {tab === "news" ? <News /> : tab === "mine" ? <Mine /> : <Company />}
    </>
  );
}

function News() {
  const { workspace } = useWorkspace();
  const news = useQuery(allNotificationsQuery(workspace.id));
  const read = useReadAll();
  return (
    <Card className="max-w-3xl p-4">
      <QueryState query={news}>
        {(data) => data.items.length === 0 ? <EmptyState title="Nothing yet">You hear here when a task, a workflow or AI work needs you.</EmptyState> : (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold">{data.unread ? `${data.unread} unread` : "All read"}</h2>
              {data.unread > 0 && <Button variant="secondary" busy={read.isPending} onClick={() => read.mutate()}>Mark all as read</Button>}
            </div>
            <NewsList items={data.items} />
            {data.items.length === 100 && <p className="text-muted mt-3 text-sm italic">The newest 100.</p>}
          </>
        )}
      </QueryState>
    </Card>
  );
}

function Mine() {
  const { workspace } = useWorkspace();
  const preferences = useQuery(newsPreferencesQuery(workspace.id));
  return <QueryState query={preferences}>{(data) => <MyChoices key={JSON.stringify(data)} data={data} />}</QueryState>;
}

function MyChoices({ data }: { data: NewsPreferences }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (form: FormData) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/notifications/preferences", {
      params: { path: { workspace_id: workspace.id } },
      body: { choices: data.choices.filter((c) => !c.locked).map(({ category }) => ({ category, in_app: form.has(`${category}-app`), email: form.get(`${category}-email`) as "now" })) },
    })),
    message: "Your choices are saved", refresh: workspaceKey(workspace.id),
  });
  return (
    <Card className="max-w-3xl p-5">
      <h2 className="text-lg font-semibold">How you hear about things</h2>
      <p className="text-muted mt-1 text-sm">{data.email_works ? <>A daily summary comes at {data.daily_at.slice(0, 5)}. What you read here first is <em>not sent</em>.</> : "Your company has no email connected, so for now everything stays in Imboni. Your choices count as soon as it has."}</p>
      <form className="mt-4 space-y-4" onSubmit={(event) => { event.preventDefault(); save.mutate(new FormData(event.currentTarget)); }}>
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <ul className="divide-line divide-y">
          {data.choices.map((c) => (
            <li key={c.category} className="grid gap-x-6 gap-y-2 py-4 sm:grid-cols-[1fr_14rem]">
              <div>
                <h3 className="font-semibold">{CATEGORIES[c.category].label} {c.locked && <Badge>Set by your company</Badge>}</h3>
                <p className="text-muted text-sm">{CATEGORIES[c.category].help}</p>
              </div>
              <div>
                <Checkbox label="In Imboni" aria-label={`${CATEGORIES[c.category].label} in Imboni`} name={`${c.category}-app`} defaultChecked={c.in_app} disabled={c.locked} />
                <SelectField label="By email" aria-label={`${CATEGORIES[c.category].label} by email`} name={`${c.category}-email`} options={EMAIL_WHEN} defaultValue={c.email} disabled={c.locked} />
              </div>
            </li>
          ))}
        </ul>
        <Button type="submit" busy={save.isPending}>Save my choices</Button>
      </form>
    </Card>
  );
}

function Company() {
  const { workspace } = useWorkspace();
  const settings = useQuery(newsSettingsQuery(workspace.id));
  return (
    <div className="max-w-3xl space-y-6">
      <QueryState query={settings}>{(data) => <CompanyRules key={JSON.stringify(data)} data={data} />}</QueryState>
      <Emails />
    </div>
  );
}

function CompanyRules({ data }: { data: NewsSettings }) {
  const { workspace, open } = useWorkspace();
  const save = useSave({
    save: (form: FormData) => {
      const values = formValues(form);
      return unwrap(api.PUT("/v1/workspaces/{workspace_id}/notifications/settings", {
        params: { path: { workspace_id: workspace.id } },
        body: {
          email_enabled: values.checked("email_enabled"), connection_id: values.id("connection_id"), daily_at: values.text("daily_at"),
          policies: data.policies.map(({ category }) => ({ category, email: values.text(`${category}-email`) as "now", required: values.checked(`${category}-required`) })),
        },
      }));
    },
    message: "Settings saved", refresh: workspaceKey(workspace.id),
  });
  return (
    <Card className="p-5">
      <h2 className="text-lg font-semibold">Email for the whole company</h2>
      {data.simulated && <div className="mt-3"><Notice tone="warn">Simulated: a stand-in for testing takes the emails. Nobody receives them.</Notice></div>}
      <form className="mt-4 space-y-5" onSubmit={(event) => { event.preventDefault(); save.mutate(new FormData(event.currentTarget)); }}>
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <fieldset disabled={!open} className="min-w-0 space-y-5">
          <legend className="sr-only">Email for the whole company</legend>
          {data.connections.length === 0 ? <Notice>No email service is connected, so nothing is sent by email. Connect Gmail, Outlook or Resend for sending under <Link href={`/w/${workspace.id}/integrations`} className="font-semibold underline underline-offset-4">Integrations</Link> and test it there.</Notice> : (
            <>
              <Checkbox label="Send notifications by email" name="email_enabled" defaultChecked={data.email_enabled} hint="The email names what happened and has a link. Details stay in Imboni." />
              <SelectField label="Sent through" name="connection_id" placeholder="Choose" defaultValue={data.connection_id ?? ""} options={data.connections.map((c) => ({ value: c.id, label: `${c.name}, ${c.account}${c.works ? "" : " (not tested)"}` }))} />
            </>
          )}
          <TextField label="Daily summary at" name="daily_at" type="time" defaultValue={data.daily_at.slice(0, 5)} required hint={`In the time of ${workspace.timezone.replaceAll("_", " ")}`} />
          <div>
            <h3 className="font-semibold">Rules</h3>
            <p className="text-muted text-sm">Where people haven&apos;t chosen themselves. &ldquo;For everyone&rdquo; takes the choice away.</p>
            <ul className="divide-line divide-y">
              {data.policies.map((p) => (
                <li key={p.category} className="grid items-end gap-x-6 gap-y-1 py-3 sm:grid-cols-2">
                  <SelectField label={`${CATEGORIES[p.category].label} by email`} name={`${p.category}-email`} options={EMAIL_WHEN} defaultValue={p.email} />
                  <Checkbox label="For everyone" aria-label={`${CATEGORIES[p.category].label} for everyone`} name={`${p.category}-required`} defaultChecked={p.required} />
                </li>
              ))}
            </ul>
          </div>
          <Button type="submit" busy={save.isPending}>Save settings</Button>
        </fieldset>
      </form>
    </Card>
  );
}

function Emails() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const emails = useQuery(newsEmailsQuery(workspace.id, { page: url.page, page_size: 20 }));
  return (
    <Card>
      <div className="px-4 pt-4"><h2 className="font-semibold">Emails</h2><p className="text-muted text-sm">&ldquo;Sent&rdquo; means that the email service took it, not that someone has read it.</p></div>
      <QueryState query={emails}>
        {(data) => data.items.length === 0 ? <EmptyState title="No emails yet" /> : (
          <>
            <ul className="divide-line mt-2 divide-y">
              {data.items.map((mail) => (
                <li key={mail.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
                  <div className="min-w-0 flex-1 basis-60">
                    <p className="font-medium wrap-break-word">{mail.category ? CATEGORIES[mail.category].label : "Daily summary"} for {mail.person}</p>
                    <p className="text-muted">{formatDateTime(mail.sent_at ?? mail.created_at, workspace.timezone)}{mail.attempts > 1 && ` · ${mail.attempts} tries`}</p>
                    {mail.error && <p className="text-bad wrap-break-word">{mail.error}</p>}
                  </div>
                  {mail.simulated && <Badge tone="warn">Simulated</Badge>}
                  <Badge tone={EMAIL_LOOK[mail.status].tone}>{EMAIL_LOOK[mail.status].label}</Badge>
                </li>
              ))}
            </ul>
            <Pagination page={url.page} pageSize={20} total={data.total} onChange={(page) => url.set({ page })} />
          </>
        )}
      </QueryState>
    </Card>
  );
}
