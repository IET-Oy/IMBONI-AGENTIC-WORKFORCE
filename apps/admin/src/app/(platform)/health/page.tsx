import type { Metadata } from "next";
import { HealthPage } from "@/components/reports";

export const metadata: Metadata = { title: "Health" };
export default function Page() {
  return <HealthPage />;
}
