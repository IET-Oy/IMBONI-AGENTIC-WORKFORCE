"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useWorkspace } from "@/components/workspace-context";
import { TaskTrend } from "@/components/trend-chart";
import { buttonClass } from "@ui/button";
import { Badge, Card, PageHeader } from "@ui/feedback";
import { formatBytes } from "@ui/format";
import { QueryState } from "@ui/query-state";
import { formatDate, formatDateTime } from "@ui/time";
import type { Dashboard as Data, Permission } from "@/lib/api/client";
import { auditQuery, dashboardQuery } from "@/lib/api/queries";
import { describe } from "@/lib/labels";

const STATUS = {
  trialing: { label: "Trial", tone: "warn" },
  active: { label: "Active", tone: "good" },
  past_due: { label: "Payment overdue", tone: "bad" },
  cancelled: { label: "Cancelled", tone: "bad" },
} as const;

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
      <div className="mt-6 grid gap-6 lg:grid-cols-[2fr_3fr] lg:items-start">
        <Plan />
        {can("audit.read") && <RecentActivity />}
      </div>
    </>
  );
}

function Figures({ data }: { data: Data }) {
  const { workspace, can } = useWorkspace();
  const tiles: { label: string; value: number; path: string; needs?: Permission; alert?: boolean }[] = [
    { label: "Active tasks", value: data.tasks_active, path: "/tasks", needs: "tasks.read" },
    { label: "Overdue tasks", value: data.tasks_overdue, path: "/tasks?view=overdue", needs: "tasks.read", alert: data.tasks_overdue > 0 },
    { label: "Pending approvals", value: data.approvals_pending, path: "/approvals", needs: "approvals.read" },
    { label: "AI employees", value: data.ai_employees, path: "/agents", needs: "agents.read" },
    { label: "Departments", value: data.departments, path: "/departments" },
    { label: "Active people", value: data.active_people, path: "/members", needs: "members.read" },
  ];
  return (
    <>
      <ul className="grid grid-cols-2 gap-3 md:grid-cols-3 md:gap-4">
        {tiles.filter((tile) => !tile.needs || can(tile.needs)).map(({ label, value, path, alert }) => (
          <li key={label}>
            <Link href={`/w/${workspace.id}${path}`} className="border-line bg-surface hover:border-control hover:bg-sunken transition-colors block rounded-xl border p-4">
              <span className="text-muted block text-sm">{label}</span>
              <span className="mt-1 flex flex-wrap items-center gap-2">
                <span className="text-3xl font-semibold">{value.toLocaleString("en")}</span>
                {alert && <Badge tone="bad">Needs attention</Badge>}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {can("tasks.read") && (
        <Card className="mt-6 p-5">
          <h2 className="font-semibold">Tasks in the last 14 days</h2>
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

function Meter({ label, used, limit, text }: { label: string; used: number; limit: number; text: string }) {
  const share = limit > 0 ? Math.min(100, (used / limit) * 100) : 100;
  return (
    <div>
      <div className="flex justify-between gap-3 text-sm"><span>{label}</span><span className="text-muted tabular-nums">{text}</span></div>
      <div aria-hidden className="bg-sunken mt-1.5 h-2 overflow-hidden rounded-full">
        <div className={`h-full rounded-full ${share >= 100 ? "bg-bad" : "bg-brand"}`} style={{ width: `${share}%` }} />
      </div>
    </div>
  );
}

function Plan() {
  const { subscription: plan, timezone } = useWorkspace().workspace;
  const status = STATUS[plan.status];
  const seats = plan.seats_used + plan.seats_reserved;
  return (
    <Card className="space-y-4 p-5">
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-semibold">{plan.plan_name} plan</h2>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      <Meter label="People and invitations" used={seats} limit={plan.seats_limit} text={`${seats} of ${plan.seats_limit}`} />
      <Meter label="AI employees" used={plan.agents_used} limit={plan.agents_limit} text={`${plan.agents_used} of ${plan.agents_limit}`} />
      <Meter
        label="Storage" used={plan.storage_used_bytes} limit={plan.storage_limit_bytes}
        text={`${formatBytes(plan.storage_used_bytes)} of ${formatBytes(plan.storage_limit_bytes)}`}
      />
      <p className="text-muted text-sm">
        {plan.status === "trialing" && plan.trial_ends_at && `Trial period ends ${formatDate(plan.trial_ends_at, timezone)}. `}
        Online payment isn&apos;t available yet.
      </p>
    </Card>
  );
}

function RecentActivity() {
  const { workspace } = useWorkspace();
  const recent = useQuery(auditQuery(workspace.id, { page_size: 8 }));
  return (
    <Card>
      <div className="flex items-center justify-between gap-3 px-5 pt-3">
        <h2 className="font-semibold">Recent activity</h2>
        <Link href={`/w/${workspace.id}/audit`} className={buttonClass("quiet")}>View all</Link>
      </div>
      <QueryState query={recent}>
        {(data) => (
          <ul className="divide-line divide-y px-5 pb-2">
            {data.items.map((entry) => (
              <li key={entry.id} className="py-3 text-sm">
                <p className="wrap-break-word"><strong className="font-semibold">{entry.actor_label}</strong> {describe(entry)}</p>
                <p className="text-muted mt-0.5">{formatDateTime(entry.created_at, workspace.timezone)}</p>
              </li>
            ))}
          </ul>
        )}
      </QueryState>
    </Card>
  );
}
