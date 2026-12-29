import type { Metadata } from "next";
import { Agents } from "@/components/agents";

export const metadata: Metadata = { title: "AI employees" };
export default function Page() {
  return <Agents />;
}
