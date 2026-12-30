import type { ReactNode } from "react";

/** The whole app on one sheet of glass, with a small dock beside it on a large screen. What is inside scrolls, never the sheet. */
export const GlassScreen = ({ children, dock, className = "" }: { children: ReactNode; dock?: ReactNode; className?: string }) => (
  <div className="flex h-dvh items-center justify-center gap-3 p-(--pane-gap) pt-[max(var(--pane-gap),env(safe-area-inset-top))]">
    {dock && <div className="hidden xl:block">{dock}</div>}
    <div className={`glass-canvas h-full max-w-[110rem] min-w-0 flex-1 ${className}`}>{children}</div>
  </div>
);

/** A message or a loading sign in the middle of an otherwise empty sheet. */
export const GlassMessage = ({ children }: { children: ReactNode }) => (
  <GlassScreen className="overflow-y-auto">
    <main className="mx-auto max-w-md space-y-4 px-4 py-24">{children}</main>
  </GlassScreen>
);
