"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { SignOutButton } from "@/components/sign-out";
import { Button } from "@/components/ui/button";
import { Loading, Notice } from "@/components/ui/feedback";
import { api, unwrap } from "@/lib/api/client";
import { meQuery } from "@/lib/api/queries";
import { ROLES } from "@/lib/labels";

export function AcceptInvitation({ token }: { token: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const me = useQuery(meQuery());
  const preview = useQuery({
    queryKey: ["invitation", token],
    staleTime: Infinity,
    enabled: token.length >= 20,
    queryFn: () => unwrap(api.POST("/v1/invitations/preview", { body: { token } })),
  });
  const accept = useMutation({
    mutationFn: () => unwrap(api.POST("/v1/invitations/accept", { body: { token } })),
    onSuccess: async ({ workspace_id }) => {
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      router.replace(`/w/${workspace_id}`);
    },
  });
  const signedInAs = me.data && (
    <p className="text-muted text-sm wrap-break-word">You are signed in as {me.data.email}.</p>
  );
  if (token.length < 20) {
    return <Notice tone="error">This invitation link is incomplete. Ask for the full link.</Notice>;
  }
  if (preview.error) {
    return (
      <div className="space-y-4">
        <Notice tone="error">{preview.error.message}</Notice>
        {signedInAs}
        <SignOutButton />
      </div>
    );
  }
  if (!preview.data) return <Loading rows={2} />;
  const { workspace_name, role } = preview.data;
  return (
    <div className="space-y-5">
      <p>
        You&apos;re invited to <strong>{workspace_name}</strong> as {ROLES[role].label}.{" "}
        {ROLES[role].description}.
      </p>
      {signedInAs}
      {accept.error && <Notice tone="error">{accept.error.message}</Notice>}
      <Button className="w-full" busy={accept.isPending || accept.isSuccess} onClick={() => accept.mutate()}>
        Join {workspace_name}
      </Button>
    </div>
  );
}
