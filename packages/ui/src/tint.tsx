"use client";
import { usePathname } from "next/navigation";
import { useLayoutEffect } from "react";

/**
 * Which tint the glass has on which page, by the first part of the address (after the company, in the company app).
 * A page that isn't listed is pink. The colours themselves are in glass.css.
 */
export const TINTS: Record<string, string> = {
  chief: "lavender", work: "lavender", approvals: "lavender",
  agents: "cyan",
  departments: "blue", members: "blue", messages: "blue", companies: "blue", accounts: "blue",
  performance: "mint",
  projects: "peach", tasks: "peach", workflows: "peach",
  reports: "champagne", documents: "champagne", plans: "champagne",
  settings: "grey", roles: "grey", governance: "grey", ai: "grey", integrations: "grey", audit: "grey", staff: "grey",
};

export function tintOf(pathname: string) {
  const [, first = "", , inside = ""] = pathname.split("/");
  return TINTS[first === "w" ? inside : first] ?? "pink";
}

/** The same choice as a script, for the first picture. Afterwards PageTint follows the address. */
export const TINT_SCRIPT = `var p=location.pathname.split("/");document.documentElement.dataset.tint=${JSON.stringify(TINTS)}[p[1]==="w"?p[3]:p[1]]||"pink"`;

/** Once per app. The colours fade by themselves, because every layer of glass is mixed from one token. */
export function PageTint() {
  const pathname = usePathname();
  useLayoutEffect(() => { document.documentElement.dataset.tint = tintOf(pathname); }, [pathname]);
  return null;
}
