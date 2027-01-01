import type { Metadata } from "next";
import { Schedules } from "@/components/schedules";

export const metadata: Metadata = { title: "Schedules" };
export default function Page() {
  return <Schedules />;
}
