"use client";
import Link from "next/link";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Button } from "./button";
import { Loading, Notice } from "./feedback";
import { TextField } from "./field";
import { SignOutButton } from "./sign-out";
import { supabase } from "./supabase";
import { CodeForm } from "./two-step";

const PASSWORD_MIN = 10;
const link = "text-brand font-semibold underline underline-offset-4";

const MESSAGES: Record<string, string> = {
  invalid_credentials: "That email and password don't match. Check them and try again.",
  email_not_confirmed: "Confirm your email address first. We sent you a link when you signed up.",
  weak_password: `Choose a stronger password of at least ${PASSWORD_MIN} characters.`,
  same_password: "Choose a password you haven't used here before.",
  over_request_rate_limit: "Too many attempts. Wait a few minutes and try again.",
  over_email_send_rate_limit: "Too many emails sent. Wait a few minutes and try again.",
};

function useAuthForm(action: (values: Record<string, string>) => Promise<{ code?: string } | null>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>;
    setBusy(true);
    setError("");
    try {
      const failure = await action(values);
      if (failure) setError(MESSAGES[failure.code ?? ""] ?? "That didn't work. Try again in a moment.");
    } catch {
      setError("Can't reach Imboni. Check your connection and try again.");
    }
    setBusy(false);
  }
  return { busy, error, submit };
}

const callback = (next: string) =>
  `${window.location.origin}/auth/callback?next=${encodeURIComponent(next)}`;

// A full page load, so no data from a previous session stays in memory.
const go = (path: string) => window.location.assign(path);

function Form({ form, submitLabel, children }: { form: ReturnType<typeof useAuthForm>; submitLabel: string; children: ReactNode }) {
  return (
    <form onSubmit={form.submit} className="space-y-5">
      {form.error && <Notice tone="error">{form.error}</Notice>}
      {children}
      <Button type="submit" busy={form.busy} className="w-full">
        {submitLabel}
      </Button>
    </form>
  );
}

/** With `signInOnly`, there is no way to create an account from the page. */
export function LoginForm({ next, signInOnly = false }: { next: string; signInOnly?: boolean }) {
  const form = useAuthForm(async ({ email = "", password = "" }) => {
    const { error } = await supabase().auth.signInWithPassword({ email, password });
    if (!error) go(next);
    return error;
  });
  return (
    <>
      <Form form={form} submitLabel="Sign in">
        <TextField label="Email" name="email" type="email" autoComplete="email" required />
        <TextField label="Password" name="password" type="password" autoComplete="current-password" required />
      </Form>
      {!signInOnly && <div className="mt-6 space-y-3 text-sm">
        <p>
          <Link className={link} href="/forgot-password">Forgot your password?</Link>
        </p>
        <p>
          New to Imboni?{" "}
          <Link className={link} href={`/signup?next=${encodeURIComponent(next)}`}>Create an account</Link>
        </p>
      </div>}
    </>
  );
}

export function SignupForm({ next }: { next: string }) {
  const [sentTo, setSentTo] = useState("");
  const form = useAuthForm(async ({ email = "", password = "", full_name = "" }) => {
    const { data, error } = await supabase().auth.signUp({
      email,
      password,
      options: { data: { full_name: full_name.trim() }, emailRedirectTo: callback(next) },
    });
    if (error) return error;
    if (data.session) go(next);
    else setSentTo(email);
    return null;
  });
  if (sentTo) {
    return (
      <div role="status" className="space-y-3">
        <h2 className="text-lg font-semibold">Check your email</h2>
        <p>
          If <strong className="wrap-break-word">{sentTo}</strong> can be registered, a confirmation link is on
          its way. Open it to finish signing up.
        </p>
        <p className="text-muted text-sm">
          Already have an account? <Link className={link} href={`/login?next=${encodeURIComponent(next)}`}>Sign in</Link>
        </p>
      </div>
    );
  }
  return (
    <>
      <Form form={form} submitLabel="Create account">
        <TextField label="Full name" name="full_name" autoComplete="name" maxLength={120} required />
        <TextField label="Work email" name="email" type="email" autoComplete="email" required />
        <TextField
          label="Password" name="password" type="password" autoComplete="new-password"
          minLength={PASSWORD_MIN} hint={`At least ${PASSWORD_MIN} characters`} required
        />
      </Form>
      <p className="mt-6 text-sm">
        Already have an account?{" "}
        <Link className={link} href={`/login?next=${encodeURIComponent(next)}`}>Sign in</Link>
      </p>
    </>
  );
}

export function ForgotPasswordForm() {
  const [sent, setSent] = useState(false);
  const form = useAuthForm(async ({ email = "" }) => {
    const { error } = await supabase().auth.resetPasswordForEmail(email, {
      redirectTo: callback("/reset-password"),
    });
    if (!error) setSent(true);
    return error;
  });
  if (sent) return <p role="status">If that address has an account, a reset link is on its way.</p>;
  return (
    <Form form={form} submitLabel="Send reset link">
      <TextField label="Email" name="email" type="email" autoComplete="email" required />
    </Form>
  );
}

export function ResetPasswordForm() {
  // The link in an email alone must not open an account that has a second step.
  const [step, setStep] = useState<"looking" | "code" | "password">("looking");
  useEffect(() => {
    supabase().auth.mfa.getAuthenticatorAssuranceLevel().then(({ data }) =>
      setStep(data?.nextLevel === "aal2" && data.currentLevel !== "aal2" ? "code" : "password"));
  }, []);
  const form = useAuthForm(async ({ password = "" }) => {
    const { auth } = supabase();
    const { error } = await auth.updateUser({ password });
    if (error) return error;
    // Whoever knew the old password must not stay signed in somewhere else.
    await auth.signOut({ scope: "others" });
    go("/");
    return null;
  });
  if (step === "looking") return <Loading rows={2} />;
  if (step === "code") return <CodeForm reason="Your account is protected with a second step." done={() => setStep("password")} cancel={<SignOutButton />} />;
  return (
    <Form form={form} submitLabel="Save new password">
      <TextField
        label="New password" name="password" type="password" autoComplete="new-password"
        minLength={PASSWORD_MIN} hint={`At least ${PASSWORD_MIN} characters`} required
      />
    </Form>
  );
}
