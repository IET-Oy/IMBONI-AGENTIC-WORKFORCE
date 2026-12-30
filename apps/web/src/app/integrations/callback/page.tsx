import type { Metadata } from "next";
import { AuthLayout } from "@ui/auth-layout";
import { FinishSignIn } from "@/components/finish-sign-in";

export const metadata: Metadata = { title: "Connecting", referrer: "no-referrer" };
export default async function Page({ searchParams }: PageProps<"/integrations/callback">) {
  const query = await searchParams;
  const one = (key: string) => (typeof query[key] === "string" ? query[key] : "");
  return (
    <AuthLayout title="Connecting the service">
      <FinishSignIn state={one("state")} code={one("code")} realm={one("realmId")} refused={one("error") !== ""} />
    </AuthLayout>
  );
}
