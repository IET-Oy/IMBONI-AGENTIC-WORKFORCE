"use client";
import { DayChart, type Series } from "@ui/day-chart";
import type { Dashboard } from "@/lib/api/client";

const TASKS: Series<Dashboard["task_trend"][number]>[] = [
  { label: "Created", fill: "bg-series-1", value: (day) => day.created },
  { label: "Completed", fill: "bg-series-2", value: (day) => day.completed },
];
export const TaskTrend = ({ days }: { days: Dashboard["task_trend"] }) => <DayChart days={days} series={TASKS} caption="Tasks created and completed by day" />;
