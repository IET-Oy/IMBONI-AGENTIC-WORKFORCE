import { Suspense } from "react";
import { WorkspaceShell } from "@/components/workspace-shell";
import { Loading } from "@/components/ui/feedback";

export default async function Layout({ children, params }: LayoutProps<"/w/[workspaceId]">) {
  const { workspaceId } = await params;
  return (
    <WorkspaceShell id={workspaceId}>
      <Suspense fallback={<Loading />}>{children}</Suspense>
    </WorkspaceShell>
  );
}
