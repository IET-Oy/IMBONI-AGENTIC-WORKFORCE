import type { Metadata } from "next";
import { WorkflowRunPage } from "@/components/workflow-run-page";

export const metadata: Metadata = { title: "Workflow run" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/workflows/runs/[runId]">) {
  return <WorkflowRunPage runId={(await params).runId} />;
}
