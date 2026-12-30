"use client";
import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { buttonClass } from "@ui/button";
import { Loading, Notice } from "@ui/feedback";
import { api, unwrap } from "@/lib/api/client";

const COMPANY = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

/** A service sends people back here. The server checks that the same person started it, minutes ago. */
export function FinishSignIn({ state, code, realm, refused }: { state: string; code: string; realm: string; refused: boolean }) {
  const router = useRouter();
  const workspace_id = state.split(".")[0] ?? "";
  const known = COMPANY.test(workspace_id);
  const { mutate, error } = useMutation({
    mutationFn: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/integrations/sign-in/complete", {
      params: { path: { workspace_id } }, body: { state, code, realm },
    })),
    onSuccess: (made) => router.replace(`/w/${workspace_id}/integrations?connected=${made.id}`),
  });
  const sent = useRef(false);
  const complete = known && code !== "" && !refused;
  useEffect(() => {
    // It works once, so it must not be sent twice.
    if (!complete || sent.current) return;
    sent.current = true;
    mutate();
  }, [complete, mutate]);
  const problem = refused ? "The service didn't allow it, or you cancelled. Nothing was connected." : !complete ? "This link is incomplete. Start again from Integrations." : error?.message;
  if (!problem) return <Loading rows={2} label="Connecting" />;
  return (
    <div className="space-y-4">
      <Notice tone="error">{problem}</Notice>
      <Link href={known ? `/w/${workspace_id}/integrations` : "/"} className={buttonClass("secondary")}>{known ? "Back to Integrations" : "Back to Imboni"}</Link>
    </div>
  );
}
