"use client";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "@/components/workspace-context";
import { agentsQuery, departmentsQuery, membersQuery, rolesQuery } from "./api/queries";

/** Open departments, plus the one a record already has even if it was archived since. */
export function useDepartmentOptions(current?: { id: string | null; name: string | null }) {
  const { workspace } = useWorkspace();
  const { data = [] } = useQuery(departmentsQuery(workspace.id));
  const options = data.filter((d) => d.status === "active").map((d) => ({ value: d.id, label: d.name }));
  if (current?.id && !options.some((o) => o.value === current.id)) {
    options.unshift({ value: current.id, label: current.name ?? "Current department" });
  }
  return options;
}

export function usePeopleOptions(current?: { id: string | null; name: string | null }) {
  const { workspace, can } = useWorkspace();
  const { data } = useQuery({
    ...membersQuery(workspace.id, { status: "active", page_size: 100 }),
    enabled: can("members.read"),
  });
  const options = (data?.items ?? []).map((m) => ({ value: m.id, label: m.full_name || m.email }));
  if (current?.id && !options.some((o) => o.value === current.id)) {
    options.unshift({ value: current.id, label: current.name ?? "Current person" });
  }
  return { options, truncated: (data?.total ?? 0) > 100 };
}

export function useRoles() {
  const { workspace } = useWorkspace();
  return useQuery(rolesQuery(workspace.id)).data ?? [];
}

/** AI employees someone can choose. Tasks can only go to active ones. */
export function useAgentOptions({ activeOnly = false, except, current }: {
  activeOnly?: boolean; except?: string; current?: { id: string; name: string }[];
} = {}) {
  const { workspace, can } = useWorkspace();
  const { data } = useQuery({
    ...agentsQuery(workspace.id, { status: activeOnly ? "active" : undefined, page_size: 100 }),
    enabled: can("agents.read"),
  });
  const options = (data?.items ?? []).filter((a) => a.id !== except).map((a) => ({ value: a.id, label: `${a.display_name} (${a.job_title})` }));
  for (const { id, name } of current ?? []) {
    if (!options.some((o) => o.value === id)) options.unshift({ value: id, label: name });
  }
  return options;
}
