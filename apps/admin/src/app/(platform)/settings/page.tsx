import type { Metadata } from "next";
import { ServiceSettings } from "@/components/service";

export const metadata: Metadata = { title: "Settings" };
export default function Page() {
  return <ServiceSettings />;
}
