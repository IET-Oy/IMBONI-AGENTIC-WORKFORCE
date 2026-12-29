import type { Metadata } from "next";
import { Staff } from "@/components/service";

export const metadata: Metadata = { title: "Administrators" };
export default function Page() {
  return <Staff />;
}
