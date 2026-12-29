import type { Metadata } from "next";
import { ReportView } from "@/components/reports";

export const metadata: Metadata = { title: "Report" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/reports/[reportId]">) {
  return <ReportView reportId={(await params).reportId} />;
}
