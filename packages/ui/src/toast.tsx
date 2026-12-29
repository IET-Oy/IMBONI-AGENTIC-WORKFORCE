"use client";
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { CircleCheck } from "lucide-react";

const ToastContext = createContext<(message: string) => void>(() => {});
/** Confirms something the server has already accepted. Show failures next to their cause instead. */
export const useToast = () => useContext(ToastContext);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<{ id: number; message: string }>();
  const show = useCallback((message: string) => {
    const id = Date.now();
    setToast({ id, message });
    setTimeout(() => setToast((current) => (current?.id === id ? undefined : current)), 5000);
  }, []);
  return (
    <ToastContext value={show}>
      {children}
      <div
        role="status"
        className="pointer-events-none fixed inset-x-4 bottom-20 z-50 flex justify-center md:bottom-6"
      >
        {toast && (
          <p className="bg-ink text-canvas flex items-center gap-2 rounded-lg px-4 py-3 text-sm font-medium shadow-lg">
            <CircleCheck aria-hidden className="size-4 shrink-0" />
            {toast.message}
          </p>
        )}
      </div>
    </ToastContext>
  );
}
