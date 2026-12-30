"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Button } from "./button";
import { Dialog } from "./dialog";
import { Badge, Card, Loading, Notice } from "./feedback";
import { TextField } from "./field";
import { GlassMessage } from "./glass";
import { SignOutButton } from "./sign-out";
import { supabase } from "./supabase";
import { formatDate } from "./time";
import { useToast } from "./toast";

type Setup = { factor: string; picture?: string; secret?: string };
const MESSAGES: Record<string, string> = {
  mfa_verification_failed: "That code isn't right. Codes change every 30 seconds, so use the newest one.",
  mfa_challenge_expired: "That took too long. Enter the newest code.",
  over_request_rate_limit: "Too many attempts. Wait a few minutes and try again.",
};

/** The app to confirm with: the one that was set up before, or a new one with its picture to scan. */
async function prepare(another: boolean): Promise<Setup> {
  const { mfa } = supabase().auth;
  const { data, error } = await mfa.listFactors();
  if (error) throw error;
  const ready = data.totp.find((factor) => factor.status === "verified");
  if (ready && !another) return { factor: ready.id };
  // One that was begun but never confirmed can't be used, because its picture is only shown once.
  for (const factor of data.all.filter(({ status }) => status === "unverified")) await mfa.unenroll({ factorId: factor.id });
  const made = await mfa.enroll({ factorType: "totp", friendlyName: `Imboni ${new Date().toISOString().slice(0, 19)}`, issuer: "Imboni" });
  if (made.error) throw made.error;
  return { factor: made.data.id, picture: made.data.totp.qr_code, secret: made.data.totp.secret };
}

/** Asks for the code of an app, after showing the picture for a new one. The API is what refuses everything until this is done. */
export function CodeForm({ done, another = false, title, reason, cancel }: {
  done: () => void;
  /** Add an app, although there is one already. */
  another?: boolean;
  title?: (isNew: boolean) => ReactNode;
  reason?: string;
  cancel: ReactNode;
}) {
  const [setup, setSetup] = useState<Setup>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let left = false;
    prepare(another).then((found) => !left && setSetup(found), () => !left && setError("Sign-in can't be reached. Reload the page to try again."));
    return () => { left = true; };
  }, [another]);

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
    <div className="space-y-4">
      {title?.(Boolean(setup?.picture))}
      {error && <Notice tone="error">{error}</Notice>}
      {!setup && !error && <Loading label="Preparing the second step" />}
      {setup && (
        <form onSubmit={confirm} className="space-y-5">
          {reason && <p>{reason}</p>}
          {setup.picture ? (
            <>
              <p>You sign in with your password <strong>and</strong> a code from your phone. Scan this with an authenticator app, such as Google Authenticator or 1Password.</p>
              {/* A drawing made by the sign-in service for this moment, so there is nothing to optimise. */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={setup.picture} alt="Picture to scan with an authenticator app" className="mx-auto size-48 rounded-xl bg-white p-3" />
              <p className="text-sm">Can&apos;t scan it? Type this into the app: <code className="font-semibold break-all select-all">{setup.secret}</code></p>
            </>
          ) : <p>Enter the code that your authenticator app shows for Imboni.</p>}
          <TextField label="Code" name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]{6,7}" maxLength={7} hint="Six numbers" required autoFocus />
          {!setup.picture && <p className="text-muted text-sm">Lost your phone? <em>Ask Imboni&apos;s support to remove the second step.</em></p>}
          <div className="flex flex-wrap gap-2"><Button type="submit" busy={busy}>Confirm</Button>{cancel}</div>
        </form>
      )}
      {!setup && error && cancel}
    </div>
  );
}

/** In place of the whole app, until the sign-in is confirmed. */
export const TwoStep = ({ done, reason }: { done: () => void; reason: string }) => (
  <GlassMessage>
    <CodeForm done={done} reason={reason} cancel={<SignOutButton />}
      title={(isNew) => <h1 className="text-2xl font-semibold">{isNew ? "Protect your sign-in" : "Confirm it's you"}</h1>} />
  </GlassMessage>
);

const APPS = ["authenticator-apps"];

/** Where people turn it on and off for themselves. With `required`, going without isn't possible. */
export function TwoStepCard({ required, onAdded }: { required?: string; onAdded?: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<string>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const apps = useQuery({
    queryKey: APPS,
    queryFn: async () => {
      const { data, error: problem } = await supabase().auth.mfa.listFactors();
      if (problem) throw problem;
      return data.totp.filter(({ status }) => status === "verified");
    },
  });
  const count = apps.data?.length ?? 0;
  const last = count === 1;

  async function remove() {
    setBusy(true);
    setError("");
    const { auth } = supabase();
    const { error: problem } = await auth.mfa.unenroll({ factorId: removing! });
    if (problem) setError("That didn't work. Try again in a moment.");
    else {
      await auth.refreshSession();
      setRemoving(undefined);
      toast(last ? "Two-step sign-in is off" : "The app was removed");
      await queryClient.invalidateQueries();
    }
    setBusy(false);
  }

  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">Two-step sign-in</h2>
        {apps.data && <Badge tone={count ? "good" : "warn"}>{count ? "On" : "Off"}</Badge>}
      </div>
      <p className="text-muted mt-1 text-sm">A code from your phone, <em>as well as your password</em>. Someone who learns your password still can&apos;t get in.</p>
      {apps.error && <div className="mt-4"><Notice tone="error">Your authenticator apps can&apos;t be shown now. Reload the page to try again.</Notice></div>}
      {count > 0 && (
        <ul className="divide-line mt-3 divide-y text-sm">
          {apps.data!.map((app, index) => (
            <li key={app.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <p><strong>Authenticator app {index + 1}</strong> <em className="text-muted">added {formatDate(app.created_at, Intl.DateTimeFormat().resolvedOptions().timeZone)}</em></p>
              <Button variant="quiet" aria-label={`Remove authenticator app ${index + 1}`} onClick={() => { setError(""); setRemoving(app.id); }}>Remove…</Button>
            </li>
          ))}
        </ul>
      )}
      {last && <p className="mt-2 text-sm">Add a second app on another device, so that losing your phone doesn&apos;t lock you out.</p>}
      {apps.data && count < 5 && (
        <Button variant={count ? "secondary" : "primary"} className="mt-4" onClick={() => setAdding(true)}>{count ? "Add another app" : "Turn on"}</Button>
      )}
      {adding && (
        <Dialog title={count ? "Add another app" : "Turn on two-step sign-in"} onClose={() => setAdding(false)}>
          <CodeForm another cancel={<Button variant="secondary" onClick={() => setAdding(false)}>Cancel</Button>} done={() => {
            setAdding(false);
            onAdded?.();
            toast(count ? "The app was added" : "Two-step sign-in is on");
            queryClient.invalidateQueries();
          }} />
        </Dialog>
      )}
      {removing && (
        <Dialog title={last ? "Turn off two-step sign-in?" : "Remove this app?"} onClose={() => setRemoving(undefined)}>
          <div className="space-y-5">
            {error && <Notice tone="error">{error}</Notice>}
            <p className="text-sm">{!last ? "Its codes stop working. Your other app still works." : required ?? "Your password alone will open your account."}</p>
            <div className="flex flex-wrap justify-end gap-3">
              <Button variant="secondary" onClick={() => setRemoving(undefined)}>Keep it</Button>
              <Button variant="danger" busy={busy} onClick={remove}>{last ? "Turn off" : "Remove"}</Button>
            </div>
          </div>
        </Dialog>
      )}
    </Card>
  );
}
