"use client";
import { useQuery } from "@tanstack/react-query";
import { MessageCircle } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { ActionDialog, SectionDialog, type AgentAction, type Section } from "@/components/agent-actions";
import { AVAILABILITY, StatusBadge, useCatalogue } from "@/components/agent-fields";
import { Memory } from "@/components/agent-memory";
import { ImproveDialog } from "@/components/agent-assistant";
import { AgentStudio } from "@/components/agent-studio";
import { MessageBody } from "@/components/messages";
import { PictureDialog, Portrait } from "@/components/portrait";
import { RunRow, TalkDialog } from "@/components/runs";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, EmptyState, Notice } from "@ui/feedback";
import { FormDialog } from "@ui/form-dialog";
import { formatDay } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { Segmented } from "@ui/segmented";
import { ACTION_TYPES } from "@/lib/governance";
import { kpiTarget } from "@/lib/performance";
import { formatDate, formatDateTime } from "@ui/time";
import { useSave } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { toProfile } from "@/lib/agent-profile";
import { api, unwrap, type Agent, type AgentVersion } from "@/lib/api/client";
import { agentMessagesQuery, agentQuery, agentVersionsQuery, agentWorkQuery, runsQuery, tasksQuery, workspaceKey } from "@/lib/api/queries";
import { describeValue, fieldName, words } from "@/lib/labels";

const VIEWS = [["profile", "Profile"], ["work", "Work"], ["memory", "Memory"], ["test", "Try it"], ["history", "History"]] as const;

export function AgentPage({ agentId }: { agentId: string }) {
  const { workspace } = useWorkspace();
  const agent = useQuery(agentQuery(workspace.id, agentId));
  return (
    <>
      <Link href={`/w/${workspace.id}/agents`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All AI employees</Link>
      <QueryState query={agent}>{(data) => <AgentView agent={data} />}</QueryState>
    </>
  );
}

function AgentView({ agent }: { agent: Agent }) {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [action, setAction] = useState<AgentAction | "picture" | "improve" | "talk">();
  const manage = can("agents.manage") && open;
  const views = VIEWS.filter(([key]) => key !== "test" || manage);
  const view = views.find(([key]) => key === url.get("view"))?.[0] ?? "profile";
  const act = (name: AgentAction, label: string, variant: "primary" | "secondary" | "danger" = "secondary") =>
    <Button variant={variant} onClick={() => setAction(name)}>{label}</Button>;
  return (
    <>
      <header className="glass-plate mb-4 flex flex-wrap items-center gap-5 rounded-xl p-5">
        <Portrait id={agent.portrait_id} name={agent.display_name} size="lg" />
        <div className="min-w-0 flex-1 basis-60">
          <h1 className="text-3xl wrap-break-word md:text-4xl">{agent.display_name}</h1>
          <p className="wrap-break-word">{agent.job_title}{agent.department_name && ` in ${agent.department_name}`}</p>
          <p className="text-muted mt-1 mb-2 text-sm wrap-break-word">
            #{agent.hashtag}{agent.previous_hashtags.length > 0 && `, before that ${agent.previous_hashtags.map((h) => `#${h}`).join(", ")}`}
          </p>
          <StatusBadge status={agent.status} />
        </div>
        {agent.status === "active" && can("executions.start") && open && <Button onClick={() => setAction("talk")}><MessageCircle aria-hidden className="size-4" /> Talk to {agent.display_name}</Button>}
      </header>
      {manage && (
        <div className="glass-plate mb-4 flex flex-wrap gap-2 rounded-xl p-3">
          {agent.status === "archived" ? act("inactive", "Bring back", "primary") : agent.status === "active" ? act("inactive", "Deactivate") : act("active", "Activate", "primary")}
          <Button variant="secondary" onClick={() => setAction("picture")}>{agent.portrait_id ? "Change picture" : "Add a picture"}</Button>
          {agent.status !== "archived" && <Button variant="secondary" onClick={() => setAction("improve")}>Improve with AI</Button>}
          {act("duplicate", "Duplicate")}
          <Link href={`/w/${workspace.id}/agents/new?like=${agent.id}`} className={buttonClass("secondary")}>Create a variation</Link>
          {act("template", "Save as template")}
          {agent.template_code && act("restore", "Restore default")}
          {agent.status !== "archived" && act("archived", "Archive", "danger")}
        </div>
      )}
      {agent.status === "draft" && agent.missing.length > 0 && (
        <div className="mb-6"><Notice tone="warn">Before you can activate {agent.display_name}, add {agent.missing.join(", ")}.</Notice></div>
      )}
      {agent.needs_review && agent.status !== "archived" && (
        <div className="mb-6"><Notice tone="warn">The assistant wrote part of this profile. Someone has to review it before {agent.display_name} can start working.</Notice></div>
      )}
      <Segmented label="View" value={view} options={views} onChange={(next) => url.set({ view: next === "profile" ? "" : next })} />
      {view === "profile" && <Profile agent={agent} manage={manage} />}
      {view === "work" && <Work agent={agent} />}
      {view === "memory" && <Memory agent={agent} manage={manage} />}
      {view === "test" && <AgentStudio profile={toProfile(agent)} />}
      {view === "history" && <History agent={agent} manage={manage} />}
      {action === "picture" && <PictureDialog agent={agent} onClose={() => setAction(undefined)} />}
      {action === "improve" && <ImproveDialog agent={agent} onClose={() => setAction(undefined)} />}
      {action === "talk" && <TalkDialog agent={agent} onClose={() => setAction(undefined)} />}
      {action && action !== "picture" && action !== "improve" && action !== "talk" && <ActionDialog agent={agent} action={action} onClose={() => setAction(undefined)} />}
    </>
  );
}

/** Label and value. An empty value says so instead of leaving a gap. */
export function Facts({ children }: { children: ReactNode }) {
  return <dl className="space-y-4 text-sm">{children}</dl>;
}
export function Fact({ label, children }: { label: string; children?: ReactNode }) {
  const empty = !children || (Array.isArray(children) && children.length === 0);
  return (
    <div className="min-w-0">
      <dt className="text-muted">{label}</dt>
      <dd className="mt-0.5 wrap-break-word whitespace-pre-line">{empty ? <span className="text-muted">Not set</span> : children}</dd>
    </div>
  );
}
/** Called as a function inside a Fact, so the Fact can tell when the list is empty. */
export const BulletList = ({ items }: { items: string[] }) =>
  items.length > 0 && <ul className="list-disc space-y-1 pl-5">{items.map((item) => <li key={item}>{item}</li>)}</ul>;

export function EditableCard({ title, onEdit, className = "", children }: { title: string; onEdit?: () => void; className?: string; children: ReactNode }) {
  return (
    <Card className={`p-4 sm:p-5 ${className}`}>
      <div className="mb-3 flex min-h-11 items-center justify-between gap-3">
        <h2 className="font-semibold">{title}</h2>
        {onEdit && <Button variant="quiet" aria-label={`Edit ${title}`} onClick={onEdit}>Edit</Button>}
      </div>
      {children}
    </Card>
  );
}

function Profile({ agent, manage }: { agent: Agent; manage: boolean }) {
  const { workspace } = useWorkspace();
  const catalogue = useCatalogue();
  const [editing, setEditing] = useState<Section>();
  const edit = (section: Section) => (manage ? () => setEditing(section) : undefined);
  const provider = catalogue?.providers.find((p) => p.code === agent.model_provider);
  const levelName = (code: string) => catalogue?.autonomy.find((a) => a.code === code)?.name ?? words(code);
  const toolName = (code: string) => catalogue?.tools.find((t) => t.code === code)?.name ?? code;
  const toolStatus = (code: string) => catalogue?.tools.find((t) => t.code === code)?.status ?? "unavailable";
  const links = (items: { id: string; name: string }[]) => items.length > 0 && (
    <span className="flex flex-wrap gap-x-3 gap-y-1">
      {items.map(({ id, name }) => <Link key={id} href={`/w/${workspace.id}/agents/${id}`} className="text-brand underline underline-offset-4">{name}</Link>)}
    </span>
  );
  return (
    <>
      <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
        <div className="grid min-w-0 gap-4">
          <EditableCard title="Role" onEdit={edit("role")}>
            <Facts>
              <Fact label="Biography">{agent.biography}</Fact>
              <Fact label="Job description">{agent.job_description}</Fact>
              <Fact label="Responsibilities">{BulletList({ items: agent.responsibilities })}</Fact>
              <Fact label="Skills">{agent.skills.length > 0 && <span className="flex flex-wrap gap-2">{agent.skills.map((s) => <Badge key={s}>{s}</Badge>)}</span>}</Fact>
              <Fact label="Reports it delivers">{BulletList({ items: agent.reports_due })}</Fact>
            </Facts>
          </EditableCard>
          <EditableCard title="Knowledge and instructions" onEdit={edit("knowledge")}>
            <Facts>
              <Fact label="Instructions">{agent.system_instructions}</Fact>
              <Fact label="Needs to know">{BulletList({ items: agent.knowledge_needs })}</Fact>
              <Fact label="Knowledge notes">{agent.knowledge_notes}</Fact>
              <Fact label="Documents">{BulletList({ items: agent.documents.map((d) => d.name) })}</Fact>
              <Fact label="Style">{`${words(agent.tone)} tone, ${agent.detail} answers${agent.language ? `, in ${agent.language}` : ""}`}</Fact>
            </Facts>
          </EditableCard>
          <EditableCard title="KPIs and targets" onEdit={edit("goals")}>
            {agent.kpis.length === 0 ? <p className="text-muted text-sm">No targets yet.</p> : (
              <>
                <KpiList items={agent.kpis} />
                <ProgressLink query={`agent=${agent.id}`} />
              </>
            )}
          </EditableCard>
        </div>
        <div className="grid min-w-0 gap-4">
          <EditableCard title="Identity" onEdit={edit("identity")}>
            <Facts>
              <Fact label="Name">{agent.display_name}</Fact>
              <Fact label="Hashtag">#{agent.hashtag}</Fact>
              <Fact label="Department">{agent.department_id && <Link href={`/w/${workspace.id}/departments/${agent.department_id}`} className="text-brand underline underline-offset-4">{agent.department_name}</Link>}</Fact>
              <Fact label="Employee ID"><code className="text-xs break-all">{agent.id}</code></Fact>
              <Fact label="Added">{formatDate(agent.created_at, workspace.timezone)}</Fact>
              {agent.reviewed_at && <Fact label="Reviewed">{`${agent.reviewed_by_name} on ${formatDate(agent.reviewed_at, workspace.timezone)}`}</Fact>}
            </Facts>
          </EditableCard>
          <EditableCard title="Reporting" onEdit={edit("reporting")}>
            <Facts>
              <Fact label="Reports to">{agent.manager_agent_id ? links([{ id: agent.manager_agent_id, name: agent.manager_name ?? "" }]) : agent.manager_name}</Fact>
              <Fact label="Reporting to it">{links(agent.reports) || "Nobody"}</Fact>
              <Fact label="Works closely with">{links(agent.collaborators)}</Fact>
            </Facts>
          </EditableCard>
          <EditableCard title="Permissions and approvals" onEdit={edit("limits")}>
            <Facts>
              <Fact label="Independence">
                {levelName(agent.limits.autonomy)}
                {agent.limits.autonomy_lowered && <span className="text-warn block">Set to {levelName(agent.autonomy).toLowerCase()}, but the department or the company&apos;s rules allow no more than this.</span>}
              </Fact>
              {agent.limits.narrower.length > 0 && (
                <Fact label="Less for some actions">{BulletList({ items: agent.limits.narrower.map((n) => `${n.tool ? toolName(n.tool) : n.action_type ? ACTION_TYPES[n.action_type] : ""}: ${levelName(n.max_autonomy)}`) })}</Fact>
              )}
              <Fact label="Always asks a person about"><BulletList items={agent.approval_categories.map((c) => catalogue?.approval_categories.find((a) => a.code === c)?.name ?? words(c))} /></Fact>
              <Fact label="Turns to a person when">{BulletList({ items: agent.escalate_when })}</Fact>
              {agent.notice && <Fact label="Note under its work">{agent.notice}</Fact>}
            </Facts>
          </EditableCard>
          <EditableCard title="Tools" onEdit={edit("tools")}>
            {agent.tools.length === 0 ? <p className="text-muted text-sm">None chosen.</p> : (
              <>
                <ul className="space-y-1.5 text-sm">
                  {agent.tools.map((tool) => (
                    <li key={tool} className="flex justify-between gap-3">{toolName(tool)} <Badge tone={agent.limits.blocked_tools.includes(tool) ? "warn" : toolStatus(tool) === "implemented" ? "good" : "neutral"}>{agent.limits.blocked_tools.includes(tool) ? "Blocked by department" : AVAILABILITY[toolStatus(tool)]}</Badge></li>
                  ))}
                </ul>
              </>
            )}
          </EditableCard>
          <EditableCard title="Model" onEdit={edit("model")}>
            <Facts>
              <Fact label="Model">{!agent.model_provider ? "Automatic, chosen for each task" : provider && `${provider.models.find((m) => m.code === agent.model)?.name ?? agent.model} by ${provider.name}`}</Fact>
              {provider && <Fact label="Connection">{AVAILABILITY[provider.status]}</Fact>}
              {agent.effort && <Fact label="Effort">{words(agent.effort)}</Fact>}
              {agent.temperature != null && <Fact label="Temperature">{agent.temperature}</Fact>}
            </Facts>
          </EditableCard>
        </div>
      </div>
      {editing && <SectionDialog agent={agent} section={editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}

/** Leads to the figures behind the targets. */
export function ProgressLink({ query }: { query: string }) {
  const { workspace, can } = useWorkspace();
  return can("reports.read") && <p className="mt-3 text-sm"><Link href={`/w/${workspace.id}/performance?${query}`} className="text-brand font-semibold underline underline-offset-4">See performance</Link></p>;
}

export const KpiList = ({ items }: { items: Agent["kpis"] }) => (
  <ul className="divide-line divide-y text-sm">
    {items.map((kpi, i) => (
      <li key={i} className="flex flex-wrap justify-between gap-x-4 py-2"><span className="min-w-0 wrap-break-word">{kpi.name}</span><span className="text-muted">{kpiTarget(kpi)}, {kpi.period}</span></li>
    ))}
  </ul>
);

function Work({ agent }: { agent: Agent }) {
  const { can } = useWorkspace();
  return (
    <div className="space-y-6">
      {can("tasks.read") ? <><Figures agent={agent} /><AgentRuns agent={agent} /><AgentTasks agent={agent} /></> : <Card><EmptyState title="Your role can't see tasks" /></Card>}
      {can("messages.read") && <AgentMessages agent={agent} />}
    </div>
  );
}

function Figures({ agent }: { agent: Agent }) {
  const { workspace } = useWorkspace();
  const work = useQuery(agentWorkQuery(workspace.id, agent.id));
  return (
    <QueryState query={work}>
      {(data) => (
        <section aria-label="Performance">
          <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {([
              ["Open tasks", data.open], ["Overdue", data.overdue], ["Completed in 30 days", data.completed_last_30_days],
              ["Finished on time", data.completed_with_due_date ? `${Math.round((100 * data.completed_on_time) / data.completed_with_due_date)}%` : "No data"],
            ] as const).map(([label, value]) => (
              <div key={label} className="glass-card rounded-xl border p-4"><dt className="text-muted text-sm">{label}</dt><dd className="figure mt-2 text-3xl">{value}</dd></div>
            ))}
          </dl>
          <p className="text-muted mt-2 text-sm">Counted from tasks assigned to {agent.display_name}, {formatDateTime(data.as_of, workspace.timezone)}.</p>
        </section>
      )}
    </QueryState>
  );
}

/** The newest AI work this person may see. */
function AgentRuns({ agent }: { agent: Agent }) {
  const { workspace } = useWorkspace();
  const runs = useQuery(runsQuery(workspace.id, { agent_id: agent.id, page_size: 5 }));
  if (!runs.data?.total) return null;
  return (
    <Card>
      <div className="flex items-center justify-between gap-3 px-4 pt-2"><h2 className="font-semibold">Newest AI work</h2><Link href={`/w/${workspace.id}/work?agent=${agent.id}`} className={buttonClass("quiet")}>See all {runs.data.total}</Link></div>
      <ul className="divide-line divide-y">{runs.data.items.map((run) => <RunRow key={run.id} run={run} />)}</ul>
    </Card>
  );
}

const PAGE_SIZE = 10;

function AgentTasks({ agent }: { agent: Agent }) {
  const { workspace } = useWorkspace();
  const [page, setPage] = useState(1);
  const tasks = useQuery(tasksQuery(workspace.id, { view: "all", agent_id: agent.id, page, page_size: PAGE_SIZE }));
  return (
    <Card>
      <h2 className="px-4 pt-4 font-semibold">Tasks</h2>
      <QueryState query={tasks}>
        {(data) => data.items.length === 0 ? <EmptyState title="No tasks yet">{agent.status === "active" ? "Assign one under Tasks." : "Only active AI employees can be given tasks."}</EmptyState> : (
          <>
            <ul className="divide-line divide-y text-sm">
              {data.items.map((task) => (
                <li key={task.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-3">
                  <Link href={`/w/${workspace.id}/tasks/${task.id}`} className="min-w-0 py-1 font-medium wrap-break-word underline-offset-4 hover:underline">{task.title}</Link>
                  <span className="text-muted flex items-center gap-3">{task.due_on && `Due ${formatDay(task.due_on)}`} <Badge tone={task.is_overdue ? "bad" : "neutral"}>{task.is_overdue ? "Overdue" : words(task.status)}</Badge></span>
                </li>
              ))}
            </ul>
            {data.total > PAGE_SIZE && <Pagination page={page} pageSize={PAGE_SIZE} total={data.total} onChange={setPage} />}
          </>
        )}
      </QueryState>
    </Card>
  );
}

function AgentMessages({ agent }: { agent: Agent }) {
  const { workspace } = useWorkspace();
  const [page, setPage] = useState(1);
  const messages = useQuery(agentMessagesQuery(workspace.id, agent.id, { page, page_size: PAGE_SIZE }));
  return (
    <Card>
      <h2 className="px-4 pt-4 font-semibold">Messages that mention {agent.display_name}</h2>
      <QueryState query={messages}>
        {(data) => data.items.length === 0 ? <EmptyState title="Nobody has mentioned it yet">Write #{agent.hashtag} in a message.</EmptyState> : (
          <>
            <ul className="divide-line divide-y text-sm">
              {data.items.map((message) => (
                <li key={message.id} className="px-4 py-3">
                  <p className="text-muted"><strong className="text-ink font-semibold">{message.author_label}</strong> in # {message.channel_name}, {formatDateTime(message.created_at, workspace.timezone)}</p>
                  <MessageBody message={message} />
                </li>
              ))}
            </ul>
            {data.total > PAGE_SIZE && <Pagination page={page} pageSize={PAGE_SIZE} total={data.total} onChange={setPage} />}
          </>
        )}
      </QueryState>
    </Card>
  );
}

const REASONS = { created: "added this AI employee", edited: "made changes", default_restored: "restored the default configuration", version_restored: "restored an earlier version" };

function History({ agent, manage }: { agent: Agent; manage: boolean }) {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const [restoring, setRestoring] = useState<AgentVersion>();
  const versions = useQuery(agentVersionsQuery(workspace.id, agent.id, { page: url.page, page_size: PAGE_SIZE }));
  return (
    <Card>
      <QueryState query={versions}>
        {(data) => data.items.length === 0 ? <EmptyState title="No changes recorded yet" /> : (
          <>
            <ol className="divide-line divide-y text-sm">
              {data.items.map((version) => (
                <li key={version.version} className="px-4 py-4">
                  <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
                    <p className="min-w-0 flex-1 basis-60"><strong className="font-semibold">{version.changed_by_label}</strong> {REASONS[version.reason]}<span className="text-muted block">Version {version.version}, {formatDateTime(version.created_at, workspace.timezone)}</span></p>
                    {version.version === agent.version ? <Badge tone="good">Current</Badge> : manage && <Button variant="quiet" aria-label={`Restore version ${version.version}`} onClick={() => setRestoring(version)}>Restore</Button>}
                  </div>
                  <VersionChanges changes={version.changes} />
                </li>
              ))}
            </ol>
            {data.total > PAGE_SIZE && <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />}
          </>
        )}
      </QueryState>
      {restoring && <RestoreVersion agent={agent} version={restoring} onClose={() => setRestoring(undefined)} />}
    </Card>
  );
}

function VersionChanges({ changes }: { changes: AgentVersion["changes"] }) {
  const entries = Object.entries(changes as Record<string, { from: unknown; to: unknown }>)
    .map(([key, { from, to }]) => ({ name: fieldName(key), from: describeValue(from), to: describeValue(to) }));
  const short = entries.filter((e) => e.from.length + e.to.length < 100 && !`${e.from}${e.to}`.includes("\n"));
  const long = entries.filter((e) => !short.includes(e));
  return (
    <div className="mt-2 space-y-1">
      {short.map((e) => <p key={e.name} className="wrap-break-word">{e.name}: {e.from} → {e.to}</p>)}
      {long.map((e) => (
        <details key={e.name}>
          <summary className="flex min-h-8 items-center font-medium">{e.name} changed. Show both</summary>
          <div className="grid gap-3 py-2 sm:grid-cols-2">
            {([["Before", e.from], ["After", e.to]] as const).map(([label, text]) => (
              <div key={label} className="bg-sunken min-w-0 rounded-lg p-3"><p className="text-muted">{label}</p><p className="wrap-break-word whitespace-pre-line">{text}</p></div>
            ))}
          </div>
        </details>
      ))}
    </div>
  );
}

function RestoreVersion({ agent, version, onClose }: { agent: Agent; version: AgentVersion; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/agents/{agent_id}/versions/{version}/restore", {
      params: { path: { workspace_id: workspace.id, agent_id: agent.id, version: version.version } },
    })),
    message: `Version ${version.version} was restored`,
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title={`Restore version ${version.version}?`} submit="Restore" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm">The whole profile goes back to how it was on {formatDateTime(version.created_at, workspace.timezone)}. Its status and picture stay as they are now, and links to things that no longer exist are left out.</p>
    </FormDialog>
  );
}
