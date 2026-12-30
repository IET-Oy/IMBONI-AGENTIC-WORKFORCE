"use client";
import { useEffect, useState, type FormEvent } from "react";
import { Button } from "./button";
import { Loading, Notice } from "./feedback";
import { TextField } from "./field";
import { GlassMessage } from "./glass";
import { SignOutButton } from "./sign-out";
import { supabase } from "./supabase";

type Setup = { factor: string; picture?: string; secret?: string };
const MESSAGES: Record<string, string> = {
  mfa_verification_failed: "That code isn't right. Codes change every 30 seconds, so use the newest one.",
  mfa_challenge_expired: "That took too long. Enter the newest code.",
  over_request_rate_limit: "Too many attempts. Wait a few minutes and try again.",
};

/** The app to confirm with: the one that was set up before, or a new one with its picture to scan. */
async function prepare(): Promise<Setup> {
  const { mfa } = supabase().auth;
  const { data, error } = await mfa.listFactors();
  if (error) throw error;
  const ready = data.totp.find((factor) => factor.status === "verified");
  if (ready) return { factor: ready.id };
  // One that was begun but never confirmed can't be used, because its picture is only shown once.
  for (const factor of data.all.filter(({ status }) => status === "unverified")) await mfa.unenroll({ factorId: factor.id });
  const made = await mfa.enroll({ factorType: "totp", friendlyName: `Imboni ${new Date().toISOString().slice(0, 16)}`, issuer: "Imboni" });
  if (made.error) throw made.error;
  return { factor: made.data.id, picture: made.data.totp.qr_code, secret: made.data.totp.secret };
}

/** The second step of signing in. The API refuses everything until it is done, so this only asks for it. */
export function TwoStep({ done }: { done: () => void }) {
  const [setup, setSetup] = useState<Setup>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let left = false;
    prepare().then((found) => !left && setSetup(found), () => !left && setError("Sign-in can't be reached. Reload the page to try again."));
    return () => { left = true; };
  }, []);

  async function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const code = String(new FormData(event.currentTarget).get("code")).replaceAll(/\s/g, "");
    setBusy(true);
    setError("");
    try {
      const { error: problem } = await supabase().auth.mfa.challengeAndVerify({ factorId: setup!.factor, code });
      if (problem) setError(MESSAGES[problem.code ?? ""] ?? "That didn't work. Try again in a moment.");
      else done();
    } catch {
      setError("Can't reach Imboni. Check your connection and try again.");
    }
    setBusy(false);
  }

  return (
    <GlassMessage>
      <h1 className="text-2xl font-semibold">{setup?.picture ? "Protect your sign-in" : "Confirm it's you"}</h1>
      {error && <Notice tone="error">{error}</Notice>}
      {!setup && !error && <Loading label="Preparing the second step" />}
      {setup && (
        <form onSubmit={confirm} className="space-y-5">
          {setup.picture ? (
            <>
              <p>Administrators sign in with a password <strong>and</strong> a code from their phone. Scan this with an authenticator app, such as Google Authenticator or 1Password.</p>
              {/* A drawing made by the sign-in service for this moment, so there is nothing to optimise. */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={setup.picture} alt="Picture to scan with an authenticator app" className="mx-auto size-48 rounded-xl bg-white p-3" />
              <p className="text-sm">Can&apos;t scan it? Type this into the app: <code className="font-semibold break-all select-all">{setup.secret}</code></p>
            </>
          ) : <p>Enter the code that your authenticator app shows for Imboni.</p>}
          <TextField label="Code" name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]{6,7}" maxLength={7} hint="Six numbers" required autoFocus />
          <div className="flex flex-wrap gap-2"><Button type="submit" busy={busy}>Confirm</Button><SignOutButton /></div>
        </form>
      )}
      {!setup && error && <SignOutButton />}
    </GlassMessage>
  );
}
