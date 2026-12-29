"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AuthLayout } from "@/components/auth-layout";
import { SignOutButton } from "@/components/sign-out";
import { Button, buttonClass } from "@/components/ui/button";
import { Loading, Notice } from "@/components/ui/feedback";
import { api, unwrap } from "@/lib/api/client";
import { meQuery } from "@/lib/api/queries";

const WorkspaceFields = dynamic(() => import("@/components/workspace-fields"), {
  ssr: false,
  loading: () => <Loading />,
});

export default function Page() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const me = useQuery(meQuery());
  const create = useMutation({
    mutationFn: (form: FormData) => {
      const text = (key: string) => String(form.get(key));
      return unwrap(
        api.POST("/v1/workspaces", {
          body: { name: text("name"), country: text("country"), currency: text("currency"), timezone: text("timezone") },
        }),
      );
    },
    onSuccess: async ({ workspace_id }) => {
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      router.replace(`/w/${workspace_id}`);
    },
  });
  const existing = me.data?.workspaces[0];
  return (
    <AuthLayout title="Set up your company" description="Each company gets its own private workspace. You can change these details later.">
      <form
        className="space-y-5"
        onSubmit={(event) => {
          event.preventDefault();
          create.mutate(new FormData(event.currentTarget));
        }}
      >
        {create.error && <Notice tone="error">{create.error.message}</Notice>}
        <WorkspaceFields />
        <Button type="submit" busy={create.isPending || create.isSuccess} className="w-full">
          Create workspace
        </Button>
      </form>
      <div className="mt-4 flex flex-wrap justify-between gap-2">
        {existing && (
          <Link href={`/w/${existing.id}`} className={buttonClass("quiet")}>
            Back to {existing.name}
          </Link>
        )}
        <SignOutButton />
      </div>
    </AuthLayout>
  );
}
