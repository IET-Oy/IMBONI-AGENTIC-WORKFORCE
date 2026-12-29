"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, Upload } from "lucide-react";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { SelectField, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatBytes } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { formatDate } from "@ui/time";
import { useSave } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type Document } from "@/lib/api/client";
import { documentsQuery, workspaceKey } from "@/lib/api/queries";
import { useDepartmentOptions } from "@/lib/options";

const PAGE_SIZE = 20;
const READING = { pending: "Not read yet", ready: "Readable by AI", unsupported: "AI can't read this type", failed: "AI couldn't read it" } as const;
const MAX_BYTES = 20 * 1024 * 1024;

export function Documents() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [uploading, setUploading] = useState(false);
  const [deleting, setDeleting] = useState<Document>();
  const departments = useDepartmentOptions();
  const documents = useQuery(documentsQuery(workspace.id, {
    q: url.get("q") || undefined, department_id: url.get("department") || undefined, page: url.page, page_size: PAGE_SIZE,
  }));
  const download = useMutation({
    mutationFn: async (document: Document) => {
      const content = await unwrap(api.GET("/v1/workspaces/{workspace_id}/documents/{document_id}/content", {
        params: { path: { workspace_id: workspace.id, document_id: document.id } }, parseAs: "blob",
      }));
      const link = window.document.createElement("a");
      link.href = URL.createObjectURL(content as Blob);
      link.download = document.name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
    },
  });
  return (
    <>
      <PageHeader
        title="Documents" description="Files your company shares. AI employees read only those they are given."
        action={can("documents.upload") && open && <Button onClick={() => setUploading(true)}><Upload aria-hidden className="size-4" /> Upload a file</Button>}
      />
      <div className="mb-4 grid gap-3 sm:grid-cols-[2fr_1fr]">
        <SearchField label="Search by file name" value={url.get("q")} onSearch={(q) => url.set({ q })} />
        <SelectField label="Department" placeholder="All departments" options={departments} value={url.get("department")} onChange={(e) => url.set({ department: e.target.value })} />
      </div>
      {download.error && <div className="mb-4"><Notice tone="error">{download.error.message}</Notice></div>}
      <Card>
        <QueryState query={documents}>
          {(data) => data.items.length === 0 ? (
            <EmptyState title="No documents here">Files can be up to 20 MB each.</EmptyState>
          ) : (
            <>
              <ul className="divide-line divide-y">
                {data.items.map((document) => (
                  <li key={document.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
                    <div className="min-w-0 flex-1 basis-60">
                      <p className="font-medium wrap-break-word">{document.name}</p>
                      <p className="text-muted wrap-break-word">
                        {formatBytes(document.size_bytes)} · {document.department_name ?? "Whole company"} · {document.uploaded_by_name}, {formatDate(document.created_at, workspace.timezone)}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Badge tone={document.text_status === "failed" ? "warn" : "neutral"}>{READING[document.text_status]}</Badge>
                      {document.ai_shared && <Badge tone="good">All AI employees</Badge>}
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {document.can_share && open && <Sharing document={document} />}
                      <Button variant="quiet" aria-label={`Download ${document.name}`} busy={download.isPending && download.variables.id === document.id} onClick={() => download.mutate(document)}>
                        <Download aria-hidden className="size-4" /> Download
                      </Button>
                      {document.can_delete && open && <Button variant="quiet" aria-label={`Delete ${document.name}`} onClick={() => setDeleting(document)}>Delete</Button>}
                    </div>
                  </li>
                ))}
              </ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
      {uploading && <UploadDialog onClose={() => setUploading(false)} />}
      {deleting && <DeleteDialog document={deleting} onClose={() => setDeleting(undefined)} />}
    </>
  );
}

function Sharing({ document }: { document: Document }) {
  const { workspace } = useWorkspace();
  const [asking, setAsking] = useState(false);
  const save = useSave({
    save: () => unwrap(api.PUT("/v1/workspaces/{workspace_id}/documents/{document_id}/sharing", {
      params: { path: { workspace_id: workspace.id, document_id: document.id } }, body: { ai_shared: !document.ai_shared },
    })),
    message: (saved) => `${saved.name} is ${saved.ai_shared ? "open to" : "no longer open to"} all AI employees`,
    refresh: workspaceKey(workspace.id),
    onDone: () => setAsking(false),
  });
  const verb = document.ai_shared ? "Stop sharing" : "Share with AI";
  return (
    <>
      <Button variant="quiet" aria-label={`${verb}: ${document.name}`} onClick={() => setAsking(true)}>{verb}</Button>
      {asking && (
        <FormDialog title={document.ai_shared ? "Stop sharing with all AI employees?" : "Share with all AI employees?"} submit={verb} saving={save} onSubmit={() => save.mutate()} onClose={() => setAsking(false)}>
          <p className="text-sm wrap-break-word">{document.ai_shared ? `Only AI employees and departments that ${document.name} is linked to can read it afterwards.` : `Every AI employee in your company can read ${document.name}, and use it in answers to anyone who may see documents.`}</p>
        </FormDialog>
      )}
    </>
  );
}

function UploadDialog({ onClose }: { onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: async (form: FormData) => {
      const file = form.get("file") as File;
      if (file.size > MAX_BYTES) throw new Error("Files can be up to 20 MB.");
      const body = new FormData();
      body.set("file", file);
      if (form.get("department_id")) body.set("department_id", String(form.get("department_id")));
      return unwrap(api.POST("/v1/workspaces/{workspace_id}/documents", {
        params: { path: { workspace_id: workspace.id } },
        body: { file: "" }, // only satisfies the type: the form below is what gets sent
        bodySerializer: () => body,
      }));
    },
    message: (saved) => `${saved.name} was uploaded`,
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title="Upload a file" submit="Upload" saving={save} onSubmit={(_, form) => save.mutate(form)} onClose={onClose}>
      <TextField label="File" name="file" type="file" hint="Up to 20 MB. Everyone who can see documents can download it." required />
      <SelectField label="Department" name="department_id" placeholder="Whole company" options={useDepartmentOptions()} />
    </FormDialog>
  );
}

function DeleteDialog({ document, onClose }: { document: Document; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: () => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/documents/{document_id}", {
      params: { path: { workspace_id: workspace.id, document_id: document.id } },
    })),
    message: `${document.name} was deleted`,
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title="Delete this document?" submit="Delete" tone="danger" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm wrap-break-word">{document.name} will be deleted for everyone. This can&apos;t be undone.</p>
    </FormDialog>
  );
}
