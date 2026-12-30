"use client";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Download, Pencil, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { DocumentBadges } from "@/components/documents";
import { useWorkspace } from "@/components/workspace-context";
import { Button, buttonClass } from "@ui/button";
import { Badge, Card, ErrorState, Loading, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextArea, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatBytes, formatDay } from "@ui/format";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { api, unwrap, type Document, type DocumentDetail } from "@/lib/api/client";
import { documentQuery, workspaceKey } from "@/lib/api/queries";
import { CATEGORIES, categoryOptions, ORIGINS, uploadVersion, useDownload, VIRUS_CHECK, VISIBILITY } from "@/lib/documents";
import { useAgentOptions, useDepartmentOptions } from "@/lib/options";

export function DocumentPage({ documentId }: { documentId: string }) {
  const { workspace } = useWorkspace();
  const document = useQuery(documentQuery(workspace.id, documentId));
  return (
    <>
      <Link href={`/w/${workspace.id}/documents`} className={`${buttonClass("quiet")} mb-2 -ml-4`}>All documents</Link>
      <QueryState query={document}>{(data) => <View document={data} />}</QueryState>
    </>
  );
}

const Section = ({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) => (
  <Card className="p-5">
    <div className="mb-3 flex flex-wrap items-center justify-between gap-2"><h2 className="font-semibold">{title}</h2>{action}</div>
    {children}
  </Card>
);

function View({ document }: { document: DocumentDetail }) {
  const { workspace, open } = useWorkspace();
  const [dialog, setDialog] = useState<"edit" | "version" | "access" | "delete">();
  const download = useDownload(workspace.id);
  const close = () => setDialog(undefined);
  const path = { params: { path: { workspace_id: workspace.id, document_id: document.id } } };
  const refresh = workspaceKey(workspace.id);
  const again = useSave({ save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/documents/{document_id}/read-again", path)), message: "It will be read again", refresh });
  const keep = useSave({ save: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/documents/{document_id}/library", path)), message: "Added to the library", refresh });
  const restore = useSave({
    save: (number: number) => unwrap(api.POST("/v1/workspaces/{workspace_id}/documents/{document_id}/versions/{number}/restore", { params: { path: { ...path.params.path, number } } })),
    message: (saved) => `Version ${saved.version} is the current one`, refresh,
  });
  const edit = document.can_edit && open;
  const error = download.error ?? again.error ?? keep.error ?? restore.error;
  const facts: [string, ReactNode][] = [
    ["Kind", <>{CATEGORIES[document.category]} {document.category_source === "suggested" && <Badge>Suggested, not checked</Badge>}</>],
    ["Department", document.department_name ?? "Whole company"],
    ["Who may see it", VISIBILITY[document.visibility]],
    ["Belongs to", ORIGINS[document.origin]],
    ["Deleted on", document.delete_on ? formatDay(document.delete_on) : "Kept until someone deletes it"],
    ["Virus check", VIRUS_CHECK[document.virus_check]],
    ["Uploaded by", `${document.uploaded_by_name}, ${formatDateTime(document.created_at, workspace.timezone)}`],
  ];
  return (
    <>
      <PageHeader
        title={document.name} description={document.description || undefined}
        action={(
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" disabled={document.virus_check === "harmful"} busy={download.isPending} onClick={() => download.mutate(document)}><Download aria-hidden className="size-4" /> Download</Button>
            {edit && <Button variant="secondary" onClick={() => setDialog("version")}><Upload aria-hidden className="size-4" /> New version</Button>}
            {edit && <Button variant="secondary" onClick={() => setDialog("edit")}><Pencil aria-hidden className="size-4" /> Edit</Button>}
          </div>
        )}
      />
      <div className="mb-6 space-y-3">
        <div className="flex flex-wrap gap-2"><DocumentBadges document={document} /></div>
        {error && <Notice tone="error">{error.message}</Notice>}
        {document.text_error && <Notice tone="warn">{document.text_error}</Notice>}
        {document.meaning_error && <Notice tone="warn">It can only be found by its words: {document.meaning_error}</Notice>}
        {document.origin !== "library" && (
          <Notice>This file belongs to one {document.origin}, so it isn&apos;t company knowledge. {edit && <Button variant="quiet" busy={keep.isPending} onClick={() => keep.mutate()}>Add to the library</Button>}</Notice>
        )}
      </div>
      <div className="grid gap-6 lg:grid-cols-[3fr_2fr] lg:items-start">
        <div className="min-w-0 space-y-6">
          {document.origin === "library" && (
            <Section title="AI employees that may read it" action={document.can_share && open && <Button variant="quiet" onClick={() => setDialog("access")}>Change</Button>}>
              {document.ai_shared ? <p className="text-sm">Every AI employee.</p> : document.agents.length + document.departments.length === 0 ? <p className="text-muted text-sm">None yet.</p> : (
                <ul className="flex flex-wrap gap-2">
                  {document.agents.map((a) => <li key={a.id}><Badge>{a.name}</Badge></li>)}
                  {document.departments.map((d) => <li key={d.id}><Badge>Everyone in {d.name}</Badge></li>)}
                </ul>
              )}
              <p className="text-muted mt-3 text-sm">They use it only in work for people who may see it themselves.</p>
            </Section>
          )}
          <Section title="What AI employees read" action={edit && document.text_status !== "pending" && document.virus_check !== "harmful" && <Button variant="quiet" busy={again.isPending} onClick={() => again.mutate()}>Read again</Button>}>
            {document.text_method === "ocr" && <p className="text-muted mb-3 text-sm">Read from a picture, so there can be mistakes.</p>}
            {document.text_status === "ready" ? <Text key={document.version} document={document} /> : <p className="text-muted text-sm">{document.text_status === "pending" ? "The file is being read. This page updates by itself." : "There is no text to show."}</p>}
          </Section>
        </div>
        <div className="min-w-0 space-y-6">
          <Section title="Details">
            <dl className="space-y-3 text-sm">{facts.map(([name, value]) => <div key={name}><dt className="text-muted">{name}</dt><dd className="wrap-break-word">{value}</dd></div>)}</dl>
          </Section>
          <Section title="Versions">
            <ul className="divide-line divide-y text-sm">
              {document.versions.map((v) => (
                <li key={v.number} className="py-3">
                  <p className="flex flex-wrap items-center gap-2 font-medium">Version {v.number} {v.number === document.version && <Badge tone="good">Current</Badge>}</p>
                  {v.virus_check !== "clean" && <p className={v.virus_check === "harmful" ? "text-bad" : "text-muted"}>{v.virus_check === "harmful" ? `Virus found: ${v.virus_name}. It can't be opened.` : "Not checked for viruses yet"}</p>}
                  {v.note && <p className="wrap-break-word">{v.note}</p>}
                  <p className="text-muted wrap-break-word">{v.name}, {formatBytes(v.size_bytes)} · {v.uploaded_by_name}, {formatDateTime(v.created_at, workspace.timezone)}</p>
                  <div className="-ml-4 flex flex-wrap">
                    <Button variant="quiet" disabled={v.virus_check === "harmful"} aria-label={`Download version ${v.number}`} onClick={() => download.mutate({ id: document.id, name: v.name, version: v.number })}>Download</Button>
                    {edit && v.number !== document.version && v.virus_check !== "harmful" && <Button variant="quiet" aria-label={`Use this version: ${v.number}`} busy={restore.isPending && restore.variables === v.number} onClick={() => restore.mutate(v.number)}>Use this version</Button>}
                  </div>
                </li>
              ))}
            </ul>
          </Section>
          {document.can_delete && open && <Button variant="secondary" onClick={() => setDialog("delete")}>Delete document</Button>}
        </div>
      </div>
      {dialog === "edit" && <EditDialog document={document} onClose={close} />}
      {dialog === "version" && <VersionDialog document={document} onClose={close} />}
      {dialog === "access" && <AccessDialog document={document} onClose={close} />}
      {dialog === "delete" && <DeleteDialog document={document} onClose={close} />}
    </>
  );
}

function Text({ document }: { document: DocumentDetail }) {
  const { workspace } = useWorkspace();
  const text = useInfiniteQuery({
    queryKey: [...workspaceKey(workspace.id), "document-text", document.id, document.version],
    initialPageParam: 0,
    queryFn: ({ pageParam }) => unwrap(api.GET("/v1/workspaces/{workspace_id}/documents/{document_id}/text", {
      params: { path: { workspace_id: workspace.id, document_id: document.id }, query: { after: pageParam } },
    })),
    getNextPageParam: (last) => (last.length === 20 ? last.at(-1)?.position : undefined),
  });
  if (text.error && !text.data) return <ErrorState error={text.error} retry={() => text.refetch()} />;
  if (!text.data) return <Loading rows={2} />;
  return (
    <div tabIndex={0} role="region" aria-label="Text of the file" className="max-h-96 space-y-4 overflow-y-auto text-sm">
      {text.data.pages.flat().map((part) => (
        <div key={part.position}>
          {part.place && <h3 className="text-muted font-medium">{part.place}</h3>}
          <p className="wrap-break-word whitespace-pre-line">{part.content}</p>
        </div>
      ))}
      {text.hasNextPage && <Button variant="secondary" busy={text.isFetchingNextPage} onClick={() => text.fetchNextPage()}>Show more</Button>}
    </div>
  );
}

function EditDialog({ document, onClose }: { document: DocumentDetail; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PATCH("/v1/workspaces/{workspace_id}/documents/{document_id}", {
      params: { path: { workspace_id: workspace.id, document_id: document.id } },
      body: {
        name: values.text("name"), description: values.text("description"), department_id: values.id("department_id"),
        visibility: values.text("visibility") as Document["visibility"], category: values.text("category") as Document["category"],
        confidential: values.checked("confidential"), delete_on: values.id("delete_on"),
      },
    })),
    message: "Document saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Edit document" submit="Save document" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <TextField label="Name" name="name" defaultValue={document.name} maxLength={200} required />
      <TextArea label="Description" name="description" rows={2} defaultValue={document.description} maxLength={500} />
      <SelectField label="Kind" name="category" options={categoryOptions} defaultValue={document.category} hint={document.category_source === "suggested" ? "Suggested from words in the file. Saving confirms your choice." : undefined} />
      <SelectField label="Department" name="department_id" placeholder="Whole company" defaultValue={document.department_id ?? ""} options={useDepartmentOptions({ id: document.department_id, name: document.department_name })} />
      <SelectField label="Who may see it" name="visibility" options={Object.entries(VISIBILITY).map(([value, label]) => ({ value, label }))} defaultValue={document.visibility} hint="People who manage all documents always can." />
      <Checkbox label="Confidential" hint="It can't be given to every AI employee at once" name="confidential" defaultChecked={document.confidential} />
      <TextField label="Delete on" name="delete_on" type="date" defaultValue={document.delete_on ?? ""} hint="Leave empty to keep it. All its versions are deleted, and so are the notes AI employees made from it." />
    </FormDialog>
  );
}

function VersionDialog({ document, onClose }: { document: DocumentDetail; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (form: FormData) => uploadVersion(workspace.id, document.id, form.get("file") as File, String(form.get("note") ?? "")),
    message: (saved) => `Version ${saved.version} was added`, refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Add a new version" submit="Add version" saving={save} onSubmit={(_, form) => save.mutate(form)} onClose={onClose}>
      <TextField label="File" name="file" type="file" hint="It replaces what AI employees read. The older versions stay here." required />
      <TextField label="What changed?" name="note" maxLength={300} />
    </FormDialog>
  );
}

function AccessDialog({ document, onClose }: { document: DocumentDetail; onClose: () => void }) {
  const { workspace, can } = useWorkspace();
  const [everyone, setEveryone] = useState(document.ai_shared);
  const agents = useAgentOptions({ current: document.agents });
  const departments = useDepartmentOptions();
  const limited = document.confidential || document.visibility !== "company";
  const save = useSave({
    save: (form: FormData) => unwrap(api.PUT("/v1/workspaces/{workspace_id}/documents/{document_id}/access", {
      params: { path: { workspace_id: workspace.id, document_id: document.id } },
      body: {
        ai_shared: everyone,
        agent_ids: can("agents.manage") ? form.getAll("agent_ids").map(String) : document.agents.map((a) => a.id),
        department_ids: can("departments.manage") ? form.getAll("department_ids").map(String) : document.departments.map((d) => d.id),
      },
    })),
    message: "Access saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  const chosen = { agents: new Set(document.agents.map((a) => a.id)), departments: new Set(document.departments.map((d) => d.id)) };
  return (
    <FormDialog title="Who may read this file?" submit="Save access" saving={save} onSubmit={(_, form) => save.mutate(form)} onClose={onClose}>
      <Checkbox label="Every AI employee" hint={limited ? "Not possible while the file is confidential or limited to some people" : undefined} disabled={limited && !everyone} checked={everyone} onChange={(e) => setEveryone(e.target.checked)} />
      {can("agents.manage") && (
        <fieldset className="max-h-60 overflow-y-auto">
          <legend className="text-sm font-medium">AI employees</legend>
          {agents.map((a) => <Checkbox key={a.value} label={a.label} name="agent_ids" value={a.value} defaultChecked={chosen.agents.has(a.value)} />)}
        </fieldset>
      )}
      {can("departments.manage") && (
        <fieldset className="max-h-60 overflow-y-auto">
          <legend className="text-sm font-medium">All AI employees of a department</legend>
          {departments.map((d) => <Checkbox key={d.value} label={d.label} name="department_ids" value={d.value} defaultChecked={chosen.departments.has(d.value)} />)}
        </fieldset>
      )}
    </FormDialog>
  );
}

function DeleteDialog({ document, onClose }: { document: DocumentDetail; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const router = useRouter();
  const save = useSave({
    save: () => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/documents/{document_id}", { params: { path: { workspace_id: workspace.id, document_id: document.id } } })),
    message: `${document.name} was deleted`,
    // Not this page: its document is gone.
    refresh: [...workspaceKey(workspace.id), "documents"],
    onDone: () => router.replace(`/w/${workspace.id}/documents`),
  });
  return (
    <FormDialog title="Delete this document?" submit="Delete" tone="danger" saving={save} onSubmit={() => save.mutate()} onClose={onClose}>
      <p className="text-sm wrap-break-word">{document.name} and all its versions will be deleted for everyone, together with the notes AI employees made from it. This can&apos;t be undone.</p>
    </FormDialog>
  );
}
