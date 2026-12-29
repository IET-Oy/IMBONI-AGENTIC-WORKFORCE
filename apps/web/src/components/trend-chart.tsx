"use client";
import { useState } from "react";
import { formatDay } from "@ui/format";
import type { Dashboard } from "@/lib/api/client";

const SERIES = [
  { key: "created", label: "Created", fill: "bg-series-1" },
  { key: "completed", label: "Completed", fill: "bg-series-2" },
] as const;

/** Tasks created and completed on each of the last 14 days. */
export function TaskTrend({ days }: { days: Dashboard["task_trend"] }) {
  const [active, setActive] = useState<number>();
  const [table, setTable] = useState(false);
  const highest = Math.max(...days.flatMap((day) => [day.created, day.completed]));
  const step = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000].find((n) => n * 4 >= highest) ?? Math.ceil(highest / 4);
  const top = step * Math.max(1, Math.ceil(highest / step));
  const ticks = Array.from({ length: top / step + 1 }, (_, i) => top - i * step);
  const short = (day: string) =>
    new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${day}T00:00:00Z`));
  const shown = active === undefined ? undefined : days[active];
  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <ul className="flex gap-4 text-sm">
          {SERIES.map(({ key, label, fill }) => (
            <li key={key} className="flex items-center gap-2"><span aria-hidden className={`${fill} size-2.5 rounded-sm`} />{label}</li>
          ))}
        </ul>
        <button type="button" aria-pressed={table} onClick={() => setTable(!table)} className="text-brand hover:bg-brand-soft min-h-11 rounded-lg px-3 text-sm font-semibold">
          {table ? "Show chart" : "Show table"}
        </button>
      </div>
      {table ? (
        <table className="mt-2 w-full text-sm tabular-nums">
          <caption className="sr-only">Tasks created and completed by day</caption>
          <thead className="border-line border-b text-left">
            <tr><th scope="col" className="py-2">Day</th><th scope="col">Created</th><th scope="col">Completed</th></tr>
          </thead>
          <tbody className="divide-line divide-y">
            {days.map((day) => (
              <tr key={day.day}><th scope="row" className="py-1.5 text-left font-normal">{formatDay(day.day)}</th><td>{day.created}</td><td>{day.completed}</td></tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="mt-3 grid grid-cols-[auto_1fr] gap-x-2">
          <div aria-hidden className="text-muted flex h-44 flex-col justify-between text-right text-xs leading-none tabular-nums">
            {ticks.map((tick) => <span key={tick} className="-my-1.5">{tick}</span>)}
          </div>
          <div className="relative h-44" onPointerLeave={() => setActive(undefined)}>
            <div aria-hidden className="absolute inset-0 flex flex-col justify-between">
              {ticks.map((tick) => <span key={tick} className="bg-line h-px" />)}
            </div>
            <div className="absolute inset-0 flex">
              {days.map((day, index) => (
                <button
                  key={day.day} type="button"
                  aria-label={`${formatDay(day.day)}: ${day.created} created, ${day.completed} completed`}
                  onPointerEnter={() => setActive(index)} onFocus={() => setActive(index)} onBlur={() => setActive(undefined)}
                  className={`flex min-w-0 flex-1 items-end justify-center gap-0.5 rounded-sm px-0.5 ${active === index ? "bg-sunken/60" : ""}`}
                >
                  {SERIES.map(({ key, fill }) => (
                    <span key={key} className={`${fill} max-w-3 min-w-0 flex-1 rounded-t`} style={{ height: `${(day[key] / top) * 100}%` }} />
                  ))}
                </button>
              ))}
            </div>
            {shown && (
              <div
                aria-hidden
                className="border-line bg-surface pointer-events-none absolute -top-2 z-10 rounded-lg border px-3 py-2 text-sm shadow-lg"
                style={active! < days.length / 2 ? { left: `${((active! + 1) / days.length) * 100}%` } : { right: `${(1 - active! / days.length) * 100}%` }}
              >
                <p className="text-muted text-xs whitespace-nowrap">{formatDay(shown.day)}</p>
                {SERIES.map(({ key, label, fill }) => (
                  <p key={key} className="flex items-center gap-2 whitespace-nowrap">
                    <span className={`${fill} h-0.5 w-3`} /><strong className="tabular-nums">{shown[key]}</strong> {label.toLowerCase()}
                  </p>
                ))}
              </div>
            )}
          </div>
          <span />
          <div aria-hidden className="text-muted mt-2 flex justify-between text-xs">
            {[days[0], days.at(-1)].map((day) => day && <span key={day.day}>{short(day.day)}</span>)}
          </div>
        </div>
      )}
    </div>
  );
}
