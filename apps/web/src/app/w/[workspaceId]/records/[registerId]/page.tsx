import type { Metadata } from "next";
import { RegisterPage } from "@/components/records";

export const metadata: Metadata = { title: "Records" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/records/[registerId]">) {
  return <RegisterPage registerId={(await params).registerId} />;
}
