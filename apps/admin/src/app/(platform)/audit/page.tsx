import type { Metadata } from "next";
import { PlatformAudit } from "@/components/service";

export const metadata: Metadata = { title: "Audit log" };
export default function Page() {
  return <PlatformAudit />;
}
