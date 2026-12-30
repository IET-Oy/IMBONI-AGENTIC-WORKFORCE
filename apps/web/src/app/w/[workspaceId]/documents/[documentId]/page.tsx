import type { Metadata } from "next";
import { DocumentPage } from "@/components/document-page";

export const metadata: Metadata = { title: "Document" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/documents/[documentId]">) {
  return <DocumentPage documentId={(await params).documentId} />;
}
