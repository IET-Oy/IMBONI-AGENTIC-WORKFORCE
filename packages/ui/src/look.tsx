"use client";
import { useSyncExternalStore } from "react";
import { Segmented } from "./segmented";
import { TINT_SCRIPT } from "./tint";

/** Day is the default. The choice is kept in this browser. */
const LOOKS = [["day", "Day"], ["evening", "Evening"], ["device", "Same as device"]] as const;
type Look = (typeof LOOKS)[number][0];
const KEY = "imboni-look";

/** Runs before the first picture is drawn, so the wrong one never flashes by. */
export const LookScript = () => (
  <script dangerouslySetInnerHTML={{ __html: `${TINT_SCRIPT};try{var l=localStorage.getItem("${KEY}");if(l==="evening"||l==="device")document.documentElement.dataset.look=l}catch(e){}` }} />
);

const waiting = new Set<() => void>();
const subscribe = (tell: () => void) => { waiting.add(tell); return () => { waiting.delete(tell); }; };
const read = () => (document.documentElement.dataset.look as Look | undefined) ?? "day";

function choose(look: Look) {
  document.documentElement.dataset.look = look;
  try { localStorage.setItem(KEY, look); } catch { /* Not kept, but still used until the page closes. */ }
  waiting.forEach((tell) => tell());
}

export function LookChoice() {
  const look = useSyncExternalStore(subscribe, read, () => "day" as Look);
  return <Segmented label="Appearance" value={look} options={LOOKS} onChange={choose} />;
}
