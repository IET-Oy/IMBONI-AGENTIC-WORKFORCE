import type { Metadata } from "next";
import { AgentWizard } from "@/components/agent-wizard";

export const metadata: Metadata = { title: "Add an AI employee" };
export default function Page() {
  return <AgentWizard />;
}
