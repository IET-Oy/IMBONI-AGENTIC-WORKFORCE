"use client";
import { createContext, useContext } from "react";
import type { Me, Permission, Workspace } from "@/lib/api/client";

type Value = { workspace: Workspace; me: Me };
export const WorkspaceContext = createContext<Value | null>(null);

export function useWorkspace() {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace must be used inside a workspace page");
  return {
    ...value,
    /** Hides what a person can't use. The API makes the real decision. */
    can: (permission: Permission) => value.workspace.my_permissions.includes(permission),
    /** False in a suspended or deactivated company, where nothing can be changed. */
    open: value.workspace.status === "active",
  };
}
