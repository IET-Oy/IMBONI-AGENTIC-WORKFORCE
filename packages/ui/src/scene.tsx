"use client";
import { usePathname } from "next/navigation";

/**
 * The eight photos behind the glass, and the parts of both apps that have each. Neighbours in the menu differ.
 * Calm skies are behind long lists, and the photos with more to see behind pages with a few large cards.
 */
const SCENES = {
  flock: ["", "schedules", "reports", "billing"],
  gulls: ["login", "chief", "agents", "health"],
  ferry: ["tasks", "members", "audit", "records"],
  surf: ["workflows", "performance", "ai", "usage"],
  trawler: ["work", "governance", "companies", "weekly"],
  lake: ["daily", "approvals", "departments", "settings", "centre"],
  harbour: ["messages", "integrations", "accounts", "staff"],
  forest: ["documents", "roles", "projects", "plans", "requests", "notifications"],
} as const;

export function sceneOf(path: string) {
  const [first = "", , part = ""] = path.split("/").filter(Boolean);
  const name = first === "w" ? part : first;
  return Object.entries(SCENES).find(([, parts]) => (parts as readonly string[]).includes(name))?.[0] ?? "gulls";
}

/** The photo of the page you are on. It stands still behind everything and fades into the next one. */
export const Scene = () => <div aria-hidden className="scene" data-scene={sceneOf(usePathname())} />;
