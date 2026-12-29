import type { Metadata } from "next";
import { SignupForm } from "@ui/auth-forms";
import { AuthLayout } from "@ui/auth-layout";
import { safePath } from "@ui/safe-path";

export const metadata: Metadata = { title: "Create an account" };

export default async function Page({ searchParams }: PageProps<"/signup">) {
  const { next } = await searchParams;
  return (
    <AuthLayout title="Create your account" description="Next, you'll set up your company or join one that invited you.">
      <SignupForm next={safePath(typeof next === "string" ? next : null)} />
    </AuthLayout>
  );
}
