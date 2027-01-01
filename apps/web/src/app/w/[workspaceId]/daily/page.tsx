import type { Metadata } from "next";
import { DailyReports } from "@/components/daily-reports";

export const metadata: Metadata = { title: "Daily reports" };
export default function Page() {
  return <DailyReports />;
}
