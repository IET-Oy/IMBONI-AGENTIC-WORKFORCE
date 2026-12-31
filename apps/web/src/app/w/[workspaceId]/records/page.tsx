import type { Metadata } from "next";
import { Registers } from "@/components/records";

export const metadata: Metadata = { title: "Records" };
export default function Page() {
  return <Registers />;
}
