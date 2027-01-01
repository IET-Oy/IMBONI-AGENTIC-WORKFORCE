import type { Metadata } from "next";
import { ReportingCentre } from "@/components/centre";

export const metadata: Metadata = { title: "Reporting centre" };
export default function Page() {
  return <ReportingCentre />;
}
