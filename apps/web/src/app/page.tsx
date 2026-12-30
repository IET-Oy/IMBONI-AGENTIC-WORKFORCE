"use client";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { CannotOpen } from "@ui/app-shell";
import { GlassMessage } from "@ui/glass";
import { Loading } from "@ui/feedback";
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
  if (me.error) {
    return <CannotOpen title="We can't open Imboni" message={me.error.message} retry={() => me.refetch()} />;
  }
  return (
    <GlassMessage>
      <h1 className="sr-only">Imboni</h1>
      <Loading label="Opening your workspace" />
    </GlassMessage>
  );
}
