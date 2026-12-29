import type { Metadata } from "next";
import { ForgotPasswordForm } from "@/components/auth-forms";
import { AuthLayout } from "@/components/auth-layout";

export const metadata: Metadata = { title: "Reset your password" };

export default function Page() {
  return (
    <AuthLayout title="Reset your password" description="We'll email you a link to choose a new one.">
      <ForgotPasswordForm />
    </AuthLayout>
  );
}
