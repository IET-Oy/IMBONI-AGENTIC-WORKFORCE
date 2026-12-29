import type { Metadata } from "next";
import { LoginForm } from "@ui/auth-forms";
import { AuthLayout } from "@ui/auth-layout";
import { safePath } from "@ui/safe-path";

export const metadata: Metadata = { title: "Sign in" };

export default async function Page({ searchParams }: PageProps<"/login">) {
  const { next } = await searchParams;
  return (
    <AuthLayout title="Platform administration" description="For Imboni staff only. To work in a company, use the company app.">
      <LoginForm signInOnly next={safePath(typeof next === "string" ? next : null)} />
    </AuthLayout>
  );
}
