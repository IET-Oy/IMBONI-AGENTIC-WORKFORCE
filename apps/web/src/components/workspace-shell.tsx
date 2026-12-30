"use client";
import { useQuery } from "@tanstack/react-query";
import {
  Bot, BriefcaseBusiness, Building2, ChartNoAxesColumn, FileText, Gauge, KeyRound, Scale, LayoutDashboard, ListTodo, MessagesSquare, Network, Plug, Plus,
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
import { ApiError, type Me, type Permission } from "@/lib/api/client";
import { meQuery, workspaceQuery } from "@/lib/api/queries";
import { Notifications } from "./notifications";
import { WorkspaceContext } from "./workspace-context";

type Item = { path: string; label: string; icon: LucideIcon; needs?: Permission | Permission[]; primary?: boolean };
const NAV: { label: string; items: Item[] }[] = [
  {
    label: "Work",
    items: [
      { path: "", label: "Dashboard", icon: LayoutDashboard, primary: true },
      { path: "/chief", label: "Chief of Staff", icon: Network, needs: "agents.read" },
      { path: "/tasks", label: "Tasks", icon: ListTodo, needs: "tasks.read", primary: true },
      { path: "/workflows", label: "Workflows", icon: Workflow, needs: ["workflows.read", "workflows.run"] },
      { path: "/work", label: "AI work", icon: BriefcaseBusiness, needs: "agents.read" },
      { path: "/approvals", label: "Approvals", icon: ShieldCheck, needs: "approvals.read", primary: true },
      { path: "/messages", label: "Messages", icon: MessagesSquare, needs: "messages.read", primary: true },
      { path: "/documents", label: "Documents", icon: FileText, needs: "documents.read" },
      { path: "/performance", label: "Performance", icon: Gauge, needs: "reports.read" },
      { path: "/reports", label: "Reports", icon: ChartNoAxesColumn, needs: "reports.read" },
    ],
  },
  {
    label: "Workforce",
    items: [
      { path: "/agents", label: "AI employees", icon: Bot, needs: "agents.read" },
      { path: "/departments", label: "Departments", icon: Building2 },
      { path: "/members", label: "People", icon: UsersRound, needs: "members.read" },
    ],
  },
  {
    label: "Company",
    items: [
      { path: "/roles", label: "Roles", icon: KeyRound },
      { path: "/governance", label: "Governance", icon: Scale, needs: "agents.read" },
      { path: "/ai", label: "AI settings", icon: SlidersHorizontal, needs: "ai.manage" },
      { path: "/integrations", label: "Integrations", icon: Plug },
      { path: "/audit", label: "Audit log", icon: ScrollText, needs: "audit.read" },
      { path: "/settings", label: "Settings", icon: Settings },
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
  const { status, my_permissions } = workspace.data;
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
        banner={status !== "active" && (
          <Notice tone="warn">
            This company is {status === "cancelled" ? "deactivated" : status}. You can view it, but not make changes.
          </Notice>
        )}
      >
        {/* Remounted for each company, so one never shows another's data while loading. */}
        <div key={id}>{children}</div>
      </AppShell>
    </WorkspaceContext>
  );
}
