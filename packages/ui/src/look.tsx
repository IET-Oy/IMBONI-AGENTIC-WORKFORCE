"use client";
import { Moon, Sun } from "lucide-react";
import { useSyncExternalStore } from "react";
import { Segmented } from "./segmented";

/** Day is the default. The choice is kept in this browser. */
const LOOKS = [["day", "Day"], ["evening", "Evening"], ["device", "Same as device"]] as const;
type Look = (typeof LOOKS)[number][0];
const KEY = "imboni-look";

/** Runs before the first picture is drawn, so the wrong one never flashes by. */
export const LookScript = () => (
  <script dangerouslySetInnerHTML={{ __html: `try{var l=localStorage.getItem("${KEY}");if(l==="evening"||l==="device")document.documentElement.dataset.look=l}catch(e){}` }} />
);

const waiting = new Set<() => void>();
const subscribe = (tell: () => void) => { waiting.add(tell); return () => { waiting.delete(tell); }; };
const read = () => (document.documentElement.dataset.look as Look | undefined) ?? "day";

function choose(look: Look) {
  document.documentElement.dataset.look = look;
  try { localStorage.setItem(KEY, look); } catch { /* Not kept, but still used until the page closes. */ }
  waiting.forEach((tell) => tell());
}

/** One press between day and evening. All choices are under "Your account". */
export function LookButton() {
  const evening = useSyncExternalStore(subscribe, () => getComputedStyle(document.documentElement).colorScheme === "dark" || (read() === "device" && matchMedia("(prefers-color-scheme: dark)").matches), () => false);
  const Icon = evening ? Moon : Sun;
  const label = evening ? "Switch to day" : "Switch to evening";
  return (
    <button type="button" aria-label={label} title={label} onClick={() => choose(evening ? "day" : "evening")} className="glass-control border-control hidden size-11 shrink-0 place-items-center rounded-full border sm:grid">
      <Icon aria-hidden className="size-5" />
    </button>
  );
}

export function LookChoice() {
  const look = useSyncExternalStore(subscribe, read, () => "day" as Look);
  return <Segmented label="Appearance" value={look} options={LOOKS} onChange={choose} />;
}
