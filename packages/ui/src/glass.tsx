import type { ReactNode } from "react";

/** The whole app on one clear sheet of glass, with a small dock beside it on a large screen. What is inside scrolls, never the sheet. */
export const GlassScreen = ({ children, dock, className = "" }: { children: ReactNode; dock?: ReactNode; className?: string }) => (
  <div className="flex h-dvh items-center justify-center gap-3 p-(--pane-gap) pt-[max(var(--pane-gap),env(safe-area-inset-top))]">
    {dock && <div className="hidden xl:block">{dock}</div>}
    <div className={`glass-canvas h-full max-w-[110rem] min-w-0 flex-1 ${className}`}>{children}</div>
  </div>
);

/** A message or a loading sign in the middle of an otherwise empty sheet. */
export const GlassMessage = ({ children }: { children: ReactNode }) => (
  <GlassScreen className="overflow-y-auto">
    <main className="glass-card mx-auto my-16 w-[calc(100%-2rem)] max-w-md space-y-4 rounded-3xl border p-6">{children}</main>
  </GlassScreen>
);
