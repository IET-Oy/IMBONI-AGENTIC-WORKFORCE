import type { Metadata } from "next";
import { Governance } from "@/components/governance";

export const metadata: Metadata = { title: "Governance" };
export default function Page() {
  return <Governance />;
}
