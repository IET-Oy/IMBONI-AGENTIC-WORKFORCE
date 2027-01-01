"use client";
import { useState } from "react";
import { formatDay } from "./format";
import { smooth } from "./smooth";

/** With a `line`, a colour, the chart is drawn as smooth lines instead of bars. */
export type Series<Row> = { label: string; fill: string; line?: string; value: (row: Row) => number };

/** Steps of 1, 2 or 5 times a power of ten, at most four of them. Whole ones unless all is below one. */
export function scale(highest: number) {
  let step = highest > 0 && highest < 1 ? 1e-6 : 1;
  for (let power = step; step * 4 < highest; power *= 10) step = [1, 2, 5, 10].map((n) => n * power).find((n) => n * 4 >= highest) ?? power * 10;
  const top = step * Math.max(1, Math.ceil(highest / step));
  return { top, ticks: Array.from({ length: Math.round(top / step) + 1 }, (_, i) => top - i * step) };
}

/** Bars or lines for each day or week, with exact values on hover or focus, and as a table. */
export function DayChart<Row extends { day: string }>({ days, series, caption, format = String, first = "Day", name = formatDay, brief, onPick }: {
  days: Row[]; series: readonly Series<Row>[]; caption: string; format?: (value: number) => string; first?: string;
  /** For steps other than days: what to call one, and a shorter form for under the chart. */
  name?: (day: string) => string; brief?: (day: string) => string;
  /** Opens the records behind a day or week. */
  onPick?: (row: NoInfer<Row>) => void;
}) {
  const [active, setActive] = useState<number>();
  const [table, setTable] = useState(false);
  const { top, ticks } = scale(Math.max(...days.flatMap((day) => series.map((s) => s.value(day)))));
  const short = brief ?? ((day: string) =>
    new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${day}T00:00:00Z`)));
  const lines = series.every((s) => s.line);
  // Under lines there is room for more than the first and the last day.
  const every = Math.ceil(days.length / 7);
  const named = lines ? days.filter((_, i) => i % every === Math.floor(every / 2)) : [days[0], days.at(-1)];
  const shown = active === undefined ? undefined : days[active];
  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          {series.length > 1 && series.map(({ label, fill }) => (
            <li key={label} className="flex items-center gap-2"><span aria-hidden className={`${fill} size-2.5 rounded-sm`} />{label}</li>
          ))}
        </ul>
        <button type="button" aria-pressed={table} onClick={() => setTable(!table)} className="text-brand hover:bg-brand-soft min-h-11 rounded-lg px-3 text-sm font-semibold">
          {table ? "Show chart" : "Show table"}
        </button>
      </div>
      {table ? (
        <table className="mt-2 w-full text-sm tabular-nums">
          <caption className="sr-only">{caption}</caption>
          <thead className="border-line border-b text-left">
            <tr><th scope="col" className="py-2">{first}</th>{series.map(({ label }) => <th key={label} scope="col">{label}</th>)}</tr>
          </thead>
          <tbody className="divide-line divide-y">
            {days.map((day) => (
              <tr key={day.day}><th scope="row" className="py-1.5 text-left font-normal">{onPick ? <button type="button" onClick={() => onPick(day)} className="text-brand min-h-8 font-medium underline underline-offset-4">{name(day.day)}</button> : name(day.day)}</th>{series.map(({ label, value }) => <td key={label}>{format(value(day))}</td>)}</tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="mt-3 grid grid-cols-[auto_1fr] gap-x-2">
          <div aria-hidden className="text-muted flex h-44 flex-col justify-between text-right text-xs leading-none tabular-nums">
            {ticks.map((tick) => <span key={tick} className="-my-1.5">{format(tick)}</span>)}
          </div>
          <div className="relative h-44" onPointerLeave={() => setActive(undefined)}>
            <div aria-hidden className="absolute inset-0 flex flex-col justify-between">
              {ticks.map((tick) => <span key={tick} className="bg-line h-px" />)}
            </div>
            {lines && (
              <svg aria-hidden viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 size-full overflow-visible">
                {series.map(({ label, line, value }) => {
                  const path = smooth(days.map((day, i) => [((i + 0.5) / days.length) * 100, 100 - (value(day) / top) * 100]));
                  const [from, to] = [50 / days.length, 100 - 50 / days.length];
                  return (
                    <g key={label}>
                      <path d={`${path}L${to},100L${from},100Z`} fill={line} opacity={0.16} />
                      <path d={path} fill="none" stroke={line} strokeWidth={2.5} strokeLinecap="round" vectorEffect="non-scaling-stroke" />
                    </g>
                  );
                })}
              </svg>
            )}
            <div className="absolute inset-0 flex">
              {days.map((day, index) => (
                <button
                  key={day.day} type="button"
                  aria-label={`${first === "Day" ? "" : `${first} `}${name(day.day)}: ${series.map(({ label, value }) => `${format(value(day))} ${label.toLowerCase()}`).join(", ")}`}
                  onClick={onPick && (() => onPick(day))} onPointerEnter={() => setActive(index)} onFocus={() => setActive(index)} onBlur={() => setActive(undefined)}
                  className={`relative flex min-w-0 flex-1 items-end justify-center gap-0.5 rounded-sm px-px sm:px-0.5 ${active === index ? "bg-sunken/60" : ""}`}
                >
                  {lines ? (active === index || days.length <= 14) && series.map(({ label, fill, value }) => (
                    <span key={label} className={`${fill} border-white absolute left-1/2 size-2 -translate-x-1/2 translate-y-1/2 rounded-full border`} style={{ bottom: `${(value(day) / top) * 100}%` }} />
                  )) : series.map(({ label, fill, value }) => (
                    <span key={label} className={`${fill} max-w-3 min-w-0 flex-1 rounded-t`} style={{ height: `${(value(day) / top) * 100}%` }} />
                  ))}
                </button>
              ))}
            </div>
            {shown && (
              <div
                aria-hidden
                className="glass-float pointer-events-none absolute -top-2 z-10 rounded-lg px-3 py-2 text-sm"
                style={active! < days.length / 2 ? { left: `${((active! + 1) / days.length) * 100}%` } : { right: `${(1 - active! / days.length) * 100}%` }}
              >
                <p className="text-muted text-xs whitespace-nowrap">{first === "Day" ? "" : `${first} `}{name(shown.day)}</p>
                {series.map(({ label, fill, value }) => (
                  <p key={label} className="flex items-center gap-2 whitespace-nowrap">
                    <span className={`${fill} h-0.5 w-3`} /><strong className="tabular-nums">{format(value(shown))}</strong> {label.toLowerCase()}
                  </p>
                ))}
              </div>
            )}
          </div>
          <span />
          <div aria-hidden className={`text-muted mt-2 flex justify-between text-xs ${lines ? "*:flex-1 *:text-center" : ""}`}>
            {named.map((day) => day && <span key={day.day}>{short(day.day)}</span>)}
          </div>
        </div>
      )}
    </div>
  );
}
