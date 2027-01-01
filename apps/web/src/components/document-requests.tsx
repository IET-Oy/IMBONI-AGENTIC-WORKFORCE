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
import { formatDay } from "@ui/format";
import { useSave } from "@ui/use-save";
import { api, unwrap, type InformationRequest } from "@/lib/api/client";
import { documentsQuery, requestsQuery, workspaceKey } from "@/lib/api/queries";
import { uploadDocument } from "@/lib/documents";
import { STATUS } from "@/lib/information";

/** What AI employees wait for: for one task, or from you. Shows nothing while they have all they need. */
export function MissingDocuments({ taskId, className = "" }: { taskId?: string; className?: string }) {
  const { workspace } = useWorkspace();
  const requests = useQuery(requestsQuery(workspace.id, { show: "waiting", mine: !taskId, task_id: taskId, page_size: taskId ? 50 : 5 }));
  if (!requests.data?.items.length) return null;
  const more = requests.data.total - requests.data.items.length;
  return (
    <Card className={`p-4 sm:p-5 ${className}`}>
      <h2 className="flex items-center gap-2 font-semibold"><FileQuestion aria-hidden className="size-5" /> Documents that AI employees asked for</h2>
      <RequestList items={requests.data.items} />
      {more > 0 && <p className="mt-2 text-sm"><Link href={`/w/${workspace.id}/requests`} className="text-brand font-medium underline underline-offset-4">And {more} more</Link></p>}
    </Card>
  );
}

export function RequestList({ items }: { items: InformationRequest[] }) {
  const { workspace, open } = useWorkspace();
  const [answering, setAnswering] = useState<InformationRequest>();
  return (
    <>
      <ul className="divide-line mt-2 divide-y text-sm">
        {items.map((item) => (
          <li key={item.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-3">
            <div className="min-w-0 flex-1 basis-60">
              <Link href={`/w/${workspace.id}/requests/${item.id}`} className="inline-block py-1 font-medium wrap-break-word underline-offset-4 hover:underline">{item.title}</Link>
              {item.reason && <p className="wrap-break-word">{item.agent_name}: <em>“{item.reason}”</em></p>}
              <p className="text-muted wrap-break-word">
                {[`Request ${item.number}`, `from ${item.escalated_to_name ?? item.requested_from_name}`, !item.closed_at && `due ${formatDay(item.due_on)}`, item.reminders > 0 && `reminded ${item.reminders === 1 ? "once" : `${item.reminders} times`}`].filter(Boolean).join(", ")}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <StatusBadge request={item} />
              {item.can_answer && open && item.wants === "file" && <Button aria-label={`Answer: ${item.title}`} onClick={() => setAnswering(item)}>Answer</Button>}
            </div>
          </li>
        ))}
      </ul>
      {answering && <AnswerDialog request={answering} onClose={() => setAnswering(undefined)} />}
    </>
  );
}

export const StatusBadge = ({ request }: { request: Pick<InformationRequest, "status" | "reading"> }) => (
  <Badge tone={STATUS[request.status].tone}>{request.reading ? "Being read" : request.status === "received" ? "Being checked" : STATUS[request.status].label}</Badge>
);

export function AnswerDialog({ request, onClose }: { request: InformationRequest; onClose: () => void }) {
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
      return unwrap(api.POST("/v1/workspaces/{workspace_id}/information-requests/{request_id}/answer", {
        params: { path: { workspace_id: workspace.id, request_id: request.id } }, body: { document_id, note },
      }));
    },
    message: (saved) => (saved.status === "received" ? "File given. It is checked next" : `${request.agent_name} knows that there is none`),
    refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title={`${request.agent_name} needs a document`} submit="Send answer" saving={save} onSubmit={(_, form) => save.mutate(form)} onClose={onClose}>
      <div className="text-sm"><p className="font-medium wrap-break-word">{request.title}</p>{request.reason && <p className="text-muted wrap-break-word">{request.reason}</p>}</div>
      {upload && <TextField label="Upload the file" name="file" type="file" hint={request.requirement_id ? "It is checked first. It stays in the library, where only the department sees it." : `It is checked first. Then ${request.agent_name} can use it for this work.`} />}
      {can("documents.read") && <SelectField label={upload ? "Or choose one you already have" : "Choose the document"} name="document_id" placeholder="None" options={(files.data?.items ?? []).map((f) => ({ value: f.id, label: f.name }))} />}
      <TextArea label="Note (optional with a file)" name="note" rows={2} maxLength={1000} hint="If there is no such document, say so here. The work then goes on without it." />
    </FormDialog>
  );
}
