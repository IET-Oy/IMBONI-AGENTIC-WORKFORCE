import type { Metadata } from "next";
import { Workflows } from "@/components/workflows";

export const metadata: Metadata = { title: "Workflows" };
export default function Page() {
  return <Workflows />;
}
