import type { Metadata } from "next";
import { InformationRequests } from "@/components/information-requests";

export const metadata: Metadata = { title: "Requests" };
export default function Page() {
  return <InformationRequests />;
}
