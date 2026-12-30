"use client";
import { useMutation } from "@tanstack/react-query";
import { api, unwrap, type Document } from "./api/client";

export const MAX_BYTES = 20 * 1024 * 1024;
export const READING = { pending: "Being read", ready: "Readable by AI", unsupported: "No readable text", failed: "Couldn't be read" } as const;
export const VIRUS_CHECK: Record<Document["virus_check"], string> = { unchecked: "Not checked yet", clean: "Checked, nothing found", harmful: "Virus found" };
export const CATEGORIES: Record<Document["category"], string> = {
  policy: "Policy", procedure: "Procedure", contract: "Contract", finance: "Finance", report: "Report", personnel: "Personnel",
  technical: "Technical", marketing: "Marketing", correspondence: "Correspondence", other: "Other",
};
export const VISIBILITY: Record<Document["visibility"], string> = {
  company: "Everyone who can see documents", department: "Only its department", restricted: "Only the uploader and document managers",
};
export const ORIGINS: Record<Document["origin"], string> = { library: "Library", task: "Files of tasks", conversation: "Files of conversations" };
export const categoryOptions = Object.entries(CATEGORIES).map(([value, label]) => ({ value, label }));

/** What really gets sent. The body next to it only satisfies the type. */
const form = (values: Record<string, File | string | null | undefined>) => {
  const body = new FormData();
  for (const [key, value] of Object.entries(values)) if (value) body.set(key, value);
  return () => body;
};

function check(file: File) {
  if (file.size > MAX_BYTES) throw new Error("Files can be up to 20 MB.");
  return file;
}

export const uploadDocument = (workspace_id: string, file: File, more: { department_id?: string | null; origin?: Document["origin"] } = {}) =>
  unwrap(api.POST("/v1/workspaces/{workspace_id}/documents", { params: { path: { workspace_id } }, body: { file: "", origin: "library" }, bodySerializer: form({ file: check(file), ...more }) }));

export const uploadVersion = (workspace_id: string, document_id: string, file: File, note: string) =>
  unwrap(api.POST("/v1/workspaces/{workspace_id}/documents/{document_id}/versions", { params: { path: { workspace_id, document_id } }, body: { file: "", note: "" }, bodySerializer: form({ file: check(file), note }) }));

function saveAs(content: Blob, name: string) {
  const link = window.document.createElement("a");
  link.href = URL.createObjectURL(content);
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}

export const useDownload = (workspace_id: string) =>
  useMutation({
    mutationFn: async ({ id, name, version }: { id: string; name: string; version?: number }) => {
      const content = await unwrap(version
        ? api.GET("/v1/workspaces/{workspace_id}/documents/{document_id}/versions/{number}/content", { params: { path: { workspace_id, document_id: id, number: version } }, parseAs: "blob" })
        : api.GET("/v1/workspaces/{workspace_id}/documents/{document_id}/content", { params: { path: { workspace_id, document_id: id } }, parseAs: "blob" }));
      saveAs(content as Blob, name);
    },
  });
