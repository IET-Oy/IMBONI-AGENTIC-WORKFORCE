"use client";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { ErrorState, Loading } from "@/components/ui/feedback";
import { meQuery } from "@/lib/api/queries";

/** Sends people to their company, or to set one up. */
export default function Home() {
  const router = useRouter();
  const me = useQuery(meQuery());
  useEffect(() => {
    if (!me.data) return;
    const first = me.data.workspaces[0];
    router.replace(first ? `/w/${first.id}` : "/onboarding");
  }, [me.data, router]);
  return (
    <main className="mx-auto max-w-md pt-24">
      <h1 className="sr-only">Imboni</h1>
      {me.error ? <ErrorState error={me.error} retry={() => me.refetch()} /> : <Loading label="Opening your workspace" />}
    </main>
  );
}
