import type { ReactNode } from "react";
import { Card } from "@ui/feedback";

export function GovernanceSection({ title, about, action, children }: { title: string; about: string; action?: ReactNode; children: ReactNode }) {
  return (
    <Card>
      <div className="border-line flex flex-wrap items-start justify-between gap-3 border-b p-4 sm:p-5">
        <div className="max-w-2xl min-w-0"><h2 className="font-semibold">{title}</h2><p className="text-muted mt-1 text-sm">{about}</p></div>
        {action}
      </div>
      {children}
    </Card>
  );
}
