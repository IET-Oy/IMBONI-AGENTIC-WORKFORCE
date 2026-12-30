"use client";
import { useQuery } from "@tanstack/react-query";
import { AlarmClock, Bot, Building2, HardDrive, ListTodo, ShieldCheck, UsersRound, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { TaskTrend } from "@/components/trend-chart";
import { buttonClass } from "@ui/button";
import { Badge, Card, PageHeader } from "@ui/feedback";
import { SUBSCRIPTION_STATUS } from "@ui/billing";
import { formatBytes } from "@ui/format";
import { Meter, Tile } from "@ui/meter";
import { QueryState } from "@ui/query-state";
import { formatDate, formatDateTime } from "@ui/time";
import type { Dashboard as Data, Permission } from "@/lib/api/client";
import { auditQuery, dashboardQuery } from "@/lib/api/queries";
import { describe } from "@/lib/labels";

export function Dashboard() {
  const { workspace, can } = useWorkspace();
  const dashboard = useQuery({ ...dashboardQuery(workspace.id), refetchInterval: 60_000 });
  return (
    <>
      <PageHeader
        title={workspace.name}
        description={dashboard.data && `Updated ${formatDateTime(dashboard.data.as_of, workspace.timezone)}`}
      />
      <QueryState query={dashboard}>{(data) => <Figures data={data} />}</QueryState>
      <div className="mt-4 grid gap-4 lg:grid-cols-[2fr_3fr] lg:items-start">
        <Plan />
        {can("audit.read") && <RecentActivity />}
      </div>
    </>
  );
}

const greeting = (hour: number) => (hour < 5 ? "Good night" : hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening");
const few = (count: number, one: string, many: string) => `${count.toLocaleString("en")} ${count === 1 ? one : many}`;

/** The company's own time, large, with what is waiting right now. */
function Clock({ data }: { data: Data }) {
  const { me, workspace, can } = useWorkspace();
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const tick = setInterval(() => setNow(new Date()), 5_000);
    return () => clearInterval(tick);
  }, []);
  const show = (options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-GB", { ...options, timeZone: workspace.timezone }).format(now);
  const time = show({ hour: "2-digit", minute: "2-digit" });
  const name = me.full_name.trim().split(/\s+/)[0];
  const late = can("tasks.read") ? data.tasks_overdue : 0;
  const waiting = can("approvals.read") ? data.approvals_pending : 0;
  return (
    <Card className="flex flex-col justify-between gap-6 p-6">
      <div>
        <p className="font-semibold">{show({ weekday: "long", day: "numeric", month: "long" })}</p>
        <p className="figure mt-3 text-8xl">{time}</p>
        <p className="text-muted mt-3 text-sm italic">{workspace.timezone.split("/").at(-1)!.replaceAll("_", " ")} time</p>
      </div>
      <p className="text-lg leading-snug">
        {greeting(Number(time.slice(0, 2)))}{name && <>, <em>{name}</em></>}.{" "}
        {late > 0 && <><strong>{few(late, "task is", "tasks are")}</strong> <em>overdue</em>. </>}
        {waiting > 0 && <><strong>{few(waiting, "approval waits", "approvals wait")}</strong> for a decision.</>}
        {late + waiting === 0 && can("tasks.read") && can("approvals.read") && <>Nothing is <em>late</em> or waiting for a decision.</>}
      </p>
    </Card>
  );
}

function Figures({ data }: { data: Data }) {
  const { workspace, can } = useWorkspace();
  const tiles: { label: string; value: number; path: string; icon: LucideIcon; color: string; needs?: Permission; urgent?: boolean; note?: string }[] = [
    { label: "Active tasks", value: data.tasks_active, path: "/tasks", icon: ListTodo, color: "#1f5fe0", needs: "tasks.read" },
    { label: "Overdue tasks", value: data.tasks_overdue, path: "/tasks?view=overdue", icon: AlarmClock, color: "#d96a00", needs: "tasks.read", urgent: data.tasks_overdue > 0, note: data.tasks_overdue > 0 ? "needs attention" : "none late" },
    { label: "Pending approvals", value: data.approvals_pending, path: "/approvals", icon: ShieldCheck, color: "#128a68", needs: "approvals.read", note: data.approvals_pending > 0 ? "to be decided" : "none waiting" },
    { label: "AI employees", value: data.ai_employees, path: "/agents", icon: Bot, color: "#8a3ddb", needs: "agents.read" },
    { label: "Departments", value: data.departments, path: "/departments", icon: Building2, color: "#c9437c" },
    { label: "Active people", value: data.active_people, path: "/members", icon: UsersRound, color: "#0f7f9c", needs: "members.read" },
  ];
  return (
    <>
      <div className="grid gap-4 lg:grid-cols-[2fr_3fr]">
        <Clock data={data} />
        <ul className="grid grid-cols-2 gap-3 md:gap-4">
          {tiles.filter((tile) => !tile.needs || can(tile.needs)).map(({ path, label, value, note, icon, color, urgent }) => (
            <li key={label}>
              <Link href={`/w/${workspace.id}${path}`} className="glass-card hover:border-control hover:bg-sunken transition-colors block h-full rounded-xl border p-4">
                <Tile label={label} value={value} note={note} icon={icon} color={color} urgent={urgent} />
              </Link>
            </li>
          ))}
        </ul>
      </div>
      {can("tasks.read") && (
        <Card className="mt-4 p-5">
          <h2 className="text-lg">Tasks in the last <em>14 days</em></h2>
          {data.task_trend.some((day) => day.created || day.completed) ? (
            <TaskTrend days={data.task_trend} />
          ) : (
            <p className="text-muted mt-2 text-sm">
              No tasks yet. {can("tasks.create") && <Link href={`/w/${workspace.id}/tasks`} className="text-brand font-semibold underline underline-offset-4">Create the first one</Link>}
            </p>
          )}
        </Card>
      )}
    </>
  );
}

function Plan() {
  const { workspace, can } = useWorkspace();
  const { subscription: plan, timezone } = workspace;
  const status = SUBSCRIPTION_STATUS[plan.status];
  const seats = plan.seats_used + plan.seats_reserved;
  return (
    <Card className="space-y-3 p-5">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-lg">{plan.plan_name} plan</h2>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      <Meter icon={UsersRound} label="People and invitations" used={seats} limit={plan.seats_limit} text={`${seats} of ${plan.seats_limit}`} />
      <Meter icon={Bot} label="AI employees" used={plan.agents_used} limit={plan.agents_limit} text={`${plan.agents_used} of ${plan.agents_limit}`} />
      <Meter
        icon={HardDrive} label="Storage" used={plan.storage_used_bytes} limit={plan.storage_limit_bytes}
        text={`${formatBytes(plan.storage_used_bytes)} of ${formatBytes(plan.storage_limit_bytes)}`}
      />
      {plan.status === "trialing" && plan.trial_ends_at && <p className="text-muted text-sm italic">Trial period ends {formatDate(plan.trial_ends_at, timezone)}.</p>}
      {can("billing.manage") && <Link href={`/w/${workspace.id}/billing`} className={`${buttonClass("quiet")} -ml-4`}>Plan and billing</Link>}
    </Card>
  );
}

function RecentActivity() {
  const { workspace } = useWorkspace();
  const recent = useQuery(auditQuery(workspace.id, { page_size: 8 }));
  return (
    <Card>
      <div className="flex items-center justify-between gap-3 px-5 pt-3">
        <h2 className="text-lg">Recent activity</h2>
        <Link href={`/w/${workspace.id}/audit`} className={buttonClass("quiet")}>View all</Link>
      </div>
      <QueryState query={recent}>
        {(data) => (
          <ul className="divide-line divide-y px-5 pb-2">
            {data.items.map((entry) => (
              <li key={entry.id} className="py-3 text-sm">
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
