import type { Metadata } from "next";
import { Companies } from "@/components/companies";

export const metadata: Metadata = { title: "Companies" };
export default function Page() {
  return <Companies />;
}
