"use client";
import { useQuery } from "@tanstack/react-query";
import {
  Bot, BriefcaseBusiness, Building2, ChartNoAxesColumn, FileText, Gauge, KeyRound, Scale, LayoutDashboard, ListTodo, CreditCard, MessagesSquare, Network, Plug, Plus,
  ScrollText, Settings, ShieldCheck, SlidersHorizontal, Sparkles, ClipboardCheck, FileSearch, UsersRound, Workflow, type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { AppShell, CannotOpen } from "@ui/app-shell";
import { buttonClass } from "@ui/button";
import { Loading, Notice } from "@ui/feedback";
import { GlassMessage } from "@ui/glass";
import { SelectField } from "@ui/field";
import { ApiError, type Me, type Permission, type Workspace } from "@/lib/api/client";
import { meQuery, workspaceQuery } from "@/lib/api/queries";
import { Notifications } from "./notifications";
import { WorkspaceContext } from "./workspace-context";

type Item = { path: string; label: string; icon: LucideIcon; color: string; needs?: Permission | Permission[]; primary?: boolean };
const NAV: { label: string; items: Item[] }[] = [
  {
    label: "Work",
    items: [
      { path: "", label: "Dashboard", icon: LayoutDashboard, color: "#2f74e0", primary: true },
      { path: "/chief", label: "Chief of Staff", icon: Network, color: "#7d55d6", needs: "agents.read" },
      { path: "/tasks", label: "Tasks", icon: ListTodo, color: "#c95f17", needs: "tasks.read", primary: true },
      { path: "/workflows", label: "Workflows", icon: Workflow, color: "#5560d8", needs: ["workflows.read", "workflows.run"] },
      { path: "/work", label: "AI work", icon: BriefcaseBusiness, color: "#128089", needs: "agents.read" },
      { path: "/approvals", label: "Approvals", icon: ShieldCheck, color: "#1f8a50", needs: "approvals.read", primary: true },
      { path: "/messages", label: "Messages", icon: MessagesSquare, color: "#1f8a50", needs: "messages.read", primary: true },
      { path: "/documents", label: "Documents", icon: FileText, color: "#a4700c", needs: "documents.read" },
      { path: "/performance", label: "Performance", icon: Gauge, color: "#c9437c", needs: "reports.read" },
      { path: "/reports", label: "Reports", icon: ChartNoAxesColumn, color: "#2f74e0", needs: "reports.read" },
    ],
  },
  {
    label: "Workforce",
    items: [
      { path: "/agents", label: "AI employees", icon: Bot, color: "#7d55d6", needs: "agents.read" },
      { path: "/departments", label: "Departments", icon: Building2, color: "#c95f17" },
      { path: "/members", label: "People", icon: UsersRound, color: "#128089", needs: "members.read" },
    ],
  },
  {
    label: "Company",
    items: [
      { path: "/roles", label: "Roles", icon: KeyRound, color: "#a4700c" },
      { path: "/governance", label: "Governance", icon: Scale, color: "#5560d8", needs: "agents.read" },
      { path: "/ai", label: "AI settings", icon: SlidersHorizontal, color: "#6b6f78", needs: "ai.manage" },
      { path: "/integrations", label: "Integrations", icon: Plug, color: "#c9437c" },
      { path: "/audit", label: "Audit log", icon: ScrollText, color: "#cf433b", needs: "audit.read" },
      { path: "/billing", label: "Billing", icon: CreditCard, color: "#1f8a50", needs: "billing.manage" },
      { path: "/settings", label: "Settings", icon: Settings, color: "#6b6f78" },
    ],
  },
];

function Switcher({ me, id }: { me: Me; id: string }) {
  const router = useRouter();
  return (
    <div className="space-y-2">
      <SelectField
        label="Company"
        value={id}
        onChange={(event) => router.push(`/w/${event.target.value}`)}
        options={me.workspaces.map((w) => ({ value: w.id, label: w.name }))}
      />
      <Link href="/onboarding" className={`${buttonClass("quiet")} w-full justify-start! px-3!`}>
        <Plus aria-hidden className="size-4" /> Add a company
      </Link>
    </div>
  );
}

const SOON_MS = 5 * 86_400_000;

/** What everyone should know about the state of the company. Who may pay also gets the way to do it. */
function Standing({ workspace: { id, status, suspended_for_billing: unpaid, subscription, my_permissions, as_of } }: { workspace: Workspace }) {
  const pay = my_permissions.includes("billing.manage") && <> <Link href={`/w/${id}/billing`} className="font-semibold underline underline-offset-4">Open billing</Link></>;
  if (status !== "active") {
    return (
      <Notice tone="warn">
        This company is {status === "cancelled" ? "deactivated" : status}{unpaid && " until its subscription is paid"}. You can view it, but not make changes.{unpaid && pay}
      </Notice>
    );
  }
  if (!pay) return null;
  if (subscription.status === "past_due") return <Notice tone="error">An invoice is overdue.{pay}</Notice>;
  const left = subscription.status === "trialing" && subscription.trial_ends_at ? Date.parse(subscription.trial_ends_at) - Date.parse(as_of) : Infinity;
  if (left < SOON_MS) return <Notice tone="warn">{left > 0 ? "Your trial ends soon." : "Your trial has ended."} Choose a plan to go on.{pay}</Notice>;
  return null;
}

export function WorkspaceShell({ id, children }: { id: string; children: ReactNode }) {
  const me = useQuery(meQuery());
  const workspace = useQuery(workspaceQuery(id));

  // Once loaded, a failed background refresh must not blank the page,
  // unless access itself has been withdrawn.
  const error = me.error ?? workspace.error;
  const lostAccess = error instanceof ApiError && [401, 403, 404].includes(error.status);
  if (error && (lostAccess || !me.data || !workspace.data)) {
    return (
      <CannotOpen title="We can't open this workspace" message={error.message} retry={() => { me.refetch(); workspace.refetch(); }}>
        <Link href="/" className={buttonClass("quiet")}>Go to your workspaces</Link>
      </CannotOpen>
    );
  }
  if (!me.data || !workspace.data) {
    return (
      <GlassMessage><Loading label="Opening your workspace" /></GlassMessage>
    );
  }
  const { my_permissions } = workspace.data;
  const groups = NAV.map(({ label, items }) => ({
    label,
    items: items
      .filter((item) => !item.needs || [item.needs].flat().some((p) => my_permissions.includes(p)))
      .map(({ path, ...item }) => ({ ...item, href: `/w/${id}${path}` })),
  }));
  return (
    <WorkspaceContext value={{ me: me.data, workspace: workspace.data }}>
      <AppShell
        home={`/w/${id}`}
        groups={groups}
        navLabel="Workspace"
        account={me.data.full_name || me.data.email}
        switcher={<Switcher me={me.data} id={id} />}
        toolbar={<Notifications key={id} />}
        shortcuts={[
          ...(my_permissions.includes("agents.read") ? [{ href: `/w/${id}/chief`, label: "Ask the Chief of Staff", icon: Sparkles }] : []),
          { href: `/w/${id}/tasks?view=mine`, label: "My tasks", icon: ClipboardCheck },
          { href: `/w/${id}/documents`, label: "Find in documents", icon: FileSearch },
        ]}
        banner={<Standing workspace={workspace.data} />}
      >
        {/* Remounted for each company, so one never shows another's data while loading. */}
        <div key={id}>{children}</div>
      </AppShell>
    </WorkspaceContext>
  );
}
