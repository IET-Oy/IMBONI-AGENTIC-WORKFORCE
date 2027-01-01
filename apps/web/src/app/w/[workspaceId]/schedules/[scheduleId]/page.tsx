import type { Metadata } from "next";
import { SchedulePage } from "@/components/schedule-page";

export const metadata: Metadata = { title: "Schedule" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/schedules/[scheduleId]">) {
  return <SchedulePage scheduleId={(await params).scheduleId} />;
}
