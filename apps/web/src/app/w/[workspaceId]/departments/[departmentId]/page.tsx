import type { Metadata } from "next";
import { DepartmentPage } from "@/components/department-page";

export const metadata: Metadata = { title: "Department" };
export default async function Page({ params }: PageProps<"/w/[workspaceId]/departments/[departmentId]">) {
  return <DepartmentPage departmentId={(await params).departmentId} />;
}
