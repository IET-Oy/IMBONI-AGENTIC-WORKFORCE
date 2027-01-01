import type { Metadata } from "next";
import { RequestPage } from "@/components/request-page";

export const metadata: Metadata = { title: "Request" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/requests/[requestId]">) {
  return <RequestPage requestId={(await params).requestId} />;
}
