import type { Metadata } from "next";
import { ResetPasswordForm } from "@ui/auth-forms";
import { AuthLayout } from "@ui/auth-layout";

export const metadata: Metadata = { title: "Choose a new password" };

export default function Page() {
  return (
    <AuthLayout title="Choose a new password">
      <ResetPasswordForm />
    </AuthLayout>
  );
}
