"use client";
import { LogOut } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { supabase } from "@/lib/supabase/browser";

export function SignOutButton({ className }: { className?: string }) {
  const [busy, setBusy] = useState(false);
  return (
    <Button
      variant="quiet"
      busy={busy}
      className={className}
      onClick={async () => {
        setBusy(true);
        await supabase().auth.signOut({ scope: "local" });
        window.location.assign("/login");
      }}
    >
      {!busy && <LogOut aria-hidden className="size-4" />}
      Sign out
    </Button>
  );
}
