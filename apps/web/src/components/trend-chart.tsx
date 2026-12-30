"use client";
import { useState } from "react";
import { DayChart, type Series } from "@ui/day-chart";
import { Segmented } from "@ui/segmented";
import type { Dashboard } from "@/lib/api/client";

type Day = Dashboard["trend"][number];
const TASKS: Series<Day>[] = [
  { label: "Tasks created", fill: "bg-series-1", line: "var(--series-1)", value: (day) => day.created },
  { label: "Tasks completed", fill: "bg-series-4", line: "var(--series-4)", value: (day) => day.completed },
];
const AI: Series<Day> = { label: "AI work started", fill: "bg-series-3", line: "var(--series-3)", value: (day) => day.ai_runs };
const PERIODS = [["7", "7 days"], ["30", "30 days"], ["90", "90 days"]] as const;

export function WorkTrend({ days, tasks, ai }: { days: Day[]; tasks: boolean; ai: boolean }) {
  const [period, setPeriod] = useState<(typeof PERIODS)[number][0]>("30");
  const series = [...(tasks ? TASKS : []), ...(ai ? [AI] : [])];
  const shown = days.slice(-Number(period));
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <h2 className="text-lg">Work overview</h2>
        <Segmented label="Period" value={period} options={PERIODS} onChange={setPeriod} />
      </div>
      {shown.some((day) => series.some((s) => s.value(day))) ? (
        <DayChart key={period} days={shown} series={series} caption={`Work in the last ${period} days`} />
      ) : (
        <p className="text-muted py-10 text-center text-sm">No work in the last {period} days.</p>
      )}
    </>
  );
}
