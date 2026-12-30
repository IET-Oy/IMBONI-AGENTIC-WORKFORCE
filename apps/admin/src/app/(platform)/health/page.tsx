import type { Metadata } from "next";
import { HealthPage } from "@/components/health";

export const metadata: Metadata = { title: "Health" };
export default function Page() {
  return <HealthPage />;
}
