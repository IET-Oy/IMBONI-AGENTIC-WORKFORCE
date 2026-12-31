"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, Search, Settings2, Upload } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { MissingDocuments } from "@/components/document-requests";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { Checkbox, SelectField, TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { formatBytes, formatDay } from "@ui/format";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { formatDate } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { api, unwrap, type Document, type KnowledgeSettings, type Passage } from "@/lib/api/client";
import { documentsQuery, knowledgeSettingsQuery, workspaceKey } from "@/lib/api/queries";
import { CATEGORIES, categoryOptions, ORIGINS, READING, uploadDocument, useDownload } from "@/lib/documents";
import { useAgentOptions, useDepartmentOptions } from "@/lib/options";

const PAGE_SIZE = 20;

export function DocumentBadges({ document }: { document: Document }) {
  return (
    <>
      <Badge tone={document.text_status === "failed" ? "warn" : "neutral"}>{READING[document.text_status]}{document.text_method === "ocr" && ", from a picture"}</Badge>
      {document.virus_check === "harmful" && <Badge tone="bad">Virus found</Badge>}
      {document.meaning_status === "failed" && <Badge tone="warn">Not found by meaning</Badge>}
      {document.ai_shared && <Badge tone="good">All AI employees</Badge>}
      {document.confidential && <Badge tone="warn">Confidential</Badge>}
      {document.visibility !== "company" && <Badge>{document.visibility === "department" ? "Department only" : "Restricted"}</Badge>}
    </>
  );
}

export function Documents() {
  const { workspace, can, open } = useWorkspace();
  const url = useUrlState();
  const [dialog, setDialog] = useState<"upload" | "settings">();
  const departments = useDepartmentOptions();
  const origin = (url.get("from") || "library") as Document["origin"];
  const documents = useQuery(documentsQuery(workspace.id, {
    q: url.get("q") || undefined, department_id: url.get("department") || undefined, origin,
    category: (url.get("category") || undefined) as Document["category"] | undefined, page: url.page, page_size: PAGE_SIZE,
  }));
  const download = useDownload(workspace.id);
  return (
    <>
      <PageHeader
        title="Documents" description="What your company knows, in files. AI employees read only those they are given."
        action={(
          <div className="flex flex-wrap gap-2">
            {can("documents.manage") && <Button variant="secondary" onClick={() => setDialog("settings")}><Settings2 aria-hidden className="size-4" /> Settings</Button>}
            {can("documents.upload") && open && <Button onClick={() => setDialog("upload")}><Upload aria-hidden className="size-4" /> Upload a file</Button>}
          </div>
        )}
      />
      <MissingDocuments className="mb-6" />
      <SearchInside />
      <div className="glass-plate mb-4 rounded-xl p-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <SearchField label="Search by file name" value={url.get("q")} onSearch={(q) => url.set({ q })} />
        <SelectField label="Show" options={Object.entries(ORIGINS).map(([value, label]) => ({ value, label }))} value={origin} onChange={(e) => url.set({ from: e.target.value === "library" ? "" : e.target.value })} />
        <SelectField label="Kind" placeholder="Every kind" options={categoryOptions} value={url.get("category")} onChange={(e) => url.set({ category: e.target.value })} />
        <SelectField label="Department" placeholder="All departments" options={departments} value={url.get("department")} onChange={(e) => url.set({ department: e.target.value })} />
      </div>
      {origin !== "library" && <div className="mb-4"><Notice>These files belong to one {origin}. They aren&apos;t company knowledge: AI employees find them only in that work, until someone adds them to the library.</Notice></div>}
      {download.error && <div className="mb-4"><Notice tone="error">{download.error.message}</Notice></div>}
      <Card>
        <QueryState query={documents}>
          {(data) => data.items.length === 0 ? (
            <EmptyState title="No documents here">PDF, Word, Excel, CSV, text and pictures can be read. Files can be up to 20 MB each.</EmptyState>
          ) : (
            <>
              <ul className="divide-line divide-y">
                {data.items.map((document) => (
                  <li key={document.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
                    <div className="min-w-0 flex-1 basis-60">
                      <Link href={`/w/${workspace.id}/documents/${document.id}`} className="font-medium wrap-break-word underline-offset-4 hover:underline">{document.name}</Link>
                      <p className="text-muted wrap-break-word">
                        {CATEGORIES[document.category]}{document.category_source === "suggested" && " (suggested)"} · {formatBytes(document.size_bytes)} · {document.department_name ?? "Whole company"} · {document.uploaded_by_name}, {formatDate(document.created_at, workspace.timezone)}
                        {document.version > 1 && ` · version ${document.version}`}{document.delete_on && ` · deleted on ${formatDay(document.delete_on)}`}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2"><DocumentBadges document={document} /></div>
                    <Button variant="quiet" disabled={document.virus_check === "harmful"} aria-label={`Download ${document.name}`} busy={download.isPending && download.variables.id === document.id} onClick={() => download.mutate(document)}>
                      <Download aria-hidden className="size-4" /> Download
                    </Button>
                  </li>
                ))}
              </ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
      {dialog === "upload" && <UploadDialog onClose={() => setDialog(undefined)} />}
      {dialog === "settings" && <SettingsDialog onClose={() => setDialog(undefined)} />}
    </>
  );
}

const MATCH = { words: "Same words", meaning: "Similar meaning", both: "Same words and meaning" } as const;

/** Searches the text of the library, as the reader or as one of the AI employees would. */
function SearchInside() {
  const { workspace, can } = useWorkspace();
  const agents = useAgentOptions();
  const search = useMutation({
    mutationFn: ({ query, agent_id }: { query: string; agent_id: string | null }) =>
      unwrap(api.POST("/v1/workspaces/{workspace_id}/documents/search", { params: { path: { workspace_id: workspace.id } }, body: { query, agent_id } })),
  });
  const found = search.data;
  return (
    <Card className="mb-6 p-4 sm:p-5">
      <h2 className="font-semibold">Search inside files</h2>
      <form
        className="mt-3 grid items-end gap-3 sm:grid-cols-[2fr_1fr_auto]"
        onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          search.mutate({ query: String(form.get("query")).trim(), agent_id: String(form.get("agent_id") ?? "") || null });
        }}
      >
        <TextField label="What are you looking for?" name="query" minLength={2} maxLength={300} required />
        {can("agents.read") && <SelectField label="Search as" name="agent_id" placeholder="Myself" options={agents} />}
        <Button type="submit" variant="secondary" busy={search.isPending}><Search aria-hidden className="size-4" /> Search</Button>
      </form>
      <div aria-live="polite" className="mt-4 space-y-3 empty:hidden">
        {search.error && <Notice tone="error">{search.error.message}</Notice>}
        {found?.note && <Notice tone="warn">{found.note}</Notice>}
        {found && found.passages.length === 0 && <p className="text-muted text-sm">Nothing found{search.variables?.agent_id && " that this AI employee may read"}.{!found.by_meaning && " Only the same words were looked for."}</p>}
        {found && found.passages.length > 0 && (
          <PassageList passages={found.passages} />
        )}
      </div>
    </Card>
  );
}

/** Pieces of files, each with the file it comes from. */
export function PassageList({ passages }: { passages: Passage[] }) {
  const { workspace } = useWorkspace();
  return (
    <ul aria-label="Found in files" className="divide-line max-h-96 divide-y overflow-y-auto text-sm" tabIndex={0}>
      {passages.map((p) => (
        <li key={p.ref} className="py-3">
          <p><Link href={`/w/${workspace.id}/documents/${p.document_id}`} className="font-medium wrap-break-word underline underline-offset-4">{p.document}</Link> <span className="text-muted">{[p.place, `version ${p.version}`, MATCH[p.match]].filter(Boolean).join(" · ")}</span></p>
          <p className="mt-1 line-clamp-4 wrap-break-word whitespace-pre-line">{p.text}</p>
        </li>
      ))}
    </ul>
  );
}

function UploadDialog({ onClose }: { onClose: () => void }) {
  const { workspace } = useWorkspace();
  const save = useSave({
    save: (form: FormData) => uploadDocument(workspace.id, form.get("file") as File, { department_id: String(form.get("department_id") ?? "") }),
    message: (saved) => `${saved.name} was uploaded`,
    refresh: workspaceKey(workspace.id),
    onDone: onClose,
  });
  return (
    <FormDialog title="Upload a file" submit="Upload" saving={save} onSubmit={(_, form) => save.mutate(form)} onClose={onClose}>
      <TextField label="File" name="file" type="file" hint="Up to 20 MB. Everyone who can see documents can download it, until you limit that on its page. No AI employee reads it until you choose who." required />
      <SelectField label="Department" name="department_id" placeholder="Whole company" options={useDepartmentOptions()} />
    </FormDialog>
  );
}

const LANGUAGES: Record<KnowledgeSettings["ocr_languages"][number], string> = {
  eng: "English", fin: "Finnish", swe: "Swedish", fra: "French", deu: "German", spa: "Spanish", por: "Portuguese", ita: "Italian", nld: "Dutch", swa: "Swahili", ara: "Arabic",
};
const PROVIDERS = { openai: "OpenAI", google: "Google" } as const;
const DAYS = [
  ["conversation_file_days", "Files of conversations"], ["task_file_days", "Files of tasks"],
  ["task_note_days", "Notes AI employees make for one task"], ["agent_note_days", "Notes AI employees keep for all their work"],
] as const;

function SettingsDialog({ onClose }: { onClose: () => void }) {
  const { workspace } = useWorkspace();
  const settings = useQuery(knowledgeSettingsQuery(workspace.id));
  return settings.data
    ? <SettingsForm settings={settings.data} onClose={onClose} />
    : <FormDialog title="Document settings" saving={{ isPending: false, error: settings.error }} onSubmit={() => {}} onClose={onClose}>{!settings.error && <p className="text-sm">Loading</p>}</FormDialog>;
}

function SettingsForm({ settings, onClose }: { settings: KnowledgeSettings; onClose: () => void }) {
  const { workspace, can, open } = useWorkspace();
  const save = useSave({
    save: (values: FormValues) => {
      const days = (key: string) => (values.text(key) ? values.number(key) : null);
      return unwrap(api.PUT("/v1/workspaces/{workspace_id}/knowledge-settings", {
        params: { path: { workspace_id: workspace.id } },
        body: {
          meaning_provider: can("ai.manage") ? (values.id("meaning_provider") as KnowledgeSettings["meaning_provider"]) : settings.meaning_provider,
          ocr_languages: (Object.keys(LANGUAGES) as KnowledgeSettings["ocr_languages"]).filter((code) => values.checked(code)),
          conversation_file_days: days("conversation_file_days"), task_file_days: days("task_file_days"),
          task_note_days: days("task_note_days"), agent_note_days: days("agent_note_days"),
        },
      }));
    },
    message: "Settings saved", refresh: workspaceKey(workspace.id), onDone: onClose,
  });
  return (
    <FormDialog title="Document settings" submit={open ? "Save settings" : undefined} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <SelectField
        label="Search by meaning" name="meaning_provider" placeholder="Off: look for the same words only" defaultValue={settings.meaning_provider ?? ""} disabled={!can("ai.manage")}
        options={settings.choices.map((c) => ({ value: c.provider, label: `${PROVIDERS[c.provider]}, about $${c.price} per million tokens${c.usable ? "" : " (not connected)"}` }))}
        hint="Sends the text of every file, and every question, to this provider. It counts towards your AI budget."
      />
      {settings.simulated && <Notice tone="warn">Simulated: a stand-in for testing answers here, not a real provider.</Notice>}
      <fieldset>
        <legend className="text-sm font-medium">Languages in scans and pictures</legend>
        <p className="text-muted text-sm">Choose up to three. Files that were read before stay as they are.</p>
        <div className="grid grid-cols-2 gap-x-4">
          {Object.entries(LANGUAGES).map(([code, name]) => <Checkbox key={code} label={name} name={code} defaultChecked={settings.ocr_languages.includes(code as keyof typeof LANGUAGES)} />)}
        </div>
      </fieldset>
      <fieldset className="space-y-3">
        <legend className="text-sm font-medium">Delete after this many days</legend>
        <p className="text-muted text-sm">Leave empty to keep things until someone deletes them. A change counts for what is added from now on.</p>
        {DAYS.map(([key, label]) => <TextField key={key} label={label} name={key} type="number" min={1} max={3650} step={1} defaultValue={settings[key] ?? ""} />)}
      </fieldset>
    </FormDialog>
  );
}
