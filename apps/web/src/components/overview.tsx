"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useWorkspace } from "@/components/workspace-context";
import { buttonClass } from "@/components/ui/button";
import { Badge, Card, ErrorState, Loading, PageHeader } from "@/components/ui/feedback";
import { auditQuery } from "@/lib/api/queries";
import { describe } from "@/lib/labels";
import { formatDate, formatDateTime } from "@/lib/time";

const STATUS = {
  trialing: { label: "Trial", tone: "warn" },
  active: { label: "Active", tone: "good" },
  past_due: { label: "Payment overdue", tone: "bad" },
  cancelled: { label: "Cancelled", tone: "bad" },
} as const;

export function Overview() {
  const { workspace, can } = useWorkspace();
  const { subscription: plan, timezone } = workspace;
  const status = STATUS[plan.status];
  const free = Math.max(0, plan.seats_limit - plan.seats_used - plan.seats_reserved);
  const share = (n: number) => `${Math.min(100, (n / plan.seats_limit) * 100)}%`;
  return (
    <>
      <PageHeader title={workspace.name} description={`Updated ${formatDateTime(workspace.as_of, timezone)}`} />
      <div className="grid gap-6 lg:grid-cols-[2fr_3fr] lg:items-start">
        <div className="space-y-6">
          <Card className="p-5">
            <div className="flex items-baseline justify-between gap-3">
              <h2 className="font-semibold">User seats</h2>
              <p className="text-muted text-sm tabular-nums">{free} of {plan.seats_limit} free</p>
            </div>
            <div aria-hidden className="bg-sunken mt-4 flex h-3 overflow-hidden rounded-full">
              <div className="bg-brand" style={{ width: share(plan.seats_used) }} />
              <div className="bg-warn" style={{ width: share(plan.seats_reserved) }} />
            </div>
            <dl className="mt-4 flex flex-wrap gap-x-6 gap-y-2 text-sm">
              <div className="flex items-center gap-2">
                <span aria-hidden className="bg-brand size-2.5 rounded-full" />
                <dt>Active people</dt><dd className="font-semibold tabular-nums">{plan.seats_used}</dd>
              </div>
              <div className="flex items-center gap-2">
                <span aria-hidden className="bg-warn size-2.5 rounded-full" />
                <dt>Pending invitations</dt><dd className="font-semibold tabular-nums">{plan.seats_reserved}</dd>
              </div>
            </dl>
            <Link href={`/w/${workspace.id}/members`} className={`${buttonClass("secondary")} mt-5`}>
              {can("members.manage") ? "Manage people" : "See people"}
            </Link>
          </Card>
          <Card className="p-5">
            <div className="flex items-center justify-between gap-3">
              <h2 className="font-semibold">Plan</h2>
              <Badge tone={status.tone}>{status.label}</Badge>
            </div>
            <p className="mt-2 text-sm">
              {plan.trial_ends_at
                ? `Trial period ends ${formatDate(plan.trial_ends_at, timezone)}.`
                : `${plan.plan_name} plan.`}{" "}
              <span className="text-muted">Paid plans aren&apos;t available yet.</span>
            </p>
          </Card>
        </div>
        {can("audit.read") && <RecentActivity />}
      </div>
    </>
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
      {recent.error && !recent.data ? (
        <ErrorState error={recent.error} retry={() => recent.refetch()} />
      ) : !recent.data ? (
        <Loading />
      ) : (
        <ul className="divide-line divide-y px-5 pb-2">
          {recent.data.items.map((entry) => (
            <li key={entry.id} className="py-3 text-sm">
              <p className="wrap-break-word"><strong className="font-semibold">{entry.actor_label}</strong> {describe(entry)}</p>
              <p className="text-muted mt-0.5">{formatDateTime(entry.created_at, workspace.timezone)}</p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
