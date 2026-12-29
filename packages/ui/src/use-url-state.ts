"use client";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

/** Filters live in the address, so a view can be refreshed, shared and stepped back through. */
export function useUrlState() {
  const params = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  return {
    get: (key: string) => params.get(key) ?? "",
    page: Math.max(1, Number.parseInt(params.get("page") ?? "1", 10) || 1),
    set(changes: Record<string, string | number | undefined>) {
      const next = new URLSearchParams(params);
      if (!("page" in changes)) next.delete("page");
      for (const [key, value] of Object.entries(changes)) {
        if (value === undefined || value === "" || (key === "page" && value === 1)) next.delete(key);
        else next.set(key, String(value));
      }
      const query = next.toString();
      router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
    },
  };
}
