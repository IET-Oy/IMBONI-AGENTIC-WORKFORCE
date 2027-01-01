import type { Metadata } from "next";
import { DailyReportPage } from "@/components/daily-report-page";

export const metadata: Metadata = { title: "Weekly report of a department" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/weekly/[reportId]">) {
  return <DailyReportPage reportId={(await params).reportId} />;
}
