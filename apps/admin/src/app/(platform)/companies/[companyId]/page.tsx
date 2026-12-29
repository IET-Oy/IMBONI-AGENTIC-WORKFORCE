import type { Metadata } from "next";
import { CompanyView } from "@/components/companies";

export const metadata: Metadata = { title: "Company" };
export default async function Page({ params }: PageProps<"/companies/[companyId]">) {
  return <CompanyView id={(await params).companyId} />;
}
