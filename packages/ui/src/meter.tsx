import type { LucideIcon } from "lucide-react";
import { smooth } from "./smooth";

/** How much of a limit is used, drawn like the brightness slider of a phone. The words on it say the same as the bar. */
export function Meter({ label, used, limit, text, icon: Icon }: { label: string; used: number; limit: number; text: string; icon?: LucideIcon }) {
  const share = limit > 0 ? Math.min(100, (used / limit) * 100) : 100;
  const full = share >= 100;
  return (
    <div className="bg-(--well) relative isolate flex min-h-12 items-center gap-3 overflow-hidden rounded-full px-4 py-2 text-sm">
      <div aria-hidden className={`absolute inset-y-0 left-0 -z-10 ${full ? "bg-bad-soft" : "bg-selected"}`} style={{ width: `${share}%` }} />
      {Icon && <Icon aria-hidden className="size-5 shrink-0" />}
      <span className="min-w-0 flex-1 font-semibold">{label}</span>
      <span className="tabular-nums">{text}{full && <em>, used up</em>}</span>
    </div>
  );
}

/** A number as a widget of a phone's home screen: a round coloured button, the number and what it counts. */
export function Tile({ label, value, note, icon: Icon, color, urgent = false }: { label: string; value: number; note?: string; icon: LucideIcon; color: string; urgent?: boolean }) {
  return (
    <span className="flex h-full flex-wrap items-center gap-3">
      <span className="grid size-12 shrink-0 place-items-center rounded-full text-white shadow-(--control-lift)" style={{ background: urgent ? "#c22f22" : color }}>
        <Icon aria-hidden className="size-5" />
      </span>
      <span className="order-last min-w-0 basis-full self-start sm:order-none sm:flex-1 sm:basis-0 sm:self-auto">
        <span className="block text-sm font-semibold">{label}</span>
        {note && <em className={`block text-sm ${urgent ? "text-bad" : "text-muted"}`}>{note}</em>}
      </span>
      <span className="figure ml-auto text-4xl">{value.toLocaleString("en")}</span>
    </span>
  );
}

/** A number with a small line of how it went day by day. The note says what the line counts. */
export function TrendTile({ label, value, note, days, icon: Icon, color }: { label: string; value: number; note: string; days: number[]; icon: LucideIcon; color: string }) {
  const top = Math.max(1, ...days);
  const path = smooth(days.map((day, i) => [(i / Math.max(1, days.length - 1)) * 100, 28 - (day / top) * 24]));
  return (
    <span className="flex h-full flex-col justify-between gap-3">
      <span className="flex items-start gap-3">
        <span className="grid size-12 shrink-0 place-items-center rounded-full text-white shadow-(--control-lift)" style={{ background: color }}>
          <Icon aria-hidden className="size-5" />
        </span>
        <span className="min-w-0">
          <span className="block text-3xl leading-none font-bold tabular-nums">{value.toLocaleString("en")}</span>
          <span className="mt-1 block text-sm font-medium">{label}</span>
        </span>
      </span>
      <span>
        <svg aria-hidden viewBox="0 0 100 30" preserveAspectRatio="none" className="block h-7 w-full overflow-visible">
          <path d={path} fill="none" stroke={`light-dark(${color}, color-mix(in oklab, ${color}, white 45%))`} strokeWidth={2} strokeLinecap="round" vectorEffect="non-scaling-stroke" />
        </svg>
        <span className="text-muted mt-1 block text-sm">{note}</span>
      </span>
    </span>
  );
}

/** How much of a limit is used, as a ring. */
export function Ring({ label, used, limit, text, color }: { label: string; used: number; limit: number; text: string; color: string }) {
  const share = limit > 0 ? Math.min(100, (used / limit) * 100) : 100;
  return (
    <div className="min-w-0 text-center text-sm">
      <div className="relative mx-auto size-20">
        <svg aria-hidden viewBox="0 0 36 36" className="size-full -rotate-90">
          <circle cx="18" cy="18" r="15.5" fill="none" stroke="var(--well)" strokeWidth="3.5" />
          {share > 0 && <circle cx="18" cy="18" r="15.5" fill="none" stroke={share >= 100 ? "var(--bad)" : color} strokeWidth="3.5" strokeLinecap="round" pathLength={100} strokeDasharray={`${share} 100`} />}
        </svg>
        <span className="absolute inset-0 grid place-items-center font-bold tabular-nums">{Math.floor(share)}%</span>
      </div>
      <p className="mt-2 font-semibold">{label}</p>
      <p className="text-muted tabular-nums">{text}</p>
    </div>
  );
}
