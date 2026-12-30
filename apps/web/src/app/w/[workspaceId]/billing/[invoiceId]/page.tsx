import type { Metadata } from "next";
import { InvoicePage } from "@/components/billing";

export const metadata: Metadata = { title: "Invoice" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/billing/[invoiceId]">) {
  return <InvoicePage id={(await params).invoiceId} />;
}
