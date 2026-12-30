"use client";
import { usePathname } from "next/navigation";

/** The five photos behind the glass, and the parts of both apps that have each. Neighbours in the menu differ. */
const SCENES = {
  river: ["", "approvals", "departments", "governance", "settings", "projects", "accounts"],
  kites: ["tasks", "reports", "members", "billing"],
  waves: ["workflows", "performance", "ai", "usage", "plans"],
  boat: ["work", "documents", "roles", "audit", "staff", "companies"],
  lagoon: ["login", "chief", "messages", "agents", "integrations", "health"],
} as const;

export function sceneOf(path: string) {
  const [first = "", , part = ""] = path.split("/").filter(Boolean);
  const name = first === "w" ? part : first;
  return Object.entries(SCENES).find(([, parts]) => (parts as readonly string[]).includes(name))?.[0] ?? "lagoon";
}

/** The photo of the page you are on. It stands still behind everything and fades into the next one. */
export const Scene = () => <div aria-hidden className="scene" data-scene={sceneOf(usePathname())} />;
