import type { Metadata } from "next";
import { UsagePage } from "@/components/reports";

export const metadata: Metadata = { title: "Usage and costs" };
export default function Page() {
  return <UsagePage />;
}
