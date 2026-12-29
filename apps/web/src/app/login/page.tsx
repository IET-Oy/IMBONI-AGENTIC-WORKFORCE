import type { Metadata } from "next";
import { LoginForm } from "@ui/auth-forms";
import { AuthLayout } from "@ui/auth-layout";
import { Notice } from "@ui/feedback";
import { safePath } from "@ui/safe-path";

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
