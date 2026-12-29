import type { Metadata } from "next";
import { RunPage } from "@/components/run-page";

export const metadata: Metadata = { title: "AI work" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/work/[runId]">) {
  return <RunPage runId={(await params).runId} />;
}
