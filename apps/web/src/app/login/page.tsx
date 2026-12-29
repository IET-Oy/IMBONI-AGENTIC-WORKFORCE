import type { Metadata } from "next";
import { LoginForm } from "@/components/auth-forms";
import { AuthLayout } from "@/components/auth-layout";
import { Notice } from "@/components/ui/feedback";
import { safePath } from "@/lib/safe-path";

export const metadata: Metadata = { title: "Sign in" };

export default async function Page({ searchParams }: PageProps<"/login">) {
  const { next, notice } = await searchParams;
  return (
    <AuthLayout title="Sign in">
      {notice === "link" && (
        <div className="mb-6">
          <Notice>
            If you were confirming your email, sign in to continue. If a link has expired, request a new one.
          </Notice>
        </div>
      )}
      <LoginForm next={safePath(typeof next === "string" ? next : null)} />
    </AuthLayout>
  );
}
