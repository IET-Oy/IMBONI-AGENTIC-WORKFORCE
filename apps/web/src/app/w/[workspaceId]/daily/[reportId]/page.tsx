import type { Metadata } from "next";
import { DailyReportPage } from "@/components/daily-report-page";

export const metadata: Metadata = { title: "Daily report" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/daily/[reportId]">) {
  return <DailyReportPage reportId={(await params).reportId} />;
}
