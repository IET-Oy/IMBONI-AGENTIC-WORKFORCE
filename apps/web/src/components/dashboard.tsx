"use client";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Bot, ChartNoAxesColumn, CircleCheck, ListPlus, ListTodo, ShieldCheck, Sparkles, UsersRound, Workflow, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { Portrait } from "@/components/portrait";
import { useWorkspace } from "@/components/workspace-context";
import { WorkTrend } from "@/components/trend-chart";
import { buttonClass } from "@ui/button";
import { Badge, Card } from "@ui/feedback";
import { SUBSCRIPTION_STATUS } from "@ui/billing";
import { formatBytes } from "@ui/format";
import { Ring, TrendTile } from "@ui/meter";
import { QueryState } from "@ui/query-state";
import { formatDate, formatDateTime } from "@ui/time";
import type { Dashboard as Data, Permission } from "@/lib/api/client";
import { auditQuery, chiefQuery, dashboardQuery } from "@/lib/api/queries";
import { describe } from "@/lib/labels";

export function Dashboard() {
  const { me, workspace, can } = useWorkspace();
  const dashboard = useQuery({ ...dashboardQuery(workspace.id), refetchInterval: 60_000 });
  const name = me.full_name.trim().split(/\s+/)[0];
  return (
    <>
      <header className="glass-plate mb-4 rounded-xl px-5 py-4">
        <h1 className="text-3xl wrap-break-word md:text-4xl">Welcome back{name && `, ${name}`}!</h1>
        <p className="text-muted mt-1.5">
          <strong className="text-ink">{workspace.name}</strong>
          {dashboard.data && <>. <Waiting data={dashboard.data} /> <em className="whitespace-nowrap">Updated {formatDateTime(dashboard.data.as_of, workspace.timezone)}</em></>}
        </p>
      </header>
      <QueryState query={dashboard}>{(data) => <Figures data={data} />}</QueryState>
      <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        <QuickActions />
        {can("audit.read") && <RecentActivity />}
        <Plan />
      </div>
    </>
  );
}

const few = (count: number, one: string, many: string) => `${count.toLocaleString("en")} ${count === 1 ? one : many}`;

/** What needs someone now. */
function Waiting({ data }: { data: Data }) {
  const { workspace, can } = useWorkspace();
  const late = can("tasks.read") ? data.tasks_overdue : 0;
  const waiting = can("approvals.read") ? data.approvals_pending : 0;
  const link = "text-brand font-semibold underline underline-offset-4";
  return (
    <>
      {late > 0 && <><Link href={`/w/${workspace.id}/tasks?view=overdue`} className={link}>{few(late, "task is", "tasks are")} overdue</Link>. </>}
      {waiting > 0 && <><Link href={`/w/${workspace.id}/approvals`} className={link}>{few(waiting, "approval waits", "approvals wait")} for a decision</Link>. </>}
    </>
  );
}

function Figures({ data }: { data: Data }) {
  const { workspace, can } = useWorkspace();
  const recent = data.trend.slice(-14);
  const line = (pick: (day: Data["trend"][number]) => number) => ({ days: recent.map(pick), sum: recent.reduce((sum, day) => sum + pick(day), 0) });
  const [created, completed, requested, ai] = [line((d) => d.created), line((d) => d.completed), line((d) => d.approvals_requested), line((d) => d.ai_runs)];
  const tiles: { label: string; value: number; note: string; days: number[]; path: string; icon: LucideIcon; color: string; needs: Permission }[] = [
    { label: "Active tasks", value: data.tasks_active, note: `${created.sum.toLocaleString("en")} new in 14 days`, days: created.days, path: "/tasks", icon: ListTodo, color: "#1f5fe0", needs: "tasks.read" },
    { label: "Completed tasks", value: completed.sum, note: "in the last 14 days", days: completed.days, path: "/tasks?view=all", icon: CircleCheck, color: "#0a8a66", needs: "tasks.read" },
    { label: "Pending approvals", value: data.approvals_pending, note: `${requested.sum.toLocaleString("en")} asked in 14 days`, days: requested.days, path: "/approvals", icon: ShieldCheck, color: "#d96a00", needs: "approvals.read" },
    { label: "AI employees", value: data.ai_employees, note: `${few(ai.sum, "run", "runs")} in 14 days`, days: ai.days, path: "/agents", icon: Bot, color: "#8a3ddb", needs: "agents.read" },
  ];
  const [tasks, agents] = [can("tasks.read"), can("agents.read")];
  return (
    <>
      <ul className="grid grid-cols-2 gap-3 md:gap-4 xl:grid-cols-4">
        {tiles.filter(({ needs }) => can(needs)).map(({ path, label, value, note, days, icon, color }) => (
          <li key={label}>
            <Link href={`/w/${workspace.id}${path}`} className="glass-card hover:border-control hover:bg-sunken block h-full rounded-xl border p-4 transition-colors"><TrendTile label={label} value={value} note={note} days={days} icon={icon} color={color} /></Link>
          </li>
        ))}
      </ul>
      <div className={`mt-4 grid gap-4 ${tasks && agents ? "lg:grid-cols-[minmax(0,1fr)_15rem]" : ""}`}>
        {(tasks || agents) && <Card className="min-w-0 p-5"><WorkTrend days={data.trend} tasks={tasks} ai={agents} /></Card>}
        {agents && <Assistant />}
      </div>
    </>
  );
}

/** The way to the Chief of Staff, the company's own AI assistant. */
function Assistant() {
  const { workspace } = useWorkspace();
  const { data } = useQuery(chiefQuery(workspace.id));
  const ready = data && !data.problem;
  return (
    <Card className="flex flex-col items-center gap-4 p-5 text-center">
      <h2 className="flex items-center gap-2 self-start text-lg"><Sparkles aria-hidden className="text-brand size-5" /> AI assistant</h2>
      <span className="my-auto rounded-full bg-(--glass-control) p-2 shadow-(--control-lift)"><Portrait id={data?.chief?.portrait_id} name={data?.chief?.name ?? "Chief of Staff"} size="lg" /></span>
      {data && <p className="glass-control rounded-3xl px-4 py-2.5 text-sm font-medium">{ready ? "How can I help you today?" : "I'm not set up yet."}</p>}
      <Link href={`/w/${workspace.id}/chief`} className={`${buttonClass()} w-full`}>{data && !ready ? "See what is missing" : "Ask me anything"}</Link>
    </Card>
  );
}

function QuickActions() {
  const { workspace, can } = useWorkspace();
  const actions: { label: string; path: string; icon: LucideIcon; color: string; needs: Permission }[] = [
    { label: "Add a task", path: "/tasks", icon: ListPlus, color: "#1f5fe0", needs: "tasks.create" },
    { label: "Run a workflow", path: "/workflows", icon: Workflow, color: "#8a3ddb", needs: "workflows.run" },
    { label: "Manage team", path: "/members", icon: UsersRound, color: "#0a8a66", needs: "members.read" },
    { label: "View reports", path: "/reports", icon: ChartNoAxesColumn, color: "#d96a00", needs: "reports.read" },
  ];
  const mine = actions.filter(({ needs }) => can(needs));
  if (mine.length === 0) return null;
  return (
    <Card className="p-5">
      <h2 className="text-lg">Quick actions</h2>
      <ul className="mt-3 grid grid-cols-2 gap-3 2xl:grid-cols-4">
        {mine.map(({ label, path, icon: Icon, color }) => (
          <li key={label}>
            <Link href={`/w/${workspace.id}${path}`} className="glass-control border-line flex h-full flex-col items-center gap-2 rounded-xl border p-3 text-center text-sm font-semibold 2xl:px-1">
              <span aria-hidden className="grid size-11 place-items-center rounded-full text-white shadow-(--control-lift)" style={{ background: color }}><Icon className="size-5" /></span>
              {label}
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Plan() {
  const { workspace, can } = useWorkspace();
  const { subscription: plan, timezone } = workspace;
  const status = SUBSCRIPTION_STATUS[plan.status];
  const seats = plan.seats_used + plan.seats_reserved;
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-lg">{plan.plan_name} plan</h2>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      <p className="text-muted text-sm">How much of it is used</p>
      <div className="mt-4 grid grid-cols-3 gap-2">
        <Ring label="People" used={seats} limit={plan.seats_limit} text={`${seats} of ${plan.seats_limit}`} color="var(--series-1)" />
        <Ring label="AI" used={plan.agents_used} limit={plan.agents_limit} text={`${plan.agents_used} of ${plan.agents_limit}`} color="var(--series-3)" />
        <Ring label="Storage" used={plan.storage_used_bytes} limit={plan.storage_limit_bytes} text={`of ${formatBytes(plan.storage_limit_bytes)}`} color="var(--series-4)" />
      </div>
      {plan.status === "trialing" && plan.trial_ends_at && <p className="text-muted mt-4 text-sm italic">Trial period ends {formatDate(plan.trial_ends_at, timezone)}.</p>}
      {can("billing.manage") && <Link href={`/w/${workspace.id}/billing`} className={`${buttonClass("quiet")} mt-2 -ml-4`}>Plan and billing</Link>}
    </Card>
  );
}

function RecentActivity() {
  const { workspace } = useWorkspace();
  const recent = useQuery(auditQuery(workspace.id, { page_size: 3 }));
  return (
    <Card>
      <div className="flex items-center justify-between gap-3 pt-3 pl-5">
        <h2 className="text-lg">Recent activity</h2>
        <Link href={`/w/${workspace.id}/audit`} className={buttonClass("quiet")}>View all <ArrowRight aria-hidden className="size-4" /></Link>
      </div>
      <QueryState query={recent}>
        {(data) => (
          <ul className="divide-line divide-y px-5 pb-2">
            {data.items.map((entry) => (
              <li key={entry.id} className="py-2.5 text-sm">
                <p className="wrap-break-word"><strong className="font-semibold">{entry.actor_label}</strong> {describe(entry)}</p>
                <p className="text-muted mt-0.5 italic">{formatDateTime(entry.created_at, workspace.timezone)}</p>
              </li>
            ))}
          </ul>
        )}
      </QueryState>
    </Card>
  );
}
