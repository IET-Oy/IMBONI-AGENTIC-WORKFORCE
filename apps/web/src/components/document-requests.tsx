"use client";
import { useQuery } from "@tanstack/react-query";
import { FileQuestion } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card } from "@ui/feedback";
import { SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatDateTime } from "@ui/time";
import { useSave } from "@ui/use-save";
import { api, unwrap, type DocumentRequest } from "@/lib/api/client";
import { documentRequestsQuery, documentsQuery, workspaceKey } from "@/lib/api/queries";
import { uploadDocument } from "@/lib/documents";

const STATUS = {
  pending: { label: "Waiting for the file", tone: "warn" }, received: { label: "Received", tone: "good" },
  not_available: { label: "Doesn't exist", tone: "neutral" }, withdrawn: { label: "No longer needed", tone: "neutral" },
} as const;

/** Files that AI employees wait for. Shows nothing while they have all they need. */
export function MissingDocuments({ taskId, className = "" }: { taskId?: string; className?: string }) {
  const { workspace } = useWorkspace();
  const requests = useQuery(documentRequestsQuery(workspace.id, { waiting: true, task_id: taskId, page_size: 100 }));
  if (!requests.data?.items.length) return null;
  return <RequestList items={requests.data.items} withTask={!taskId} className={className} />;
}

export function RequestList({ items, withTask, className = "" }: { items: DocumentRequest[]; withTask?: boolean; className?: string }) {
  const { workspace, open } = useWorkspace();
  const [answering, setAnswering] = useState<DocumentRequest>();
  return (
    <Card className={`p-4 sm:p-5 ${className}`}>
      <h2 className="flex items-center gap-2 font-semibold"><FileQuestion aria-hidden className="size-5" /> Documents that AI employees asked for</h2>
      <ul className="divide-line mt-2 divide-y text-sm">
        {items.map((item) => (
          <li key={item.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-3">
            <div className="min-w-0 flex-1 basis-60">
              <p className="font-medium wrap-break-word">{item.title}</p>
              {item.reason && <p className="wrap-break-word">{item.agent_name}: “{item.reason}”</p>}
              <p className="text-muted wrap-break-word">
                {withTask && <><Link href={`/w/${workspace.id}/tasks/${item.task_id}`} className="underline underline-offset-4">{item.task_title}</Link> · </>}
                {item.status === "pending" ? `asked ${item.requested_from_name}, ${formatDateTime(item.created_at, workspace.timezone)}`
                  : [item.answered_by_name, item.answered_at && formatDateTime(item.answered_at, workspace.timezone), item.document_name, item.note].filter(Boolean).join(" · ")}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <Badge tone={STATUS[item.status].tone}>{item.reading ? "Being read" : STATUS[item.status].label}</Badge>
              {item.can_answer && open && <Button aria-label={`Answer: ${item.title}`} onClick={() => setAnswering(item)}>Answer</Button>}
            </div>
          </li>
        ))}
      </ul>
      {answering && <AnswerDialog request={answering} onClose={() => setAnswering(undefined)} />}
    </Card>
  );
}

function AnswerDialog({ request, onClose }: { request: DocumentRequest; onClose: () => void }) {
  const { workspace, can } = useWorkspace();
  const upload = can("documents.upload");
  const files = useQuery({ ...documentsQuery(workspace.id, { page_size: 100 }), enabled: can("documents.read") });
  const save = useSave({
    save: async (form: FormData) => {
      const note = String(form.get("note") ?? "").trim();
      const file = form.get("file");
      const chosen = String(form.get("document_id") ?? "");
      const isNew = file instanceof File && file.size > 0;
      if (!isNew && !chosen && !note) throw new Error("Choose a file, or say why there is none.");
      const document_id = isNew ? (await uploadDocument(workspace.id, file, { origin: "task" })).id : chosen || null;
      return unwrap(api.POST("/v1/workspaces/{workspace_id}/document-requests/{request_id}/answer", {
        params: { path: { workspace_id: workspace.id, request_id: request.id } }, body: { document_id, note },
      }));
    },
    message: (saved) => (saved.status === "received" ? `${request.agent_name} goes on once the file has been read` : `${request.agent_name} goes on without it`),
    refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title={`${request.agent_name} needs a document`} submit="Send answer" saving={save} onSubmit={(_, form) => save.mutate(form)} onClose={onClose}>
      <div className="text-sm"><p className="font-medium wrap-break-word">{request.title}</p>{request.reason && <p className="text-muted wrap-break-word">{request.reason}</p>}</div>
      {upload && <TextField label="Upload the file" name="file" type="file" hint={`${request.agent_name} can read it for this task only.`} />}
      {can("documents.read") && <SelectField label={upload ? "Or choose one you already have" : "Choose the document"} name="document_id" placeholder="None" options={(files.data?.items ?? []).map((f) => ({ value: f.id, label: f.name }))} />}
      <TextArea label="Note (optional with a file)" name="note" rows={2} maxLength={1000} hint="If there is no such document, say so here. The work then goes on without it." />
    </FormDialog>
  );
}
