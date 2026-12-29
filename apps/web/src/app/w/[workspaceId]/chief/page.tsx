import type { Metadata } from "next";
import { ChiefOfStaff } from "@/components/chief";

export const metadata: Metadata = { title: "Chief of Staff" };
export default function Page() {
  return <ChiefOfStaff />;
}
