import type { Metadata } from "next";
import { Runs } from "@/components/runs";

export const metadata: Metadata = { title: "AI work" };
export default function Page() {
  return <Runs />;
}
