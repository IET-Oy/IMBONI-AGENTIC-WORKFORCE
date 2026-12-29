import type { Metadata } from "next";
import { InitiativePage } from "@/components/initiative-page";

export const metadata: Metadata = { title: "Chief of Staff" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/chief/[initiativeId]">) {
  return <InitiativePage initiativeId={(await params).initiativeId} />;
}
