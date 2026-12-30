import type { Metadata } from "next";
import { TaskPage } from "@/components/task-page";

export const metadata: Metadata = { title: "Task" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/tasks/[taskId]">) {
  return <TaskPage taskId={(await params).taskId} />;
}
