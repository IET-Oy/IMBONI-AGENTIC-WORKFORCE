import type { Metadata } from "next";
import { AgentPage } from "@/components/agent-page";

export const metadata: Metadata = { title: "AI employee" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/agents/[agentId]">) {
  return <AgentPage agentId={(await params).agentId} />;
}
