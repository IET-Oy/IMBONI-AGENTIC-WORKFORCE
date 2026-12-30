import type { Metadata } from "next";
import { WorkflowPage } from "@/components/workflow-page";

export const metadata: Metadata = { title: "Workflow" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/workflows/[workflowId]">) {
  return <WorkflowPage workflowId={(await params).workflowId} />;
}
