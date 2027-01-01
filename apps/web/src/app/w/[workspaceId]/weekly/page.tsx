import type { Metadata } from "next";
import { WeeklyReports } from "@/components/weekly-reports";

export const metadata: Metadata = { title: "Weekly reports" };
export default function Page() {
  return <WeeklyReports />;
}
