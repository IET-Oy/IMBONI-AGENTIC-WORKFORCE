import type { Metadata } from "next";
import { AcceptInvitation } from "@/components/accept-invitation";
import { AuthLayout } from "@/components/auth-layout";

export const metadata: Metadata = { title: "Join a workspace" };

export default async function Page({ searchParams }: PageProps<"/invite">) {
  const { token } = await searchParams;
  return (
    <AuthLayout title="Join a workspace">
      <AcceptInvitation token={typeof token === "string" ? token : ""} />
    </AuthLayout>
  );
}
