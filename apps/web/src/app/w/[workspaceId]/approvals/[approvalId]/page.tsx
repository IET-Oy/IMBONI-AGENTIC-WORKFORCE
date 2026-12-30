import type { Metadata } from "next";
import { ApprovalPage } from "@/components/approval-page";

export const metadata: Metadata = { title: "Approval" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/approvals/[approvalId]">) {
  return <ApprovalPage approvalId={(await params).approvalId} />;
}
