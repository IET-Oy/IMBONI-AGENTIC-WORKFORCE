import type { Metadata } from "next";
import { Plans } from "@/components/service";

export const metadata: Metadata = { title: "Plans" };
export default function Page() {
  return <Plans />;
}
