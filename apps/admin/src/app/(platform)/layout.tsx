import { Suspense, type ReactNode } from "react";
import { PlatformShell } from "@/components/platform-shell";
import { Loading } from "@ui/feedback";

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <PlatformShell>
      <Suspense fallback={<Loading />}>{children}</Suspense>
    </PlatformShell>
  );
}
